#!/usr/bin/env bash
# Check what the central host serves: the files of a release, and the
# security headers of hosting/_headers. Anyone can run it from a checkout of
# the release's tag with the SHA256SUMS attached to the release:
#
#   hosting/check-deploy.sh https://hubbub.schuele-embedded.de SHA256SUMS
#
# Exit code 0 only if every file matches and every header is there, exactly
# as in _headers (a header set twice is joined with a comma and fails).
set -euo pipefail

usage="usage: check-deploy.sh <origin> <SHA256SUMS>"
origin=${1:?$usage}
sums=${2:?$usage}
origin=${origin%/}
here=$(cd "$(dirname "$0")" && pwd)
failed=0
fail() {
  echo "FAIL: $*"
  failed=1
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# One request: sets $status and $location, keeps the body and the headers
# (lower case) in $work.
request() {
  local out
  rm -f "$work/body" "$work/raw"
  out=$(curl -sS --proto '=https,http' --max-time 20 -H 'Cache-Control: no-cache' \
    -o "$work/body" -D "$work/raw" -w '%{http_code} %{redirect_url}' "$1") || out="000 "
  status=${out%% *}
  location=${out#* }
  tr -d '\r' < "$work/raw" 2> /dev/null | tr '[:upper:]' '[:lower:]' > "$work/headers" || true
}
# The body behind a path, following redirects within the origin only
# (Pages sends /index.html to /, /404.html to /404).
get() {
  local url=$origin$1 hops
  for hops in 1 2 3; do
    request "$url"
    case "$status" in
      200) cat "$work/body"; return 0 ;;
      301 | 302 | 307 | 308)
        case "$location" in
          "$origin"/*) url=$location ;;
          *) echo "redirect to $location" >&2; return 1 ;;
        esac ;;
      *) echo "status $status" >&2; return 1 ;;
    esac
  done
  return 1
}
# The headers of a path (no redirects followed), with its status.
headers_of() {
  request "$origin$1"
  echo "status: $status"
  cat "$work/headers"
}
has() { grep -qxF -- "$2" <<< "$1" || fail "$3: not exactly '$2'"; }
lacks() { ! grep -q "^$2:" <<< "$1" || fail "$3: has $2"; }

request "$origin/"
if [ "$status" = 000 ]; then
  echo "FAIL: $origin does not answer"
  exit 1
fi

# 1. Every file of the app, byte for byte (_headers is read by the host).
count=0
while read -r expected path; do
  file=${path#central-app/}
  case "$file" in _headers | .* | */.*) continue ;; esac
  actual=$( (get "/$file" 2>/dev/null || echo "not served") | sha256sum | cut -d' ' -f1)
  [ "$actual" = "$expected" ] || fail "/$file: $actual, expected $expected"
  count=$((count + 1))
done < <(grep '  central-app/' "$sums")
[ "$count" -gt 0 ] || fail "no central-app/ entries in $sums"
index=$(grep '  central-app/index.html$' "$sums" | cut -d' ' -f1)
[ "$( (get / || true) | sha256sum | cut -d' ' -f1)" = "$index" ] || fail "/ is not index.html"
echo "$count files compared"

# 2. The headers of the rule for every path (/*), exactly as written there.
mapfile -t wanted < <(
  awk '/^\/\*$/ { rule = 1; next } /^[^ ]/ { rule = 0 }
       rule && /^  [A-Za-z-]+: / { sub(/^  /, ""); print tolower($0) }' "$here/_headers"
)
[ "${#wanted[@]}" -ge 7 ] || fail "$here/_headers: the rule for /* has ${#wanted[@]} headers"
asset=$(grep -m1 -o 'central-app/assets/[^ ]*' "$sums" | cut -d/ -f2-)
random="/~$RANDOM$RANDOM/"
for path in / /sw.js /manifest.webmanifest "/$asset" "$random" /~root/; do
  got=$(headers_of "$path")
  for header in "${wanted[@]}"; do
    case "$path:$header" in
      /assets/*:cache-control:* | /~*:cache-control:*) continue ;;
    esac
    has "$got" "$header" "$path"
  done
  lacks "$got" access-control-allow-origin "$path"
  case "$path" in
    /assets/*) has "$got" "cache-control: public, max-age=31536000, immutable" "$path" ;;
    /~*) has "$got" "status: 404" "$path" ;; # no other site in a ~user folder
    *) has "$got" "status: 200" "$path" ;;
  esac
done

# 3. Nothing else.
for path in /.htaccess /_headers /assets/ /.git/config; do
  status=$(headers_of "$path" | sed -n 1p)
  [ "$status" != "status: 200" ] || fail "$path is served"
done

if [ "$failed" = 0 ]; then echo "OK: $origin serves this release with its headers"; fi
exit "$failed"
