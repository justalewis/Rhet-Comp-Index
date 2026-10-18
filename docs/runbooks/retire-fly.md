# Retiring the Fly.io deployment

Pinakes ran on Fly.io until 2026-09-19, when production moved to a Windows Server at the WAC Clearinghouse ([WINDOWS-SERVER-RUNBOOK.md](../WINDOWS-SERVER-RUNBOOK.md)). The Fly app kept running afterwards, and `.github/workflows/fly-deploy.yml` kept deploying it after every green Tests run until 2026-10-18, when the workflow became manual-only. This runbook covers the rest: what is still on Fly, why it should go, and how to take it down.

Every step that deletes something is irreversible and is yours to run; nothing here runs on its own. The commands use `flyctl`, logged in to the account that owns the app.

## What is still there

Checked with `flyctl` on 2026-10-18.

| What | Detail |
|---|---|
| App | `rhet-comp-index` (personal org), hostname `rhet-comp-index.fly.dev` |
| Machine | `1850e66c611578`, region `iad`, 2 GB, started, health check passing. `min_machines_running = 1` and `auto_stop_machines = 'off'` in [`fly.toml`](../../fly.toml), so it runs around the clock. |
| Volume | `rhet_comp_data` (`vol_vl63d6p2g52okxgv`), 3 GB, encrypted, mounted at `/data`. Holds Fly's own `articles.db`. Fly takes a snapshot daily and keeps each for 5 days (`flyctl volumes snapshots list vol_vl63d6p2g52okxgv -a rhet-comp-index`). |
| Certificates | `pinakes.xyz` (issued) and `www.pinakes.xyz` (not verified) |
| IP addresses | Dedicated IPv6 `2a09:8280:1::e3:908e:0`; shared IPv4 `66.241.124.12` |
| Fly secrets | 20, including live credentials: `PINAKES_ADMIN_TOKEN`, `PINAKES_SECRET_KEY`, the SMTP login, the six `PINAKES_BACKUP_*` values (bucket keys and age public key), `PINAKES_DATASTORIES_PASSWORD`, the JWA login, `SENTRY_DSN`. `flyctl secrets list -a rhet-comp-index` shows the names. |
| GitHub | The `FLY_API_TOKEN` repository secret (created 2026-03-15), used only by `fly-deploy.yml` |
| Repository | [`fly.toml`](../../fly.toml), [`Dockerfile`](../../Dockerfile), `.dockerignore`, [`fly-deploy.yml`](../../.github/workflows/fly-deploy.yml) |
| Cloudflare | Proxied DNS records for `pinakes.xyz` and `www.pinakes.xyz`, which the redirect Worker's routes depend on (step 5) |
| Offsite bucket | The encrypted backups the Fly app uploaded nightly until 2026-09-19 |

## Why retire it

- **Nothing reaches it.** `pinakes.xyz` is answered by the redirect Worker in [`deploy/xyz-redirect`](../../deploy/xyz-redirect/README.md), which never forwards a request to an origin, and `PINAKES_CLOUDFLARE_ONLY=1` on the app turns away direct requests to `rhet-comp-index.fly.dev` with a 403, except `/health`.
- **Its database is a stale copy with personal data in it.** Nothing has fetched into it since 2026-09-19. It still holds what it held then: email addresses in `redaction_requests` and `alert_subscriptions`, client IPs on tag votes and suggestions, and the real name of any author whose removal was processed on the Clearinghouse server after the move. Those removals never reached this copy.
- **It holds live credentials** as Fly secrets, on a machine nobody watches.
- **It costs money** while the machine runs, and the volume is billed until it is deleted.
- **The only use left is the Worker's rollback,** which would serve that stale copy to the public. [`deploy/xyz-redirect/README.md`](../../deploy/xyz-redirect/README.md#rolling-back) already warns against it.

## Before you start

- **Accept that the rollback goes away.** Once the app is gone, removing the Worker's routes would leave `pinakes.xyz` with nothing behind it. That is the intended end state.
- **Decide about shared credentials.** Destroying the app deletes Fly's copy of each secret, not the credential itself. If the server uses the same SMTP login, bucket keys or admin token, those stay valid; rotate any you consider exposed by having lived on this machine.

## Steps

### 1. Check nothing is only on the Fly volume

The server has had all the traffic since 2026-09-19. The question is whether anything written to Fly before the move failed to come across. Compare a few counts on both sides. On Fly, open a shell on the machine (interactive, so there is no quoting to fight with):

```powershell
flyctl ssh console -a rhet-comp-index
```

Then, inside the machine:

