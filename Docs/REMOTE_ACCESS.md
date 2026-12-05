# Remote access (Firebase launcher + Cloudflare tunnel)

This install: Firebase project `hitseer-ai` (Spark plan, owner's Google account), launcher at
<https://hitseer-ai.web.app>. Deployed 2026-12-06; the tunnel waits for the owner's go (see Status below).

HitSeer AI runs on the owner's Mac: database, worker, X-Ray and AI all need it. Remote access lets the team open it
from anywhere at one fixed address without moving anything to a paid server.

```
browser ──> https://<project-id>.web.app        Firebase Hosting (free Spark plan): a static launcher page
              │  reads endpoint.json, checks <tunnel>/api/healthz
              └──> https://<words>.trycloudflare.com    Cloudflare quick tunnel (no account, no cost)
                     └──> cloudflared on the Mac ──> http://127.0.0.1:8710 (the normal server)
```

- **Fixed address:** `https://<project-id>.web.app` (also `https://<project-id>.firebaseapp.com`). Bookmark this one,
  not the tunnel address. Deep links work: `https://<project-id>.web.app/apps/android/com.example.game` forwards to
  the same page through the tunnel.
- **Tunnel address changes** whenever cloudflared restarts (reboot, sleep long enough to drop the connection,
  `scripts/remote.sh restart`). The worker's `remote_publish` job checks every 2 minutes and redeploys the launcher
  with the new address, so the fixed address works again within about 2 minutes.
- **When the Mac is off or asleep** the launcher says so and retries every 30 seconds. Collection pauses too and
  overdue jobs catch up at the next start.
- **Cost: €0.** Firebase Hosting serves only a few static files (far inside the free quota); no billing account is
  linked and none is needed. Cloudflare quick tunnels need no account.

## Pieces

| Piece | Where |
| --- | --- |
| Launcher page | `deploy/firebase/public/index.html` (`{{BRAND}}` is filled in at deploy), `firebase.json` (no-store for `endpoint.json`, noindex, security headers) |
| Publisher | `scout/remote.py`, job `remote_publish` in `scout/jobs.py` (every 2 min, does nothing unless `SCOUT_REMOTE_ENABLED=true`) |
| Tunnel | `scripts/remote.sh start|stop|restart|status|publish|page|run` (`page` redeploys the launcher itself, keeping the last address); LaunchAgent `tunnel` from `scripts/install-launchd.sh install` when remote access is on |
| Hardening | `scout/api/main.py` (`EdgeMiddleware`, login limits, X-Ray guard, `/api/healthz` CORS) |
| Settings | `.env`: `SCOUT_REMOTE_ENABLED`, `SCOUT_FIREBASE_PROJECT`, `SCOUT_FIREBASE_ACCOUNT`, `SCOUT_TUNNEL_METRICS` (default `127.0.0.1:8711`), `SCOUT_FIREBASE_BIN`, `SCOUT_REMOTE_ORIGINS` (default: the two Firebase addresses) |

The deploy copy is built in `data/firebase/` (never committed). cloudflared reports its address on its metrics server
(`http://127.0.0.1:8711/quicktunnel`); the job only accepts a plain hostname from it.

## Setup (one time)

1. Tools: `brew install cloudflared firebase-cli` (or `npm i -g firebase-tools`).
2. Firebase CLI login with the Google account that owns the project: `firebase login` (check with
   `firebase login:list`).
3. Project on the free Spark plan: `firebase projects:create <project-id> --display-name "HitSeer AI"`, or in the
   Firebase console. Do not upgrade to Blaze and do not link a billing account: Hosting for this page is free.
4. `.env` (never committed):
   ```
   SCOUT_REMOTE_ENABLED=true
   SCOUT_FIREBASE_PROJECT=<project-id>
   SCOUT_FIREBASE_ACCOUNT=<google account used by firebase login>
   ```
5. Start the tunnel and publish: `scripts/remote.sh start` then `scripts/remote.sh publish`. Restart the worker so it
   reads `.env` (`scripts/install-launchd.sh restart`, or stop and start the manual runs).
6. Make it survive reboots: `scripts/remote.sh stop`, then `scripts/install-launchd.sh install` (worker, server and
   tunnel as LaunchAgents).
7. Check: `scripts/remote.sh status`, then open `https://<project-id>.web.app` from a phone on mobile data.

## Security

The sign-in page is reachable by anyone who has the address. What protects the rest:

- Every page and API call needs a session (or an API key); writes also need the CSRF token.
- Failed sign-ins are limited per visitor (Cloudflare's client IP, 8 per 5 minutes) and for all remote visitors
  together (40 per 5 minutes), so a distributed guess stays slow. Sign-ins on the Mac itself are never blocked by
  remote visitors.
- HTTPS end to end to Cloudflare; through the tunnel the session cookie is `Secure` and HSTS is sent.
- Headers on every response: `nosniff`, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `no-referrer`,
  `X-Robots-Tag: noindex, nofollow`; the launcher has `robots.txt` `Disallow: /`.
- Local only: the API docs (`/api/docs`, `/api/openapi.json`) and X-Ray of a file path on the Mac or of a phone over
  adb. Remote users X-Ray by uploading a build or by APKPure download.
- The server still listens on 127.0.0.1 only; a request counts as remote when Cloudflare's headers
  (`cf-connecting-ip` / `cf-ray`) are present, which Cloudflare sets and overwrites.

Before sharing the address: change the generated admin password (Admin page), give every person their own account
with the lowest role that works (viewer, member), and remove accounts that are no longer needed.

## Limits

- **Quick tunnels are meant for testing.** Cloudflare gives no uptime guarantee and limits them (about 200 requests
  in flight). For a permanent setup, a named Cloudflare tunnel needs a Cloudflare account and a domain on Cloudflare
  (a domain costs money); Tailscale (free personal plan) is the alternative when only your own devices need access
  and nothing should be public.
- **Uploads through the tunnel** are capped by Cloudflare at 100 MB per request. Bigger builds: X-Ray by APKPure
  download, or on the Mac.
- **The Mac must be on and awake.** Disable sleep on power (System Settings > Battery/Energy) if the team relies on it.

## Status (2026-12-06)

- Done: project `hitseer-ai` created on the Spark plan, launcher deployed and checked in Chrome (it shows "Not set up
  yet" because no tunnel address was published), `.env` has `SCOUT_REMOTE_ENABLED=true` and
  `SCOUT_FIREBASE_PROJECT=hitseer-ai`, worker and server restarted (29 jobs; `remote_publish` skips with "no tunnel").
- Waiting for the owner: starting the tunnel (`scripts/remote.sh start`, then `scripts/remote.sh publish`). The agent
  did not start it: making the Mac's server reachable from the internet needs the owner's explicit go.
- Then: open <https://hitseer-ai.web.app> from a phone on mobile data, sign in, change the admin password, and
  install the LaunchAgents so the tunnel survives reboots.

## Turning it off

`SCOUT_REMOTE_ENABLED=false` in `.env`, `scripts/remote.sh stop` (or `scripts/install-launchd.sh install` again, which
then leaves the tunnel out, and `launchctl bootout gui/$(id -u)/com.hitseer.tunnel`), restart the worker. The launcher
then says the Mac is offline. To take the page down too: `firebase hosting:disable --project <project-id>`.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Launcher says "offline" while the Mac is on | `scripts/remote.sh status`: is there a tunnel address, and does it match the published one? `data/logs/tunnel.log` |
| Address never republished | Jobs page, `remote_publish` runs and their errors; `firebase login:list` (the CLI login can expire: `firebase login --reauth`) |
| Sign-in fails with 429 | Too many failed sign-ins; wait 5 minutes |
| X-Ray says "can only be used on the Mac itself" | Upload the build or pick APKPure |
