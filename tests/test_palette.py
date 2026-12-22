import unittest

from amargem import palette


class PaletteTest(unittest.TestCase):
    def test_every_color_and_style_is_readable(self):
        colors = [color for color, _ in palette.COLORS] + ["#808080", "#FF0000", "#777", "#0044CC"]
        for color in colors:
            color = palette.normalize_color(color)
            for style in ("paper", "glass", "terminal"):
                with self.subTest(color=color, style=style):
                    look = palette.appearance(color, style, 1.0)
                    self.assertGreaterEqual(palette.contrast(look["ink"], look["background"]), 4.5)
                    self.assertGreaterEqual(
                        palette.contrast(look["secondary"], look["background"]), 4.5
                    )

    def test_contrast_reference_values(self):
        self.assertAlmostEqual(palette.contrast("#000000", "#FFFFFF"), 21.0)
        self.assertAlmostEqual(palette.contrast("#777777", "#FFFFFF"), 4.48, places=2)

    def test_free_style_is_transparent_with_contrast_options(self):
        self.assertIn("0.00", palette.appearance("#FFF0B8", "free", 1)["background_css"])
        dark = palette.appearance("#FFF0B8", "free", 1, {"free_ink": "dark"})
        self.assertEqual(dark["ink"], palette.INK)
        backed = palette.appearance("#FFF0B8", "free", 1, {"free_backing": True})
        self.assertIn("0.55", backed["background_css"])

    def test_unreadable_terminal_color_is_replaced(self):
        look = palette.appearance("#27292D", "terminal", 1, {"terminal_color": "#27292D"})
        self.assertGreaterEqual(palette.contrast(look["ink"], look["background"]), 4.5)

    def test_normalizes_and_rejects(self):
        self.assertEqual(palette.normalize_color(" #abc "), "#AABBCC")
        for value in ("abc", "#12", "red;} * {", None):
            with self.assertRaises(ValueError):
                palette.normalize_color(value)
