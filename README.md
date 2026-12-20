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
