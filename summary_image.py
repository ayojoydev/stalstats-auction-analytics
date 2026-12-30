"""Server-side PNG summary; no external rendering services."""
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

async def render(api,base,settings,items):
    import asyncio
    async def get(path,params):
        r=await api.get(base+path,params=params);r.raise_for_status();return r.json()
    async def group(item,name):
        values=await asyncio.gather(*(get('/api/current',{'item':item,'quantity':size}) for size in settings['clusters']),get('/api/sales',{'item':item,'step':settings['step']}))
        return name,list(zip(settings['clusters'],values[:-1])),values[-1]
    groups=await asyncio.gather(*(group(item,name) for item,name in items.items()))
    return await asyncio.to_thread(draw,groups,settings)

def draw(groups,settings):
    def font(n,bold=False):
        return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf',n)
    def num(n):return f'{n:,.0f}'.replace(',',' ')
    block=105+len(settings['clusters'])*30+130
    image=Image.new('RGB',(1400,155+len(groups)*block+70),'#101820');d=ImageDraw.Draw(image)
    d.text((35,22),'STALSTATS · АУКЦИОН',font=font(32,True),fill='#63d4ff')
    d.text((35,72),'RU · цены за штуку · '+datetime.now(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y %H:%M МСК'),font=font(20),fill='#b5c5d5')
    y=130
    for index,(name,rows,data) in enumerate(groups):
        d.rounded_rectangle((24,y,1376,y+block-12),radius=15,fill='#1d2935' if index%2==0 else '#273541')
        d.text((44,y+12),name+' подарок',font=font(25,True),fill='white')
        columns=[44,230,510,820,1030]
        headers=['\u041b\u043e\u0442, \u0448\u0442.','\u041c\u0435\u0434\u0438\u0430\u043d\u0430 \u20bd/\u0448\u0442.','\u041c\u0438\u043d\u0438\u043c\u0443\u043c \u20bd/\u0448\u0442.','\u041b\u043e\u0442\u043e\u0432','\u0421\u043d\u0438\u043c\u043e\u043a, \u041c\u0421\u041a']
        for x,title in zip(columns,headers):d.text((x,y+52),title,font=font(18),fill='#8ea4b7')
        ry=y+85
        for size,values in rows:
            if values:
                r=values[-1];stamp=datetime.fromisoformat(r['time']).astimezone(ZoneInfo('Europe/Moscow')).strftime('%d.%m %H:%M')
                values=[str(size),num(r['median']),num(r['minimum']),str(r['lots']),stamp]
            else:values=[str(size),'нет снимка','—','—','—']
            for x,value in zip(columns,values):d.text((x,ry),value,font=font(20),fill='#e8f0f7')
            ry+=30
        bins=data['bins'];total=sum(b['sales'] for b in bins)
        d.text((44,ry+8),f'Продажи за час: {total} сделок · топ-3 диапазона цены',font=font(18),fill='#63d4ff')
        top=sorted(bins,key=lambda b:b['sales'],reverse=True)[:3];peak=max((b['sales'] for b in top),default=1) or 1
        for n,b in enumerate(top):
            by=ry+38+n*24
            d.text((44,by),f'{num(b["low"])}–<{num(b["high"])} ₽',font=font(17),fill='#d1dce7')
            width=max(2,int(b['sales']/peak*530));d.rectangle((430,by+3,430+width,by+19),fill='#36bada')
            d.text((980,by),str(b['sales'])+' сделок',font=font(17),fill='white')
        if not bins:d.text((44,ry+42),'История продаж ещё не загружена',font=font(18),fill='#a8b7c5')
        y+=block
    d.text((35,y+7),'Дорогие выбросы исключены · API может задерживать данные',font=font(18),fill='#9db0c0')
    output=BytesIO();image.save(output,format='PNG');return output.getvalue()
