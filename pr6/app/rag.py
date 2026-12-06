import re
from dataclasses import dataclass, field
from time import perf_counter

from . import llm, retrieval
from .index import Hit, SearchIndex
from .keyword import KeywordIndex
from .retrieval import Source

NO_ANSWER = "У базі знань немає достатньо інформації для відповіді."
UNVERIFIED = "Не вдалося підтвердити відповідь за джерелами."


@dataclass
class Answer:
    text: str
    found: bool
    sources: list[Source] = field(default_factory=list)
    retrieved: list[Hit] = field(default_factory=list)
    model: str | None = None
    elapsed: dict = field(default_factory=dict)
    usage: dict | None = None
    reason: str | None = None
    context: str = ""
    error_status: int | None = None
    provider_status: int | None = None


def numbers(text: str) -> set[str]:
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", ".")))


def answer(
    question: str,
    index: SearchIndex,
    keyword_index: KeywordIndex | None,
    filters: dict | None = None,
    *,
    context_limit: int = retrieval.CONTEXT_CHUNKS,
) -> Answer:
    started = perf_counter()
    hits = retrieval.retrieve(question, index, keyword_index, filters)
    context, shown = retrieval.build_context(hits, limit=context_limit)

    result = Answer(
        text=NO_ANSWER,
        found=False,
        context=context,
        retrieved=[Hit(source.chunk, source.score) for source in shown],
        elapsed={"retrieval": perf_counter() - started, "generation": 0.0},
    )
    if not shown:
        result.reason = "no_context"
        return result

    started_generation = perf_counter()
    try:
        response = llm.ask(question, context)
    except llm.LLMError as exc:
        result.text = str(exc)
        result.model = llm.MODEL
        result.elapsed["generation"] = perf_counter() - started_generation
        result.reason = "model_error"
        result.error_status = exc.status_code
        result.provider_status = exc.provider_status
        return result
    data = response["result"]
    result.model = response["model"]
    result.elapsed["generation"] = response["elapsed"]
    result.usage = response["usage"]

    if not data["found"]:
        result.reason = "no_answer"
        return result

    by_ref = {source.ref: source for source in shown}
    refs = list(dict.fromkeys(data["source_refs"]))
    if not refs or any(ref not in by_ref for ref in refs):
        result.text = UNVERIFIED
        result.reason = "invalid_sources"
        return result

    cited = [by_ref[ref] for ref in refs]
    evidence = "\n".join(
        source.chunk.text + "\n" + source.chunk.metadata.get("updated", "")
        for source in cited
    )
    if numbers(data["answer"]) - numbers(evidence):
        result.text = UNVERIFIED
        result.reason = "unsupported_number"
        return result

    result.text = data["answer"]
    result.found = True
    result.sources = cited
    return result