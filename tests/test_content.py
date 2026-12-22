import unittest
from datetime import datetime

import gi

gi.require_version("Pango", "1.0")
from gi.repository import Pango

from amargem import content, highlight, palette
from amargem.models import KINDS, Note, default_data, new_item, new_link

NOW = datetime(2026, 12, 22, 12, 0)


class ContentTest(unittest.TestCase):
    def test_every_kind_has_title_text_and_markdown(self):
        for kind in KINDS:
            note = Note(kind=kind, data=default_data(kind))
            self.assertTrue(content.display_title(note))
            self.assertIsInstance(content.plain_text(note), str)
            self.assertIsInstance(content.markdown_text(note), str)

    def test_checklist_and_links_as_text(self):
        note = Note(kind="checklist", data={"items": [new_item("um", True), new_item("dois")]})
        self.assertEqual(content.plain_text(note), "[x] um\n[ ] dois")
        self.assertIn("- [x] um", content.markdown_text(note))
        note = Note(kind="links", data={"links": [new_link("Site", "https://a.b/(c)")]})
        self.assertIn("[Site](<https://a.b/(c)>)", content.markdown_text(note))

    def test_code_fence_never_collides_with_content(self):
        note = Note(kind="code", body="```\nx\n```", data={"language": "python"})
        self.assertTrue(content.markdown_text(note).startswith("````python\n"))

    def test_search_ignores_case_and_accents(self):
        note = Note(title="Reunião", body="Amanhã às 9", tags=["Família"])
        self.assertTrue(content.matches(note, "reuniao FAMILIA"))
        self.assertFalse(content.matches(note, "reuniao praia"))

    def test_urls(self):
        self.assertEqual(content.normalize_url("exemplo.org/a"), "https://exemplo.org/a")
        self.assertEqual(content.normalize_url("localhost:8080/x"), "http://localhost:8080/x")
        self.assertEqual(content.normalize_url("a@b.c"), "mailto:a@b.c")
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "", "a b", "data:text/html,x"):
            with self.assertRaises(ValueError):
                content.normalize_url(bad)

    def test_countdown_units(self):
        note = Note(kind="countdown", data={"target": "2026-12-24T14:30"})
        self.assertEqual(
            content.countdown_parts(note, NOW), [(2, "dias"), (2, "horas"), (30, "minutos")]
        )
        note.data["show_days"] = False
        self.assertEqual(content.countdown_parts(note, NOW)[0], (50, "horas"))
        note.data["target"] = "2026-12-20T00:00"
        self.assertTrue(content.countdown_finished(note, NOW))
        self.assertEqual(content.countdown_parts(note, NOW)[0][0], 0)

    def test_dates(self):
        self.assertEqual(content.format_datetime(datetime(2026, 12, 23, 9, 5), NOW), "amanhã, 09:05")
        self.assertEqual(content.format_datetime(datetime(2027, 1, 3, 9, 5), NOW), "3 jan 2027, 09:05")


class MarkupTest(unittest.TestCase):
    def assert_valid(self, markup):
        ok, _attributes, text, _accelerator = Pango.parse_markup(markup, -1, "\0")
        self.assertTrue(ok)
        return text

    def test_markdown_is_valid_pango_and_escapes_html(self):
        source = (
            "# Oi & tchau\n**forte** e *leve* e ~~fora~~ `a<b`\n- item\n- [x] feito\n> citação\n"
            "---\n```\n<b>**cru**</b>\n```\n<script>alert(1)</script> 2 * 3 * 4 snake_case_nome"
        )
        text = self.assert_valid(content.markdown_markup(source, links=False))
        self.assertIn("forte e leve e fora a<b", text)
        self.assertIn("<b>**cru**</b>", text)
        self.assertIn("<script>alert(1)</script> 2 * 3 * 4 snake_case_nome", text)

    def test_unusual_markdown_never_breaks_the_markup(self):
        for source in ("***a** b*", "**a *b** c*", "[a](b", "[x](javascript:alert(1))", "`", "** **",
                       '[a](http://x/"onclick=)', "*_a*_", "&amp; <", "```\nsem fim"):
            with self.subTest(source=source):
                self.assert_valid(content.markdown_markup(source, links=False))

    def test_code_keeps_every_character(self):
        source = 'def f(x):\n\treturn "a<b" + str(12) # fim\n'
        text = self.assert_valid(highlight.markup(source, "auto", dark=False))
        self.assertEqual(text, source)
        tokens = {token for _start, _end, token in highlight.spans(source)}
        self.assertEqual(tokens, {"keyword", "string", "number", "comment"})

    def test_all_languages_compile_and_detect(self):
        for language in highlight.LANGUAGES:
            highlight.markup("select 1 from x -- 'a' <b> /* c */ #d\n", language, dark=True)
        self.assertEqual(highlight.detect("SELECT * FROM notas"), "sql")
        self.assertEqual(highlight.detect('{"a": 1}'), "json")
        self.assertEqual(highlight.detect("um texto qualquer"), "none")

    def test_token_colors_are_readable(self):
        for name, background in (("light", "#DCEBD5"), ("light", "#E7DFF5"), ("dark", "#29251F")):
            for color in highlight.COLORS[name].values():
                self.assertGreaterEqual(palette.contrast(color, background), 4.5, (color, background))
