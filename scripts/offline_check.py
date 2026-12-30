#!/usr/bin/env python3
"""Offline-readiness check: no external runtime URLs in backend or frontend code.

Allowed hosts: localhost, 127.0.0.1, the compose network names (api, web, db,
cache, rabbitmq) and W3C namespaces. Anything else fails the check.

Usage: python3 scripts/offline_check.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = [
    ROOT / "services" / "api" / "app",
    ROOT / "apps" / "web" / "src",
    ROOT / "infra" / "nginx",
    ROOT / "infra" / "prometheus",
]
ALLOWED_PATTERNS = [
    re.compile(r"^https?://(localhost|127\.0\.0\.1|api|web|db|cache|rabbitmq|prometheus|grafana)(:\d+)?(/|$)"),
    re.compile(r"^http://www\.w3\.org/"),
    re.compile(r"^https?://[$<{]"),  # placeholder or template kept in docs-like code
]
URL_RE = re.compile(r"https?://[^\s\"'`<>)\]]+")
CDN_MARKERS = ("cdn.", "googleapis.com", "gstatic.com", "unpkg.com", "jsdelivr.net", "cloudflare")

SKIP_SUFFIXES = {".pyc", ".map", ".lock"}


def _allowed(url: str) -> bool:
    return any(pattern.match(url) for pattern in ALLOWED_PATTERNS)


def scan() -> tuple[list[tuple[str, int, str]], int]:
    findings: list[tuple[str, int, str]] = []
    scanned = 0
    for base in SCAN_DIRS:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix in SKIP_SUFFIXES:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            scanned += 1
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line_number, line in enumerate(text.splitlines(), start=1):
                for match in URL_RE.finditer(line):
                    url = match.group(0).rstrip(".,;")
                    lowered = url.lower()
                    if any(marker in lowered for marker in CDN_MARKERS) or not _allowed(url):
                        findings.append((str(path.relative_to(ROOT)), line_number, url))
    return findings, scanned


def main() -> int:
    findings, scanned = scan()
    print(f"scanned files: {scanned}")
    if findings:
        print(f"external runtime URLs found: {len(findings)}")
        for path, line, url in findings:
            print(f"  {path}:{line}: {url}")
        return 1
    print("external runtime URLs found: 0")
    print("offline check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
