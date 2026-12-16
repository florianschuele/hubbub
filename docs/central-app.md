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
to the central host over FTPS or SFTP (`hosting/deploy.sh`), but only after
a maintainer approves it in the `central-app` environment. Afterwards it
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

The upload is encrypted and checks whom it talks to: FTPS (FTP with TLS,
what most shared hosting offers) only with a valid certificate for the
host name, SFTP only with the host key you stored. Plain FTP is refused.

On the host:

1. An upload account that can only reach the folder the subdomain serves,
   so its password or key cannot touch anything else (in cPanel: *FTP
   Accounts*, with the subdomain's document root as its directory).
   Apache with `.htaccess` allowed and `mod_headers` on; the check after
   each upload fails if the headers are missing.
2. Access logs off or anonymized, where the host offers it.

On GitHub (*Settings → Environments → New environment*, name `central-app`):

1. *Required reviewers*: the maintainers who approve uploads; admins may
   not bypass.
2. *Deployment branches and tags*: selected; add the tag rule `v*` (and a
   branch rule such as `main` only while trying it out).
3. Variables: `DEPLOY_PROTOCOL` (`ftps` or `sftp`), `DEPLOY_HOST` (for FTPS
   the name the server's certificate is for, often not your own domain),
   `DEPLOY_PORT` (if not 21 or 22), `DEPLOY_USER`, `DEPLOY_DIR` (the folder
   as the account sees it, `/` if it is locked to it).
4. FTPS: the secret `DEPLOY_PASSWORD`. SFTP: the secret `DEPLOY_KEY` (a
   private key used for nothing else, `ssh-keygen -t ed25519 -N ""`) and
   the variable `DEPLOY_KNOWN_HOSTS` (`ssh-keyscan -p <port> <host>`,
   compared with the fingerprint the host publishes).

To find the certificate's host name: `openssl s_client -starttls ftp
-connect <your domain>:21 </dev/null | openssl x509 -noout -subject`.

With the `gh` command line:

```sh
repo=florianschuele/hubbub env=central-app
gh api -X PUT "repos/$repo/environments/$env" --input - <<JSON
{"reviewers": [{"type": "User", "id": $(gh api user --jq .id)}],
 "can_admins_bypass": false,
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST "repos/$repo/environments/$env/deployment-branch-policies" -f name='v*' -f type=tag
gh variable set DEPLOY_PROTOCOL --env "$env" --body ftps
gh variable set DEPLOY_HOST --env "$env" --body ftp.example.net
gh variable set DEPLOY_USER --env "$env" --body upload-user
gh variable set DEPLOY_DIR --env "$env" --body /
gh secret set DEPLOY_PASSWORD --env "$env"   # asks for it; not shown, not in the shell history
```

### Still to do before the first public release

- Release tags signed (`git tag -s`); the workflow does not verify the
  signature yet.
- A second maintainer, so an upload needs someone else's approval.
- Two-factor authentication on GitHub, the hosting account, the registrar and
  DNS; registrar lock, DNSSEC and CAA records for the domain.
