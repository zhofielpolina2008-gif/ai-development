"""Run from pr4: python compare/run_compare.py"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import llm
from app.schema import validate

folder = ROOT / 'compare'
cases = json.loads((folder / 'requests.json').read_text(encoding='utf-8-sig'))
context = (ROOT / 'context.md').read_text(encoding='utf-8')
output = folder / 'results.local.json'
rows = []

def run(mode, message, history):
    started = time.perf_counter()
    row = {'mode': mode, 'message': message, 'schema_ok': False}
    try:
        if mode == 'context':
            messages = llm.build_messages(message, history, context)
            row['estimated_prompt_tokens'] = sum(llm.estimate_tokens(m['content']) + 4 for m in messages)
            result = llm.ask(message, history, context)
            row.update(result)
            row['schema_ok'] = True
            return row, result['result']['reply']
        if mode == 'vague':
            messages = [{'role':'system','content':'Ти помічник служби підтримки інтернет-магазину.'}, {'role':'user','content':message}]
        else:
            messages = llm.build_messages(message, [], '')
        row['estimated_prompt_tokens'] = sum(llm.estimate_tokens(m['content']) + 4 for m in messages)
        response = llm.get_client().chat.completions.create(model=llm.MODEL, messages=messages, temperature=llm.TEMPERATURE, max_tokens=llm.MAX_TOKENS)
        raw = response.choices[0].message.content or ''
        row['raw'] = raw
        row['usage'] = response.usage.model_dump() if response.usage else None
        try:
            row['result'] = validate(raw)
            row['schema_ok'] = True
        except ValueError as exc:
            row['validation_error'] = str(exc)
        return row, row.get('result', {}).get('reply', raw)
    except Exception as exc:
        row['error'] = type(exc).__name__
        row['status'] = getattr(exc, 'status_code', None)
        return row, None
    finally:
        row['wall_seconds'] = round(time.perf_counter() - started, 3)

def save(row, label):
    row['case'] = label
    rows.append(row)
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"{len(rows)}/36 {row['mode']} | {label} | schema={row['schema_ok']} | {row.get('error', 'OK')}", flush=True)

for mode in ('vague', 'structured', 'context'):
    for i, case in enumerate(cases['звернення'], 1):
        row, _ = run(mode, case['текст'], [])
        save(row, f'Q{i}: {case["вид"]}')
    for i, dialog in enumerate(cases['діалоги'], 1):
        history = []
        for j, message in enumerate(dialog['репліки'], 1):
            row, reply = run(mode, message, history if mode == 'context' else [])
            save(row, f'D{i}.{j}')
            if reply is not None:
                history.extend([{'role':'user','content':message}, {'role':'assistant','content':reply}])
            time.sleep(1)
print('Saved:', output)
