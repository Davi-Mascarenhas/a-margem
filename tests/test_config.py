import json

from amargem import paths
from amargem.config import DEFAULTS, Config

from base import ProfileTestCase


class ConfigTest(ProfileTestCase):
    def test_persists_and_notifies_only_real_changes(self):
        config, seen = Config(), []
        disconnect = config.connect(seen.append)
        config["theme"] = "dark"
        config["theme"] = "dark"
        self.assertEqual(seen, ["theme"])
        disconnect()
        config["layout"] = "list"
        self.assertEqual(seen, ["theme"])
        self.assertEqual(Config()["theme"], "dark")

    def test_invalid_file_falls_back_to_defaults(self):
        paths.config_path().write_text("{quebrado")
        self.assertEqual(Config().values, DEFAULTS)

    def test_ignores_unknown_and_invalid_stored_values(self):
        paths.config_path().write_text(
            json.dumps({"theme": "neon", "blur": "sim", "grid_size": 9999, "antigo": 1})
        )
        config = Config()
        self.assertEqual((config["theme"], config["blur"], config["grid_size"]), ("system", True, 80))
        self.assertNotIn("antigo", config.values)

    def test_rejects_invalid_updates_entirely(self):
        config = Config()
        with self.assertRaises(ValueError):
            config.update({"theme": "dark", "default_color": "azul"})
        self.assertEqual(config["theme"], "system")
