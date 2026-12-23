"""Base dos testes: cada caso usa um perfil XDG próprio e descartável."""

import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

# Antes de carregar o GTK: nada deve alcançar o barramento da sessão nem uma instância em uso.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
os.environ["GSETTINGS_BACKEND"] = "memory"


class ProfileTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="a-margem-teste-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        environment = {
            "HOME": str(self.root),
            "XDG_DATA_HOME": str(self.root / "data"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "XDG_DATA_DIRS": f"{self.root / 'sistema'}:/usr/share",
            "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
        }
        patcher = mock.patch.dict(os.environ, environment)
        patcher.start()
        self.addCleanup(patcher.stop)


def without_system_extension(test: unittest.TestCase) -> None:
    """Uma instalação real em /usr/share não pode influenciar os testes."""
    from amargem import paths

    patcher = mock.patch.object(paths, "data_dirs", lambda: [paths.data_home()])
    patcher.start()
    test.addCleanup(patcher.stop)


def _png(width: int, height: int) -> bytes:
    def chunk(name: bytes, content: bytes) -> bytes:
        return struct.pack(">I", len(content)) + name + content + struct.pack(
            ">I", zlib.crc32(name + content)
        )

    rows = (b"\0" + b"\x60\x76\x53" * width) * height
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(
        b"IDAT", zlib.compress(rows)
    ) + chunk(b"IEND", b"")


PNG = _png(4, 2)
