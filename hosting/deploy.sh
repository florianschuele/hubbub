#!/usr/bin/env bash
# Upload the built phone app to the central host (used by the release
# workflow), over FTPS or SFTP. Both are encrypted and check whom they talk
# to; plain FTP is not supported.
#
#   hosting/deploy.sh <app directory>
#
# Environment:
#   DEPLOY_PROTOCOL   ftps (default) or sftp
#   DEPLOY_HOST       the server; for FTPS the name its certificate is for
#   DEPLOY_PORT       default 21 (FTPS) or 22 (SFTP)
#   DEPLOY_USER       the upload account (only for this site's folder)
#   DEPLOY_DIR        the folder the subdomain serves, as the account sees it
#   FTPS: DEPLOY_PASSWORD; the certificate must be valid for DEPLOY_HOST
#         (DEPLOY_CA_FILE: another CA, for tests only)
#   SFTP: DEPLOY_KEY_FILE (private key), DEPLOY_KNOWN_HOSTS_FILE (the host
#         key; nothing else is trusted)
#
# Order matters for phones that load the app during the upload: script and
# style files have a content hash in their names, so new ones never replace
# old ones. They go first, index.html last. Assets of the previous upload are
# kept (an open app may still ask for them); older ones are removed.
set -euo pipefail

app=${1:?usage: deploy.sh <app directory>}
protocol=${DEPLOY_PROTOCOL:-ftps}
: "${DEPLOY_HOST:?}" "${DEPLOY_USER:?}" "${DEPLOY_DIR:?}"
test -f "$app/index.html" -a -f "$app/sw.js" -a -d "$app/assets" -a -f "$app/.htaccess" || {
  echo "$app is not an app build with .htaccess" >&2
  exit 1
}

case "$protocol" in
  ftps)
    : "${DEPLOY_PASSWORD:?}"
    export LFTP_PASSWORD=$DEPLOY_PASSWORD # read by --env-password, not on a command line
    ca=""
    if [ -n "${DEPLOY_CA_FILE:-}" ]; then ca="set ssl:ca-file '$DEPLOY_CA_FILE'"; fi
    # TLS for login, listings and every file; a valid certificate for the host.
    connect="set ftp:ssl-force true
set ftp:ssl-auth TLS
set ftp:ssl-protect-data true
set ftp:ssl-protect-list true
set ssl:verify-certificate true
set ssl:check-hostname true
set ftp:passive-mode true
$ca
open --env-password -u '$DEPLOY_USER' -p ${DEPLOY_PORT:-21} ftp://$DEPLOY_HOST"
    ;;
  sftp)
    : "${DEPLOY_KEY_FILE:?}" "${DEPLOY_KNOWN_HOSTS_FILE:?}"
    # The host key must match; no prompts, no agent, no other keys.
    ssh_cmd="ssh -a -x -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
    ssh_cmd+=" -o UserKnownHostsFile=$DEPLOY_KNOWN_HOSTS_FILE -i $DEPLOY_KEY_FILE"
    connect="set sftp:connect-program '$ssh_cmd'
open -u '$DEPLOY_USER', -p ${DEPLOY_PORT:-22} sftp://$DEPLOY_HOST"
    ;;
  *)
    echo "DEPLOY_PROTOCOL must be ftps or sftp" >&2
    exit 1
    ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
(cd "$app/assets" && ls -1) | sort > "$work/current"

run_lftp() {
  lftp -c "set net:max-retries 2
set net:timeout 30
set cmd:fail-exit yes
$connect
cd '$DEPLOY_DIR'
$1"
}

# Connect once first (a wrong certificate, host key or login stops
# everything here), then read what the previous upload put into assets/
# (none on the first upload; FTP servers may not list dot files).
run_lftp "cls -1" > /dev/null
: > "$work/previous"
if run_lftp "get -O '$work' .hubbub-assets" 2> /dev/null; then
  sort "$work/.hubbub-assets" > "$work/previous"
fi

echo "Uploading $(wc -l < "$work/current") assets and the app to $DEPLOY_HOST:$DEPLOY_DIR ($protocol)"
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
