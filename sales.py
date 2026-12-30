import token_pool
import asyncio, os, json, hashlib
from datetime import datetime, timezone, timedelta
from statistics import median
import httpx
import psycopg

status = {}
def db():
    return psycopg.connect(os.environ['DATABASE_URL'])
def initialize():
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS sales_coverage(item text PRIMARY KEY, started timestamptz, updated timestamptz)')
        c.execute('''CREATE TABLE IF NOT EXISTS sales(region text,item text,fingerprint text,quantity int,price numeric,time timestamptz, PRIMARY KEY(region,item,fingerprint))''')
        c.execute('CREATE INDEX IF NOT EXISTS sales_lookup ON sales(region,item,time)')
def save(item, entries):
    groups={}
    for e in entries:
        if e['amount']>0 and e['price']>0:
            groups.setdefault(e['amount'],[]).append(e)
    with db() as c:
        c.execute("INSERT INTO sales_coverage VALUES(%s,now(),now()) ON CONFLICT(item) DO UPDATE SET started=CASE WHEN sales_coverage.updated<now()-interval '1 hour' THEN now() ELSE sales_coverage.started END, updated=now()",(item,))
        c.execute("DELETE FROM sales WHERE time < now()-interval '30 days'")
        for quantity,group in groups.items():
            previous=c.execute("SELECT price/quantity FROM sales WHERE item=%s AND region='RU' AND quantity=%s AND time>=now()-interval '1 hour'",(item,quantity)).fetchall()
            if len(previous)<10:
                previous=c.execute("SELECT price/quantity FROM sales WHERE item=%s AND region='RU' AND quantity=%s AND time>=now()-interval '1 day'",(item,quantity)).fetchall()
            prices=[float(r[0]) for r in previous] if len(previous)>=10 else [e['price']/quantity for e in group]
            if len(prices)<10:
                continue
            ceiling=median(prices)*1.5
            occurrences={}
            for e in group:
                if e['price']/quantity>ceiling:
                    continue
                key=json.dumps(e,sort_keys=True)
                occurrences[key]=occurrences.get(key,0)+1
                fingerprint=hashlib.sha256((key+':'+str(occurrences[key])).encode()).hexdigest()
                c.execute("INSERT INTO sales VALUES('RU',%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(item,fingerprint,quantity,e['price'],e['time']))
async def run(items):
    token=os.environ.get('STALCRAFT_TOKEN','').strip()
    if not token and not os.environ.get('STALCRAFT_USER_TOKENS', '').strip() and not (os.environ.get('STALSTATS_DATABASE_URL') or os.environ.get('STALSTATS_CONFIG_FILE')):
        return
    async with token_pool.Client() as client:
        while True:
            for item in items:
                status[item]={'state':'loading','loaded':0}
                try:
                    entries=[]; offset=0
                    cutoff=datetime.now(timezone.utc)-timedelta(hours=1)
                    while True:
                        r=await client.get(f'https://eapi.stalcraft.net/ru/auction/{item}/history',params={'offset':offset,'limit':200,'additional':'true'})
                        r.raise_for_status(); page=r.json(); batch=page['prices']
                        entries.extend(e for e in batch if datetime.fromisoformat(e['time'].replace('Z','+00:00'))>=cutoff)
                        offset+=len(batch);status[item]['loaded']=offset
                        if offset>=page['total'] or (batch and datetime.fromisoformat(batch[-1]['time'].replace('Z','+00:00'))<cutoff):
                            break
                        if not batch or offset>100000:
                            raise ValueError('incomplete')
                        await asyncio.sleep(1)
                    await asyncio.to_thread(save,item,entries)
                    status[item]={'state':'ready','loaded':offset,'updated':datetime.now(timezone.utc).isoformat()}
                except httpx.HTTPStatusError as e:
                    status[item]={'state':'api_error','code':e.response.status_code}
                    if e.response.status_code in (401,403):return
                    if e.response.status_code==429:await asyncio.sleep(60)
                except Exception:
                    status[item]={'state':'failed'}
                await asyncio.sleep(2)
            await asyncio.sleep(300)
