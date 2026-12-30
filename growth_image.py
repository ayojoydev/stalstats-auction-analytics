"""PNG comparison of adjacent sales hours."""
import asyncio
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image,ImageDraw,ImageFont
from growth import change

async def render(api,base,settings,items):
    async def load(item,name):
        r=await api.get(base+'/api/growth',params={'item':item});r.raise_for_status();return name,r.json()
    groups=await asyncio.gather(*(load(i,n) for i,n in items.items()))
    return await asyncio.to_thread(draw,groups,settings)

def draw(groups,settings):
    def font(n,bold=False):return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf',n)
    def num(value):return '—' if value is None else f'{value:,.0f}'.replace(',',' ')
    block=150+len(settings['clusters'])*42
    im=Image.new('RGB',(1600,150+len(groups)*block+80),'#101820');d=ImageDraw.Draw(im)
    d.text((32,22),'STALSTATS · ДИНАМИКА СПРОСА И ЦЕН',font=font(30,True),fill='#63d4ff')
    d.text((32,72),'Последний час против предыдущего · RU · '+datetime.now(ZoneInfo('Europe/Moscow')).strftime('%d.%m %H:%M МСК'),font=font(21),fill='#b5c5d5')
    columns=[44,180,360,540,720,930,1190,1410]
    headers=['Лот, шт.','Сделок было','Стало','Изм.','Штук стало','Цена была','Цена стала','Изм.']
    y=130
    for index,(name,data) in enumerate(groups):
        d.rounded_rectangle((24,y,1576,y+block-12),radius=15,fill='#1d2935' if index%2==0 else '#273541')
        d.text((44,y+12),name+' подарок',font=font(25,True),fill='white')
        stamp=data.get('updated')
        if stamp:
            end=datetime.fromisoformat(stamp).astimezone(ZoneInfo('Europe/Moscow'))
            from datetime import timedelta
            period=f'{(end-timedelta(hours=2)):%H:%M}–{(end-timedelta(hours=1)):%H:%M} → {(end-timedelta(hours=1)):%H:%M}–{end:%H:%M} МСК'
            d.text((44,y+50),period,font=font(18),fill='#9fb4c5')
        for x,title in zip(columns,headers):d.text((x,y+82),title,font=font(18),fill='#9fb4c5')
        ry=y+112
        if not data['comparable']:
            d.text((44,ry),'Недостаточно истории для сравнения двух часов',font=font(20),fill='#f5cb81')
        else:
            by_size={r['quantity']:r for r in data['clusters']}
            for size in settings['clusters']:
                row=by_size.get(size,{'current':{'sales':0,'units':0,'median':None},'previous':{'sales':0,'units':0,'median':None}})
                now,before=row['current'],row['previous']
                values=[str(size),num(before['sales']),num(now['sales']),change(now['sales'],before['sales']),num(now['units']),num(before['median']),num(now['median']),change(now['median'],before['median']) if now['median'] is not None else '—']
                for n,(x,value) in enumerate(zip(columns,values)):
                    color='#5cdbad' if n in (3,7) and value.startswith('+') else '#fa9b9b' if n in (3,7) and value.startswith('-') else '#e8f0f7'
                    d.text((x,ry),value,font=font(20),fill=color)
                ry+=42
        if data.get('historical'):d.text((44,y+block-42),'Старые записи учтены; полнота прошлых периодов не подтверждена',font=font(16),fill='#f5cb81')
        y+=block
    d.text((32,y+8),'Цены за штуку · дорогие выбросы исключены · «—» — нет базы для процента · API может задерживать данные',font=font(18),fill='#9fb4c5')
    output=BytesIO();im.save(output,format='PNG');return output.getvalue()
