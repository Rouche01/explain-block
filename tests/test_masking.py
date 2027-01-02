import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain_block.languages.scanner import mask_non_code


def _same_shape(test: unittest.TestCase, original: str, masked: str):
    test.assertEqual(len(masked), len(original))
    test.assertEqual(masked.count("\n"), original.count("\n"))


class RustMaskingTests(unittest.TestCase):
    def test_comments_strings_chars_are_blanked(self):
        code = (
            "// use where match\n"
            "/* impl trait ? */\n"
            "fn f() { let s = \"use ?\"; let c = '?'; x.unwrap(); }\n"
        )
        masked = mask_non_code(code, "rust")
        _same_shape(self, code, masked)
        for leaked in ("use", "where", "match", "impl", "trait", "?"):
            self.assertNotIn(leaked, masked.replace("unwrap", ""))
        self.assertIn("x.unwrap()", masked)

    def test_raw_and_byte_strings_are_blanked(self):
        code = 'let a = r#"use ? where"#; let b = br##"match ?"##; let c = b"?use";'
        masked = mask_non_code(code, "rust")
        _same_shape(self, code, masked)
        for leaked in ("use", "where", "match", "?"):
            self.assertNotIn(leaked, masked)

    def test_nested_block_comment_is_blanked_whole(self):
        code = "/* outer /* inner use ? */ still comment */ let x = 1;"
        masked = mask_non_code(code, "rust")
        self.assertNotIn("use", masked)
        self.assertNotIn("?", masked)
        self.assertIn("let x = 1;", masked)

    def test_lifetimes_and_attributes_stay_visible(self):
        code = "fn f<'a>(x: &'a str) -> &'a str { x } #[derive(Debug)] struct S;"
        masked = mask_non_code(code, "rust")
        self.assertEqual(masked, code)

    def test_escape_in_char_literal_is_blanked(self):
        code = r"let q = '\''; let n = '\n'; let x.rs = 1;"
        masked = mask_non_code(code, "rust")
        self.assertNotIn("\\", masked)
        self.assertNotIn("'", masked)
        self.assertIn("let x.rs = 1;", masked)

    def test_unterminated_string_stops_at_newline(self):
        code = 'let s = "use\nlet t = unwrap();'
        masked = mask_non_code(code, "rust")
        _same_shape(self, code, masked)
        self.assertNotIn("use", masked)
        self.assertIn("let t = unwrap();", masked)


class GoMaskingTests(unittest.TestCase):
    def test_escaped_rune_is_blanked_whole(self):
        code = r"var q = '\''; go work()"
        masked = mask_non_code(code, "go")
        self.assertNotIn("'", masked)
        self.assertIn("go work()", masked)

    def test_comments_backticks_runes_and_strings(self):
        code = (
            "// use defer\n"
            "/* match ? */\n"
            "var s = `use ?`\n"
            "var r = '?'\n"
            "var t = \"match ?\"\n"
            "go work()\n"
        )
        masked = mask_non_code(code, "go")
        _same_shape(self, code, masked)
        for leaked in ("use", "defer", "match", "?"):
            self.assertNotIn(leaked, masked)
        self.assertIn("go work()", masked)


class PythonMaskingTests(unittest.TestCase):
    def test_comment_docstring_and_strings(self):
        code = (
            "def f(x):\n"
            "    '''use where ?'''\n"
            '    """match impl ?"""\n'
            "    # async move\n"
            "    return f\"{x} use ?\"\n"
        )
        masked = mask_non_code(code, "python")
        _same_shape(self, code, masked)
        for leaked in ("use", "where", "match", "impl", "async", "move", "?"):
            self.assertNotIn(leaked, masked)
        self.assertIn("def f(x):", masked)
        self.assertIn("return", masked)

    def test_hash_inside_string_is_not_a_comment(self):
        code = 'x = "# not a comment"\ny = 1\n'
        masked = mask_non_code(code, "python")
        self.assertNotIn("not a comment", masked)
        self.assertIn("y = 1", masked)

    def test_quote_inside_hash_comment_does_not_open_a_string(self):
        code = "# it's use\nx = 1\n"
        masked = mask_non_code(code, "python")
        self.assertNotIn("use", masked)
        self.assertIn("x = 1", masked)


