import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from amargem import __version__, service, shell

ROOT = Path(__file__).resolve().parent.parent
EXTENSION = ROOT / "extension" / shell.UUID


class ExtensionTest(unittest.TestCase):
    def test_metadata_matches_the_application(self):
        metadata = json.loads((EXTENSION / "metadata.json").read_text())
        self.assertEqual(metadata["uuid"], shell.UUID)
        self.assertEqual(metadata["settings-schema"], shell.SCHEMA)
        self.assertEqual(metadata["version-name"], __version__)
        self.assertIn("51", metadata["shell-version"])

    @unittest.skipUnless(shutil.which("glib-compile-schemas"), "sem glib-compile-schemas")
    def test_schema_compiles(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                ["glib-compile-schemas", "--strict", f"--targetdir={directory}", EXTENSION / "schemas"],
                check=True, capture_output=True,
            )
            self.assertTrue((Path(directory) / "gschemas.compiled").exists())

    @unittest.skipUnless(shutil.which("gjs"), "sem gjs")
    def test_geometry_and_monitors(self):
        result = subprocess.run(
            ["gjs", "-m", ROOT / "tests" / "geometry_test.js", EXTENSION / "geometry.js"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "geometria ok"), result.stderr)

    @unittest.skipUnless(shutil.which("gjs"), "sem gjs")
    def test_every_module_has_valid_syntax(self):
        # Reflect.parse analisa o módulo sem executar os imports exclusivos do Shell.
        script = (
            "import GLib from 'gi://GLib'; import System from 'system';"
            "for (const path of System.programArgs) {"
            " const [, bytes] = GLib.file_get_contents(path);"
            " Reflect.parse(new TextDecoder().decode(bytes), {target: 'module', source: path}); }"
            "print('ok');"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write(script)
            file.flush()
            modules = sorted(EXTENSION.glob("*.js"))
            self.assertTrue(modules)
            result = subprocess.run(
                ["gjs", "-m", file.name, *modules], capture_output=True, text=True, timeout=30
            )
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "ok"), result.stderr)

    def test_no_note_leaves_the_desktop_layer(self):
        layer = (EXTENSION / "layer.js").read_text()
        self.assertEqual(re.findall(r"(\S+)\.(?:add|insert)_child\w*\(", layer),
                         ["global.window_group", "this._layer"])

    def test_pointing_at_a_color_does_not_move_the_others(self):
        style = (EXTENSION / "stylesheet.css").read_text()
        rules = re.findall(r"\.a-margem-swatch(?:[:.][^{]*)\{([^}]*)\}", style)
        self.assertEqual(len(rules), 2)
        for rule in rules:
            self.assertRegex(rule, r"^ border-color: [^;]+; $")

    def test_uses_only_methods_the_service_offers(self):
        offered = set(re.findall(r'(?:method|signal) name="(\w+)"', service.INTROSPECTION))
        used = set()
        for module in EXTENSION.glob("*.js"):
            used |= set(re.findall(r"(?:\.call|\.send|_ask|_send)\(\s*'(\w+)'", module.read_text()))
        self.assertLessEqual({"Quit", "UpdateNote", "OpenCentral", "TrashNote"}, used)
        self.assertLessEqual(used, offered)
