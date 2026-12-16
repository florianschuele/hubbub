#!/usr/bin/env bash
# Upload the built phone app to the central host over SFTP (used by the
# release workflow; works with SFTP-only accounts, no shell needed).
#
#   hosting/deploy-sftp.sh <app directory>
#
# Environment: SFTP_HOST, SFTP_PORT (default 22), SFTP_USER, SFTP_DIR (the
# folder the subdomain serves), SFTP_KEY_FILE (private key),
# SFTP_KNOWN_HOSTS_FILE (the host's key; nothing else is trusted).
#
# Order matters for phones that load the app during the upload: script and
# style files have a content hash in their names, so new ones never replace
# old ones. They go first, index.html last. Assets of the previous upload are
# kept (an open app may still ask for them); older ones are removed.
set -euo pipefail

app=${1:?usage: deploy-sftp.sh <app directory>}
: "${SFTP_HOST:?}" "${SFTP_USER:?}" "${SFTP_DIR:?}" "${SFTP_KEY_FILE:?}" "${SFTP_KNOWN_HOSTS_FILE:?}"
port=${SFTP_PORT:-22}
test -f "$app/index.html" -a -f "$app/sw.js" -a -d "$app/assets" -a -f "$app/.htaccess" || {
  echo "$app is not an app build with .htaccess" >&2
  exit 1
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
(cd "$app/assets" && ls -1) | sort > "$work/current"

# The host key must match; no prompts, no agent, no other keys.
ssh_cmd="ssh -a -x -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
ssh_cmd+=" -o UserKnownHostsFile=$SFTP_KNOWN_HOSTS_FILE -i $SFTP_KEY_FILE"
run_lftp() {
  lftp -c "set sftp:connect-program '$ssh_cmd'
set net:max-retries 2
set net:timeout 30
set cmd:fail-exit yes
open -u '$SFTP_USER', -p $port sftp://$SFTP_HOST
cd '$SFTP_DIR'
$1"
}

# Connect once first (a wrong host key or login stops everything here), and
# read what the previous upload put into assets/ (none on the first upload).
listing=$(run_lftp "cls -1a")
: > "$work/previous"
if grep -qx '.hubbub-assets' <<< "$listing"; then
  run_lftp "get -O '$work' .hubbub-assets"
  sort "$work/.hubbub-assets" > "$work/previous"
fi

echo "Uploading $(wc -l < "$work/current") assets and the app to $SFTP_HOST:$SFTP_DIR"
cp "$work/current" "$work/.hubbub-assets"
run_lftp "mirror --reverse --no-perms --exclude-glob index.html --exclude-glob sw.js '$app' .
put -O . '$app/sw.js'
put -O . '$app/index.html'
put -O . '$work/.hubbub-assets'"

# Remove assets that neither this nor the previous upload uses (not when the
# same release is uploaded again: the one before may still be open somewhere).
if cmp -s "$work/current" "$work/previous"; then
  echo "Done (same release as before)."
  exit 0
fi
run_lftp "cd assets
cls -1" | sed 's#/$##' | sort > "$work/remote"
mapfile -t stale < <(comm -23 "$work/remote" <(sort -u "$work/current" "$work/previous"))
if [ "${#stale[@]}" -gt 0 ]; then
  echo "Removing ${#stale[@]} old assets"
  run_lftp "cd assets
$(printf "rm '%s'\n" "${stale[@]}")"
fi
echo "Done."
