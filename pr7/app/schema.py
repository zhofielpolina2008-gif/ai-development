"""Формат відповіді та перевірка JSON перед викликом правил."""

import json
from decimal import Decimal

from jsonschema import Draft202012Validator

TEXT = {"type": ["string", "null"]}
MONEY = {"type": ["string", "number", "null"]}


def object_schema(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def output_schema() -> dict:
    item = object_schema({
        "name": TEXT, "unit": TEXT, "quantity": MONEY, "price": MONEY, "amount": MONEY,
    })
    return object_schema({
        "document_type": {"enum": ["рахунок", "інший", None]},
        "number": TEXT,
        "date": TEXT,
        "valid_until": TEXT,
        "supplier": object_schema({"name": TEXT, "code": TEXT, "iban": TEXT}),
        "buyer": object_schema({"name": TEXT, "code": TEXT}),
        "items": {"type": ["array", "null"], "items": item},
        "total_without_vat": MONEY,
        "vat": MONEY,
        "total": MONEY,
    })


def json_values(value):
    """Підготувати значення для інтерфейсу, зберігаючи всі цифри."""
    if isinstance(value, dict):
        return {key: json_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_values(item) for item in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str):
        return value.strip() or None
    return value


def invalid_constant(value: str):
    raise ValueError(f"Недопустиме число JSON: {value}.")


def validate(raw: str) -> dict:
    """Порожні рядки означають відсутнє значення."""
    value = json.loads(raw, parse_float=Decimal, parse_constant=invalid_constant)
    validator = Draft202012Validator(output_schema())
    problem = next(validator.iter_errors(value), None)
    if problem is not None:
        field = ".".join(map(str, problem.absolute_path)) or "document"
        raise ValueError(f"Неправильна структура поля {field}.")
    return json_values(value)
