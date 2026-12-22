"""Base dos testes: cada caso usa um perfil XDG próprio e descartável."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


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
            "XDG_DATA_DIRS": str(self.root / "sistema"),
            "PATH": str(self.root / "bin"),
        }
        patcher = mock.patch.dict(os.environ, environment)
        patcher.start()
        self.addCleanup(patcher.stop)
