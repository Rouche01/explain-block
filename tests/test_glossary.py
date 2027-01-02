import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain_block.cli import glossary_lines

GLOSSARY = Path(__file__).resolve().parents[1] / "glossary.json"
MAX_ENTRIES = 50
MAX_WORDS = 14


class GlossaryTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(GLOSSARY.read_text(encoding="utf-8"))

    def test_entries_stay_within_budget(self):
        for lang, entries in self.data.items():
            self.assertIsInstance(entries, dict, lang)
            self.assertLessEqual(len(entries), MAX_ENTRIES, lang)

    def test_values_are_one_liners(self):
        for lang, entries in self.data.items():
            for key, text in entries.items():
                self.assertTrue(key.strip(), f"empty key in {lang}")
                self.assertTrue(text.strip(), f"empty value for {lang}:{key!r}")
                words = len(text.split())
                self.assertLessEqual(words, MAX_WORDS, f"{lang}:{key!r} has {words} words")

    def test_matching_injects_only_that_language(self):
        code = "fn f() -> Result<String, ()> { let mut x = 1; Ok(String::new()) }"
        lines = glossary_lines("rust", code)
        self.assertTrue(any("`Result`" in line for line in lines), lines)
        # Rust code must not pick up the Rust-only entries through another language's table
        py_keys = [l.split("`")[1] for l in glossary_lines("python", code)]
        self.assertNotIn("Result", py_keys)
        self.assertNotIn("mut ", py_keys)
        self.assertEqual(glossary_lines("rust", "let x = 1;"), [])

    def test_prose_does_not_trigger_identifier_keys(self):
        prose = "because somewhere remove public structure enumerate"
        self.assertEqual(glossary_lines("rust", prose), [])
        self.assertTrue(any("`use `" in l for l in glossary_lines("rust", "use std::fs::File;")))
        self.assertTrue(any("`unwrap()`" in l for l in glossary_lines("rust", "x.unwrap();")))
        self.assertFalse(any("`unwrap()`" in l for l in glossary_lines("rust", "my_unwrap();")))

    def test_longer_key_subsumes_shorter_one(self):
        lines = glossary_lines("rust", "fn f(&mut self) {}")
        keys = [l.split("`")[1] for l in lines]
        self.assertIn("&mut ", keys)
        self.assertNotIn("mut ", keys)

    def test_shorter_key_kept_when_it_also_stands_alone(self):
        lines = glossary_lines("rust", "fn f(&mut self) { let mut x = 1; }")
        keys = [l.split("`")[1] for l in lines]
        self.assertIn("&mut ", keys)
        self.assertIn("mut ", keys)

    def test_comments_and_strings_do_not_trigger(self):
        code = '// use where match impl pub\nlet s = "? move";\nx.unwrap();'
        keys = [l.split("`")[1] for l in glossary_lines("rust", code)]
        self.assertEqual(keys, ["unwrap()"])

    def test_attribute_and_real_code_still_trigger(self):
        code = "#[derive(Debug)] struct S;"
        keys = [l.split("`")[1] for l in glossary_lines("rust", code)]
        self.assertIn("#[derive(", keys)
        self.assertIn("struct ", keys)

    def test_go_seed_matches_go_code(self):
        code = (
            "func f() {\n"
            "    ch := make(chan int)\n"
            "    defer close(ch)\n"
            "    go work(ch)\n"
            "}\n"
        )
        keys = [l.split("`")[1] for l in glossary_lines("go", code)]
        for expected in (":=", "make(", "chan ", "defer ", "go "):
            self.assertIn(expected, keys)
        self.assertTrue(any("`func(`" in l for l in glossary_lines("go", "f := func() {}")))
        self.assertEqual(glossary_lines("go", "// defer make(chan"), [])
        string_keys = [l.split("`")[1] for l in glossary_lines("go", 's := "defer go chan"')]
        self.assertEqual(string_keys, [":="])

    def test_python_seed_matches_python_code(self):
        code = (
            "@lru_cache\n"
            "def inner(x: Optional[int] = None) -> Any:\n"
            "    yield x\n"
            "async def fetch(client, *args, **kwargs):\n"
            "    await client.get()\n"
        )
        keys = [l.split("`")[1] for l in glossary_lines("python", code)]
        for expected in ("lru_cache", "Optional", "->", "Any", "yield", "async def ", "*args", "**kwargs", "await "):
            self.assertIn(expected, keys)
        self.assertEqual(
            glossary_lines("python", "# yield async def with match\nx = 'async def with match'"),
            [],
        )
        extra = (
            "@staticmethod\n@classmethod\n"
            "def f(x: int | None = None) -> None: ...\n"
            "class R(Protocol):\n"
            "    y: int = field(default_factory=list)\n"
        )
        extra_keys = [l.split("`")[1] for l in glossary_lines("python", extra)]
        for expected in ("@staticmethod", "@classmethod", "| None", "Protocol", "default_factory"):
            self.assertIn(expected, extra_keys)


if __name__ == "__main__":
    unittest.main()
