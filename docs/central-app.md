# The central app

`https://hubbub.schuele-embedded.de` serves the phone app as static files.
It has no backend, no database, no accounts, no analytics and no cookies. It
never sees family data: phones talk only to their own household's gateway.

The same build is shipped inside the integration and served at
`/hubbub-app/` for households that prefer not to trust a central host. Admins
choose per household which origins the gateway accepts (Devices tab).

## Build

`cd frontend && npm ci && npm run build:app` writes the app to
`custom_components/hubbub/frontend/app/`. All URLs are relative, so the same
files work at `/` and at `/hubbub-app/`.

## Required response headers

Every response must carry the headers in [`hosting/`](../hosting) (Apache
`.htaccess` and a `_headers` file for static hosts that support it):

- `Content-Security-Policy` with `script-src 'self'`, `connect-src https:`
  (phones connect to their own gateway, wherever it is),
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'none'`
- `Strict-Transport-Security` with preload
- `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`
- `Permissions-Policy` allowing only the camera (QR scanning)
- `Cache-Control: no-cache` for `index.html`, `sw.js` and the manifest;
  long-lived caching for `assets/`

## Deployment

The release workflow (`.github/workflows/release.yml`) builds once per tag
`v<version>`, publishes the GitHub release, and then uploads the same build
to the central host over SFTP (`hosting/deploy-sftp.sh`), but only after a
maintainer approves it in the `central-app` environment. Afterwards it
fetches every file from the live site and compares it with the release
(`hosting/check-deploy.sh`), and checks the security headers.

- Built in CI only; no manual uploads. Build provenance is attested for the
  zip and every app file (`gh attestation verify <file> -R florianschuele/hubbub`).
- `SHA256SUMS` of every file is attached to each release. Anyone can compare
  them with what is served:
  `hosting/check-deploy.sh https://hubbub.schuele-embedded.de SHA256SUMS`
- Uploads never break an open app: files with a content hash in their name
  go first, `index.html` last, and the previous release's files stay.
- Started by hand (*Actions → Release → Run workflow*), the workflow uploads
  the app from the chosen branch without a release, e.g. to try it out. The
  environment decides which branches and tags may be uploaded at all.

### Setting it up

On the host:

1. A separate SFTP user that can only reach the folder the subdomain serves,
   so the key cannot touch anything else. Apache with `.htaccess` allowed
   and `mod_headers` on; the check after each upload fails if the headers
   are missing.
2. Access logs off or anonymized, where the host offers it.
3. A key used for nothing else:

   ```sh
   ssh-keygen -t ed25519 -N "" -C hubbub-deploy -f hubbub-deploy
   ```

   Add `hubbub-deploy.pub` to the SFTP user's authorized keys.
4. The host's key, compared with the fingerprint your host publishes:

   ```sh
   ssh-keyscan -p 22 sftp.example.net > known_hosts && ssh-keygen -lf known_hosts
   ```

   The upload refuses any other host key. For a port other than 22 the lines
   start with `[host]:port`, which is what `ssh-keyscan -p` writes.

On GitHub (*Settings → Environments → New environment*, name `central-app`):

1. *Required reviewers*: the maintainers who approve uploads.
2. *Deployment branches and tags*: selected; add the tag rule `v*` (and a
   branch rule such as `main` only while trying it out).
3. Variables: `SFTP_HOST`, `SFTP_PORT` (if not 22), `SFTP_USER`, `SFTP_DIR`
   (the folder, as the SFTP user sees it), `SFTP_KNOWN_HOSTS` (the
   `known_hosts` file from step 4).
4. Secret: `SFTP_KEY`, the content of `hubbub-deploy` (the private key).
   Then delete the local copy.

With the `gh` command line, the same in one go:

```sh
repo=florianschuele/hubbub env=central-app
gh api -X PUT "repos/$repo/environments/$env" --input - <<JSON
{"reviewers": [{"type": "User", "id": $(gh api user --jq .id)}],
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST "repos/$repo/environments/$env/deployment-branch-policies" -f name='v*' -f type=tag
gh variable set SFTP_HOST --env "$env" --body sftp.example.net
gh variable set SFTP_USER --env "$env" --body hubbub-deploy
gh variable set SFTP_DIR --env "$env" --body /
gh variable set SFTP_KNOWN_HOSTS --env "$env" < known_hosts
gh secret set SFTP_KEY --env "$env" < hubbub-deploy && rm hubbub-deploy
```

### Still to do before the first public release

- Release tags signed (`git tag -s`); the workflow does not verify the
  signature yet.
- A second maintainer, so an upload needs someone else's approval.
- Two-factor authentication on GitHub, the hosting account, the registrar and
  DNS; registrar lock, DNSSEC and CAA records for the domain.
