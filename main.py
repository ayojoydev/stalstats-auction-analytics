import os
import asyncio
from contextlib import suppress
import collector
import sales
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from statistics import median
import psycopg
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ITEMS = {"nknq6": "Скромный подарок", "4k31p": "Маленький подарок", "krzv0": "Обычный подарок", "q0ng6": "Большой подарок", "j0gv7": "Огромный подарок"}

def connect():
    return psycopg.connect(os.environ['DATABASE_URL'])

@asynccontextmanager
async def lifespan(app):
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS observations (
        region text NOT NULL, item text NOT NULL, lot_id text NOT NULL,
        quantity integer NOT NULL CHECK(quantity > 0), price numeric NOT NULL CHECK(price > 0),
        first_seen timestamptz NOT NULL DEFAULT now(),
        UNIQUE(region,item,lot_id,quantity,price))''')
        db.execute('CREATE INDEX IF NOT EXISTS observations_lookup ON observations(region,item,quantity,first_seen)')
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS market_current(region text,item text,quantity int,median numeric,minimum numeric,lots int,updated timestamptz, PRIMARY KEY(region,item,quantity))')
    sales.initialize()
    sales_task = asyncio.create_task(sales.run(ITEMS))
    task = asyncio.create_task(collector.run(ITEMS, ingest, Snapshot, Lot))
    try:
        yield
    finally:
        sales_task.cancel()
        with suppress(asyncio.CancelledError):
            await sales_task
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

app = FastAPI(title='StalStats Auction — local', lifespan=lifespan)

class Lot(BaseModel):
    id: str = Field(min_length=1,max_length=200)
    quantity: int = Field(gt=0)
    price: int = Field(gt=0)

class Snapshot(BaseModel):
    region: str = Field(default='RU',pattern='^[A-Za-z]{2,10}$')
    item: str = Field(min_length=1,max_length=100)
    lots: list[Lot] = Field(max_length=100000)

@app.get('/')
def home():
    return FileResponse('index.html')

@app.get('/api/items')
def items():
    return ITEMS

@app.post('/api/snapshots')
def ingest(snapshot: Snapshot):
    accepted = excluded = pending = 0
    region = snapshot.region.upper()
    with connect() as db:
        db.execute("DELETE FROM observations WHERE first_seen < now() - interval '30 days'")
        db.execute('DELETE FROM market_current WHERE region=%s AND item=%s',(region,snapshot.item))
        for quantity in {lot.quantity for lot in snapshot.lots}:
            group = [lot for lot in snapshot.lots if lot.quantity == quantity]
            # Count each distinct lot once in the baseline, rather than each poll.
            rows = db.execute('''SELECT DISTINCT ON (lot_id) price / quantity, first_seen FROM observations
                WHERE region=%s AND item=%s AND quantity=%s AND first_seen >= now()-interval '1 day'
                ORDER BY lot_id,first_seen DESC''', (region,snapshot.item,quantity)).fetchall()
            hourly = [float(p) for p,t in rows if (datetime.now(timezone.utc)-t).total_seconds() <= 3600]
            prices = hourly if len(hourly)>=10 else [float(p) for p,t in rows]
            if len(prices)<10:
                prices = [lot.price/lot.quantity for lot in {lot.id:lot for lot in group}.values()]
            if len(prices)<10:
                pending += len(group)
                continue
            ceiling = median(prices)*1.5
            filtered=[lot for lot in group if lot.price/lot.quantity<=ceiling]
            if filtered:
                unit_prices=[lot.price/lot.quantity for lot in filtered]
                db.execute('INSERT INTO market_current VALUES(%s,%s,%s,%s,%s,%s,now())', (region,snapshot.item,quantity,median(unit_prices),min(unit_prices),len(filtered)))
            for lot in group:
                if lot.price/lot.quantity > ceiling:
                    excluded += 1
                    continue
                result = db.execute('''INSERT INTO observations(region,item,lot_id,quantity,price)
                    VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''', (region,snapshot.item,lot.id,quantity,lot.price))
                accepted += result.rowcount
    return dict(accepted=accepted,excluded=excluded,pending=pending)

@app.get('/api/history')
def history(item: str, region: str='RU', quantity: int=1):
    with connect() as db:
        rows = db.execute('''SELECT date_trunc('hour',first_seen) AS hour,
          percentile_cont(0.5) WITHIN GROUP (ORDER BY price/quantity), min(price/quantity),count(*)
          FROM observations WHERE region=%s AND item=%s AND quantity=%s
          AND first_seen >= now()-interval '30 days' GROUP BY hour ORDER BY hour''',
          (region.upper(),item,quantity)).fetchall()
    return [dict(time=t.isoformat(),median=float(m),minimum=float(n),lots=c) for t,m,n,c in rows]

@app.get('/api/collector')
def collector_status():
    return collector.status

@app.get('/api/sales')
def sales_chart(item: str, region: str='RU', step: int=1000, quantity: int=0):
    from fastapi import HTTPException
    if step<1 or quantity<0:
        raise HTTPException(422,'Invalid bin width or quantity')
    with connect() as db:
        bins=db.execute("""SELECT floor(price/quantity/%s)*%s,count(*),sum(quantity)
          FROM sales WHERE region=%s AND item=%s AND time>=now()-interval '1 hour'
          AND (%s=0 OR quantity=%s) GROUP BY 1 ORDER BY 1""",(step,step,region.upper(),item,quantity,quantity)).fetchall()
        trend=db.execute("""SELECT date_bin(interval '5 minutes',time,timestamptz '2000-01-01'),
          percentile_cont(0.5) WITHIN GROUP(ORDER BY price/quantity),count(*) FROM sales
          WHERE region=%s AND item=%s AND time>=now()-interval '1 day' AND (%s=0 OR quantity=%s)
          GROUP BY 1 ORDER BY 1""",(region.upper(),item,quantity,quantity)).fetchall()
    return dict(bins=[dict(low=float(l),high=float(l)+step,sales=n,units=int(u)) for l,n,u in bins],
      trend=[dict(time=t.isoformat(),price=float(p),sales=n) for t,p,n in trend],
      status=sales.status.get(item,{'state':'waiting'}) if region.upper()=='RU' else {'state':'not_collected'})

@app.get('/api/current')
def current(item: str, region: str='RU', quantity: int=1):
    with connect() as db:
        row=db.execute('SELECT updated,median,minimum,lots FROM market_current WHERE region=%s AND item=%s AND quantity=%s',(region.upper(),item,quantity)).fetchone()
    return [] if row is None else [dict(time=row[0].isoformat(),median=float(row[1]),minimum=float(row[2]),lots=row[3])]
@app.get('/api/growth')
def growth(item: str):
    with connect() as db:
        coverage=db.execute('SELECT started,updated FROM sales_coverage WHERE item=%s',(item,)).fetchone()
        earliest,latest=db.execute("SELECT min(time),max(time) FROM sales WHERE item=%s AND region='RU'",(item,)).fetchone()
        historical=False
        if coverage:
            start,end=coverage
            if earliest and earliest<start:
                start=earliest
                historical=True
        elif earliest:
            start,end=earliest,datetime.now(timezone.utc)
            historical=True
        else:
            return dict(comparable=False,updated=None,clusters=[],historical=False)
        rows=db.execute("""SELECT quantity, time >= %s-interval '1 hour' AS recent,
          count(*),sum(quantity),percentile_cont(0.5) WITHIN GROUP(ORDER BY price/quantity)
          FROM sales WHERE item=%s AND region='RU' AND time>=%s-interval '2 hours' AND time<%s
          GROUP BY quantity,recent""",(end,item,end,end)).fetchall()
    groups={}
    for quantity,recent,count,units,price in rows:
        empty=lambda:dict(sales=0,units=0,median=None)
        row=groups.setdefault(quantity,dict(quantity=quantity,current=empty(),previous=empty()))
        row['current' if recent else 'previous']=dict(sales=count,units=int(units),median=float(price))
    return dict(comparable=(end-start).total_seconds()>=7200,updated=end.isoformat(),clusters=list(groups.values()),historical=historical)
