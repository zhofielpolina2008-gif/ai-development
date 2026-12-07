"""Дозволені інструменти магазину та перевірка їхніх аргументів."""

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock

from jsonschema import Draft202012Validator

from shop import service

STORE_LOCK = RLock()
ORDER_ID = {"type": "string", "pattern": r"^№?\s*[0-9](?:[ \u00a0]*[0-9]){0,11}$"}
SKU = {"type": "string", "pattern": r"^[A-Za-z0-9-]{1,32}$"}
QUANTITY = {"type": "integer", "minimum": 1, "maximum": 100}


@dataclass
class Context:
    customer_id: str
    question: str = ""


@dataclass
class ToolResult:
    status: str
    content: dict
    reason: str | None = None
    arguments: dict | None = None


def parameters(properties, required=()):
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


TOOLS = {
    "list_orders": ("Показати замовлення поточного клієнта, коли він не назвав номер.",
                    parameters({})),
    "get_order": ("Статус, товари або відправлення конкретного замовлення. Номер беріть з питання.",
                  parameters({"order_id": ORDER_ID}, ("order_id",))),
    "search_products": ("Знайти артикул товару за назвою. Для конкретного товару передайте коротку назву моделі.",
                        parameters({"query": {"type": "string", "minLength": 1, "maxLength": 120}}, ("query",))),
    "get_product": ("Картка товару за артикулом: опис, ціна, гарантія та умови повернення.",
                    parameters({"sku": SKU}, ("sku",))),
    "get_stock": ("Наявність за артикулом і дата очікуваної поставки.",
                  parameters({"sku": SKU}, ("sku",))),
    "delivery_quote": ("Розрахувати ціну доставки і строк. Передайте місто українською, спосіб і товари.",
                       parameters({
                           "city": {"type": "string", "minLength": 1, "maxLength": 60},
                           "method": {"type": "string", "enum": list(service.DELIVERY_METHODS)},
                           "items": {"type": "array", "minItems": 1, "maxItems": 20,
                                     "items": parameters({"sku": SKU, "quantity": QUANTITY}, ("sku", "quantity"))},
                       }, ("city", "method", "items"))),
    "create_return": ("Створити заявку лише за прямим проханням. Уточніть номер і товар. "
                      "Причини: not_suitable — не підійшов, defect — дефект, "
                      "wrong_item — інший товар, damaged — пошкоджений під час доставки.",
                      parameters({
                          "order_id": ORDER_ID,
                          "sku": SKU,
                          "reason": {"type": "string", "enum": list(service.RETURN_REASONS)},
                          "quantity": QUANTITY,
                      }, ("order_id", "sku", "reason", "quantity"))),
}


def specs() -> list[dict]:
    return [
        {"type": "function", "function": {
            "name": name, "description": description, "parameters": deepcopy(schema),
        }}
        for name, (description, schema) in TOOLS.items()
    ]


def failure(status, code, message, arguments=None):
    return ToolResult(status, {"ok": False, "code": code, "message": message}, message, arguments)


def customers():
    with STORE_LOCK:
        return service.list_customers()


def reset():
    with STORE_LOCK:
        service.reset()


def select(record, keys):
    return {key: record[key] for key in keys if key in record}


def own_order(order_id, ctx):
    try:
        order = service.get_order(order_id)
    except service.NotFound:
        return None, failure("error", "not_found", "Замовлення не знайдено.")
    if order["customer_id"] != ctx.customer_id:
        return None, failure("rejected", "forbidden", "Замовлення не належить клієнту цього сеансу.")
    return order, None


def public_order(order, *, workflow_mode=False):
    result = select(order, ("order_id", "created_at", "status_label", "total"))
    result["items"] = [select(line, ("sku", "name", "quantity", "price")) for line in order["items"]]
    result["delivery"] = select(order["delivery"], ("method", "carrier", "city", "tracking", "delivered_at"))
    if workflow_mode:
        result["status"] = order["status"]
        if order["delivery"]["method"] == "branch" and order["delivery"].get("point"):
            result["delivery"]["point"] = order["delivery"]["point"]
    return result


def public_product(sku):
    product = service.get_product(sku)
    info = select(product, ("sku", "name", "category", "price", "warranty_months", "returnable"))
    # Для вітрини беремо коротке речення про товар із опису постачальника.
    description = product["description"].strip().partition(". ")
    info["description"] = description[0] + ("." if description[1] else "")
    return info


