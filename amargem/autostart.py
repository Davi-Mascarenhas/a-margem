"""Início com o sistema pelo mecanismo padrão do XDG."""

import shutil
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, paths

PACKAGED = Path("/usr/bin/a-margem")


def command() -> str:
    if PACKAGED.is_file():
        return str(PACKAGED)
    local = Path(__file__).resolve().parent.parent / "bin" / "a-margem"
    found = local if local.is_file() else shutil.which("a-margem")
    if found:
        return _quote(str(found))
    return f"{_quote(sys.executable)} -m amargem"


def _quote(value: str) -> str:
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    return '"' + value.replace("%", "%%") + '"'


def is_enabled() -> bool:
    return paths.autostart_path().is_file()


def set_enabled(enabled: bool) -> None:
    path = paths.autostart_path()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[Desktop Entry]\nType=Application\n"
        f"Name={APP_NAME}\nExec={command()} --background\nIcon={APP_ID}\n"
        "Terminal=false\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n",
        "utf-8",
    )
