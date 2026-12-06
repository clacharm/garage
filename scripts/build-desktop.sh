#!/usr/bin/env bash
# build-desktop.sh — builds the desktop app (Tauri 2 window + Python server as a PyInstaller sidecar).
#   0. version of pyproject.toml copied into the package, Tauri, Cargo and npm files (scripts/sync_version.py)
#   1. server -> one executable (PyInstaller) copied to desktop/src-tauri/binaries/
#   2. tauri build -> desktop/src-tauri/target/release/bundle/ (.app and .dmg on macOS; AppImage/deb/rpm on Linux)
#   3. the packages are copied to dist/<version>/ (one folder per version, see CHANGELOG.md)
# Build on each system you target (Tauri does not cross-compile to macOS). Needs Rust, Node >= 20, uv.
# Options: --skip-sidecar (reuse the existing executable), --debug.
set -euo pipefail
REPO="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKIP_SIDECAR=0 TAURI_ARGS=()
for a in "$@"; do
    case "$a" in
        --skip-sidecar) SKIP_SIDECAR=1 ;;
        --debug) TAURI_ARGS+=(--debug) ;;
        *) echo "option inconnue : $a" >&2; exit 2 ;;
    esac
done
cd "$REPO"
echo "== 0/2 version"
uv run python scripts/sync_version.py
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
grep -q "^## \[$VERSION\]" CHANGELOG.md || { echo "CHANGELOG.md n'a pas de section [$VERSION]" >&2; exit 1; }
TRIPLE="$(rustc -vV | sed -n 's/^host: //p')"
BIN_DIR="$REPO/desktop/src-tauri/binaries"
mkdir -p "$BIN_DIR"
if [[ $SKIP_SIDECAR -eq 0 ]]; then
    echo "== 1/2 sidecar PyInstaller ($TRIPLE)"
    uv run pyinstaller --noconfirm --clean --distpath desktop/sidecar/dist --workpath desktop/sidecar/build \
        desktop/sidecar/garage-server.spec
    cp desktop/sidecar/dist/garage-server "$BIN_DIR/garage-server-$TRIPLE"
    chmod +x "$BIN_DIR/garage-server-$TRIPLE"
fi
[[ -x "$BIN_DIR/garage-server-$TRIPLE" ]] || { echo "sidecar absent : $BIN_DIR/garage-server-$TRIPLE" >&2; exit 1; }
echo "== 2/2 tauri build ($VERSION)"
cd "$REPO/desktop"
[[ -d node_modules ]] || npm install
npx tauri build ${TAURI_ARGS[@]+"${TAURI_ARGS[@]}"}
OUT="$REPO/dist/$VERSION"
mkdir -p "$OUT"
find src-tauri/target/*/bundle -maxdepth 2 \( -name "*_${VERSION}_*" -o -name "*-${VERSION}-*" -o -name '*.app' \) \
    \( -name '*.AppImage' -o -name '*.deb' -o -name '*.rpm' -o -name '*.dmg' -o -name '*.app' \) -exec cp -R {} "$OUT/" \;
echo "== paquets de la version $VERSION :"
ls -1 "$OUT" | sed 's/^/  dist\/'"$VERSION"'\//'
