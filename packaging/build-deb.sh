#!/usr/bin/env bash
# Build a Debian package. No debhelper needed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="${VERSION:-0.5.1}"
ARCH="$(dpkg --print-architecture)"
PKG="lac-linux"
STAGE="$ROOT/build/deb/${PKG}"

rm -rf "$ROOT/build/deb"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/lib/${PKG}" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE/usr/share/doc/${PKG}"

cp -r src "$STAGE/usr/lib/${PKG}/src"
cp -r tools "$STAGE/usr/lib/${PKG}/tools"
find "$STAGE/usr/lib/${PKG}" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$STAGE/usr/lib/${PKG}" -name '*.pyc' -delete
cp packaging/lac-linux.sh "$STAGE/usr/bin/lac-linux"
cp packaging/lac-assets "$STAGE/usr/bin/lac-assets"
cp packaging/lac-keys "$STAGE/usr/bin/lac-keys"
cp packaging/lac-gamepad "$STAGE/usr/bin/lac-gamepad"

# The native loader is small; build it when a C compiler is present.
if make -C runtime -s >/dev/null 2>&1; then
  install -Dm755 runtime/lac-runtime "$STAGE/usr/bin/lac-runtime"
else
  echo "warning: lac-runtime was not built (needs gcc and zlib1g-dev)" >&2
fi
cp packaging/io.github.uzairdeveloper223.LacLinux.desktop "$STAGE/usr/share/applications/"
cp packaging/io.github.uzairdeveloper223.LacLinux.svg "$STAGE/usr/share/icons/hicolor/scalable/apps/"
for size in 48 128 256; do
  install -Dm644 "packaging/icons/io.github.uzairdeveloper223.LacLinux-${size}.png" \
    "$STAGE/usr/share/icons/hicolor/${size}x${size}/apps/io.github.uzairdeveloper223.LacLinux.png"
done
cp README.md LICENSE AUTHORS "$STAGE/usr/share/doc/${PKG}/"
chmod +x "$STAGE/usr/bin/lac-linux" "$STAGE/usr/bin/lac-assets" "$STAGE/usr/bin/lac-keys" \
  "$STAGE/usr/bin/lac-gamepad"

INSTALLED_SIZE="$(du -sk "$STAGE" | cut -f1)"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: ${PKG}
Version: ${VERSION}
Section: games
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_SIZE}
Maintainer: Uzair Mughal <contact@uzair.is-a.dev>
Homepage: https://github.com/uzairdeveloper223/LAC-Linux
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adwaita-1 (>= 1.4), zlib1g
Suggests: waydroid
Description: GTK client for Los Angeles Crimes on Linux
 A GTK4 and libadwaita app that keeps your Android games in a library,
 shows what each build contains, maps keyboard and mouse controls for
 on-foot, car and helicopter play, and keeps Android-shaped storage for
 saves and the OBB.
EOF

dpkg-deb --root-owner-group --build "$STAGE" "$ROOT/build/${PKG}_${VERSION}_${ARCH}.deb"
echo "Built $ROOT/build/${PKG}_${VERSION}_${ARCH}.deb"
