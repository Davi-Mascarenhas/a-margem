import os
import shutil
import subprocess
import unittest
from pathlib import Path

from amargem import APP_ID, __version__
from amargem.shell import UUID
from base import ProfileTestCase

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("glib-compile-schemas"), "requer glib-compile-schemas")
class LocalInstallTest(ProfileTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "casa do usuário"
        self.data = self.home / ".local/share"
        self.program = self.home / ".local/bin/a-margem"
        self.environment = {
            key: value for key, value in os.environ.items() if not key.startswith("XDG_")
        } | {"HOME": str(self.home), "GSETTINGS_BACKEND": "memory"}
        self.personal = {
            self.data / "a-margem/notas.db": b"notas",
            self.home / ".config/a-margem/config.json": b"{}",
        }
        for path, content in self.personal.items():
            path.parent.mkdir(parents=True)
            path.write_bytes(content)

    def run_script(self, *arguments):
        return subprocess.run(
            [ROOT / "scripts/install-local.sh", *arguments],
            env=self.environment, capture_output=True, text=True,
        )

    def test_installs_updates_and_removes_without_touching_notes(self):
        for _ in range(2):
            result = self.run_script()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ative a extensão", result.stdout)
        library = self.home / ".local/lib/a-margem"
        self.assertEqual([path.name for path in library.iterdir()], ["amargem"])

        version = subprocess.run(
            [self.program, "--version"], env=self.environment, cwd=self.root,
            capture_output=True, text=True,
        )
        self.assertIn(__version__, version.stdout, version.stderr)

        entry = (self.data / f"applications/{APP_ID}.desktop").read_text("utf-8")
        commands = [line for line in entry.splitlines() if line.startswith("Exec=")]
        self.assertEqual(
            commands,
            [f'Exec="{self.program}" {option}' for option in ("%F", "--new", "--toggle")],
        )
        services = list((self.data / "dbus-1/services").iterdir())
        self.assertEqual(len(services), 2)
        for service in services:
            self.assertIn(f'Exec="{self.program}" --background', service.read_text("utf-8"))
        self.assertTrue((self.data / f"icons/hicolor/scalable/apps/{APP_ID}.svg").is_file())
        self.assertTrue((self.data / f"gnome-shell/extensions/{UUID}/metadata.json").is_file())

        command = subprocess.run(
            ["/usr/bin/python3", "-c", "from amargem import autostart; print(autostart.command())"],
            env=self.environment | {"PYTHONPATH": str(library)}, cwd=self.root,
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertIn(command, ("/usr/bin/a-margem", f'"{self.program}"'))

        result = self.run_script("--uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        for path, content in self.personal.items():
            self.assertEqual(path.read_bytes(), content)
        left = {
            path for path in self.home.rglob("*")
            if path.is_file() and ".cache" not in path.parts and path.suffix != ".cache"
        }
        self.assertEqual(left, set(self.personal))

    def test_keeps_another_program_with_the_same_name(self):
        self.program.parent.mkdir(parents=True)
        self.program.write_text("#!/bin/sh\n")
        for arguments in ((), ("--uninstall",)):
            self.assertEqual(self.run_script(*arguments).returncode, 1)
        self.assertEqual(self.program.read_text(), "#!/bin/sh\n")
        self.assertFalse((self.home / ".local/lib").exists())


if __name__ == "__main__":
    unittest.main()
