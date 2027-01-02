"""Brace-depth scanner shared by the brace-based languages (Rust, Go, JavaScript/TypeScript)."""
from __future__ import annotations


def _raw_string_end(text: str, i: int):
    """If a Rust raw string starts at i (r"...", r#"..."#, br#"..."#, ...), return end index."""
    n = len(text)
    j = i
    if j < n and text[j] == "b":
        j += 1
    if j >= n or text[j] != "r":
        return None
    j += 1
    hashes = 0
    while j < n and text[j] == "#":
        hashes += 1
        j += 1
    if j >= n or text[j] != '"':
        return None
    term = '"' + "#" * hashes
    end = text.find(term, j + 1)
    if end == -1:
        return None
    return end + len(term)


JS_LANGS = ("javascript", "javascriptreact", "typescript", "typescriptreact")

# After these characters a `/` starts a regex literal rather than a division.
_JS_REGEX_PREV = set("(:=,[!&|?{};+-*%<>~^")
_JS_REGEX_KEYWORDS = {
    "return", "case", "typeof", "instanceof", "in", "of", "new",
    "delete", "void", "yield", "await", "do", "else", "throw",
}


def _js_regex_allowed(text, i):
    """True when the text before position i can be followed by a regex literal."""
    j = i - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    if j < 0:
        return True
    prev = text[j]
    if prev in _JS_REGEX_PREV:
        return True
    if prev.isalnum() or prev in "_$":
        k = j
        while k >= 0 and (text[k].isalnum() or text[k] in "_$"):
            k -= 1
        return text[k + 1 : j + 1] in _JS_REGEX_KEYWORDS
    return False


def _js_regex_end(text, i):
    """i is at the `/` of a regex literal; index past it and its flags, or None.

    Returns None when no closing `/` is found on the same line (so `/` was division).
    """
    n = len(text)
    j = i + 1
    in_class = False
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "\n":
            return None
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            j += 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1  # flags
            return j
        j += 1
    return None


def _blank(chars, start, end):
    for k in range(start, end):
        if chars[k] != "\n":
            chars[k] = " "


def _skip_quoted(text, i, quote):
    """i is at the opening quote; index just past the closing quote (or the newline/EOF)."""
    n = len(text)
    i += 1
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == quote:
            return i + 1
        if c == "\n":  # unterminated single-line literal: stop at the newline
            return i
        i += 1
    return n


def _skip_py_triple(text, i, quote):
    """i is at a triple-quote opener; index just past the closing triple quote."""
    n = len(text)
    term = quote * 3
    j = i + 3
    while j < n:
        if text[j] == "\\":
            j += 2
            continue
        if text.startswith(term, j):
            return j + 3
        j += 1
    return n


def _skip_template_expr(text, i):
    """i is just after `${`; index just past the matching `}` (n if unterminated)."""
    n = len(text)
    depth = 1
    j = i
    while j < n:
        c = text[j]
        if c == "`":
            j = _skip_template(text, j)
            continue
        if c in ("'", '"'):
            j = _skip_quoted(text, j, c)
            continue
        if c == "/" and j + 1 < n and text[j + 1] == "/":
            k = text.find("\n", j)
            j = n if k == -1 else k
            continue
        if c == "/" and j + 1 < n and text[j + 1] == "*":
            k = text.find("*/", j + 2)
            j = n if k == -1 else k + 2
            continue
        if c == "/" and _js_regex_allowed(text, j):
            end = _js_regex_end(text, j)
            if end is not None:
                j = end  # a `}` inside a regex must not close the interpolation
                continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _skip_template(text, i):
    """i is at a JS/TS backtick; index just past the closing backtick.

    Interpolations (${...}) are skipped with brace, string, comment and nested
    template awareness - their contents are blanked too, because masking a bit
    of real code is safe (we merely lose a glossary hit) and the opposite is not.
    """
    n = len(text)
    j = i + 1
    while j < n:
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "`":
            return j + 1
        if text[j] == "$" and j + 1 < n and text[j + 1] == "{":
            j = _skip_template_expr(text, j + 2)
            continue
        j += 1
    return n


def _rust_raw_end(text, i):
    """r\"..\", r#\"..\"#, br#\"..\"#, cr#\"..\"# starting at i -> index past it."""
    n = len(text)
    j = i
    if text[j] in "bc":
        j += 1
    if j >= n or text[j] != "r":
        return None
    j += 1
    hashes = 0
    while j < n and text[j] == "#":
        hashes += 1
        j += 1
    if j >= n or text[j] != '"':
        return None
    end = text.find('"' + "#" * hashes, j + 1)
    return n if end == -1 else end + 1 + hashes


def _rust_char_end(text, i):
    """If a Rust char literal starts at i, index past it; None for a lifetime (i+1)."""
    n = len(text)
    if i + 1 >= n or text[i + 1] == "\n":
        return None
    if text[i + 1] == "\\":  # '\n', '\'', '\x41', '\u{1F600}'
        j = i + 3  # skip the backslash and the escaped character itself
        limit = min(n, i + 14)
        while j < limit:
            if text[j] == "'":
                return j + 1
            if text[j] == "\n":
                return None
            j += 1
        return None
    if i + 2 < n and text[i + 2] == "'" and text[i + 1] != "'":
        return i + 3
    return None  # a lifetime such as 'a or 'static: leave it visible as code


def _go_rune_end(text, i):
    """If a Go rune literal starts at i, index past it; else None."""
    n = len(text)
    if i + 1 >= n or text[i + 1] == "\n":
        return None
    if text[i + 1] == "\\":
        j = i + 3  # skip the backslash and the escaped character itself
        while j < min(n, i + 12):
            if text[j] == "'":
                return j + 1
            if text[j] == "\n":
                return None
            j += 1
        return None
    if i + 2 < n and text[i + 2] == "'" and text[i + 1] != "'":
        return i + 3
    return None