```sh
python -c "import sqlite3; c=sqlite3.connect('/data/articles.db'); [print(t, c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]) for t in ('articles','redaction_ledger','redaction_requests','alert_subscriptions','user_tags','tag_feedback','suppressed_articles')]"
exit
```

On the server, the same counts:

```powershell
C:\Pinakes\venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect(r'C:\Pinakes\data\articles.db'); [print(t, c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]) for t in ('articles','redaction_ledger','redaction_requests','alert_subscriptions','user_tags','tag_feedback','suppressed_articles')]"
```

The server's counts are normally at least Fly's. A lower one can be legitimate: an unsubscribe deletes its `alert_subscriptions` row, and unconfirmed signups are deleted after a week. Otherwise, find out why before going on, because that request, subscription or vote may exist only on Fly.

### 2. Keep a final copy only if you need one

Usually you don't: step 1 shows the server has everything. If you want one anyway, take it with SQLite's online backup rather than copying the live file, and treat the result as sensitive (step 1 says what is in it):

```powershell
flyctl ssh console -a rhet-comp-index
```

```sh
python -c "import sqlite3; s=sqlite3.connect('/data/articles.db'); d=sqlite3.connect('/data/fly-final.db'); s.backup(d); d.close()"
exit
```

```powershell
flyctl ssh sftp get /data/fly-final.db .\fly-final.db -a rhet-comp-index
```

Store it encrypted, off the server, and set a date to delete it.

### 3. Stop the machine (optional pause)

To watch for a week before destroying anything:

```powershell
flyctl machine stop 1850e66c611578 -a rhet-comp-index
```

This is a pause, not an off switch. `auto_start_machines = true`, so any request that reaches Fly for this app starts the machine again, and the volume stays billed. Step 4 is the real stop.

### 4. Destroy the app

```powershell
flyctl volumes snapshots list vol_vl63d6p2g52okxgv -a rhet-comp-index   # what Fly is holding
flyctl apps destroy rhet-comp-index
```

`flyctl` asks for confirmation. Destroying the app removes its machine, volume, certificates, IP addresses and secrets. Afterwards, check in the Fly dashboard that no volume or snapshot for it remains; snapshots follow Fly's own retention.

### 5. Leave the Cloudflare records in place

The redirect Worker takes over `pinakes.xyz` through Workers routes, and routes only run on hostnames with a proxied DNS record. Keep the proxied records for `pinakes.xyz` and `www.pinakes.xyz`. Their Fly target being gone does not matter, because the Worker answers every request itself (`deploy/xyz-redirect/src/worker.js` never calls an origin). If you'd rather the zone not name a Fly address, change each to Cloudflare's placeholder for a Worker-only hostname, an `AAAA` record with content `100::`, still proxied. Don't delete them: without a proxied record the Worker stops answering and the domain goes dark.

### 6. Remove the deploy credential

```powershell
gh secret delete FLY_API_TOKEN --repo justalewis/Rhet-Comp-Index
```

Then revoke the token itself at Fly, in the dashboard's Tokens page or with `flyctl tokens list` and `flyctl tokens revoke`. A deploy token scoped to the app may die with it, but a personal or organization token outlives the app.

### 7. Clean up the repository

In one pull request, after step 4:

- Delete `.github/workflows/fly-deploy.yml`, `fly.toml`, `Dockerfile` and `.dockerignore`. Also consider `cron.yml`, `maintenance.yml` and `alerts.yml`, which POST to `pinakes.xyz` and have been manual-only since 2026-09-19.
- The code paths that only run when `FLY_APP_NAME` is set: the `PINAKES_SECRET_KEY` fail-fast and `_ensure_wac_data` in `app.py`, the Fly rules in `rate_limit.resolve_client_ip`, `web_helpers.require_cloudflare_origin` (`PINAKES_CLOUDFLARE_ONLY`), and `mem_watchdog.py`. Either delete them or make them work on the server, but don't leave them silently inert.
- `gunicorn` in `requirements.txt`, and the Fly "Next steps" that `restore.py` prints.
- The "former Fly.io deployment" paragraphs in the README, `docs/architecture.md`, the install guide, `docs/runbooks/disaster-recovery.md`, `deploy/windows/README.md`, and the "Rolling back" section of `deploy/xyz-redirect/README.md`.

### 8. Decide about the Fly-era offsite backups

The bucket still holds the encrypted nightly backups the Fly app uploaded until 2026-09-19. They contain the same personal data as the volume, and the names of any authors removed since. [runbooks/author-redaction.md](author-redaction.md) covers what a "hard forget" means for backups. Decide how long to keep them, and set a lifecycle rule on the bucket or delete them by hand.
