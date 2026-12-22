#!/bin/sh
# Instala a extensão do GNOME Shell somente para o usuário atual.
# Uso: scripts/install-extension.sh [--no-enable]
set -eu

case "${1:-}" in
    ""|--no-enable) ;;
    *) echo "Uso: scripts/install-extension.sh [--no-enable]" >&2; exit 2 ;;
esac

uuid="a-margem@davi-mascarenhas"
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
source="$root/extension/$uuid"
target="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$uuid"

if ! command -v glib-compile-schemas >/dev/null; then
    echo "Instale o pacote libglib2.0-bin para preparar a extensão." >&2
    exit 1
fi

mkdir -p "$(dirname -- "$target")"
staging=$(mktemp -d "$(dirname -- "$target")/.a-margem.XXXXXX")
trap 'rm -rf "$staging"' EXIT
cp -r "$source/." "$staging/"
chmod 755 "$staging"
glib-compile-schemas --strict "$staging/schemas"
rm -rf "$target"
mv "$staging" "$target"

echo "Extensão instalada em $target"
if [ "${1:-}" = --no-enable ]; then
    exit 0
fi
if gnome-extensions enable "$uuid" 2>/dev/null; then
    echo "Extensão ativada. Se for uma atualização, entre novamente na sessão."
elif PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root" /usr/bin/python3 -c \
    'from amargem import shell; shell.enable_on_login()' 2>/dev/null; then
    # No Wayland, o Shell só enxerga uma extensão nova na próxima sessão.
    echo "Extensão ativada para a próxima sessão. Saia da sessão e entre de novo para concluir."
else
    echo "Saia da sessão, entre de novo e ative a extensão nas configurações do À Margem."
fi
