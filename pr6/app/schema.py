from pydantic import BaseModel, ConfigDict


class ModelAnswer(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )

    answer: str
    source_refs: list[int]
    found: bool


def output_schema() -> dict:
    return ModelAnswer.model_json_schema()


def validate(raw: str) -> dict:
    result = ModelAnswer.model_validate_json(raw)
    if not result.answer:
        raise ValueError("Модель повернула порожню відповідь.")
    return result.model_dump()