def mask_non_code(text: str, lang: str | None = None) -> str:
    """Blank out comments and string/char literals, keeping length and newlines.

    Used by the glossary matcher so a key cannot fire from prose in a comment or
    string literal. For an unknown language the text is returned unchanged
    (callers only mask what they can mask correctly).
    """
    if not text:
        return text
    python = lang == "python"
    go = lang == "go"
    rust = lang == "rust"
    js = lang in JS_LANGS
    if not (python or go or rust or js):
        return text
    chars = list(text)
    n = len(text)
    i = 0
    while i < n:
        c = text[i]
        if python and c == "#":
            j = text.find("\n", i)
            j = n if j == -1 else j
            _blank(chars, i, j)
            i = j
            continue
        if not python and c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j == -1 else j
            _blank(chars, i, j)
            i = j
            continue
        if not python and c == "/" and i + 1 < n and text[i + 1] == "*":
            if rust:  # Rust block comments nest
                depth = 1
                j = i + 2
                while j < n and depth:
                    if text.startswith("/*", j):
                        depth += 1
                        j += 2
                    elif text.startswith("*/", j):
                        depth -= 1
                        j += 2
                    else:
                        j += 1
                end = j
            else:
                k = text.find("*/", i + 2)
                end = n if k == -1 else k + 2
            _blank(chars, i, end)
            i = end
            continue
        if js and c == "/":
            if _js_regex_allowed(text, i):
                end = _js_regex_end(text, i)
                if end is not None:
                    _blank(chars, i, end)
                    i = end
                    continue
        if rust and c in "rbc":
            prev = text[i - 1] if i > 0 else ""
            if not (prev.isalnum() or prev == "_"):
                end = _rust_raw_end(text, i)
                if end is not None:
                    _blank(chars, i, end)
                    i = end
                    continue
        if c == '"':
            if python and text.startswith('"""', i):
                end = _skip_py_triple(text, i, '"')
            else:
                end = _skip_quoted(text, i, '"')
            _blank(chars, i, end)
            i = end
            continue
        if c == "'":
            if js:
                end = _skip_quoted(text, i, "'")
                _blank(chars, i, end)
                i = end
                continue
            if python:
                if text.startswith("'''", i):
                    end = _skip_py_triple(text, i, "'")
                else:
                    end = _skip_quoted(text, i, "'")
                _blank(chars, i, end)
                i = end
                continue
            if go:
                end = _go_rune_end(text, i)
            elif rust:
                end = _rust_char_end(text, i)
            else:
                end = None
            if end is not None:
                _blank(chars, i, end)
                i = end
            else:
                i += 1
            continue
        if c == "`":
            if go:
                k = text.find("`", i + 1)
                end = n if k == -1 else k + 1
                _blank(chars, i, end)
                i = end
                continue
            if js:
                end = _skip_template(text, i)
                _blank(chars, i, end)
                i = end
                continue
        i += 1
    return "".join(chars)


def scan_structure(text: str, lang: str | None = None):
    """Brace depth per line, ignoring braces inside comments and string/char literals.
    `lang` switches single quotes from Rust char-literal to JS string semantics."""
    js = lang in JS_LANGS
    lines = text.split("\n")
    n_lines = len(lines)
    depth_before = [0] * n_lines
    depth_after = [0] * n_lines
    opens = [False] * n_lines

    depth = 0
    line = 0
    i = 0
    n = len(text)

    def newline():
        nonlocal line
        if line < n_lines:
            depth_after[line] = depth
        line += 1
        if line < n_lines:
            depth_before[line] = depth

    while i < n:
        c = text[i]
        if c == "\n":
            newline()
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            bd = 1
            while i < n and bd > 0:
                if text.startswith("/*", i):
                    bd += 1
                    i += 2
                elif text.startswith("*/", i):
                    bd -= 1
                    i += 2
                elif text[i] == "\n":
                    newline()
                    i += 1
                else:
                    i += 1
            continue
        if c in ("r", "b"):
            prev = text[i - 1] if i > 0 else ""
            if not (prev.isalnum() or prev == "_"):
                end = _raw_string_end(text, i)
                if end is not None:
                    while i < end:
                        if text[i] == "\n":
                            newline()
                        i += 1
                    continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 1
                    if i < n and text[i] == "\n":
                        newline()
                    i += 1
                elif text[i] == "\n":
                    newline()
                    i += 1
                else:
                    i += 1
            i += 1
            continue
        if c == "`":  # Go raw string
            i += 1
            while i < n and text[i] != "`":
                if text[i] == "\n":
                    newline()
                i += 1
            i += 1
            continue
        if c == "'":  # char literal vs Rust lifetime; JS single-quoted string
            if js:
                i += 1
                while i < n and text[i] != "'":
                    if text[i] == "\\":
                        i += 1
                        if i < n and text[i] == "\n":
                            newline()
                        i += 1
                    elif text[i] == "\n":
                        newline()
                        i += 1
                    else:
                        i += 1
                i += 1
                continue
            if i + 2 < n and text[i + 2] == "'" and text[i + 1] != "\\":
                i += 3
                continue
            if i + 3 < n and text[i + 1] == "\\" and text[i + 3] == "'":
                i += 4
                continue
            j = text.find("'", i + 1)
            if j != -1 and j - i <= 12 and "\n" not in text[i:j]:
                i = j + 1
                continue
            i += 1
            continue
        if c == "{":
            depth += 1
            opens[line] = True
            i += 1
            continue
        if c == "}":
            depth -= 1
            i += 1
            continue
        i += 1

    if line < n_lines:
        depth_after[line] = depth
    return depth_before, depth_after, opens
