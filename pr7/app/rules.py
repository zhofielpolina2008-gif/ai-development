"""Перевірка реквізитів, дат і сум за даними документа."""

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "reference"
CENT = Decimal("0.01")


@dataclass
class Issue:
    field: str
    rule: str
    message: str
    severity: str = "error"


def load_reference() -> tuple[dict, list[dict]]:
    company = json.loads((REFERENCE_DIR / "company.json").read_text(encoding="utf-8"))
    suppliers = json.loads((REFERENCE_DIR / "suppliers.json").read_text(encoding="utf-8"))
    return company, suppliers


def compact(value: str) -> str:
    return "".join(value.split())


def normal_name(value: str) -> str:
    value = value.translate(str.maketrans({"’": "'", "ʼ": "'", "‘": "'"}))
    value = value.translate(str.maketrans("", "", '«»"“”'))
    return " ".join(value.casefold().split())


def iban_digits(value: str) -> str:
    return compact(value).upper()


def code_is_valid(code: str) -> bool:
    if re.fullmatch(r"[0-9]{10}", code):
        weights = (-1, 5, 7, 9, 4, 6, 10, 5, 7)
        checksum = sum(int(digit) * weight for digit, weight in zip(code, weights)) % 11 % 10
        return checksum == int(code[-1])
    if not re.fullmatch(r"[0-9]{8}", code):
        return False

    weights = (1, 2, 3, 4, 5, 6, 7)
    if 30_000_000 <= int(code) < 60_000_000:
        weights = (7, 1, 2, 3, 4, 5, 6)
    checksum = sum(int(digit) * weight for digit, weight in zip(code, weights)) % 11
    if checksum == 10:
        checksum = sum(int(digit) * (weight + 2) for digit, weight in zip(code, weights)) % 11
    return checksum % 10 == int(code[-1])


def number_value(value: str | int) -> Decimal:
    text = compact(str(value)).replace(",", ".")
    if not re.fullmatch(r"[+-]?[0-9]{1,14}(?:\.[0-9]{1,6})?", text):
        raise ValueError("Очікується десяткове число.")
    return Decimal(text)


def read_number(value, field: str, issues: list[Issue]) -> Decimal | None:
    if value is None:
        return None
    try:
        return number_value(value)
    except ValueError:
        issues.append(Issue(field, "number_format", "Потрібне десяткове число."))
        return None


def read_date(value: str | None, field: str, issues: list[Issue]) -> date | None:
    if value is None:
        return None
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        issues.append(Issue(field, "date_format", "Потрібна дійсна дата у форматі РРРР-ММ-ДД."))
        return None


def check_sums(document: dict, supplier: dict | None, issues: list[Issue]) -> None:
    subtotal = read_number(document["total_without_vat"], "total_without_vat", issues)
    vat = read_number(document["vat"], "vat", issues)
    total = read_number(document["total"], "total", issues)
    line_amounts = []

    with localcontext() as context:
        context.prec = 50
        for index, row in enumerate(document["items"] or []):
            path = f"items.{index}"
            quantity = read_number(row["quantity"], f"{path}.quantity", issues)
            price = read_number(row["price"], f"{path}.price", issues)
            amount = read_number(row["amount"], f"{path}.amount", issues)
            line_amounts.append(amount)

            if None not in (quantity, price, amount):
                calculated = (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
                if abs(calculated - amount) > CENT:
                    issues.append(Issue(f"{path}.amount", "arithmetic_line",
                                        "Сума рядка не дорівнює кількості, помноженій на ціну."))

        if subtotal is not None and line_amounts and None not in line_amounts:
            if abs(sum(line_amounts) - subtotal) > CENT:
                issues.append(Issue("total_without_vat", "arithmetic_subtotal",
                                    "Підсумок без ПДВ не збігається із сумою позицій."))

        if subtotal is not None and vat is not None and supplier is not None:
            rate = Decimal("0.20") if supplier["vat_payer"] else Decimal("0")
            calculated = (subtotal * rate).quantize(CENT, rounding=ROUND_HALF_UP)
            if (rate == 0 and vat != 0) or (rate != 0 and abs(calculated - vat) > CENT):
                issues.append(Issue("vat", "arithmetic_vat",
                                    "ПДВ не відповідає ставці постачальника."))

        if None not in (subtotal, vat, total) and abs(subtotal + vat - total) > CENT:
            issues.append(Issue("total", "arithmetic_total",
                                "До сплати має бути підсумок без ПДВ плюс ПДВ."))


def check(document: dict) -> list[Issue]:
    if document["document_type"] == "інший":
        return [Issue("document_type", "document_type", "Документ не є рахунком на оплату.")]

    seller = document["supplier"]
    buyer = document["buyer"]
    required = {field: document[field] for field in (
        "document_type", "number", "date", "items", "total_without_vat", "vat", "total",
    )}
    required.update({f"supplier.{key}": value for key, value in seller.items()})
    required.update({f"buyer.{key}": value for key, value in buyer.items()})
    for index, row in enumerate(document["items"] or []):
        required.update({f"items.{index}.{key}": value for key, value in row.items()})

    issues = [
        Issue(field, "missing_required", "Обов’язкове поле відсутнє або не читається.")
        for field, value in required.items()
        if value is None or value == []
    ]

    company, suppliers = load_reference()
    for prefix, party in (("supplier", seller), ("buyer", buyer)):
        if party["code"] and not code_is_valid(compact(party["code"])):
            issues.append(Issue(f"{prefix}.code", "code_checksum",
                                "Формат коду або контрольна цифра неправильні."))

    buyer_code = compact(buyer["code"] or "")
    if buyer_code and buyer_code != company["code"]:
        issues.append(Issue("buyer.code", "buyer", "Код покупця не збігається з нашою компанією."))
    if buyer["name"] and normal_name(buyer["name"]) != normal_name(company["name"]):
        issues.append(Issue("buyer.name", "buyer", "Рахунок виставлено іншому покупцеві."))

    supplier_code = compact(seller["code"] or "")
    supplier = next((entry for entry in suppliers if entry["code"] == supplier_code), None)
    if supplier_code and supplier is None:
        issues.append(Issue("supplier.code", "supplier_registry", "Постачальника немає в довіднику."))
    if supplier and seller["name"] and normal_name(seller["name"]) != normal_name(supplier["name"]):
        issues.append(Issue("supplier.name", "supplier_registry", "Назва постачальника не збігається з довідником."))

    iban = iban_digits(seller["iban"] or "")
    if iban:
        if not re.fullmatch(r"UA[0-9]{27}", iban):
            issues.append(Issue("supplier.iban", "iban_format", "IBAN має починатися з UA і містити 27 цифр."))
        elif not (2 <= int(iban[2:4]) <= 98 and int(iban[4:] + "3010" + iban[2:4]) % 97 == 1):
            issues.append(Issue("supplier.iban", "iban_checksum", "Контрольне число IBAN неправильне."))
        if supplier and iban != supplier["iban"]:
            issues.append(Issue("supplier.iban", "iban_registry", "IBAN не збігається з довідником."))

    issued = read_date(document["date"], "date", issues)
    expires = read_date(document["valid_until"], "valid_until", issues)
    if issued and issued > date.today():
        issues.append(Issue("date", "future_date", "Дата рахунку не може бути в майбутньому."))
    if issued and expires and expires < issued:
        issues.append(Issue("valid_until", "date_order", "Строк дії раніше за дату рахунку."))

    check_sums(document, supplier, issues)
    return issues
