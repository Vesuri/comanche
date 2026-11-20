#!/bin/bash
# Copied from X-Wing tools/build_dosbox_x.sh at 7d52e3c (itself from Secret Weapons of the Luftwaffe).
# Build the scripted DOSBox-X reference emulator. The tree lives in $COM_DOSBOX_X_SRC (default
# ~/.local/src/comanche-dosbox-x: autoconf fails under the repo's path with a space) at the
# pinned tag; tools/patches/ORDER applies on a clean checkout. The binary is
# $COM_DOSBOX_X_SRC/src/dosbox-x, linked from the ignored tools/vendor/dosbox-x.
set -eu
TAG=dosbox-x-v2026.08.31
COMMIT=4f19017c5f565dc40d01fede0f1382892e7243d7
REPO=$(cd "$(dirname "$0")/.." && pwd)
SRC=${COM_DOSBOX_X_SRC:-$HOME/.local/src/comanche-dosbox-x}

if [ ! -d "$SRC/.git" ]; then
	git clone --branch "$TAG" --depth 1 https://github.com/joncampbell123/dosbox-x.git "$SRC"
fi
cd "$SRC"
if [ "$(git rev-parse HEAD)" != "$COMMIT" ]; then
	echo "BUILD / DOSBOX-X HEAD IS NOT $TAG ($COMMIT)" >&2
	exit 1
fi
if [ "${1:-}" = "--reset" ]; then
	git reset -q --hard "$COMMIT"
	git clean -fdxq
fi
if git diff --quiet HEAD -- . ':!*.in' && [ ! -e src/misc/com_trace.cpp ]; then
	while read -r patch; do
		git apply "$REPO/tools/patches/$patch"
	done < "$REPO/tools/patches/ORDER"
fi
[ -f configure ] || ./autogen.sh
[ -f Makefile ] || ./configure --enable-sdl2 --disable-sdl2test --disable-sdl --disable-sdltest \
	--prefix="$SRC/local"
# at most half the cores, at nice 10 (AGENTS.md)
NCPU=$(sysctl -n hw.ncpu 2>/dev/null || nproc)
nice -n 10 make -j"${JOBS:-$(( (NCPU + 1) / 2 ))}"
mkdir -p "$REPO/tools/vendor"
ln -sfn "$SRC" "$REPO/tools/vendor/dosbox-x"
echo "BUILD PASS: $SRC/src/dosbox-x"
