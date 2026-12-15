#!/bin/sh
# Check the example devices against this checkout instead of GitHub.
#
#   esphome/check-examples.sh            validate every example
#   esphome/check-examples.sh compile    also build them (downloads the ESP32 toolchain)
set -eu

here=$(cd "$(dirname "$0")" && pwd)
command=${1:-config}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

key=$(python3 -c 'import base64, os; print(base64.b64encode(os.urandom(32)).decode())')
cat > "$work/secrets.yaml" <<EOF
wifi_ssid: check
wifi_password: check-password
hubbub_display_api_key: "$key"
hubbub_display_ota_password: check
EOF

for example in "$here"/examples/*.yaml; do
  name=$(basename "$example")
  if [ "$name" = desktop.yaml ]; then
    copy=$example
  else
    copy=$work/$name
    sed -e "s|github://florianschuele/hubbub/esphome/packages/hubbub-display.yaml@main|!include $here/packages/hubbub-display.yaml|" \
        -e "s|^substitutions:|substitutions:\n  hubbub_components: $here/components|" \
        "$example" > "$copy"
  fi
  if esphome "$command" "$copy" > "$work/log" 2>&1; then
    echo "ok: $name"
  else
    cat "$work/log"
    echo "FAILED: $name"
    exit 1
  fi
done
