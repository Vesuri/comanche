#!/bin/bash
# Extract the three DOS floppy images from the user's archive into tmp/dos/disks and verify
# them against manifest/dos-disks.sha256. A differing tree already there moves to .replaced/.
set -eu
cd "$(dirname "$0")/.."
archive=tmp/originals/002713_comanche.7z
dest=tmp/dos/disks
manifest=manifest/dos-disks.sha256

shasum -a 256 -c --quiet manifest/originals.sha256

if [ -d "$dest" ] && (cd "$dest" && shasum -a 256 -c --quiet "../../../$manifest") 2>/dev/null; then
  echo "DISKS PASS (already extracted)"
  exit 0
fi

new=$(mktemp -d tmp/dos/disks.XXXXXX)
7zz e -y -o"$new" "$archive" '*/disk?.img' >/dev/null
(cd "$new" && shasum -a 256 -c --quiet "../../../$manifest")
chmod a-w "$new"/*.img

if [ -e "$dest" ]; then
  mkdir -p .replaced
  mv "$dest" ".replaced/disks.$(date +%Y%m%d%H%M%S)"
  echo "moved the previous $dest to .replaced/"
fi
mv "$new" "$dest"
echo "DISKS PASS"
