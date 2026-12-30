"""Живая терминальная панель StalStats."""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import urlopen
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

ITEMS={'nknq6':'Скромный подарок','4k31p':'Маленький подарок','krzv0':'Обычный подарок','q0ng6':'Большой подарок','j0gv7':'Огромный подарок'}
STATES={'loading':'загрузка','ready':'готово','waiting':'ожидание','scanning':'сбор','sleeping':'пауза между обходами','failed':'ошибка сбора','scan_failed':'ошибка сбора','api_error':'ошибка API','waiting_for_token':'нет токенов','not_collected':'регион не собирается','ok':'готово'}
def number(v):return f'{v:,.0f}'.replace(',',' ')
def age(value):
    seconds=max(0,int((datetime.now(timezone.utc)-datetime.fromisoformat(value)).total_seconds()))
    return f'{seconds//60} мин {seconds%60:02} с'
def get(base,path,**params):
    with urlopen(base.rstrip('/')+path+'?'+urlencode(params),timeout=10) as r:return json.load(r)
def fetch(args):
    jobs={}
    result={'current':{},'sales':{},'errors':[]}
    with ThreadPoolExecutor(max_workers=8) as executor:
        jobs[executor.submit(get,args.base,'/api/collector')]=('collector',None)
        for item in ITEMS:
            jobs[executor.submit(get,args.base,'/api/sales',item=item,region=args.region,step=args.step,quantity=args.quantity)]=('sales',item)
            for size in args.sizes:
                jobs[executor.submit(get,args.base,'/api/current',item=item,region=args.region,quantity=size)]=('current',(item,size))
        for future,(kind,key) in jobs.items():
            try:
                value=future.result()
                if kind=='collector':result[kind]=value
                else:result[kind][key]=value
            except Exception:result['errors'].append((kind,key))
    return result

def render(data,args,previous):
    market=Table(expand=True,box=None,padding=(0,1))
    for title in ['Подарок','Лот, шт.','Медиана ₽/шт.','Мин. ₽/шт.','Лотов','Изм.','Давность']:market.add_column(title,justify='left' if title=='Подарок' else 'right')
    for gift_index,(item,name) in enumerate(ITEMS.items()):
        gift_style='white on grey15' if gift_index%2==0 else 'white on grey27'
        for n,size in enumerate(args.sizes):
            rows=data['current'].get((item,size),[])
            if not rows:
                market.add_row(name if n==0 else '',str(size),'—','—','—','—','нет снимка',style=gift_style);continue
            row=rows[-1];old=previous.get((item,size));delta='—'
            if old and old!=row['median']:delta=f'{(row["median"]/old-1)*100:+.1f}%'
            previous[(item,size)]=row['median']
            market.add_row(name if n==0 else '',str(size),number(row['median']),number(row['minimum']),number(row['lots']),delta,age(row['time']),style=gift_style)
        market.add_section()
    hist=Table.grid(expand=True);hist.add_column(ratio=1);hist.add_column(ratio=1)
    panels=[]
    for item,name in ITEMS.items():
        d=data['sales'].get(item)
        if d is None:panels.append(Panel('Нет связи с API',title=name,border_style='red'));continue
        bins=d['bins'];metric='units' if args.units else 'sales';total=sum(b[metric] for b in bins)
        peak=max((b[metric] for b in bins),default=1) or 1
        top=sorted(sorted(bins,key=lambda b:b[metric],reverse=True)[:6],key=lambda b:b['low'])
        lines=[Text(f'За час: {number(total)} '+('шт.' if args.units else 'сделок'),style='bold cyan')]
        for b in top:
            line=Text(f'{number(b["low"]):>9}–<{number(b["high"]):<9} ')
            line.append('█'*max(1,round(b[metric]/peak*16)),style='cyan');line.append(' '+number(b[metric]));lines.append(line)
        if not bins:lines.append(Text('Продажи ещё не загружены',style='dim'))
        state=d['status'];lines.append(Text('Сбор продаж: '+STATES.get(state['state'],state['state'])+' · '+str(state.get('loaded',0))+' записей',style='dim'))
        panels.append(Panel(Group(*lines),title=name,border_style='blue'))
    for i in range(0,len(panels),2):hist.add_row(*panels[i:i+2],*([Text('')] if i+1==len(panels) else []))
    c=data.get('collector',{});status=STATES.get(c.get('state'),'нет связи')
    if c.get('state')=='scanning':status+=' · '+ITEMS.get(c.get('item'),'')+f' · {c.get("loaded",0)}/{c.get("total") or "…"}'
    footer=f'RU · сборщик: {status} | экран: {datetime.now().astimezone().strftime("%H:%M:%S")} | обновление {args.interval:g} с | Ctrl+C — выход'
    if data['errors']:footer+=' | ошибок запросов: '+str(len(data['errors']))
    return Group(Panel('[bold cyan]STALSTATS[/]  /  АУКЦИОН  /  ПЯТЬ ПОДАРКОВ\n[dim]Цены за штуку · дорогие выбросы исключены · данные API поступают с задержкой[/]',border_style='cyan'),Panel(market,title='Активные предложения · изменение медианы с предыдущего обновления',border_style='cyan'),Panel(hist,title=f'Продажи за последний час · шаг {number(args.step)} ₽ · 6 самых активных диапазонов каждого подарка'),Text(footer,style='yellow'))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default='http://127.0.0.1:8010');p.add_argument('--region',default='RU')
    p.add_argument('--clusters',default='1,10,100,500');p.add_argument('--step',type=int,default=1000)
    p.add_argument('--quantity',type=int,default=0);p.add_argument('--units',action='store_true')
    p.add_argument('--fullscreen',action='store_true',help='Alternate screen without scrollback');p.add_argument('--interval',type=float,default=10);p.add_argument('--once',action='store_true',help='Вывести один снимок')
    args=p.parse_args()
    try:args.sizes=list(dict.fromkeys(int(q) for q in args.clusters.split(',')))
    except ValueError:p.error('Размеры кластеров должны быть целыми числами')
    if args.interval<2 or args.step<1 or args.quantity<0 or any(q<1 for q in args.sizes):p.error('Проверьте параметры: интервал от 2 с, цены и размеры положительные')
    console=Console();previous={}
    if args.once:console.print(render(fetch(args),args,previous));return
    try:
        if not args.fullscreen:
            while True:
                console.print(render(fetch(args),args,previous))
                time.sleep(args.interval)
        with Live(Panel('Подключение к аналитике…'),console=console,screen=True,auto_refresh=False,vertical_overflow='visible') as live:
            while True:
                live.update(render(fetch(args),args,previous),refresh=True)
                time.sleep(args.interval)
    except KeyboardInterrupt:console.print('[cyan]Панель закрыта. Фоновый сбор продолжает работать.[/]')
if __name__=='__main__':main()
