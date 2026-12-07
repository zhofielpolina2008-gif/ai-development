"""Структура та перевірка розбору звернення."""

import json
import re

from jsonschema import Draft202012Validator

FIELDS = {
    "route": {"type": "string", "enum": ["return", "cancel", "status", "other", "multiple"]},
    "order_id": {"type": ["string", "null"], "maxLength": 24},
    "product": {"type": ["string", "null"], "maxLength": 120},
    "reason_text": {"type": ["string", "null"], "maxLength": 180},
    "quantity": {"type": ["integer", "null"], "minimum": 1, "maximum": 100},
}


def request_schema() -> dict:
    return {"type": "object", "properties": FIELDS, "required": list(FIELDS), "additionalProperties": False}


def validate(raw: str) -> dict:
    data = json.loads(raw)
    Draft202012Validator(request_schema()).validate(data)
    for name in ("order_id", "product", "reason_text"):
        if data[name] is not None:
            data[name] = data[name].strip() or None
    return data


def words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def grounded(data: dict, text: str) -> dict:
    """Перевірити, що дані для подальших кроків є в тексті клієнта."""
    plain = words(text)
    route = data["route"]
    wants_return = bool(re.search(r"\bповерн", plain))
    wants_cancel = bool(re.search(r"\b(?:скасу|відмін)", plain))
    admin = bool(re.search(r"повернен\w* кошт|поверніть (?:мені )?грош|нараху\w* бонус|змініть цін", plain))
    if admin:
        route = "other"
    elif wants_return and wants_cancel:
        route = "multiple"
    elif (route == "return" and not wants_return) or (route == "cancel" and not wants_cancel):
        raise ValueError("Вид дії не підтверджено текстом.")
    if route in {"other", "multiple"}:
        return {"route": route, "order_id": None, "product": None, "reason_text": None, "quantity": None}

    result = data.copy()
    result["route"] = route
    if data["order_id"]:
        if not re.fullmatch(r"№?\s*[0-9](?:\s*[0-9]){0,11}", data["order_id"]):
            raise ValueError("Некоректний номер замовлення.")
        order = re.sub(r"\D", "", data["order_id"])
        pattern = r"(?<!\d)" + r"\s*".join(order) + r"(?!\d)"
        if not re.search(pattern, text):
            raise ValueError("Номера замовлення немає в тексті.")
        result["order_id"] = order
    for name in ("product", "reason_text"):
        value = result[name]
        if value and f" {words(value)} " not in f" {plain} ":
            raise ValueError("Назву товару або причину не підтверджено текстом.")

    count = re.search(r"\b([0-9]{1,3})\s*(?:шт\b|одиниц\w*|упаков\w*)", plain)
    both = bool(re.search(r"\b(?:обидві|обидва|дві|два)\b", plain))
    quantity = int(count[1]) if count else 2 if both else 1
    if route == "return" and data["quantity"] not in (None, quantity):
        raise ValueError("Кількість не підтверджено текстом.")
    result["quantity"] = quantity if route == "return" else None
    return result


def return_reason(raw: str | None) -> str | None:
    text = words(raw or "")
    groups = {
        "not_suitable": r"не підійш|не знадоб|завелик|замал",
        "defect": r"\bdefect\b|дефект|не працю|перестав|не заряджа|не вмика",
        "wrong_item": r"не той товар|інший товар",
        "damaged": r"пошкодж|розбит",
    }
    found = [code for code, pattern in groups.items() if re.search(pattern, text)]
    return found[0] if len(found) == 1 else None
