#!/bin/sh
# Instala a extensão do GNOME Shell somente para o usuário atual.
set -eu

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
if gnome-extensions enable "$uuid" 2>/dev/null; then
    echo "Extensão ativada. Se for uma atualização, entre novamente na sessão."
else
    echo "Saia da sessão, entre de novo e execute: gnome-extensions enable $uuid"
fi
