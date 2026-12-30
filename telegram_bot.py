"""Telegram summaries. Run separately: python telegram_bot.py."""
import asyncio
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
import httpx

ITEMS={'nknq6':'Скромный','4k31p':'Маленький','krzv0':'Обычный','q0ng6':'Большой','j0gv7':'Огромный'}
DEFAULT={'minutes':30,'clusters':[1,10,100,500],'step':1000,'enabled':False}

def storage():
    db=sqlite3.connect(os.getenv('TELEGRAM_STATE_DB','telegram-state.sqlite3'))
    db.execute('CREATE TABLE IF NOT EXISTS subscriptions(chat INTEGER PRIMARY KEY, settings TEXT NOT NULL, next REAL NOT NULL)')
    return db

def read(db,chat):
    row=db.execute('SELECT settings FROM subscriptions WHERE chat=?',(chat,)).fetchone()
    return json.loads(row[0]) if row else DEFAULT.copy()

def save(db,chat,settings):
    with db:db.execute('INSERT OR REPLACE INTO subscriptions VALUES(?,?,?)',(chat,json.dumps(settings),time.time()+settings['minutes']*60))

async def summary(api,base,settings):
    parts=['📊 StalStats · RU · цены за штуку']
    for item,name in ITEMS.items():
        lines=['🎁 '+name+' подарок']
        for size in settings['clusters']:
            r=await api.get(base+'/api/current',params={'item':item,'region':'RU','quantity':size});r.raise_for_status();rows=r.json()
            if not rows:lines.append(f'{size} шт.: нет снимка');continue
            row=rows[-1];age=max(0,int((datetime.now(timezone.utc)-datetime.fromisoformat(row['time'])).total_seconds()/60))
            lines.append(f'{size} шт.: мед. {row["median"]:,.0f} ₽ · мин. {row["minimum"]:,.0f} ₽ · {row["lots"]} лотов · {age} мин назад'.replace(',',' '))
        r=await api.get(base+'/api/sales',params={'item':item,'step':settings['step']});r.raise_for_status();data=r.json()
        bins=data['bins'];lines.append(f'Продажи за час: {sum(b["sales"] for b in bins)} сделок / {sum(b["units"] for b in bins)} шт.')
        for b in sorted(bins,key=lambda b:b['sales'],reverse=True)[:3]:
            lines.append(f'  {b["low"]:,.0f}–<{b["high"]:,.0f} ₽: {b["sales"]} сделок'.replace(',',' '))
        if not bins:lines.append('История продаж пока отсутствует')
        parts.append('\n'.join(lines))
    parts.append('Дорогие выбросы исключены. API может задерживать данные.')
    return '\n\n'.join(parts)

HELP='''📊 Сводки StalStats
/summary — сводка сейчас
/on — включить рассылку
/off — выключить
/every 30 — интервал в минутах (5–1440)
/clusters 1,10,100,500 — размеры лотов (до 8)
/step 1000 — шаг цены гистограммы
/settings — ваши настройки
/help — команды'''

async def run():
    token=os.environ.get('TELEGRAM_BOT_TOKEN','').strip()
    allowed={int(v) for v in os.getenv('TELEGRAM_ALLOWED_USER_IDS','').split(',') if v.strip()}
    if not token or not allowed:raise SystemExit('Set TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_IDS')
    base=os.getenv('ANALYTICS_API_URL','http://127.0.0.1:8010').rstrip('/')
    db=storage();offset=0
    async with httpx.AsyncClient(timeout=45) as tg,httpx.AsyncClient(timeout=20) as api:
        async def call(method,**payload):
            # Do not log HTTP exceptions: Telegram URLs contain the bot token.
            r=await tg.post(f'https://api.telegram.org/bot{token}/{method}',json=payload)
            data=r.json()
            if not data.get('ok'):raise RuntimeError('telegram_request_failed')
            return data['result']
        async def send(chat,text):
            for start in range(0,len(text),3800):await call('sendMessage',chat_id=chat,text=text[start:start+3800])
        async def report(chat,settings):
            try:await send(chat,await summary(api,base,settings))
            except Exception:await send(chat,'Не удалось получить сводку. Попробуйте позже.')
        while True:
            try:
                updates=await call('getUpdates',offset=offset,timeout=10,allowed_updates=['message'])
                for update in updates:
                    offset=update['update_id']+1
                    m=update.get('message',{});user=m.get('from',{}).get('id');chat=m.get('chat',{}).get('id')
                    if user not in allowed or m.get('chat',{}).get('type')!='private':continue
                    text=m.get('text','').strip().split(maxsplit=1)
                    if not text:continue
                    command=text[0].split('@')[0];arg=text[1] if len(text)>1 else '';settings=read(db,chat)
                    try:
                        if command=='/summary':await report(chat,settings);continue
                        if command in ('/on','/off'):settings['enabled']=command=='/on'
                        elif command=='/every':
                            value=int(arg)
                            if not 5<=value<=1440:raise ValueError()
                            settings['minutes']=value
                        elif command=='/step':
                            value=int(arg)
                            if not 1<=value<=100000000:raise ValueError()
                            settings['step']=value
                        elif command=='/clusters':
                            values=list(dict.fromkeys(int(v) for v in arg.split(',')))
                            if not 1<=len(values)<=8 or any(v<1 or v>1000000 for v in values):raise ValueError()
                            settings['clusters']=values
                        elif command=='/settings':
                            await send(chat,f'Рассылка: {"включена" if settings["enabled"] else "выключена"}\nИнтервал: {settings["minutes"]} мин\nКластеры: {settings["clusters"]}\nШаг цены: {settings["step"]} ₽');continue
                        else:await send(chat,HELP);continue
                        save(db,chat,settings);await send(chat,'✅ Настройки сохранены. /settings')
                    except ValueError:await send(chat,'Некорректное значение. /help')
                for chat,raw,due in db.execute('SELECT chat,settings,next FROM subscriptions').fetchall():
                    settings=json.loads(raw)
                    if chat in allowed and settings['enabled'] and due<=time.time():
                        await report(chat,settings);save(db,chat,settings)
            except Exception:
                print('Telegram cycle failed; retrying in 10 seconds',flush=True)
                await asyncio.sleep(10)

if __name__=='__main__':
    try:asyncio.run(run())
    except KeyboardInterrupt:pass
