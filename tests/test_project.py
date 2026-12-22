import json
import re
import unittest
from pathlib import Path

from amargem import APP_ID, __version__
from amargem.shell import UUID

ROOT = Path(__file__).resolve().parent.parent


def read(name):
    return (ROOT / name).read_text("utf-8")


class ProjectTest(unittest.TestCase):
    def test_guides_are_identical(self):
        self.assertEqual(read("AGENTS.md"), read("GEMINI.md"))

    def test_version_is_the_same_everywhere(self):
        metadata = json.loads(read(f"extension/{UUID}/metadata.json"))
        self.assertEqual(metadata["version-name"], __version__)
        self.assertIn(f"## {__version__} ", read("CHANGELOG.md"))
        self.assertIn(f'version="{__version__}"', read(f"data/{APP_ID}.metainfo.xml"))
        self.assertIn(f"a-margem_{__version__}_all.deb", read("README.md"))

    def test_desktop_files_use_the_application_id(self):
        desktop = read(f"data/{APP_ID}.desktop")
        for name in ("Icon", "StartupWMClass"):
            self.assertIn(f"\n{name}={APP_ID}\n", desktop)
        for service in (ROOT / "data").glob("*.service"):
            self.assertIn(f"Name={service.stem}\n", service.read_text("utf-8"))

    def test_local_links_exist(self):
        for document in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]:
            for target in re.findall(r"\]\((?!https?:)([^)#]+)", document.read_text("utf-8")):
                with self.subTest(document=document.name, target=target):
                    self.assertTrue((document.parent / target).exists())


if __name__ == "__main__":
    unittest.main()
