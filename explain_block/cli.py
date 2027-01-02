"""CLI entry point: argument/env handling, target resolution, prompt assembly, output."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import languages
from .daemon import _daemon_main, get_fact_sheet
from .languages.scanner import mask_non_code, scan_structure
from .model import run_model
from .render import Spinner, render_docs, render_gist, render_header

GLOSSARY_PATH = Path(__file__).resolve().parent.parent / "glossary.json"
DOCS_PATH = Path(__file__).resolve().parent.parent / "docs.json"

# Language ids that read from other buckets: JSX is JavaScript with markup, TSX is
# TypeScript with markup, and TypeScript is a superset of JavaScript.
GLOSSARY_FAMILIES = {
    "javascriptreact": ("javascript",),
    "typescript": ("javascript", "typescript"),
    "typescriptreact": ("javascript", "typescript"),
}


def fence_for(code: str) -> str:
    runs = re.findall(r"`+", code)
    longest = max((len(r) for r in runs), default=0)
    return "`" * max(3, longest + 1)


def _glossary_match(key: str, text: str) -> bool:
    """True when key occurs in text as a standalone token.

    Keys that begin or end with an identifier character must not be glued to
    another identifier: `use ` fires on `use std::fs::File;` but not on
    `because `, and `unwrap()` fires on `.unwrap()` but not on `my_unwrap()`.
    """
    start = 0
    while True:
        i = text.find(key, start)
        if i == -1:
            return False
        before = text[i - 1] if i > 0 else ""
        after = text[i + len(key)] if i + len(key) < len(text) else ""
        head_ok = not (key[0].isalnum() or key[0] == "_") or not (before.isalnum() or before == "_")
        tail_ok = not (key[-1].isalnum() or key[-1] == "_") or not (after.isalnum() or after == "_")
        if head_ok and tail_ok:
            return True
        start = i + 1


def glossary_matches(lang: str, unit_text: str):
    """Return (key, text) for glossary entries that match this block."""
    try:
        data = json.loads(GLOSSARY_PATH.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError):
        return []
    entries = {}
    for name in GLOSSARY_FAMILIES.get(lang, (lang,)):
        entries.update(data.get(name) or {})
    code = mask_non_code(unit_text, lang)
    matched = [key for key in entries if key and _glossary_match(key, code)]
    # A longer matched key already explains the shorter one it contains
    # (`&mut ` subsumes `mut `), so do not inject both - unless the shorter key
    # also occurs on its own (e.g. `let mut x` next to `&mut self`).
    out = []
    for key in matched:
        supers = [other for other in matched if other != key and key in other]
        if supers:
            rest = code
            for other in supers:
                rest = rest.replace(other, " " * len(other))
            if not _glossary_match(key, rest):
                continue
        out.append((key, entries[key]))
    return out


def glossary_lines(lang: str, unit_text: str):
    return [f"- `{key}` — {text}" for key, text in glossary_matches(lang, unit_text)]


def docs_links(lang: str, keys, limit: int = 5):
    """(key, url) documentation links for matched glossary keys, in match order."""
    try:
        data = json.loads(DOCS_PATH.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError):
        return []
    table = {}
    for name in GLOSSARY_FAMILIES.get(lang, (lang,)):
        table.update(data.get(name) or {})
    out = []
    for key in keys:
        url = table.get(key)
        if isinstance(url, str) and url.startswith("https://"):
            out.append((key, url))
            if len(out) >= limit:
                break
    return out


def symbol_matches(symbol: str, item_name: str) -> bool:
    if not symbol or not item_name:
        return True
    for seg in symbol.split(" > "):
        if item_name in seg:
            return True
        ids = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", seg)
        if item_name in ids:
            return True
    return False


def pick_workdir(file_path: Path, root: str | None, text_lang: str) -> str:
    """The language server must be rooted at a real project (Cargo.toml / go.mod).
    ZED_WORKTREE_ROOT may be a monorepo folder with no manifest, where rust-analyzer fails
    with FetchWorkspaceError and never publishes diagnostics. Prefer ZED_WORKTREE_ROOT when
    it *is* a manifest root (it matches the workspaceFolders Zed sends, which is what lets
    lspmux share one rust-analyzer with Zed); otherwise the nearest manifest above the file.
    Languages with WORKTREE_ROOT_OK (JavaScript/TypeScript: vtsls handles a monorepo root)
    accept any existing worktree root so the lspmux workspace key matches Zed's."""
    lang_mod = languages.get(text_lang)
    markers = lang_mod.ROOT_MARKERS
    worktree_ok = getattr(lang_mod, "WORKTREE_ROOT_OK", False)

    def has_marker(dir_path: Path) -> bool:
        return any((dir_path / m).is_file() for m in markers)

    if root and Path(root).is_dir() and (has_marker(Path(root)) or worktree_ok):
        return str(Path(root))
    cur = file_path.parent
    for _ in range(40):
        if has_marker(cur):
            return str(cur)
        if cur.parent == cur:
            break
        cur = cur.parent
    if root and Path(root).is_dir():
        return root
    return str(file_path.parent)


