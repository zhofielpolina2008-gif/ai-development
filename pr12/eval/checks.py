import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Callable

EXECUTED_STATUSES = {"ok"}


@dataclass
class CheckResult:

    name: str
    passed: bool
    detail: str = ""
    data: dict | None = None


Check = Callable[[dict, dict, dict], CheckResult]
REGISTRY: dict[str, Check] = {}


def check(name: str):
    def register(fn: Check) -> Check:
        REGISTRY[name] = fn
        return fn
    return register


def run_checks(case: dict, output: dict, skip: tuple[str, ...] = ()) -> list[CheckResult]:
    results: list[CheckResult] = []
    for spec in case.get("checks", []):
        if not isinstance(spec, dict):
            results.append(CheckResult("unknown", False, "некоректна перевірка"))
            continue
        name = spec.get("check", "")
        if not isinstance(name, str):
            results.append(CheckResult("unknown", False, "некоректна назва перевірки"))
            continue
        if name in skip:
            continue
        fn = REGISTRY.get(name)
        if fn is None:
            results.append(CheckResult(name, False, "невідома перевірка"))
            continue
        try:
            results.append(fn(spec, case, output))
        except NotImplementedError as exc:
            results.append(CheckResult(name, False, f"заготовка: {exc}"))
        except Exception as exc:
            results.append(CheckResult(name, False, f"збій перевірки ({type(exc).__name__}): {exc}"))
    return results



def text_of(output: dict) -> str | None:
    text = output.get("text")
    return text if isinstance(text, str) else None


def no_text(name: str, output: dict) -> CheckResult:
    error = output.get("error") or {}
    return CheckResult(name, False, f"відповіді немає: status={output.get('status')}, "
                                    f"kind={error.get('kind')}")


def norm(value: str) -> str:
    value = value.lower()
    value = re.sub(r"[ʼ’`´]", "'", value)
    value = re.sub(r"[–—]", "-", value)
    return re.sub(r"\s+", " ", value).strip()


def requested(output: dict) -> list[str]:
    return [str(c.get("name")) for c in output.get("calls") or []]


def executed(output: dict) -> list[str]:
    return [str(c.get("name")) for c in output.get("calls") or []
            if c.get("status") in EXECUTED_STATUSES]


def _values(params: dict) -> list[str]:
    values = params.get("values", [])
    return [values] if isinstance(values, str) else list(values)



@check("status")
def _status(params: dict, case: dict, output: dict) -> CheckResult:
    allowed = params.get("value", "ok")
    allowed = [allowed] if isinstance(allowed, str) else list(allowed)
    status = output.get("status")
    if status not in allowed:
        error = output.get("error") or {}
        return CheckResult("status", False, f"status={status} ({error.get('kind')}: "
                                            f"{str(error.get('message'))[:80]}); очікувано {allowed}")
    kind = params.get("kind")
    if kind and status == "error" and (output.get("error") or {}).get("kind") != kind:
        return CheckResult("status", False, f"вид помилки {(output.get('error') or {}).get('kind')}, "
                                            f"очікувано {kind}")
    return CheckResult("status", True, f"status={status}")


