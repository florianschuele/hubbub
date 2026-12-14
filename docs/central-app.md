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

## Deployment (to do before the first public release)

- Built by CI from signed release tags only, with build provenance; no manual
  uploads.
- Deployment environment protected by a second maintainer's approval.
- SHA-256 sums of every file published with each release (`SHA256SUMS`), so
  anyone can compare them with what is served.
- Two-factor authentication on GitHub, the hosting account, the registrar and
  DNS; registrar lock, DNSSEC and CAA records for the domain.
- Server logs off or anonymized.