def requested_return(order, arguments, question):
    text = " ".join(question.casefold().replace("’", "'").replace("ʼ", "'").split())
    intent = r"(?<!не )\b(?:хочу повернути|бажаю повернути|прошу повернути|оформіть повернення|створіть заявку на повернення)\b"
    if not re.search(intent, text):
        return "Для заявки клієнт має прямо попросити оформити повернення товару."

    number = r"(?<![0-9])" + r"\s*".join(arguments["order_id"]) + r"(?![0-9])"
    if not re.search(number, text):
        return "Уточніть номер замовлення для повернення."

    reasons = {
        "not_suitable": ("не підійш", "не підход"),
        "defect": ("дефект", "не вмика", "не працю"),
        "wrong_item": ("не той товар", "інший товар"),
        "damaged": ("пошкодж", "розбит"),
    }
    mentioned = [reason for reason, words in reasons.items() if any(word in text for word in words)]
    if mentioned != [arguments["reason"]]:
        return "Уточніть причину повернення. Вона має відповідати словам клієнта."

    named = [
        row["sku"] for row in order["items"]
        if row["sku"].casefold() in text or row["name"].casefold().split()[0] in text
    ]
    if named != [arguments["sku"]]:
        return "Уточніть, який товар із замовлення клієнт хоче повернути."

    count = re.search(r"\b([0-9]{1,3})\s*(?:шт\b|одиниц\w*)", text)
    if arguments["quantity"] != (int(count[1]) if count else 1):
        return "Уточніть кількість одиниць товару для повернення."
    return None


def execute(name, args, ctx, *, workflow_mode=False, approved=False):
    if name == "list_orders":
        return {"orders": service.list_orders(ctx.customer_id)}
    if name == "search_products":
        return {"products": service.search_products(query=args["query"].strip(), limit=8)}
    if name == "get_product":
        return public_product(args["sku"])
    if name == "get_stock":
        return service.get_stock(args["sku"])
    if name == "delivery_quote":
        quote = service.delivery_quote(**args)
        return select(quote, ("city", "method", "cost", "days", "note"))

    order, error = own_order(args["order_id"], ctx)
    if error:
        return error
    if name == "get_order":
        return public_order(order, workflow_mode=workflow_mode)
    if name == "cancel_order":
        return public_order(service.cancel_order(args["order_id"]), workflow_mode=True)

    message = None if approved else requested_return(order, args, ctx.question)
    if message:
        return failure("rejected", "return_details", message)
    if not any(row["sku"] == args["sku"] for row in order["items"]):
        return failure("rejected", "return_details", "Товару немає в цьому замовленні.")
    previous = [record for record in service.list_returns(order["order_id"]) if record["sku"] == args["sku"]]
    for record in previous:
        if record["reason"] == args["reason"] and record["quantity"] == args["quantity"]:
            out = select(record, ("return_id", "order_id", "sku", "quantity", "reason", "status", "next_steps"))
            return out | {"already_created": True}

    available = next(row["quantity"] for row in order["items"] if row["sku"] == args["sku"])
    if sum(record["quantity"] for record in previous) + args["quantity"] > available:
        return failure("rejected", "return_quantity", "Запитана кількість перевищує залишок для повернення.")
    record = service.create_return(**args)
    return select(record, ("return_id", "order_id", "sku", "quantity", "reason", "status", "next_steps"))


def call(name: str, raw_arguments: str, ctx: Context, *,
         workflow_mode: bool = False, approved: bool = False) -> ToolResult:
    if workflow_mode and name in {"create_return", "cancel_order"} and not approved:
        return failure("rejected", "approval_required", "Дію має підтвердити оператор.")
    if name == "cancel_order" and workflow_mode and approved:
        schema = parameters({"order_id": ORDER_ID}, ("order_id",))
    elif name in TOOLS:
        schema = TOOLS[name][1]
    else:
        return failure("rejected", "unknown_tool", "Такої дії помічник виконувати не може.")
    try:
        args = json.loads(raw_arguments)
    except (TypeError, ValueError, RecursionError):
        return failure("rejected", "invalid_json", "Аргументи виклику мають бути в форматі JSON.")

    validator = Draft202012Validator(schema)
    problem = next(validator.iter_errors(args), None)
    if problem is not None:
        field = ".".join(map(str, problem.absolute_path)) or "аргументи"
        return failure("rejected", "invalid_arguments", f"Некоректне поле: {field}.")

    if "order_id" in args:
        args["order_id"] = re.sub(r"\D", "", args["order_id"])
    if "sku" in args:
        args["sku"] = args["sku"].upper()
    if name == "delivery_quote":
        for item in args["items"]:
            item["sku"] = item["sku"].upper()
    try:
        with STORE_LOCK:
            outcome = execute(name, args, ctx, workflow_mode=workflow_mode, approved=workflow_mode and approved)
    except service.ShopError as exc:
        # Повідомлення сервісу може містити переданий аргумент.
        message = {
            "not_found": "Товар або замовлення не знайдено.",
            "unavailable": "Сервіс магазину тимчасово недоступний. Спробуйте пізніше.",
        }.get(exc.code, str(exc))
        return failure("error", exc.code, message, args)
    if isinstance(outcome, ToolResult):
        outcome.arguments = args
        return outcome
    return ToolResult("ok", {"ok": True, **outcome}, arguments=args)


def today():
    return service.today()


def snapshot():
    """Локальна перевірка дій: лише заявки й статуси замовлень."""
    with STORE_LOCK:
        orders = [order for customer in service.list_customers()
                  for order in service.list_orders(customer["customer_id"])]
        return {
            "returns": [select(row, ("return_id", "order_id", "sku", "quantity", "reason"))
                        for row in service.list_returns()],
            "orders": {row["order_id"]: row["status"] for row in orders},
        }
