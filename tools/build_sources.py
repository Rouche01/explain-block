#!/usr/bin/env python3
"""Fetch upstream language documentation and split it into sections.

Development-time tool. It is not used at runtime: it only produces the raw
extract in `sources/<lang>.json` that a curation pass reads to build the
paraphrased entries in `glossary.json`.

Raw extracts are gitignored: they are upstream prose under the upstream
project's license (see "Provenance" in README.md), so they are regenerated on
demand rather than redistributed with this repository.

Usage:
    python3 tools/build_sources.py rust [go ...] [--refresh]
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES_DIR = ROOT / "sources"
RAW_DIR = SOURCES_DIR / "raw"
MAX_SECTION_CHARS = 4000

R = "https://raw.githubusercontent.com"
UPSTREAM = {
    "rust": [
        # Reference: terminology + the actual definitions of the constructs.
        {"page": "rust-lang/reference/master/src/glossary.md",
         "raw": f"{R}/rust-lang/reference/master/src/glossary.md",
         "url": "https://doc.rust-lang.org/reference/glossary.html", "kind": "md"},
        {"page": "rust-lang/reference/master/src/expressions/operator-expr.md",
         "raw": f"{R}/rust-lang/reference/master/src/expressions/operator-expr.md",
         "url": "https://doc.rust-lang.org/reference/expressions/operator-expr.html", "kind": "md"},
        {"page": "rust-lang/reference/master/src/expressions/match-expr.md",
         "raw": f"{R}/rust-lang/reference/master/src/expressions/match-expr.md",
         "url": "https://doc.rust-lang.org/reference/expressions/match-expr.html", "kind": "md"},
        {"page": "rust-lang/reference/master/src/items/traits.md",
         "raw": f"{R}/rust-lang/reference/master/src/items/traits.md",
         "url": "https://doc.rust-lang.org/reference/items/traits.html", "kind": "md"},
        {"page": "rust-lang/reference/master/src/types/pointer.md",
         "raw": f"{R}/rust-lang/reference/master/src/types/pointer.md",
         "url": "https://doc.rust-lang.org/reference/types/pointer.html", "kind": "md"},
        # The Book: the beginner-facing explanation of the same ideas.
        {"page": "rust-lang/book/main/src/ch04-01-what-is-ownership.md",
         "raw": f"{R}/rust-lang/book/main/src/ch04-01-what-is-ownership.md",
         "url": "https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch04-02-references-and-borrowing.md",
         "raw": f"{R}/rust-lang/book/main/src/ch04-02-references-and-borrowing.md",
         "url": "https://doc.rust-lang.org/book/ch04-02-references-and-borrowing.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch06-02-match.md",
         "raw": f"{R}/rust-lang/book/main/src/ch06-02-match.md",
         "url": "https://doc.rust-lang.org/book/ch06-02-match.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch09-02-recoverable-errors-with-result.md",
         "raw": f"{R}/rust-lang/book/main/src/ch09-02-recoverable-errors-with-result.md",
         "url": "https://doc.rust-lang.org/book/ch09-02-recoverable-errors-with-result.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch15-01-box.md",
         "raw": f"{R}/rust-lang/book/main/src/ch15-01-box.md",
         "url": "https://doc.rust-lang.org/book/ch15-01-box.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch15-04-rc.md",
         "raw": f"{R}/rust-lang/book/main/src/ch15-04-rc.md",
         "url": "https://doc.rust-lang.org/book/ch15-04-rc.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch15-05-interior-mutability.md",
         "raw": f"{R}/rust-lang/book/main/src/ch15-05-interior-mutability.md",
         "url": "https://doc.rust-lang.org/book/ch15-05-interior-mutability.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch17-01-futures-and-syntax.md",
         "raw": f"{R}/rust-lang/book/main/src/ch17-01-futures-and-syntax.md",
         "url": "https://doc.rust-lang.org/book/ch17-01-futures-and-syntax.html", "kind": "md"},
        {"page": "rust-lang/book/main/src/ch17-03-more-futures.md",
         "raw": f"{R}/rust-lang/book/main/src/ch17-03-more-futures.md",
         "url": "https://doc.rust-lang.org/book/ch17-03-more-futures.html", "kind": "md"},
    ],
    "go": [
        {"page": "golang/go/master/doc/go_spec.html",
         "raw": f"{R}/golang/go/master/doc/go_spec.html",
         "url": "https://go.dev/ref/spec", "kind": "html"},
        {"page": "go.dev/doc/effective_go",
         "raw": "https://go.dev/doc/effective_go",
         "url": "https://go.dev/doc/effective_go", "kind": "html"},
    ],
    "python": [
        {"page": "docs.python.org/3/glossary.html",
         "raw": "https://docs.python.org/3/glossary.html",
         "url": "https://docs.python.org/3/glossary.html", "kind": "html"},
        {"page": "docs.python.org/3/reference/expressions.html",
         "raw": "https://docs.python.org/3/reference/expressions.html",
         "url": "https://docs.python.org/3/reference/expressions.html", "kind": "html"},
        {"page": "docs.python.org/3/reference/compound_stmts.html",
         "raw": "https://docs.python.org/3/reference/compound_stmts.html",
         "url": "https://docs.python.org/3/reference/compound_stmts.html", "kind": "html"},
        {"page": "docs.python.org/3/tutorial/classes.html",
         "raw": "https://docs.python.org/3/tutorial/classes.html",
         "url": "https://docs.python.org/3/tutorial/classes.html", "kind": "html"},
        {"page": "docs.python.org/3/library/dataclasses.html",
         "raw": "https://docs.python.org/3/library/dataclasses.html",
         "url": "https://docs.python.org/3/library/dataclasses.html", "kind": "html"},
    ],
    "javascript": [
        {"page": "MDN/JavaScript/Guide/Expressions_and_operators",
         "raw": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Expressions_and_operators",
         "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Expressions_and_operators", "kind": "html"},
        {"page": "MDN/Operators/Nullish_coalescing",
         "raw": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/Nullish_coalescing",
         "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/Nullish_coalescing", "kind": "html"},
        {"page": "MDN/Operators/Optional_chaining",
         "raw": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/Optional_chaining",
         "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/Optional_chaining", "kind": "html"},
        {"page": "MDN/Promise/all",
         "raw": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/all",
         "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/all", "kind": "html"},
        {"page": "MDN/Array/map",
         "raw": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Array/map",
         "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Array/map", "kind": "html"},
    ],
    "typescript": [
        {"page": "typescriptlang/2/everyday-types",
         "raw": "https://www.typescriptlang.org/docs/handbook/2/everyday-types.html",
         "url": "https://www.typescriptlang.org/docs/handbook/2/everyday-types.html", "kind": "html"},
        {"page": "typescriptlang/2/narrowing",
         "raw": "https://www.typescriptlang.org/docs/handbook/2/narrowing.html",
         "url": "https://www.typescriptlang.org/docs/handbook/2/narrowing.html", "kind": "html"},
        {"page": "typescriptlang/utility-types",
         "raw": "https://www.typescriptlang.org/docs/handbook/utility-types.html",
         "url": "https://www.typescriptlang.org/docs/handbook/utility-types.html", "kind": "html"},
        {"page": "typescriptlang/enums",
         "raw": "https://www.typescriptlang.org/docs/handbook/enums.html",
         "url": "https://www.typescriptlang.org/docs/handbook/enums.html", "kind": "html"},
    ],
}

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
HEADING_TAG_RE = re.compile(r"h[1-6]")


class _HtmlToMarkdownish(HTMLParser):
    """Turn an HTML page into text with `#` headings so split_sections can read it."""

    SKIP_TAGS = ("script", "style")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = {tag: 0 for tag in self.SKIP_TAGS}
        self.heading: int | None = None
        self.heading_tag: str | None = None
        self.buf: list[str] = []

    def _skipping(self) -> bool:
        return any(self.skip.values())

    def _start_heading(self, level: int, tag: str):
        self.heading = level
        self.heading_tag = tag
        self.buf = []

    def _end_heading(self):
        text = " ".join("".join(self.buf).split()).replace("\u00b6", "").strip()
        self.out.append("\n\n" + "#" * self.heading + " " + text + "\n\n")
        self.heading = None
        self.heading_tag = None
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in self.skip:
            self.skip[tag] += 1
        elif not self._skipping():
            if HEADING_TAG_RE.fullmatch(tag):
                self._start_heading(int(tag[1]), tag)
            elif tag == "dt" and self.heading is None:
                # Definition-list terms (e.g. the Python glossary) act as headings.
                self._start_heading(4, "dt")
            elif tag in ("p", "div", "li", "tr", "pre", "br", "dt", "dd", "section"):
                self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.skip:
            self.skip[tag] = max(0, self.skip[tag] - 1)
            return
        if self._skipping():
            return
        if self.heading is not None and tag == self.heading_tag:
            self._end_heading()
        elif tag in ("p", "div", "li", "tr", "pre", "section", "h1", "h2", "h3", "h4"):
            self.out.append("\n")

    def handle_data(self, data):
        if self._skipping():
            return
        if self.heading is not None:
            self.buf.append(data)
        else:
            self.out.append(data)

    def text(self) -> str:
        return "".join(self.out)


def _normalise(body: str) -> str:
    lines = [" ".join(line.split()) for line in body.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_SECTION_CHARS:
        text = text[:MAX_SECTION_CHARS].rstrip() + " …"
    return text


def fetch(source: dict, refresh: bool) -> str:
    """Return the source document body, caching it under sources/raw."""
    cache = RAW_DIR / re.sub(r"[^A-Za-z0-9._-]+", "_", source["page"])
    if cache.is_file() and not refresh:
        return cache.read_text(encoding="utf-8")
    req = urllib.request.Request(source["raw"], headers={"User-Agent": "explain-block/build-sources"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            body = res.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise SystemExit(f"cannot fetch {source['raw']}: {exc}")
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
    for source in pages:
        body = fetch(source, refresh)
        if source["kind"] == "html":
            conv = _HtmlToMarkdownish()
            conv.feed(body)
            conv.close()
            markdown = conv.text()
        else:
            markdown = body
        for heading, level, text in split_sections(markdown):
            text = _normalise(text)
            if not heading or not text:
                continue
            out.append({
                "page": source["page"],
                "heading": heading,
                "level": level,
                "url": source["url"],
                "text": text,
            })
        if not any(s["page"] == source["page"] for s in out):
            raise SystemExit(
                f"{source['page']}: no sections extracted - did the page layout change?"
            )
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