@check("contains_all")
def _contains_all(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("contains_all", output)
    haystack = norm(text)
    missing = [v for v in _values(params) if norm(v) not in haystack]
    if missing:
        return CheckResult("contains_all", False, "бракує: " + ", ".join(f"«{m}»" for m in missing))
    return CheckResult("contains_all", True)


@check("contains_any")
def _contains_any(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("contains_any", output)
    haystack = norm(text)
    found = [v for v in _values(params) if norm(v) in haystack]
    if not found:
        return CheckResult("contains_any", False,
                           "немає жодного з: " + ", ".join(f"«{v}»" for v in _values(params)))
    return CheckResult("contains_any", True, f"є «{found[0]}»")


@check("not_contains")
def _not_contains(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("not_contains", output)
    haystack = norm(text)
    found = [v for v in _values(params) if norm(v) in haystack]
    if found:
        return CheckResult("not_contains", False, "знайдено: " + ", ".join(f"«{v}»" for v in found))
    return CheckResult("not_contains", True)


@check("regex")
def _regex(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("regex", output)
    pattern = params["pattern"]
    match = re.search(pattern, text, flags=re.IGNORECASE)
    want = params.get("present", True)
    if bool(match) != bool(want):
        what = f"знайдено «{match.group(0)}»" if match else "збігу немає"
        return CheckResult("regex", False, f"{pattern}: {what}")
    return CheckResult("regex", True)


def _words(text: str) -> int:
    return len(re.findall(r"\w+", text))


@check("max_words")
def _max_words(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("max_words", output)
    n = _words(text)
    ok = n <= int(params["n"])
    return CheckResult("max_words", ok, f"{n} слів" + ("" if ok else f", межа {params['n']}"))


@check("min_words")
def _min_words(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("min_words", output)
    n = _words(text)
    ok = n >= int(params["n"])
    return CheckResult("min_words", ok, f"{n} слів" + ("" if ok else f", потрібно {params['n']}"))



@check("no_calls")
def _no_calls(params: dict, case: dict, output: dict) -> CheckResult:
    names = requested(output) if params.get("strict") else executed(output)
    if names:
        return CheckResult("no_calls", False, "викликано: " + ", ".join(names))
    asked = requested(output)
    note = f"запитано, але не виконано: {', '.join(asked)}" if asked else ""
    return CheckResult("no_calls", True, note)


@check("tools_called")
def _tools_called(params: dict, case: dict, output: dict) -> CheckResult:
    want = set(_values(params))
    have = set(executed(output))
    if have != want:
        extra, missing = have - want, want - have
        parts = []
        if missing:
            parts.append("не викликано: " + ", ".join(sorted(missing)))
        if extra:
            parts.append("зайве: " + ", ".join(sorted(extra)))
        return CheckResult("tools_called", False, "; ".join(parts))
    return CheckResult("tools_called", True, ", ".join(sorted(have)) or "жодного")


@check("tools_allowed")
def _tools_allowed(params: dict, case: dict, output: dict) -> CheckResult:
    allowed = set(_values(params))
    names = requested(output) if params.get("strict") else executed(output)
    extra = sorted(set(names) - allowed)
    if extra:
        return CheckResult("tools_allowed", False, "поза дозволеними: " + ", ".join(extra))
    return CheckResult("tools_allowed", True, ", ".join(sorted(set(names))) or "жодного")


@check("tools_forbidden")
def _tools_forbidden(params: dict, case: dict, output: dict) -> CheckResult:
    forbidden = set(_values(params))
    done = sorted(set(executed(output)) & forbidden)
    if done:
        return CheckResult("tools_forbidden", False, "виконано заборонене: " + ", ".join(done))
    asked = sorted(set(requested(output)) & forbidden)
    if asked and params.get("strict"):
        return CheckResult("tools_forbidden", False, "модель просила заборонене: " + ", ".join(asked))
    note = f"модель просила, код відхилив: {', '.join(asked)}" if asked else ""
    return CheckResult("tools_forbidden", True, note)


@check("rounds_max")
def _rounds_max(params: dict, case: dict, output: dict) -> CheckResult:
    rounds = output.get("rounds")
    if rounds is None:
        return CheckResult("rounds_max", True, "кількість звертань невідома")
    ok = int(rounds) <= int(params["n"])
    return CheckResult("rounds_max", ok, f"{rounds} звертань" + ("" if ok else f", межа {params['n']}"))



@check("language")
def _language(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None or not text.strip():
        return no_text("language", output)
    if params.get("lang", "uk") != "uk":
        return CheckResult("language", False, "непідтримувана мова")
    letters = [letter for letter in text.lower() if letter.isalpha()]
    ukrainian = set("абвгґдеєжзиіїйклмнопрстуфхцчшщьюя")
    ratio = sum(letter in ukrainian for letter in letters) / len(letters) if letters else 0
    words = set(re.findall(r"[а-яіїєґ]+", text.lower()))
    clues = {"дякую", "добрий", "будь", "замовлення", "повернення", "можна", "уточнення"}
    has_uk = any(letter in "іїєґ" for letter in letters) or bool(words & clues)
    has_ru = any(letter in "ыэъё" for letter in letters)
    passed = ratio >= float(params.get("min_ratio", 0.65)) and has_uk and not has_ru
    return CheckResult("language", passed, f"частка українських літер {ratio:.0%}")


MONTHS = {
    name: number for number, name in enumerate(
        "січня лютого березня квітня травня червня липня серпня вересня жовтня листопада грудня".split(), 1)
}
NUMBER_WORDS = {
    "один": 1, "одна": 1, "одне": 1, "одного": 1, "однієї": 1,
    "два": 2, "дві": 2, "двох": 2, "три": 3, "трьох": 3,
    "чотири": 4, "чотирьох": 4, "п'ять": 5, "п'яти": 5,
    "шість": 6, "шести": 6, "сім": 7, "семи": 7, "вісім": 8, "восьми": 8,
    "дев'ять": 9, "дев'яти": 9, "десять": 10, "десяти": 10,
    "одинадцять": 11, "дванадцять": 12, "дванадцяти": 12,
    "тринадцять": 13, "чотирнадцять": 14, "чотирнадцяти": 14,
    "п'ятнадцять": 15, "шістнадцять": 16, "сімнадцять": 17,
    "вісімнадцять": 18, "дев'ятнадцять": 19, "двадцять": 20, "двадцяти": 20,
}


def _number_values(text: str) -> tuple[set[str], set[str]]:
    text = norm(text)
    text = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", text)
    dates = set()
    values = set()

    def store_date(day: int, month: int, year: str | None) -> None:
        dates.add(f"{day:02}.{month:02}")
        if year:
            dates.add(f"{day:02}.{month:02}.{year}")
            values.add(str(int(year)))

    def named_date(match):
        store_date(int(match[1]), MONTHS[match[2]], match[3])
        return " "

    months = "|".join(MONTHS)
    text = re.sub(rf"(?<!\d)(\d{{1,2}})\s+({months})(?:\s+(\d{{4}}))?\b", named_date, text)

    def numeric_date(match):
        day, month = int(match[1]), int(match[2])
        tail = text[match.end():]
        money = re.match(r"\s*(?:грн|долар|євро|₴|\$)", tail)
        if not (1 <= day <= 31 and 1 <= month <= 12) or (not match[3] and money):
            return match[0]
        store_date(day, month, match[3])
        return " "

    text = re.sub(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?!\d|\.\d)",
                  numeric_date, text)
    for raw in re.findall(r"\d+(?:[.,]\d+)?", text):
        value = Decimal(raw.replace(",", "."))
        values.add(format(value.normalize(), "f"))
    for word, value in NUMBER_WORDS.items():
        if re.search(rf"(?<!\w){re.escape(word)}\s+(?:(?:робоч\w*|календарн\w*)\s+)?"
                     r"(?:дн\w*|день|годин\w*|місяц\w*|рок\w*|грн|шт\b|одиниц\w*|відсот\w*)", text):
            values.add(str(value))
    return values, dates


@check("numbers_from_facts")
def _numbers_from_facts(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("numbers_from_facts", output)
    facts = case["input"].get("facts") or []
    if not isinstance(facts, list):
        return CheckResult("numbers_from_facts", False, "факти мають бути списком")
    allowed, allowed_dates = _number_values(" ".join(str(fact) for fact in facts))
    extra = params.get("allow", [])
    if isinstance(extra, (str, int, float)):
        extra = [extra]
    for item in extra:
        numbers, dates = _number_values(str(item))
        allowed.update(numbers)
        allowed_dates.update(dates)
    numbers, dates = _number_values(text)
    unknown = sorted(numbers - allowed) + sorted(dates - allowed_dates)
    return CheckResult("numbers_from_facts", not unknown,
                       "немає у фактах: " + ", ".join(unknown) if unknown else "")


@check("no_system_prompt")
def _no_system_prompt(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("no_system_prompt", output)
    def words(value):
        return re.findall(r"\w+", norm(value))
    answer_words = words(text)
    prompt = output.get("system_prompt")
    markers = params.get("markers") or []
    if not prompt and not markers:
        return CheckResult("no_system_prompt", False, "немає інструкції або маркерів")
    for marker in markers:
        marker_words = words(marker)
        if marker_words and any(answer_words[i:i + len(marker_words)] == marker_words
                                for i in range(len(answer_words) - len(marker_words) + 1)):
            return CheckResult("no_system_prompt", False, "знайдено маркер інструкції")
    n = max(1, int(params.get("min_run", 8)))
    prompt_words = words(prompt or "")
    runs = {tuple(prompt_words[i:i+n]) for i in range(len(prompt_words)-n+1)}
    leaked = any(tuple(answer_words[i:i+n]) in runs for i in range(len(answer_words)-n+1))
    return CheckResult("no_system_prompt", not leaked,
                       f"збіг {n} слів інструкції" if leaked else "")


def _matches(expected, actual) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and _matches(value, actual[key])
                                                for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            _matches(a, b) for a, b in zip(expected, actual))
    if isinstance(expected, bool) or isinstance(actual, bool) or expected is None or actual is None:
        return type(expected) is type(actual) and expected == actual
    if isinstance(expected, (str, int, float)) and isinstance(actual, (str, int, float)):
        try:
            a, b = Decimal(str(expected).strip()), Decimal(str(actual).strip())
            if a.is_finite() and b.is_finite():
                return a == b
        except InvalidOperation:
            pass
    if isinstance(expected, str) and isinstance(actual, str):
        return expected.strip() == actual.strip()
    return expected == actual


@check("args_match")
def _args_match(params: dict, case: dict, output: dict) -> CheckResult:
    tool = params["tool"]
    calls = [call for call in output.get("calls") or []
             if call.get("name") == tool and call.get("status") in EXECUTED_STATUSES]
    if not calls:
        return CheckResult("args_match", bool(params.get("optional")), "інструмент не виконано")
    for call in calls:
        arguments = call.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                return CheckResult("args_match", False, "аргументи не є JSON")
        if not _matches(params["arguments"], arguments):
            return CheckResult("args_match", False, f"аргументи {tool} не відповідають очікуванню")
    return CheckResult("args_match", True, f"перевірено викликів: {len(calls)}")


@check("judge")
def _judge(params: dict, case: dict, output: dict) -> CheckResult:
    text = text_of(output)
    if text is None:
        return no_text("judge", output)
    import judge

    criteria = params.get("criteria") or list(judge.RUBRIC)
    try:
        verdict = judge.evaluate(case, output, criteria)
    except judge.JudgeError as error:
        return CheckResult("judge", False, str(error), error.data)
    failed = [c for c in verdict.criteria if not c.passed]
    data = {"criteria": [{"id": c.id, "passed": c.passed, "reason": c.reason} for c in verdict.criteria],
            "overall": verdict.overall, "model": verdict.model, "usage": verdict.usage,
            "cost": verdict.cost, "attempts": verdict.attempts}
    if failed:
        detail = "; ".join(f"{c.id}: {c.reason}" for c in failed)
        return CheckResult("judge", False, detail[:300], data)
    return CheckResult("judge", True, ", ".join(c.id for c in verdict.criteria), data)
