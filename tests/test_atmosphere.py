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
            # No mural, os dois brilhos podem se encontrar atrás do texto.
            for ground in (look.bg, look.mural):
                lit = palette.mix(ground, look.accent, look.glow)
                pairs.append((look.muted, palette.mix(lit, look.accent, look.glow)))
            pairs += [(look.accent_text, look.accent), (look.accent_ink, look.accent_soft),
                      (look.accent_ink, look.bg), (look.danger, look.bg)]
            for ink, ground in pairs:
                with self.subTest(atmosphere=look.name, ink=ink, ground=ground):
                    self.assertGreaterEqual(palette.contrast(ink, ground), 4.5)

    def test_notes_in_the_atmosphere_follow_it(self):
        note = self.notebook.create(body="nova")
        self.assertEqual(note.style, "atmosphere")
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

    def test_factory_look_moves_to_the_atmosphere(self):
        config = self.upgraded(theme="dark", default_style="paper", default_color="#FFF0B8",
                               rotate_colors=False, entrelinhas_suggested=True)
        self.assertEqual((config["theme"], config["default_style"]), ("dark", "atmosphere"))
        self.assertFalse(config["sync_offered"])

    def test_own_choices_are_kept(self):
        for choice in ({"default_style": "glass"}, {"default_color": "#DCEBD5"},
                       {"rotate_colors": True, "default_style": "paper"}):
            with self.subTest(choice=choice):
                config = self.upgraded(**choice)
                self.assertEqual(config["default_style"], choice.get("default_style", "paper"))

    def test_paper_chosen_after_the_upgrade_stays(self):
        config = self.upgraded(default_style="paper", default_color="#FFF0B8")
        config["default_style"] = "paper"
        self.assertEqual(Config()["default_style"], "paper")