def display_path(file_path: Path, root: str | None) -> str:
    if root:
        try:
            return str(file_path.resolve().relative_to(Path(root).resolve()))
        except ValueError:
            pass
    return str(file_path)


def innermost(items, line_no: int):
    """Smallest span covering the 1-based line_no."""
    target = line_no - 1
    best = None
    for it in items:
        if it.start <= target <= it.end:
            if best is None or (it.end - it.start, -it.start) < (best.end - best.start, -best.start):
                best = it
    return best


def main(argv=None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if len(raw) >= 3 and raw[0] == "--lsp-daemon":
        return _daemon_main(raw[1], raw[2])
    env = os.environ
    p = argparse.ArgumentParser(add_help=True)
    p.add_argument("--file")
    p.add_argument("--row")
    p.add_argument("--symbol")
    p.add_argument("--selected")
    p.add_argument("--root")
    p.add_argument("--model", help="model id for this run (overrides env/config)")
    p.add_argument("--provider", help="model provider for this run (overrides env/config)")
    p.add_argument("--backend", choices=("auto", "pi", "http"), help="model backend for this run")
    p.add_argument("--base-url", help="OpenAI-compatible API base URL for this run")
    p.add_argument("--configure", action="store_true",
                   help="interactively choose a model backend and write the config file")
    p.add_argument("--show-config", action="store_true",
                   help="print the effective model backend settings and exit")
    args = p.parse_args(argv)
    overrides = {
        "model": args.model,
        "provider": args.provider,
        "backend": args.backend,
        "base_url": args.base_url,
    }

    if args.configure:
        from .setup import run_wizard
        try:
            return run_wizard()
        except (KeyboardInterrupt, EOFError):
            print("\nConfiguration cancelled.")
            return 1
    if args.show_config:
        from .model import resolve_settings
        from .setup import describe_settings
        print(describe_settings(resolve_settings(overrides)))
        return 0

    file_arg = args.file if args.file is not None else env.get("ZED_FILE", "")
    row_arg = args.row if args.row is not None else env.get("ZED_ROW", "")
    symbol = args.symbol if args.symbol is not None else env.get("ZED_SYMBOL", "")
    selected = args.selected if args.selected is not None else env.get("ZED_SELECTED_TEXT", "")
    root = args.root if args.root is not None else env.get("ZED_WORKTREE_ROOT", "")

    if not file_arg:
        print("no active file")
        return 1
    file_path = Path(file_arg).expanduser().resolve()
    suffix = file_path.suffix.lower()
    lang = languages.language_for_suffix(suffix)
    if not lang:
        print(
            f"unsupported file type '{suffix}' — supported languages: Rust, Go, Python, "
            "JavaScript, TypeScript"
        )
        return 1
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"cannot read {file_path}: {exc}")
        return 1

    lines = text.split("\n")
    lang_mod = languages.get(lang)
    depth_before, depth_after, opens = scan_structure(text, lang)
    items = lang_mod.find_items(text, depth_before, depth_after, opens)

    unit_text = ""
    instruction = ""
    start_line = end_line = 1
    context_text = None
    context_label = ""
    ctx_start = ctx_end = 0
    header_name = "line"

    if selected.strip():
        header_name = "selection"
        unit_text = selected.rstrip()
        idx = text.find(selected.strip())
        if idx != -1:
            start_line = text.count("\n", 0, idx) + 1
            end_line = start_line + selected.count("\n")
            enc = innermost(items, start_line)
            if enc is not None:
                enc_text = "\n".join(lines[enc.start : enc.end + 1]).strip("\n")
                if enc_text.strip() != unit_text.strip():
                    context_text = enc_text
                    context_label = enc.label
                    ctx_start, ctx_end = enc.start + 1, enc.end + 1
        else:
            try:
                start_line = int(row_arg) if row_arg else 1
            except ValueError:
                start_line = 1
            end_line = start_line + selected.count("\n")
        instruction = f"Explain this selection (lines {start_line}-{end_line})."

    else:
        if not row_arg:
            print("no cursor position")
            return 1
        try:
            row = int(row_arg)
        except ValueError:
            print(f"invalid row '{row_arg}'")
            return 1
        if row < 1 or row > len(lines):
            print(f"line {row} is out of range")
            return 1
        item = innermost(items, row)
        if item is not None:
            if not symbol_matches(symbol, item.name):
                print(
                    f"save the file and retry (cursor is in '{symbol}', "
                    f"file has '{item.name}' at line {item.decl + 1})"
                )
                return 1
            header_name = item.name
            unit_text = "\n".join(lines[item.start : item.end + 1]).strip("\n")
            start_line, end_line = item.start + 1, item.end + 1
            instruction = f"Explain this item: {item.label} (lines {start_line}-{end_line})."
        else:
            line_text = lines[row - 1]
            if not line_text.strip():
                print("nothing to explain here")
                return 0
            header_name = "line"
            unit_text = line_text
            start_line = end_line = row
            instruction = f"Explain this line (line {row})."

    imports = lang_mod.collect_imports(text, depth_before)
    matches = glossary_matches(lang, unit_text)
    glossary = [f"- `{key}` — {text}" for key, text in matches]
    workdir = pick_workdir(file_path, root, lang)

    spinner = Spinner()
    spinner.set("reading types from the language server")
    fs_status, fs_text = get_fact_sheet(
        lang, file_path, workdir, text, lines, start_line, end_line
    )
    if fs_status != "ok":
        spinner.stop()
        print(f"language server unavailable: {fs_text} — not explaining")
        return 1

    fence = fence_for(unit_text)
    parts = [f"Language: {lang}", f"File: {file_path}", instruction, ""]
    if imports:
        parts += [
            "Imports (top of file):",
            f"{fence}{lang}",
            imports,
            fence,
            "",
        ]
    if glossary:
        parts += ["Glossary:"] + glossary + [""]
    if fs_text.strip():
        parts += ["Fact sheet (from the language server):", fs_text, ""]
    parts += [
        f"Code (lines {start_line}-{end_line}):",
        f"{fence}{lang}",
        unit_text,
        fence,
    ]
    if context_text:
        cfence = fence_for(context_text)
        parts += [
            "",
            f"Enclosing context only ({context_label}, lines {ctx_start}-{ctx_end}):",
            f"{cfence}{lang}",
            context_text,
            cfence,
        ]
    user_message = "\n".join(parts)

    spinner.set("asking the model")
    out, elapsed = run_model(user_message, workdir, overrides)
    spinner.stop()
    if out is None:
        return 1

    shown = display_path(file_path, root)
    print(render_header(header_name, shown, start_line, end_line, elapsed))
    print()
    print(render_gist(out))
    links = docs_links(lang, [key for key, _ in matches])
    if links:
        print()
        print(render_docs(links))
    return 0
