"""Load approved knowledge markdown. Cache file text only — never cache eligibility."""

from __future__ import annotations

import re
from pathlib import Path

from scalify_calling.config import PROJECT_ROOT

_KNOWLEDGE_PATH = PROJECT_ROOT / "docs" / "APPROVED_KNOWLEDGE.md"
_cache_mtime: float | None = None
_cache_text: str = ""


def approved_knowledge_path() -> Path:
    return _KNOWLEDGE_PATH


def load_approved_knowledge_text(*, force: bool = False) -> str:
    global _cache_mtime, _cache_text
    path = _KNOWLEDGE_PATH
    if not path.is_file():
        return ""
    mtime = path.stat().st_mtime
    if not force and _cache_mtime == mtime and _cache_text:
        return _cache_text
    _cache_text = path.read_text(encoding="utf-8")
    _cache_mtime = mtime
    return _cache_text


def service_sections() -> list[dict[str, str]]:
    """Parse ## Services subsections. Returns placeholders as written — does not invent copy."""
    text = load_approved_knowledge_text()
    sections: list[dict[str, str]] = []
    in_services = False
    current_title = ""
    current_body: list[str] = []
    for line in text.splitlines():
        if line.startswith("## Services"):
            in_services = True
            continue
        if in_services and line.startswith("## ") and not line.startswith("### "):
            break
        if not in_services:
            continue
        if line.startswith("### "):
            if current_title:
                sections.append({"title": current_title, "body": "\n".join(current_body).strip()})
            current_title = line.removeprefix("### ").strip()
            current_body = []
        elif current_title:
            current_body.append(line)
    if current_title:
        sections.append({"title": current_title, "body": "\n".join(current_body).strip()})
    return sections


def knowledge_is_placeholder() -> bool:
    text = load_approved_knowledge_text().lower()
    return "pending approved copy" in text or not text.strip()


def prompt_variable_names() -> list[str]:
    from scalify_calling.constants import DYNAMIC_VARIABLE_NAMES

    return list(DYNAMIC_VARIABLE_NAMES)


_PRICE_HINT = re.compile(r"(\$\s*\d|€\s*\d|£\s*\d|\bper\s+month\b|\bpricing\s*:\s*\d)", re.I)


def approved_text_contains_price_claims() -> bool:
    return bool(_PRICE_HINT.search(load_approved_knowledge_text()))
