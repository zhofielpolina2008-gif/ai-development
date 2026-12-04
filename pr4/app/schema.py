import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class SupportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reply: str = Field(min_length=1)

    topic: Literal[
        "order",
        "delivery",
        "payment",
        "return",
        "warranty",
        "other"
    ]


    grounded: bool
    needs_clarification: bool
    escalate: bool
    order_id: str | None

def output_schema() -> dict:
    return SupportResponse.model_json_schema()

def validate(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"Некоректний JSON: {error}") from error

    result = SupportResponse.model_validate(data)
    return result.model_dump()


