import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain_block import cli
from explain_block.cli import docs_links
from explain_block.render import render_docs

ROOT = Path(__file__).resolve().parents[1]
DOCS = json.loads((ROOT / "docs.json").read_text(encoding="utf-8"))
GLOSSARY = json.loads((ROOT / "glossary.json").read_text(encoding="utf-8"))


class DocsFileTests(unittest.TestCase):
    def test_urls_are_official_docs_and_keys_exist_in_glossary(self):
        hosts = {
            "rust": ("https://doc.rust-lang.org/",),
            "go": ("https://go.dev/", "https://pkg.go.dev/"),
            "python": ("https://docs.python.org/3/",),
            "javascript": ("https://developer.mozilla.org/",),
            "typescript": ("https://www.typescriptlang.org/docs/handbook/",),
        }
        for lang, table in DOCS.items():
            self.assertIn(lang, hosts, f"no allowed host configured for {lang}")
            for key, url in table.items():
                self.assertIn(key, GLOSSARY.get(lang, {}), f"{lang}:{key} is not a glossary key")
                self.assertTrue(
                    url.startswith(hosts[lang]), f"{lang}:{key} -> {url}"
                )

    def test_every_url_is_https(self):
        for lang, table in DOCS.items():
            for key, url in table.items():
                self.assertTrue(url.startswith("https://"), f"{lang}:{key} -> {url}")


class DocsLinksTests(unittest.TestCase):
    def test_only_known_keys_are_linked_in_order(self):
        links = docs_links("rust", ["Drop", "not-a-key", "?"])
        self.assertEqual([k for k, _ in links], ["Drop", "?"])
        self.assertTrue(links[0][1].startswith("https://doc.rust-lang.org/"))

    def test_limit_is_respected(self):
        keys = list(DOCS["rust"])
        self.assertEqual(len(docs_links("rust", keys, limit=3)), 3)

    def test_unknown_language_has_no_links(self):
        self.assertEqual(docs_links("cobol", list(DOCS["rust"])), [])

    def test_typescript_family_merges_javascript_and_typescript_links(self):
        for lang in ("typescript", "typescriptreact"):
            links = docs_links(lang, ["??", "interface "])
            self.assertEqual([k for k, _ in links], ["??", "interface "])
        jsx = docs_links("javascriptreact", ["??", "interface "])
        self.assertEqual([k for k, _ in jsx], ["??"])

    def test_missing_docs_file_degrades_to_empty(self):
        original = cli.DOCS_PATH
        cli.DOCS_PATH = Path("/nonexistent/docs.json")
        try:
            self.assertEqual(docs_links("rust", list(DOCS["rust"])), [])
        finally:
            cli.DOCS_PATH = original

    def test_non_https_urls_are_ignored(self):
        original = cli.DOCS_PATH
        tmp = Path("/tmp/explain-block-docs-test.json")
        tmp.write_text(json.dumps({"rust": {"?": "http://insecure.example", "Drop": "https://ok.example"}}), encoding="utf-8")
        cli.DOCS_PATH = tmp
        try:
            links = docs_links("rust", ["?", "Drop"])
        finally:
            cli.DOCS_PATH = original
            tmp.unlink(missing_ok=True)
        self.assertEqual([k for k, _ in links], ["Drop"])


class RenderDocsTests(unittest.TestCase):
    def setUp(self):
        os.environ["NO_COLOR"] = "1"

    def tearDown(self):
        os.environ.pop("NO_COLOR", None)

    def test_heading_and_lines(self):
        out = render_docs([("?", "https://doc.rust-lang.org/reference/expressions/operator-expr.html")], width=78)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Docs:")
        self.assertNotIn("\x1b", out)
        self.assertIn("?", lines[1])
        self.assertIn("https://doc.rust-lang.org/", out)

    def test_long_url_is_not_broken(self):
        url = "https://doc.rust-lang.org/" + "x" * 100
        out = render_docs([("key", url)], width=50)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Docs:")
        self.assertEqual(lines[1], "  key")
        self.assertEqual(lines[2], "    " + url)
        # no dangling em-dash on a wrapped entry
        self.assertFalse(any(ln.rstrip().endswith("—") for ln in lines), lines)

    def test_short_entry_stays_on_one_line(self):
        out = render_docs([("Option", "https://doc.rust-lang.org/std/option/")], width=100)
        self.assertEqual(out.splitlines()[1], "  Option — https://doc.rust-lang.org/std/option/")

    def test_empty_returns_empty(self):
        self.assertEqual(render_docs([]), "")

    def test_key_trailing_space_is_not_shown(self):
        out = render_docs([("if let ", "https://doc.rust-lang.org/")], width=100)
        self.assertIn("  if let —", out)
        self.assertNotIn("if let  —", out)


if __name__ == "__main__":
    unittest.main()
