"""Ponto único de tradução. As mensagens de origem estão em português brasileiro."""

import gettext
from pathlib import Path

DOMAIN = "a-margem"


def _translation() -> gettext.NullTranslations:
    bundled = Path(__file__).resolve().parent / "locale"
    for directory in (bundled if bundled.is_dir() else None, None):
        try:
            return gettext.translation(DOMAIN, directory)
        except OSError:
            continue
    return gettext.NullTranslations()


_catalog = _translation()
_ = _catalog.gettext
ngettext = _catalog.ngettext
