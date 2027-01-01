#!/usr/bin/env python3
"""Fetch upstream language documentation and split it into sections.

Development-time tool. It is not used at runtime: it only produces the raw
extract in `sources/<lang>.json` that a curation pass reads to build the
paraphrased entries in `glossary.json`.

Raw extracts are gitignored: they are upstream prose under the upstream
project's license (see "Provenance" in README.md), so they are regenerated on
demand rather than redistributed with this repository.

Usage:
    python3 tools/build_sources.py rust [--refresh]
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES_DIR = ROOT / "sources"
RAW_DIR = SOURCES_DIR / "raw"

# Language -> list of upstream pages to pull.
#   repo/branch/path  where the markdown lives on GitHub
#   url               the rendered page, recorded as provenance for each section
UPSTREAM = {
    "rust": [
        # Reference: terminology + the actual definitions of the constructs.
        ("rust-lang/reference", "master", "src/glossary.md",
         "https://doc.rust-lang.org/reference/glossary.html"),
        ("rust-lang/reference", "master", "src/expressions/operator-expr.md",
         "https://doc.rust-lang.org/reference/expressions/operator-expr.html"),
        ("rust-lang/reference", "master", "src/expressions/match-expr.md",
         "https://doc.rust-lang.org/reference/expressions/match-expr.html"),
        ("rust-lang/reference", "master", "src/items/traits.md",
         "https://doc.rust-lang.org/reference/items/traits.html"),
        ("rust-lang/reference", "master", "src/types/pointer.md",
         "https://doc.rust-lang.org/reference/types/pointer.html"),
        # The Book: the beginner-facing explanation of the same ideas.
        ("rust-lang/book", "main", "src/ch04-01-what-is-ownership.md",
         "https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html"),
        ("rust-lang/book", "main", "src/ch04-02-references-and-borrowing.md",
         "https://doc.rust-lang.org/book/ch04-02-references-and-borrowing.html"),
        ("rust-lang/book", "main", "src/ch06-02-match.md",
         "https://doc.rust-lang.org/book/ch06-02-match.html"),
        ("rust-lang/book", "main", "src/ch09-02-recoverable-errors-with-result.md",
         "https://doc.rust-lang.org/book/ch09-02-recoverable-errors-with-result.html"),
        ("rust-lang/book", "main", "src/ch15-01-box.md",
         "https://doc.rust-lang.org/book/ch15-01-box.html"),
        ("rust-lang/book", "main", "src/ch15-04-rc.md",
         "https://doc.rust-lang.org/book/ch15-04-rc.html"),
        ("rust-lang/book", "main", "src/ch15-05-interior-mutability.md",
         "https://doc.rust-lang.org/book/ch15-05-interior-mutability.html"),
        ("rust-lang/book", "main", "src/ch17-01-futures-and-syntax.md",
         "https://doc.rust-lang.org/book/ch17-01-futures-and-syntax.html"),
        ("rust-lang/book", "main", "src/ch17-03-more-futures.md",
         "https://doc.rust-lang.org/book/ch17-03-more-futures.html"),
    ],
}

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def fetch(repo: str, branch: str, path: str, refresh: bool) -> str:
    """Return the markdown for one upstream page, caching it under sources/raw."""
    cache = RAW_DIR / repo.split("/")[1] / Path(path).name
    if cache.is_file() and not refresh:
        return cache.read_text(encoding="utf-8")
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "explain-block/build-sources"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            body = res.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise SystemExit(f"cannot fetch {url}: {exc}")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(body, encoding="utf-8")
    return body


def split_sections(markdown: str) -> list[tuple[str, int, str]]:
    """Split markdown into (heading, level, body) using ATX headings.

    Lines inside fenced code blocks are not headings.
    """
    sections: list[tuple[str, int, str]] = []
    heading, level = "", 0
    buf: list[str] = []
    in_fence = False
    for line in markdown.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
        m = None if in_fence else HEADING_RE.match(line)
        if m:
            if buf:
                sections.append((heading, level, "\n".join(buf).strip()))
            heading, level, buf = m.group(2), len(m.group(1)), []
        else:
            buf.append(line)
    if buf:
        sections.append((heading, level, "\n".join(buf).strip()))
    return sections


def build(lang: str, refresh: bool = False) -> Path:
    pages = UPSTREAM.get(lang)
    if not pages:
        raise SystemExit(f"unknown language '{lang}' (have: {', '.join(UPSTREAM)})")
    out = []
    for repo, branch, path, url in pages:
        markdown = fetch(repo, branch, path, refresh)
        for heading, level, body in split_sections(markdown):
            if not heading or not body:
                continue
            out.append({
                "page": f"{repo}/{path}",
                "heading": heading,
                "level": level,
                "url": url,
                "text": body,
            })
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    dest = SOURCES_DIR / f"{lang}.json"
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return dest


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("-")]
    refresh = "--refresh" in argv
    if not args:
        print(__doc__.strip().splitlines()[-1].strip())
        return 1
    for lang in args:
        dest = build(lang, refresh=refresh)
        data = json.loads(dest.read_text(encoding="utf-8"))
        words = sum(len(s["text"].split()) for s in data)
        print(f"{dest.relative_to(ROOT)}: {len(data)} sections, {words} words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
