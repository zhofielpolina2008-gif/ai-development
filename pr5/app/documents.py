"""Читання документів і поділ за розділами Markdown."""

import os
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DOCS_DIR = ROOT / "docs"
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "600"))
LIST_ITEM = r"[ \t]*(?:[-*+]|\d+\.)[ \t]+"


@dataclass
class Chunk:
    text: str
    source: str
    metadata: dict = field(default_factory=dict)


def parse_front_matter(raw: str) -> tuple[dict, str]:
    """Відокремити блок метаданих від тексту документа.

    Блок — рядки `ключ: значення` між двома рядками `---` на початку
    файлу. Повертає словник метаданих і решту тексту. Порожні значення
    (`product:` без нічого) стають порожнім рядком. Якщо блоку немає —
    порожній словник і текст як є.
    """
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, raw
    metadata: dict = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            body = "\n".join(lines[i + 1:]).lstrip("\n")
            return metadata, body
        if ":" in line:
            key, _, value = line.partition(":")
            metadata[key.strip()] = value.strip()
    return {}, raw


def load_documents(docs_dir: Path = DOCS_DIR) -> list[tuple[str, dict, str]]:
    """Прочитати всі документи колекції.

    Повертає список трійок (імʼя файлу, метадані, текст) для кожного
    `*.md` у папці, крім `README.md` — він описує колекцію, а не є її
    частиною. Порядок — за іменем файлу, щоб індекс будувався однаково
    від запуску до запуску.
    """
    documents = []
    for path in sorted(docs_dir.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        metadata, body = parse_front_matter(path.read_text(encoding="utf-8"))
        documents.append((path.name, metadata, body))
    return documents



def pack(parts, size, separator):
    current = ""
    for part in parts:
        candidate = current + separator + part if current else part
        if current and len(candidate) > size:
            yield current
            current = part
        else:
            current = candidate
    if current:
        yield current


def blocks(body, size):
    for block in re.split(r"\n[ \t]*\n+", body.strip()):
        if not block:
            continue
        lines = block.splitlines()
        if len(lines) >= 3 and all(line.startswith("|") for line in lines):
            header = "\n".join(lines[:2])
            for rows in pack(lines[2:], size - len(header) - 1, "\n"):
                yield header + "\n" + rows
        elif re.match(LIST_ITEM, block):
            items = re.split(rf"\n(?={LIST_ITEM})", block)
            yield from pack(items, size, "\n")
        elif len(block) > size:
            yield from textwrap.wrap(" ".join(block.split()), size,
                                    break_long_words=False, break_on_hyphens=False)
        else:
            yield block


def split(text: str, source: str, metadata: dict, size: int = CHUNK_SIZE) -> list[Chunk]:
    if size < 150:
        raise ValueError("CHUNK_SIZE має бути не менше 150 символів.")
    title = metadata.get("title") or source
    body = re.sub(r"\A#[ \t]+[^\n]+\n*", "", text.strip())
    sections = re.split(r"(?m)^##[ \t]+([^\n]+)$", body)
    headings = ["Вступ", *sections[1::2]]
    chunks = []
    for heading, content in zip(headings, sections[::2]):
        heading = heading.strip()
        for fragment in pack(blocks(content, size), size, "\n\n"):
            tags = {**metadata, "heading": heading}
            chunks.append(Chunk(f"{title}\n{heading}\n\n{fragment}", source, tags))
    return chunks


def load_chunks(docs_dir: Path = DOCS_DIR, *, size: int = CHUNK_SIZE) -> list[Chunk]:
    return [chunk for source, tags, text in load_documents(docs_dir)
            for chunk in split(text, source, tags, size)]
