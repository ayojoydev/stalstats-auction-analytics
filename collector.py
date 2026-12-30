from __future__ import annotations
import token_pool
import asyncio
import hashlib
import json
import os
import httpx

status = {'state': 'waiting_for_token', 'region': 'RU'}

async def fetch_lots(client, item):
    lots = []
    offset = 0
    while True:
        response = await client.get(f'https://eapi.stalcraft.net/ru/auction/{item}/lots', params={
            'offset': offset, 'limit': 200, 'sort': 'time_created', 'order': 'asc', 'additional': 'true'})
        response.raise_for_status()
        page = response.json()
        batch = page['lots']
        lots.extend(batch)
        status.update(loaded=len(lots), total=page['total'])
        offset += len(batch)
        if offset >= page['total']:
            return lots
        if not batch or offset > 100000:
            raise ValueError('incomplete_snapshot')
        await asyncio.sleep(1)

async def run(items, ingest, Snapshot, Lot):
    token = os.environ.get('STALCRAFT_TOKEN', '').strip()
    if not token and not os.environ.get('STALCRAFT_USER_TOKENS', '').strip() and not (os.environ.get('STALSTATS_DATABASE_URL') or os.environ.get('STALSTATS_CONFIG_FILE')):
        return
    async with token_pool.Client() as client:
        while True:
            for item in items:
                status.clear()
                status.update(state='scanning', region='RU', item=item, loaded=0, total=None)
                try:
                    raw = await fetch_lots(client, item)
                    lots = []
                    for entry in raw:
                        if entry['buyoutPrice'] <= 0:
                            continue
                        # API has no lot ID. Identical listings may collapse; this is a fingerprint.
                        identity = {k: entry[k] for k in ('itemId','amount','startPrice','startTime','endTime','additional')}
                        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                        lots.append(Lot(id=fingerprint, quantity=entry['amount'], price=entry['buyoutPrice']))
                    result = await asyncio.to_thread(ingest, Snapshot(region='RU', item=item, lots=lots))
                    status.update(state='ok', received=len(raw), result=result)
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    status.update(state='api_error', code=code)
                    if code in (401,403):
                        return
                    if code == 429:
                        await asyncio.sleep(60)
                except Exception:
                    status.update(state='scan_failed')
                await asyncio.sleep(2)
            status.update(state='sleeping')
            await asyncio.sleep(300)
