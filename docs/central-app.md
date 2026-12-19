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

Every response must carry the headers in [`hosting/_headers`](../hosting/_headers),
which Cloudflare Pages reads from the uploaded folder:

- `Content-Security-Policy` with `script-src 'self'`, `connect-src https:`
  (phones connect to their own gateway, wherever it is),
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'none'`
- `Strict-Transport-Security` with preload
- `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`
- `Permissions-Policy` allowing only the camera (QR scanning)
- `Cache-Control: no-cache` for `index.html`, `sw.js` and the manifest;
  long-lived caching for `assets/`
- no `Access-Control-Allow-Origin` (Pages sends `*` unless told not to)

Paths that are not part of the app answer 404 with the same headers
(`hosting/404.html`; without it Pages would answer every path with the app).

## Hosting

Cloudflare Pages serves only the uploaded files: nothing else on the host
shares the origin (the shared web hosting used up to 1.8.0 also served other
sites under `/~user/` on it, without these headers), and nothing on it runs
code. The upload needs an API token that can only change Pages projects.

The project's own address, `https://<project>.pages.dev`, serves the same
files and so does every deployment's own address; both are other origins,
which a household's gateway does not accept, and they are marked `noindex`.

## Deployment

The release workflow (`.github/workflows/release.yml`) builds once per tag
`v<version>`, publishes the GitHub release, and then uploads the same build
to Cloudflare Pages with `wrangler` (its version and checksums pinned in
`hosting/package-lock.json`), but only after a maintainer approves it in the
`central-app` environment. Afterwards it fetches every file from
`<project>.pages.dev` and from the app's address, compares it with the
release, and checks every header (`hosting/check-deploy.sh`).

- Built in CI only; no manual uploads. Build provenance is attested for the
  zip and every app file (`gh attestation verify <file> -R florianschuele/hubbub`).
- `SHA256SUMS` of every file is attached to each release. Anyone can compare
  them with what is served, from a checkout of the release's tag:
  `hosting/check-deploy.sh https://hubbub.schuele-embedded.de SHA256SUMS`
- An upload switches all files at once; an open app keeps working, its
  service worker loads the new version with the next start.
- Started by hand (*Actions → Release → Run workflow*), the workflow uploads
  the app from the chosen branch without a release, e.g. to try it out. The
  environment decides which branches and tags may be uploaded at all.

### Setting it up

At Cloudflare (a free account is enough; two-factor authentication on):

1. Create the project once, with `main` as its production branch:
   `npx wrangler@4 login`, then
   `npx wrangler@4 pages project create hubbub-app --production-branch main`
   (any free name; it becomes `hubbub-app.pages.dev`). It has to be a Pages
   project: unlike a Worker, it can serve a subdomain whose DNS stays
   elsewhere. Wrangler run by an AI agent creates a Worker instead, unless
   `--force` is added.
2. *My Profile → API Tokens → Create Token → Custom token*: permission
   *Account → Cloudflare Pages → Edit*, for this account only, nothing else.
   Note the account ID (*Workers & Pages*, right column).
3. Web Analytics for the project: off (the default).

On GitHub (*Settings → Environments → New environment*, name `central-app`):

1. *Required reviewers*: the maintainers who approve uploads; admins may
   not bypass.
2. *Deployment branches and tags*: selected; add the tag rule `v*` (and a
   branch rule such as `main` only while trying it out).
3. The variable `PAGES_PROJECT` (the project's name) and the secrets
   `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.

With the `gh` command line:

```sh
repo=florianschuele/hubbub env=central-app
gh api -X PUT "repos/$repo/environments/$env" --input - <<JSON
{"reviewers": [{"type": "User", "id": $(gh api user --jq .id)}],
 "can_admins_bypass": false,
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST "repos/$repo/environments/$env/deployment-branch-policies" -f name='v*' -f type=tag
gh variable set PAGES_PROJECT --env "$env" --body hubbub-app
gh secret set CLOUDFLARE_API_TOKEN --env "$env"    # asks for it; not shown, not in the shell history
gh secret set CLOUDFLARE_ACCOUNT_ID --env "$env"
```

Then the app's address, once the first upload is on `<project>.pages.dev`:

1. In the Pages project, *Custom domains → Set up a domain*:
   `hubbub.schuele-embedded.de`. Pages waits for the DNS record.
2. At the DNS provider, replace the record for `hubbub` with
   `CNAME <project>.pages.dev`. Pages then gets a certificate for the name.
   A CAA record for the domain must allow Cloudflare's certificate
   authorities, if there is one.
3. Re-run the failed job of the release; its last step checks the address.

### Still to do

- A second maintainer, so an upload needs someone else's approval.
- Two-factor authentication on GitHub, Cloudflare, the registrar and DNS;
  registrar lock, DNSSEC and CAA records for the domain.
