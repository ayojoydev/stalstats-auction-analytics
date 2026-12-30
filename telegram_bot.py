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
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS bot_users(user_id INTEGER PRIMARY KEY, first_seen REAL, last_seen REAL, interactions INTEGER NOT NULL DEFAULT 0)')
        # Legacy subscriptions establish existence, not historical activity.
        db.execute('INSERT OR IGNORE INTO bot_users(user_id) SELECT chat FROM subscriptions')
    return db

def record_activity(db,user_id,now=None):
    now=time.time() if now is None else now
    with db:
        db.execute("""INSERT INTO bot_users VALUES(?,?,?,1)
          ON CONFLICT(user_id) DO UPDATE SET
          first_seen=coalesce(bot_users.first_seen,excluded.first_seen),
          last_seen=excluded.last_seen, interactions=bot_users.interactions+1""",(user_id,now,now))

def user_stats(db,now=None):
    now=time.time() if now is None else now
    total,daily,weekly=db.execute("""SELECT count(*),
        coalesce(sum(last_seen>=?),0),coalesce(sum(last_seen>=?),0) FROM bot_users""",(now-86400,now-7*86400)).fetchone()
    enabled=sum(bool(json.loads(row[0]).get('enabled')) for row in db.execute('SELECT settings FROM subscriptions'))
    return dict(total=total,active_24h=daily,active_7d=weekly,subscriptions=enabled)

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

def keyboard(chat=None):
    def button(text,data):return {'text':text,'callback_data':data}
    result={'inline_keyboard':[
      [button('📊 Сводка сейчас','summary')],
      [button('▶ Включить','on'),button('⏸ Выключить','off')],
      [button('Период отправки','menu_interval'),button('Размеры лотов','menu_clusters')],
      [button('Шаг цены','menu_step'),button('Мои настройки','settings')],
      [button('📈 Динамика спроса и цен','growth')]]}
    if str(chat) in os.getenv('TELEGRAM_ADMIN_IDS','').split(','):
        result['inline_keyboard'].append([button('🔐 Статистика бота','admin_stats')])
    return result

def submenu(kind):
    choices={
      'interval':[('5 минут','every 5'),('15 минут','every 15'),('30 минут','every 30'),('1 час','every 60'),('3 часа','every 180'),('Сутки','every 1440')],
      'clusters':[('Все: 1 / 10 / 100 / 500','clusters 1,10,100,500'),('Только 1','clusters 1'),('Только 10','clusters 10'),('Только 100','clusters 100'),('Только 500','clusters 500')],
      'step':[('100 ?','step 100'),('500 ?','step 500'),('1 000 ?','step 1000'),('5 000 ?','step 5000')]}
    return {'inline_keyboard':[[{'text':text,'callback_data':data}] for text,data in choices[kind]]+[[{'text':'⬅ Главное меню','callback_data':'home'}]]}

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
    if not token:raise SystemExit('Set TELEGRAM_BOT_TOKEN')
    base=os.getenv('ANALYTICS_API_URL','http://127.0.0.1:8010').rstrip('/')
    db=storage();offset=0
    async with httpx.AsyncClient(timeout=45) as tg,httpx.AsyncClient(timeout=20) as api:
        async def call(method,**payload):
            # Do not log HTTP exceptions: Telegram URLs contain the bot token.
            r=await tg.post(f'https://api.telegram.org/bot{token}/{method}',json=payload)
            data=r.json()
            if not data.get('ok'):raise RuntimeError('telegram_error_'+str(data.get('error_code',0)))
            return data['result']
        async def send(chat,text,reply_markup=None):
            chunks=[text[i:i+3800] for i in range(0,len(text),3800)]
            for i,chunk in enumerate(chunks):
                payload={'chat_id':chat,'text':chunk}
                if i==len(chunks)-1:payload['reply_markup']=reply_markup or keyboard(chat)
                await call('sendMessage',**payload)
        pending={}
        async def report(chat,settings):
            try:
                from summary_image import render
                png=await render(api,base,settings,ITEMS)
                response=await tg.post(f'https://api.telegram.org/bot{token}/sendPhoto',
                    data={'chat_id':str(chat),'reply_markup':json.dumps(keyboard(chat)),'caption':'StalStats | RU'},
                    files={'photo':('stalstats.png',png,'image/png')})
                if not response.json().get('ok'):raise RuntimeError('photo_failed')
            except Exception:await send(chat,'Не удалось получить сводку. Попробуйте позже.')
        def launch_report(chat,settings):
            if chat not in pending or pending[chat].done():
                pending[chat]=asyncio.create_task(report(chat,settings.copy()))
        while True:
            try:
                updates=await call('getUpdates',offset=offset,timeout=10,allowed_updates=['message','callback_query'])
                for update in updates:
                    offset=update['update_id']+1
                    query=update.get('callback_query')
                    m=query.get('message',{}) if query else update.get('message',{})
                    user=(query.get('from',{}) if query else m.get('from',{})).get('id')
                    chat=m.get('chat',{}).get('id')
                    authorized=m.get('chat',{}).get('type')=='private'
                    if query:
                        await call('answerCallbackQuery',callback_query_id=query['id'],text='' if authorized else 'Нет доступа')
                    if not authorized:continue
                    record_activity(db,user)
                    raw=query.get('data','') if query else m.get('text','')
                    if query and raw.startswith('menu_'):
                        kind=raw.removeprefix('menu_')
                        if kind in ('interval','clusters','step'):
                            titles={'interval':'Как часто отправлять сводку?','clusters':'Какие размеры лотов показывать?','step':'Выберите шаг цены'}
                            await send(chat,titles[kind],submenu(kind))
                        continue
                    if query and raw=='home':await send(chat,'📊 StalStats · главное меню');continue
                    text=raw.strip().split(maxsplit=1)
                    if not text:continue
                    command='/'+text[0].lstrip('/').split('@')[0]
                    arg=text[1] if len(text)>1 else '';settings=read(db,chat)
                    try:
                        if command=='/admin_stats':
                            if str(user) not in os.getenv('TELEGRAM_ADMIN_IDS','').split(','):
                                await send(chat,'Нет доступа');continue
                            stats=user_stats(db)
                            await send(chat,f'👥 Пользователей: {stats["total"]}\nЗа 24 часа: {stats["active_24h"]}\nЗа 7 дней: {stats["active_7d"]}\nРассылок включено: {stats["subscriptions"]}');continue
                        if command=='/growth':
                            from growth import report
                            try:await send(chat,await report(api,base,settings,ITEMS))
                            except Exception:await send(chat,'Динамика временно недоступна. Попробуйте позже.')
                            continue
                        if command=='/summary':launch_report(chat,settings);continue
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
                    if settings['enabled'] and due<=time.time():
                        launch_report(chat,settings);save(db,chat,settings)
            except Exception as exc:
                print('Telegram cycle failed: '+type(exc).__name__+'; retrying in 2 seconds',flush=True)
                await asyncio.sleep(2)

if __name__=='__main__':
    import sys
    if '--stats' in sys.argv:
        db=storage()
        print(json.dumps(user_stats(db)))
        db.close()
        raise SystemExit(0)
    try:asyncio.run(run())
    except KeyboardInterrupt:pass
