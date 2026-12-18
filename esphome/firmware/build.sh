#!/bin/sh
# Build the display firmware of one board from this checkout, check it, and
# put it with its manifest into a folder. CI and the release run the same.
#
#   esphome/firmware/build.sh <board>                  CI: build and check
#   esphome/firmware/build.sh <board> <tag> <folder>   release: for tag v<version>
#
# The version is the package's hubbub_version; with a tag it must be the
# tag's. The image has to fit its slot of the partition table, so that an
# update can be written next to the running firmware.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
board=${1:?usage: build.sh <board> [<tag> <folder>]}
config=$here/$board.yaml
test -f "$config" || { echo "no $config"; exit 1; }

version=$(sed -n 's/^  hubbub_version: "\([0-9.]*\)"$/\1/p' "$here/../packages/hubbub-display.yaml")
test -n "$version" || { echo "no hubbub_version in the package"; exit 1; }
if [ $# -ge 2 ]; then
  tag=$2
  out=${3:?usage: build.sh <board> <tag> <folder>}
  [ "$tag" = "v$version" ] || { echo "the firmware is $version, the tag $tag"; exit 1; }
else
  tag=v$version
  out=$(mktemp -d)
  trap 'rm -rf "$out"' EXIT
fi

esphome compile "$config"

build=$here/.esphome/build/hubbub-display
ota=$build/build/firmware.ota.bin
factory=$build/build/firmware.factory.bin
for file in "$ota" "$factory"; do
  test -s "$file" || { echo "no $file"; exit 1; }
done

# what the display reports as its version, and compares with the manifest's
built=$(sed -n 's/^#define ESPHOME_PROJECT_VERSION "\(.*\)"$/\1/p' "$build/src/esphome/core/defines.h")
[ "$built" = "$version" ] || { echo "built as version '$built', expected $version"; exit 1; }

slot=$(awk -F', *' '$1 == "app0" { print $5 }' "$build/partitions.csv")
test -n "$slot" || { echo "no app0 in $build/partitions.csv"; exit 1; }
size=$(wc -c < "$ota")
slot=$((slot))
echo "$board $version: $size of $slot bytes ($((size * 100 / slot))%) for the app"
[ "$size" -le "$slot" ] || { echo "the firmware does not fit its partition"; exit 1; }

mkdir -p "$out"
cp "$ota" "$out/$board.ota.bin"
cp "$factory" "$out/$board.factory.bin"
python3 "$here/manifest.py" "$board" "$version" "$tag" "$out/$board.factory.bin" "$out/$board.ota.bin" \
  > "$out/$board.manifest.json"
cat "$out/$board.manifest.json"
