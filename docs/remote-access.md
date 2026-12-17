# Remote access for phones

Phones sync with Hubbub through a small gateway inside Home Assistant. For
phones to sync outside your home Wi-Fi, that gateway needs an HTTPS address on
the internet.

> **The one rule:** only `/api/hubbub/v1/` may be reachable from outside
> (plus `/hubbub-app/` if you serve the app from Home Assistant). Every other
> path must get a 404 *at the edge*, before it reaches Home Assistant.
> Never publish your whole Home Assistant.

Hubbub checks this for you. After you enter the public address, and once a
day, it requests `/`, `/auth/authorize` and `/api/` on that address. If any of
them answers with something other than 404, you get a repair issue,
`binary_sensor.hubbub_exposure_problem` turns on, and the Devices tab shows a
red warning. You can switch remote access off instantly with
`switch.hubbub_remote_access`, for example in an automation.

| | Tailscale Funnel | Cloudflare Tunnel | Own reverse proxy |
|---|---|---|---|
| Own domain needed | no (`*.ts.net`) | yes | yes (or dynamic DNS) |
| Open port on the router | no | no | yes (443) |
| Works behind DS-Lite / CGNAT | yes | yes | usually not over IPv4 |
| Where TLS ends | on your machine | at Cloudflare | on your machine |

> **Status:** Tailscale Funnel on Home Assistant OS with the Tailscale app was
> tested end to end (Home Assistant 2026.12, app 0.32.1). The other recipes
> follow the vendors' documentation but have not been tested by the
> maintainers. Run the checks at the end, and keep an eye on the self-check
> result in the Devices tab.

## Before you start

In Home Assistant, Hubbub must see the real client address of each phone,
otherwise rate limiting treats all phones as one: someone flooding the
gateway would then slow down the whole family (Hubbub does not lock out
such a shared address, so they cannot lock you out). If a proxy or tunnel runs
on another machine or in another container, add it to `configuration.yaml`:

```yaml
http:
  use_x_forwarded_for: true
  trusted_proxies:
    - 127.0.0.1      # the proxy's address as Home Assistant sees it
    - 172.30.33.0/24 # e.g. the add-on network on Home Assistant OS
```

## Recipe 1: Tailscale Funnel

Funnel publishes a service from a machine in your tailnet to the public
internet under `https://<machine>.<tailnet>.ts.net`. Phones do **not** need
Tailscale.

Funnel mount points strip their path prefix before forwarding, so the target
must contain the path again:

```bash
# on the machine that runs Tailscale and can reach Home Assistant on 8123
tailscale funnel --bg --set-path=/api/hubbub/v1 http://127.0.0.1:8123/api/hubbub/v1
# only if you serve the app from Home Assistant:
tailscale funnel --bg --set-path=/hubbub-app http://127.0.0.1:8123/hubbub-app
tailscale funnel status
```

Do **not** create a mount at `/`, and do not use a Tailscale add-on option
that funnels the whole Home Assistant: that publishes everything.

Public address for Hubbub: `https://<machine>.<tailnet>.ts.net`

### On Home Assistant OS with the Tailscale app

The community Tailscale app (add-on) can only funnel all of Home Assistant
(`share_homeassistant: funnel`). Leave that option `disabled` and set the
mount by hand, once; the app keeps it across restarts.

1. Let Home Assistant accept the forwarded requests: *Settings → System →
   Network → HTTP server → Reverse proxy*, turn on *Trust X-Forwarded-For* and
   add `127.0.0.1` as the only trusted proxy (or the `http:` block from
   *Before you start*). The app connects from there; without this, Home
   Assistant answers every forwarded request with 400.
2. In the Tailscale admin console:
   - give the machine its final name (*Machines → … → Edit machine name*).
     The address goes into the pairing code; if it changes later, phones
     have to be paired again;
   - disable key expiry for it, or remote access stops when the key expires;
   - enable HTTPS certificates (*DNS*);
   - make sure the policy grants Funnel:
     `"nodeAttrs": [{"target": ["autogroup:member"], "attr": ["funnel"]}]`.
3. Run the command inside the app's container. From the *Advanced SSH & Web
   Terminal* app, switch its protection mode off for this and back on
   afterwards:

   ```bash
   sudo docker exec app_a0d7b954_tailscale /opt/tailscale funnel --bg \
     --set-path=/api/hubbub/v1 http://127.0.0.1:8123/api/hubbub/v1
   sudo docker exec app_a0d7b954_tailscale /opt/tailscale funnel status
   ```

   Older versions of Home Assistant name the container
   `addon_a0d7b954_tailscale`. `funnel status` must list `/api/hubbub/v1`
   and nothing else. The public DNS name can take up to ten minutes to
   appear.

## Recipe 2: Cloudflare Tunnel

`cloudflared` connects outward to Cloudflare; no port is opened at home.
Cloudflare terminates TLS and could technically read the traffic.

`config.yml` (locally managed tunnel):

```yaml
tunnel: <tunnel-id>
credentials-file: /etc/cloudflared/<tunnel-id>.json

ingress:
  - hostname: home.example.org
    path: ^/api/hubbub/v1/
    service: http://127.0.0.1:8123
  # only if you serve the app from Home Assistant:
  - hostname: home.example.org
    path: ^/hubbub-app(/|$)
    service: http://127.0.0.1:8123
  # everything else: 404 at the edge
  - service: http_status:404
```

Check the rules before restarting: `cloudflared tunnel ingress validate` and
`cloudflared tunnel ingress rule https://home.example.org/api/states` (must hit
the last rule).

For dashboard-managed tunnels, add the same two public hostnames with a path,
and make sure no other public hostname points at Home Assistant.

Public address for Hubbub: `https://home.example.org`

## Recipe 3: Own reverse proxy (Caddy)

Needs port 443 forwarded to the proxy, and a public IPv4 address or IPv6.

```caddyfile
home.example.org {
	@hubbub path /api/hubbub/v1/* /hubbub-app /hubbub-app/*
	handle @hubbub {
		reverse_proxy 127.0.0.1:8123 {
			flush_interval -1 # live updates are a streamed response
		}
	}
	handle {
		respond 404
	}
}
```

Public address for Hubbub: `https://home.example.org`

## Check it

Replace the address and run from outside your network (for example on a phone
with Wi-Fi off, or a server elsewhere):

```bash
for p in / /auth/authorize /api/ /api/states /api/hubbub/v1/sync; do
  printf '%-22s' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "https://home.example.org$p"
done
```

Every line must say `404`. The gateway path answers 404 too, because unsigned
requests are refused without revealing that Hubbub exists. Then press
*Check now* in the Devices tab.

With remote access on, a preflight from the phone app shows that requests get
through to Hubbub (`204`; a 400 means Home Assistant does not trust the proxy):

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X OPTIONS https://home.example.org/api/hubbub/v1/sync \
  -H 'Origin: https://hubbub.schuele-embedded.de' -H 'Access-Control-Request-Method: POST'
```

## Home-only mode

If you don't expose anything, phones sync only on your home network. Browsers
still require HTTPS for the app to talk to Home Assistant, so this needs a
certificate inside your network. It is the fallback, not the easy path.
