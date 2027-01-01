import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build_sources


class HtmlConvertTests(unittest.TestCase):
    def _heads(self, html):
        conv = build_sources._HtmlToMarkdownish()
        conv.feed(html)
        conv.close()
        return [h for h, _, _ in build_sources.split_sections(conv.text()) if h]

    def test_unbalanced_nav_does_not_swallow_the_page(self):
        html = (
            "<html><body><nav><nav>menu</nav>"
            "<h2>Defer</h2><p>Runs later.</p>"
            "<h2>Go</h2><p>Starts a goroutine.</p>"
            "</body></html>"
        )
        self.assertEqual(self._heads(html), ["Defer", "Go"])

    def test_script_and_style_contents_are_ignored(self):
        html = (
            "<html><head><style>h2 { color: red }</style>"
            "<script>var tag = '<h2>fake</h2>';</script></head>"
            "<body><h2>Real</h2><p>text</p></body></html>"
        )
        self.assertEqual(self._heads(html), ["Real"])


if __name__ == "__main__":
    unittest.main()
