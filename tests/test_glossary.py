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

    def test_rust_and_go_second_wave_entries(self):
        rust_code = (
            "type Alias = i32;\n"
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    static X: i32 = 1;\n"
            "    const Y: i32 = 2;\n"
            "    fn f(v: &Vec<i32>) -> i32 {\n"
            "        super::helper();\n"
            "        let m: HashMap<&str, i32> = HashMap::new();\n"
            "        v.iter().map(|x| x + 1).collect::<Vec<_>>();\n"
            "        v.clone().into_iter();\n"
            "        X + Y\n"
            "    }\n"
            "}\n"
            "impl From<String> for T {}\n"
            "impl Drop for T { fn drop(&mut self) {} }\n"
        )
        rust_keys = [l.split("`")[1] for l in glossary_lines("rust", rust_code)]
        for expected in (
            "type ", "#[cfg(", "mod ", "static ", "const ", "super::", "HashMap<",
            ".iter()", ".into_iter()", "From<", "Drop",
        ):
            self.assertIn(expected, rust_keys)

        go_code = (
            "func f(x any) error {\n"
            "    switch x.(type) {\n"
            "    case int:\n"
            "        fallthrough\n"
            "    case string:\n"
            "    }\n"
            "    s := x.(string)\n"
            "    p := new(int)\n"
            "    var b strings.Builder\n"
            "    var o sync.Once\n"
            "    return fmt.Errorf(\"bad: %w\", nil)\n"
            "}\n"
        )
        go_keys = [l.split("`")[1] for l in glossary_lines("go", go_code)]
        for expected in (".(", ".(type)", "fallthrough", "new(", "strings.Builder", "Once", "Errorf("):
            self.assertIn(expected, go_keys)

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

    def test_python_dunder_and_typing_entries(self):
        code = (
            "class C:\n"
            "    __slots__ = ('a',)\n"
            "    def __iter__(self): ...\n"
            "    def __next__(self): ...\n"
            "    def __eq__(self, other): ...\n"
            "    def __call__(self): ...\n"
            "from __future__ import annotations\n"
            "row: TypedDict = {}\n"
            "x = cast(int, y)\n"
            "@wraps(fn)\n"
            "@contextmanager\n"
        )
        keys = [l.split("`")[1] for l in glossary_lines("python", code)]
        for expected in (
            "__slots__", "__iter__", "__next__", "__eq__", "__call__",
            "__future__", "TypedDict", "cast(", "wraps(", "@contextmanager",
        ):
            self.assertIn(expected, keys)

    def test_javascript_entries_match_js_code(self):
        code = (
            "const x = a ?? b;\n"
            "const y = obj?.prop ??= 1;\n"
            "async function f() { return await Promise.all([one()]); }\n"
            "const out = list.map(fn).filter(Boolean).reduce(add, 0);\n"
        )
        keys = [l.split("`")[1] for l in glossary_lines("javascript", code)]
        for expected in ("??", "?.", "??=", "async ", "await ", "Promise.all(", ".map(", ".filter(", ".reduce("):
            self.assertIn(expected, keys)

    def test_typescript_inherits_javascript_and_adds_its_own(self):
        code = (
            "interface Shape { name: string }\n"
            "type Alias = Partial<Shape>;\n"
            "const key: keyof Shape = 'name';\n"
            "const x: unknown = value;\n"
            "const y = a ?? b;\n"
        )
        ts_keys = [l.split("`")[1] for l in glossary_lines("typescript", code)]
        for expected in ("interface ", "type ", "Partial<", "keyof ", "unknown", "??"):
            self.assertIn(expected, ts_keys)
        tsx_keys = [l.split("`")[1] for l in glossary_lines("typescriptreact", code)]
        for expected in ("interface ", "??"):
            self.assertIn(expected, tsx_keys)
        jsx_keys = [l.split("`")[1] for l in glossary_lines("javascriptreact", "const y = a ?? b;")]
        self.assertIn("??", jsx_keys)

    def test_regex_literal_does_not_trigger_javascript_keys(self):
        self.assertEqual(glossary_lines("javascript", "const re = /a ?? b/;"), [])
        division = glossary_lines("javascript", "const d = a / b;")
        self.assertFalse(any("`??`" in line for line in division))


if __name__ == "__main__":
    unittest.main()
