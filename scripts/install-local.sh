#!/bin/sh
# Instala o À Margem somente para o usuário atual, sem sudo.
# Uso: scripts/install-local.sh [--uninstall]
# Notas (~/.local/share/a-margem) e configurações (~/.config/a-margem) nunca são tocadas.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
id="io.github.bitdevy.amargem"
uuid="a-margem@davi-mascarenhas"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
library="$HOME/.local/lib/a-margem"
program="$HOME/.local/bin/a-margem"

refresh() {
    if command -v update-desktop-database >/dev/null && [ -d "$data/applications" ]; then
        update-desktop-database "$data/applications" || true
    fi
    if command -v gtk-update-icon-cache >/dev/null && [ -d "$data/icons/hicolor" ]; then
        gtk-update-icon-cache -qft "$data/icons/hicolor" || true
    fi
    # O barramento só percebe sozinho as pastas que já existiam no início da sessão.
    if command -v gdbus >/dev/null; then
        gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
            --method org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
    fi
}

uninstall() {
    gnome-extensions disable "$uuid" 2>/dev/null || true
    rm -rf "$library/amargem" "$data/gnome-shell/extensions/$uuid"
    rmdir "$library" 2>/dev/null || true
    rm -f "$program" "$data/applications/$id.desktop" "$data/metainfo/$id.metainfo.xml"
    (cd "$root/data" && find icons -type f) | while IFS= read -r file; do
        rm -f "$data/$file"
    done
    for service in "$root"/data/*.service; do
        rm -f "$data/dbus-1/services/$(basename -- "$service")"
    done
    # O início automático só sai se apontar para o executável removido.
    if grep -qsF "$program" "$config/autostart/$id.desktop"; then
        rm -f "$config/autostart/$id.desktop"
    fi
    refresh
    echo "À Margem removido. Suas notas e configurações foram mantidas."
}

if [ -e "$program" ] && ! grep -qs amargem "$program"; then
    echo "Já existe outro programa em $program. Nada foi alterado." >&2
    exit 1
fi

case "${1:-}" in
    "") ;;
    --uninstall) uninstall; exit 0 ;;
    *) echo "Uso: scripts/install-local.sh [--uninstall]" >&2; exit 2 ;;
esac

mkdir -p "$library" "$(dirname -- "$program")" "$data/applications" "$data/dbus-1/services" \
    "$data/icons" "$data/metainfo"

staging=$(mktemp -d "$library/.amargem.XXXXXX")
trap 'rm -rf "$staging"' EXIT
cp -r "$root/amargem/." "$staging/"
find "$staging" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 755 "$staging"
rm -rf "$library/amargem"
mv "$staging" "$library/amargem"

# O Python do sistema é o que tem o PyGObject, mesmo com outro à frente no PATH.
sed '1s|.*|#!/usr/bin/python3|' "$root/bin/a-margem" > "$program.new"
chmod 755 "$program.new"
mv "$program.new" "$program"

# Caminho absoluto: a sessão gráfica pode não ter ~/.local/bin no PATH.
escaped=$(printf '%s' "$program" | sed 's/[\\&|]/\\&/g')
sed "s|^Exec=a-margem|Exec=\"$escaped\"|" "$root/data/$id.desktop" > "$data/applications/$id.desktop"
for service in "$root"/data/*.service; do
    sed "s|^Exec=/usr/bin/a-margem|Exec=\"$escaped\"|" "$service" \
        > "$data/dbus-1/services/$(basename -- "$service")"
done
cp -r "$root/data/icons/hicolor" "$data/icons/"
cp "$root/data/$id.metainfo.xml" "$data/metainfo/"
refresh

# Como no pacote, quem ativa a extensão é o usuário, na apresentação ou nas configurações.
"$root/scripts/install-extension.sh" --no-enable
echo "À Margem instalado em $program"
echo "Abra o aplicativo e ative a extensão para fixar as notas sobre o papel de parede."