class JsMaskingTests(unittest.TestCase):
    def test_comments_strings_template_literals(self):
        code = (
            "// use async\n"
            "/* match ? */\n"
            "const t = `use ${x} ?`;\n"
            "const s = 'move ?';\n"
            "const d = \"where ?\";\n"
            "const r = x?.y ?? z;\n"
        )
        masked = mask_non_code(code, "typescript")
        _same_shape(self, code, masked)
        for leaked in ("use", "async", "match", "move", "where"):
            self.assertNotIn(leaked, masked)
        # real `?.` / `??` on the last line stay visible; nothing above it does
        for line in masked.splitlines()[:5]:
            self.assertNotIn("?", line)
        self.assertIn("?.y ?? z", masked)

    def test_nested_template_literal_is_blanked_whole(self):
        code = "const s = `use ${`match ${y} ?`} async`;\nconst z = 1;"
        masked = mask_non_code(code, "javascript")
        _same_shape(self, code, masked)
        for leaked in ("use", "match", "async", "?"):
            self.assertNotIn(leaked, masked)
        self.assertIn("const z = 1;", masked)

    def test_template_interpolation_with_braces_and_strings(self):
        code = 'const s = `a ${ {k: "}"}.k } b use ?`;\nconst z = 1;'
        masked = mask_non_code(code, "javascript")
        _same_shape(self, code, masked)
        for leaked in ("use", "?", "}"):
            self.assertNotIn(leaked, masked)
        self.assertIn("const z = 1;", masked)

    def test_unterminated_template_blanks_to_end(self):
        code = "const s = `use ?"
        masked = mask_non_code(code, "javascript")
        _same_shape(self, code, masked)
        self.assertIn("const s =", masked)
        self.assertNotIn("use", masked)

    def test_regex_literal_after_equals_is_blanked(self):
        code = "const re = /use ?/gi;\nconst x = 1;"
        masked = mask_non_code(code, "javascript")
        _same_shape(self, code, masked)
        self.assertNotIn("use", masked)
        self.assertNotIn("?", masked)
        self.assertIn("const x = 1;", masked)

    def test_regex_literal_after_keyword_and_paren(self):
        code = "function f() { return /match ?/.test(s); }\ng(/move ?/);"
        masked = mask_non_code(code, "typescript")
        for leaked in ("match", "move", "?"):
            self.assertNotIn(leaked, masked)

    def test_division_is_not_mistaken_for_a_regex(self):
        code = "const a = x / y;\nconst b = (x + y) / 2;\nconst c = x / y / z;"
        masked = mask_non_code(code, "javascript")
        self.assertEqual(masked, code)

    def test_unclosed_slash_stays_division(self):
        code = "x = a / b;\nconst r = c / d;"
        masked = mask_non_code(code, "javascript")
        self.assertEqual(masked, code)

    def test_regex_with_brace_inside_template_interpolation(self):
        code = "const s = `${/}/.test(x) && `y ?? z`} tail`;\nconst keep = 1;"
        masked = mask_non_code(code, "javascript")
        _same_shape(self, code, masked)
        for leaked in ("y", "??"):
            self.assertNotIn(leaked, masked)
        self.assertIn("const keep = 1;", masked)


class UnknownLanguageTests(unittest.TestCase):
    def test_unknown_language_is_not_masked(self):
        code = "// use where\nlet s = '?';"
        self.assertEqual(mask_non_code(code, "cobol"), code)
        self.assertEqual(mask_non_code(code, None), code)


if __name__ == "__main__":
    unittest.main()
