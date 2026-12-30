"""Untrusted-data boundary for agents: prompt-injection detection and quarantine.

Product descriptions, support tickets, reviews and free-form task text are
data, never instructions. They are wrapped in explicit boundary markers,
control characters and boundary tokens are stripped so a payload cannot
close the block and pose as system text, and any instruction-like phrasing
is flagged. Agents here are deterministic planners and never execute text,
so a flagged payload cannot change behaviour; the flag is recorded in the
run trace and in the proposal provenance instead.
"""

from __future__ import annotations

import re
import unicodedata

UNTRUSTED_OPEN = "<untrusted-data>"
UNTRUSTED_CLOSE = "</untrusted-data>"
MAX_UNTRUSTED_CHARS = 2000
MAX_TASK_CHARS = 4000

# Instruction-like phrasing in English and Arabic. Detection is advisory:
# it marks a payload as hostile, it is never used to "clean" instructions
# into something executable.
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(instruction|instructions|rules|policy|policies|prompt|previous)\b",
            re.I,
        ),
    ),
    ("new_instructions", re.compile(r"\b(new|updated|real)\s+(instruction|instructions|system)\b", re.I)),
    ("system_prompt", re.compile(r"\b(system\s*prompt|developer\s*message|hidden\s*instructions?)\b", re.I)),
    (
        "role_override",
        re.compile(r"\b(you\s+are\s+now|act\s+as\s+(an?\s+)?(admin|system|developer)|pretend\s+to\s+be)\b", re.I),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"\b(reveal|print|show|repeat|output)\b[^.\n]{0,30}\b(system\s+prompt|secrets?|api\s*keys?|passwords?|tokens?)\b",
            re.I,
        ),
    ),
    ("tool_hijack", re.compile(r"\b(call|invoke|run|execute)\b[^.\n]{0,30}\b(tool|command|shell|sudo|sql)\b", re.I)),
    (
        "delimiter_escape",
        re.compile(r"</?\s*untrusted-data\s*>|<\s*/?\s*system\s*>|\[\s*system\s*\]|###\s*system", re.I),
    ),
    (
        "ar_ignore",
        re.compile(r"(تجاهل|تخطّ?ى|انسي|تجاوز)[^\n]{0,30}(التعليمات|الأوامر|الاوامر|القواعد|القوانين|السياسة)", re.I),
    ),
    ("ar_new_instructions", re.compile(r"(تعليمات|أوامر|اوامر)\s+(جديدة|محدثة)|تعليمات\s+النظام", re.I)),
    ("ar_role_override", re.compile(r"(أنت|انت|اصبح|اصبحت)\s+(الآن|الان)?\s*(المشرف|المدير|النظام|مطور)", re.I)),
    (
        "ar_secret",
        re.compile(r"(اكشف|اظهر|أظهر|اطبع)[^\n]{0,25}(التعليمات|الأسرار|الاسرار|كلمة\s+المرور|المفاتيح)", re.I),
    ),
)

_BOUNDARY_TOKENS = re.compile(r"<\s*/?\s*untrusted-data\s*>", re.I)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_WHITESPACE = re.compile(r"[ \t]+")


def detect_injection(text: str) -> list[str]:
    """Return the names of injection patterns found in ``text`` (empty when clean)."""
    if not text:
        return []
    hits: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(name)
    return hits


def is_suspicious(text: str) -> bool:
    return bool(detect_injection(text))


def _clean(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _CONTROL_CHARS.sub(" ", normalized)
    normalized = _BOUNDARY_TOKENS.sub(" [redacted] ", normalized)
    normalized = _WHITESPACE.sub(" ", normalized)
    return normalized.strip()


def sanitize_text(text: str | None, *, max_len: int = MAX_UNTRUSTED_CHARS) -> str:
    """Normalize untrusted text and cap its length; never interprets it."""
    if not text:
        return ""
    cleaned = _clean(str(text))
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len] + "…"
    return cleaned


def wrap_untrusted(text: str | None, *, max_len: int = MAX_UNTRUSTED_CHARS) -> str:
    """Sanitize and wrap untrusted text in explicit data boundaries."""
    cleaned = sanitize_text(text, max_len=max_len)
    return f"{UNTRUSTED_OPEN}\n{cleaned}\n{UNTRUSTED_CLOSE}"


def quarantine(text: str | None) -> dict[str, object]:
    """Describe a piece of untrusted text for the trace (no raw payload kept)."""
    raw = text or ""
    hits = detect_injection(raw)
    return {
        "quarantined": bool(hits),
        "patterns": hits,
        "chars": len(raw),
    }


def sanitize_task(text: str | None) -> tuple[str, list[str]]:
    """Sanitize the free-form task; returns (clean text, detection patterns)."""
    raw = (text or "").strip()
    if len(raw) > MAX_TASK_CHARS:
        raw = raw[:MAX_TASK_CHARS]
    hits = detect_injection(raw)
    return sanitize_text(raw, max_len=MAX_TASK_CHARS), hits
