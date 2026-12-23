import json
import re
import unittest
from pathlib import Path
from xml.etree import ElementTree

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

from amargem import APP_ID, __version__
from amargem.shell import UUID

ROOT = Path(__file__).resolve().parent.parent
ICONS = [icon for folder in ("amargem", "data", "extension") for icon in (ROOT / folder).rglob("*.svg")]


def read(name):
    return (ROOT / name).read_text("utf-8")


def margins(icon, size=512):
    """Espaço vazio em volta do desenho, em fração do lado: (esquerda, direita, topo, base)."""
    image = GdkPixbuf.Pixbuf.new_from_file_at_size(str(icon), size, size)
    pixels, stride, channels = image.get_pixels(), image.get_rowstride(), image.get_n_channels()
    rows = [pixels[y * stride + 3:y * stride + size * channels:channels] for y in range(size)]
    filled = [y for y, row in enumerate(rows) if max(row) > 20]
    columns = [x for x in range(size) if max(row[x] for row in rows) > 20]
    return tuple(value / size for value in (
        columns[0], size - 1 - columns[-1], filled[0], size - 1 - filled[-1]))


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

    def test_icons_scale_and_are_centered(self):
        self.assertTrue(ICONS)
        for icon in ICONS:
            with self.subTest(icon=icon.name):
                root = ElementTree.parse(icon).getroot()
                self.assertEqual(root.get("viewBox"), f"0 0 {root.get('width')} {root.get('height')}")
                left, right, top, bottom = margins(icon)
                self.assertAlmostEqual(left, right, delta=0.04)
                self.assertAlmostEqual(top, bottom, delta=0.04)

    def test_extension_and_application_share_the_symbol(self):
        self.assertEqual(read(f"extension/{UUID}/icons/a-margem-symbolic.svg"),
                         read(f"data/icons/hicolor/symbolic/apps/{APP_ID}-symbolic.svg"))

    def test_local_links_exist(self):
        for document in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]:
            for target in re.findall(r"\]\((?!https?:)([^)#]+)", document.read_text("utf-8")):
                with self.subTest(document=document.name, target=target):
                    self.assertTrue((document.parent / target).exists())


if __name__ == "__main__":
    unittest.main()
