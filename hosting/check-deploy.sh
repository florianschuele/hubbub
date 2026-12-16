#!/usr/bin/env bash
# Check what the central host serves: the files of a release, and the
# security headers. Anyone can run it with the SHA256SUMS of a release:
#
#   hosting/check-deploy.sh https://hubbub.schuele-embedded.de SHA256SUMS
#
# Exit code 0 only if every file matches and every header is there.
set -euo pipefail

origin=${1:?usage: check-deploy.sh <origin> <SHA256SUMS>}
sums=${2:?usage: check-deploy.sh <origin> <SHA256SUMS>}
origin=${origin%/}
failed=0
fail() {
  echo "FAIL: $*"
  failed=1
}
fetch() { curl -fsS --proto '=https,http' --max-time 20 -H 'Cache-Control: no-cache' "$@"; }

# 1. Every file of the app, byte for byte (.htaccess is not served).
count=0
while read -r expected path; do
  file=${path#central-app/}
  case "$file" in .*) continue ;; esac
  actual=$( (fetch "$origin/$file" 2>/dev/null || echo "not served") | sha256sum | cut -d' ' -f1)
  [ "$actual" = "$expected" ] || fail "$file: $actual, expected $expected"
  count=$((count + 1))
done < <(grep '  central-app/' "$sums")
[ "$count" -gt 0 ] || fail "no central-app/ entries in $sums"
index=$(grep '  central-app/index.html$' "$sums" | cut -d' ' -f1)
[ "$(fetch "$origin/" | sha256sum | cut -d' ' -f1)" = "$index" ] || fail "/ is not index.html"
echo "$count files compared"

# 2. Headers (from hosting/.htaccess or hosting/_headers).
headers() { curl -sS --max-time 20 -o /dev/null -D - "$1" | tr -d '\r' | tr '[:upper:]' '[:lower:]'; }
has() { grep -qF -- "$2" <<< "$1" || fail "$3: missing $2"; }
root=$(headers "$origin/")
for header in \
  "content-security-policy: default-src 'self'; script-src 'self';" \
  "frame-ancestors 'none'" \
  "strict-transport-security: max-age=" \
  "referrer-policy: no-referrer" \
  "x-content-type-options: nosniff" \
  "permissions-policy: camera=(self)" \
  "cross-origin-opener-policy: same-origin" \
  "cache-control: no-cache"; do
  has "$root" "$header" "/"
done
has "$(headers "$origin/sw.js")" "cache-control: no-cache" "/sw.js"
asset=$(grep -m1 -o 'central-app/assets/[^ ]*' "$sums" | cut -d/ -f2-)
has "$(headers "$origin/$asset")" "immutable" "/$asset"
code=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$origin/.htaccess")
[ "$code" != 200 ] || fail "/.htaccess is served"
code=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$origin/assets/")
[ "$code" != 200 ] || fail "/assets/ lists its files"

if [ "$failed" = 0 ]; then echo "OK: $origin serves this release with its headers"; fi
exit "$failed"
