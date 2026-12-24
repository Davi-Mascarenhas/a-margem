#!/bin/sh
# Gera o pacote .deb sem instalar nada. Uso: scripts/build-deb.sh [pasta de saída]
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output=${1:-"$root/dist"}
uuid="a-margem@davi-mascarenhas"
id="io.github.bitdevy.amargem"
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$root/amargem/__init__.py")
# No Debian, só o "~" põe uma prévia (0.3.0-rc.1) antes da versão final.
debian=$(printf %s "$version" | sed "s,-,~,")
: "${SOURCE_DATE_EPOCH:=$(git -C "$root" log -1 --format=%ct 2>/dev/null || date +%s)}"
export SOURCE_DATE_EPOCH

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
chmod 755 "$stage"
share="$stage/usr/share"
mkdir -p "$output" "$stage/DEBIAN" "$stage/usr/bin" "$share/a-margem" "$share/applications" \
    "$share/metainfo" "$share/dbus-1/services" "$share/gnome-shell/extensions" \
    "$share/doc/a-margem" "$share/icons"

cp -r "$root/amargem" "$share/a-margem/"
find "$share/a-margem" -name __pycache__ -type d -prune -exec rm -rf {} +
sed '1s|.*|#!/usr/bin/python3|' "$root/bin/a-margem" > "$stage/usr/bin/a-margem"
cp -r "$root/extension/$uuid" "$share/gnome-shell/extensions/"
glib-compile-schemas --strict "$share/gnome-shell/extensions/$uuid/schemas"
cp -r "$root/data/icons/hicolor" "$share/icons/"
cp "$root/data/$id.desktop" "$share/applications/"
cp "$root/data/$id.metainfo.xml" "$share/metainfo/"
cp "$root"/data/*.service "$share/dbus-1/services/"
cp "$root/README.md" "$share/doc/a-margem/"
cp "$root/LICENSE" "$share/doc/a-margem/copyright"
gzip -9nc "$root/CHANGELOG.md" > "$share/doc/a-margem/changelog.gz"

cat > "$stage/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v py3compile >/dev/null; then
    py3compile -p a-margem /usr/share/a-margem
fi
EOF
cat > "$stage/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
if command -v py3clean >/dev/null; then
    py3clean -p a-margem
fi
EOF

find "$stage" -type d -exec chmod 755 {} +
find "$stage" -type f -exec chmod 644 {} +
chmod 755 "$stage/usr/bin/a-margem" "$stage/DEBIAN/postinst" "$stage/DEBIAN/prerm"

size=$(du -sk --exclude=DEBIAN "$stage" | cut -f1)
cat > "$stage/DEBIAN/control" <<EOF
Package: a-margem
Version: $debian
Section: utils
Priority: optional
Architecture: all
Maintainer: Davi Mascarenhas <Bit-Devy@users.noreply.github.com>
Installed-Size: $size
Depends: python3 (>= 3.12), python3-gi, gir1.2-gtk-4.0 (>= 4.16), gir1.2-adw-1 (>= 1.7), gir1.2-gdkpixbuf-2.0
Recommends: gnome-shell (>= 51~)
Homepage: https://github.com/Davi-Mascarenhas/a-margem
Description: Pequenas anotações sobre a área de trabalho do GNOME
 Notas de texto, tarefas, lembretes, imagens, links, código, contagem
 regressiva e Markdown, com aparência própria e persistência local.
 .
 Inclui a extensão que mantém as notas sobre o papel de parede. Ela só
 passa a funcionar depois de ativada pelo usuário.
EOF
(cd "$stage" && find usr -type f -print0 | sort -z | xargs -0 md5sum) > "$stage/DEBIAN/md5sums"
chmod 644 "$stage/DEBIAN/control" "$stage/DEBIAN/md5sums"

package="$output/a-margem_${version}_all.deb"
dpkg-deb --root-owner-group --build "$stage" "$package" >/dev/null
echo "$package"
