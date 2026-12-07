"""Підготовка, вилучення, перевірки й рішення для одного документа."""

from dataclasses import dataclass, field
from time import perf_counter

from . import images, llm, rules
from .images import ImageError, UPLOAD_MAX_BYTES
from .llm import LLMError
from .rules import Issue


@dataclass
class Result:
    decision: str
    reasons: list[str] = field(default_factory=list)
    document: dict | None = None
    issues: list[Issue] = field(default_factory=list)
    image: dict = field(default_factory=dict)
    model: str | None = None
    elapsed: dict = field(default_factory=dict)
    usage: dict | None = None
    raw: str | None = None


def decide(document: dict, issues: list[Issue]) -> tuple[str, list[str]]:
    if document["document_type"] == "інший":
        return "reject", ["Це не рахунок на оплату."]

    readable = (
        document["number"], document["date"], document["valid_until"], document["total"],
        document["total_without_vat"], document["vat"], *document["supplier"].values(),
        *document["buyer"].values(),
        *(value for row in document["items"] or [] for value in row.values()),
    )
    if all(value is None for value in readable):
        return "reject", ["З документа не вдалося прочитати поля рахунку."]
    if issues:
        reasons = list(dict.fromkeys(issue.message for issue in issues))
        return "review", reasons
    return "auto", ["Обов’язкові поля прочитано. Усі перевірки пройдено."]


def process(content: bytes, *, max_side: int = images.IMAGE_MAX_SIDE) -> Result:
    started = perf_counter()
    image = images.prepare(content, max_side=max_side)
    prepared = perf_counter()
    model_result = llm.extract(image)
    extracted = perf_counter()
    document = model_result["document"]
    issues = rules.check(document)
    decision, reasons = decide(document, issues)

    return Result(
        decision=decision,
        reasons=reasons,
        document=document,
        issues=issues,
        image={"original": image.original, "sent": image.sent},
        model=model_result["model"],
        elapsed={"prepare": prepared - started, "extraction": extracted - prepared,
                 "checks": perf_counter() - extracted},
        usage=model_result["usage"],
        raw=model_result["raw"],
    )
