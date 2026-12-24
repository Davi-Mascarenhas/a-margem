import json

from amargem import atmosphere, palette, paths
from amargem.config import Config

from test_notebook import NotebookTestCase


class AtmosphereTest(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(atmosphere.set_current, "light")

    def test_every_text_is_readable_in_the_six_atmospheres(self):
        self.assertEqual(list(atmosphere.ATMOSPHERES),
                         ["light", "dark", "sepia", "carmine", "pride", "tide"])
        for look in atmosphere.ATMOSPHERES.values():
            pairs = [(look.text, ground) for ground in
                     (look.bg, look.surface, look.sidebar, look.hover, look.accent_soft)]
            pairs += [(look.muted, ground) for ground in
                      (look.bg, look.surface, look.sidebar, look.hover)]
            pairs += [(look.accent_text, look.accent), (look.accent_ink, look.accent_soft),
                      (look.accent_ink, look.bg), (look.danger, look.bg)]
            for ink, ground in pairs:
                with self.subTest(atmosphere=look.name, ink=ink, ground=ground):
                    self.assertGreaterEqual(palette.contrast(ink, ground), 4.5)

    def test_notes_in_the_atmosphere_follow_it(self):
        note = self.notebook.create(body="nova", style="atmosphere")
        for look in atmosphere.ATMOSPHERES.values():
            atmosphere.set_current(look.name)
            result = palette.appearance(note.color, note.style, 1.0)
            self.assertEqual((result["background"], result["ink"]), (look.surface, look.text))
        paper = palette.appearance("#FFF0B8", "paper", 1.0)
        atmosphere.set_current("light")
        self.assertEqual(paper, palette.appearance("#FFF0B8", "paper", 1.0))

    def test_system_theme_resolves_to_light_or_dark(self):
        self.assertEqual(atmosphere.resolve("system", True), "dark")
        self.assertEqual(atmosphere.resolve("system", False), "light")
        self.assertEqual(atmosphere.resolve("tide", True), "tide")


class UpgradeTest(NotebookTestCase):
    """Configurações da 0.1.2, que não tinham `settings_version`."""

    def upgraded(self, **stored):
        paths.config_path().write_text(json.dumps(stored), "utf-8")
        return Config()

    def test_factory_look_is_paper_and_old_keys_are_dropped(self):
        config = self.upgraded(theme="dark", rotate_colors=False, entrelinhas_suggested=True)
        self.assertEqual((config["theme"], config["default_style"]), ("dark", "paper"))
        self.assertTrue(config["vary_colors"])
        self.assertFalse(config["sync_offered"])
        self.assertNotIn("rotate_colors", config.values)

    def test_own_choices_are_kept(self):
        for choice in ({"default_style": "glass"}, {"default_style": "atmosphere"},
                       {"default_color": "#DCEBD5"}, {"vary_colors": False}):
            with self.subTest(choice=choice):
                config = self.upgraded(**choice)
                self.assertEqual({name: config[name] for name in choice}, choice)
