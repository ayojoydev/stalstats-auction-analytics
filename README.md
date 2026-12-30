# StalStats Auction Analytics

Local STALCRAFT auction analytics: FastAPI, PostgreSQL and a web dashboard.

## Run

1. Copy `.env.example` to `.env`.
2. Set `STALCRAFT_TOKEN` in `.env`, or configure comma-separated `STALCRAFT_USER_TOKENS`.
3. Run `docker compose up -d --build`.
4. Open http://localhost:8010 (API documentation: `/docs`).

Ports are bound to localhost. Authentication and the StalStats Telegram whitelist are not implemented yet; keep this deployment local.

## Features

- Background collection of RU active auction lots and purchased-lot history for five gift items.
- Exact lot-size clusters (defaults: 1, 10, 100, 500).
- Latest complete per-item market summary, hourly offer history, sale-price histogram and sale-price trend.
- Upper outlier filter: unit price above 150% of the reference median; cheap lots remain.
- Reference window: hour, falling back to day or initial batch; fewer than 10 comparable records are deferred.
- Shared token pool with request pacing, 401 disabling and 429 cooldown.

## Current limitations

Other regions can be selected but only RU is collected. Sales imports currently look back one hour; older history builds as the collector runs. Retention cleanup runs during successful imports and removes detailed observations/sales older than 30 days. Current summaries remain until replaced.

The API has no listing/sale IDs. Fingerprint deduplication can collapse identical lots, and changing offset pages can cause missing or repeated records. Histograms describe filtered API purchase records, not an exact demand estimate. Reference statistics currently use retained records and can lag a sharp market increase.

Production token-database integration, token refresh, independent reference statistics, scheduled cleanup and authentication remain future work.

## Development

`python -m compileall -q .`

Data lives in the Docker named volume `auction_data`. This repository contains no database exports or real tokens. PostgreSQL credentials in Compose are local development defaults.

## StalStats token integration

Set `STALSTATS_DATABASE_URL` and `EXBO_TOKEN_ENCRYPTION_KEY` in the private `.env`.
The encryption key must match StalStats. Use a DB account with SELECT access to
`exbo_accounts`. Configure Docker networking so the analytics container can reach
the StalStats database; `localhost` inside a container refers to that container.

When configured, StalStats is the exclusive token source (no fallback to a local
key on database errors). Non-expired accounts without `reauth_required_at` are
loaded and decrypted in memory; the pool reloads before requests at most once per
minute. Newly refreshed token values automatically replace old ones. Unchanged
401-disabled tokens remain disabled. StalStats itself owns OAuth token refresh;
this service never changes accounts or rotates refresh tokens. Run the existing
StalStats refresher alongside it. An empty/unavailable pool pauses collection
through the normal retry cycle; the last successful market snapshot stays visible.

Production connection and deployment are not configured by this repository.

### Existing VPS configuration

The StalStats deployment documentation identifies `/root/ScStatsBot/config/.env`
and the database container `scstats_db`. `compose.stalstats.yml` mounts that file
read-only. Only DATABASE_URL and EXBO_TOKEN_ENCRYPTION_KEY are used; the database
hostname is resolved as `scstats_db`, while analytics keeps its own database.
The original environment file is never copied into this repository.

Find the existing network on the VPS:

```bash
docker inspect scstats_db --format '{{json .NetworkSettings.Networks}}'
```

Set `STALSTATS_NETWORK` to that network name in the analytics private `.env`, then:

```bash
docker compose -f compose.yml -f compose.stalstats.yml up -d --build
```

Create the analytics `.env` from `.env.example` first. Leave local API tokens blank
when using StalStats integration. This deployment remains bound to localhost:8010.
The overlay does not restart or modify StalStats services.

## Terminal dashboard

On the VPS: `cd /root/stalstats-auction-analytics && python3 cli.py`.
Default item is the large gift (`q0ng6`). Examples:

```bash
python3 cli.py --item j0gv7 --clusters 1,10,100,500 --step 1000
python3 cli.py --item q0ng6 --quantity 100 --units
watch -n 30 python3 cli.py --item q0ng6
```

The CLI calls only the local API and never reads credentials.

## Telegram bot

The bot supports private chats only and requires an explicit allowlist of numeric
Telegram user IDs. Set TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_IDS (comma-separated)
in the private .env. It does not read StalStats OAuth credentials.

```bash
docker compose -f compose.yml -f compose.stalstats.yml -f compose.telegram.yml up -d --build telegram
```

Commands: /summary, /on, /off, /every 30, /clusters 1,10,100,500, /step 1000,
/settings, /help. The configured interval is the delivery interval; sales always
cover the last hour. Subscription settings survive container restarts in a named
volume. Delivery starts after the first interval following /on. Bot requests do
not trigger auction scans. Do not run two pollers with the same bot token.
