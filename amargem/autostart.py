"""Início com o sistema pelo mecanismo padrão do XDG."""

import shutil
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, paths

PACKAGED = Path("/usr/bin/a-margem")


def command() -> str:
    if PACKAGED.is_file():
        return str(PACKAGED)
    parents = Path(__file__).resolve().parents
    # Repositório ou instalação local, em que o código fica em ~/.local/lib/a-margem.
    for prefix in (parents[1], parents[3]):
        if (prefix / "bin" / "a-margem").is_file():
            return _quote(str(prefix / "bin" / "a-margem"))
    if found := shutil.which("a-margem"):
        return _quote(found)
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
