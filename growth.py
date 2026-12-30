"""Compare sales in adjacent windows; never substitute offers for sales."""
from datetime import datetime,timezone

def change(current,previous):
    if previous is None or previous==0:return '—'
    return f'{(current/previous-1)*100:+.1f}%'

async def report(api,base,settings,items):
    lines=['📈 Последний час против предыдущего','Сделки · проданные штуки · медиана ₽/шт.']
    for item,name in items.items():
        r=await api.get(base+'/api/growth',params={'item':item});r.raise_for_status();data=r.json()
        lines.append('\n'+name+' подарок')
        if data.get('historical'):
            lines.append('С учётом старых записей; полнота прошлых периодов не подтверждена')
        if data['updated']:
            age=int((datetime.now(timezone.utc)-datetime.fromisoformat(data['updated'])).total_seconds()/60)
            lines.append(f'Данные обновлены {max(0,age)} мин назад')
        if not data['comparable']:
            lines.append('Недостаточно подтверждённой истории для сравнения двух часов');continue
        by_size={row['quantity']:row for row in data['clusters']}
        for size in settings['clusters']:
            row=by_size.get(size)
            if row is None:
                lines.append(f'{size} шт.: сделок не было');continue
            now=row['current'];before=row['previous']
            lines.append(f'{size} шт.: {now["sales"]} сделок ({change(now["sales"],before["sales"])}) · {now["units"]} шт.')
            if now['median'] is not None:
                lines.append(f'  Цена: {now["median"]:,.0f} ₽ ({change(now["median"],before["median"])})'.replace(',',' '))
    lines.append('\n— означает отсутствие базы для процента. Только продажи после фильтра выбросов; API может задерживать данные.')
    return '\n'.join(lines)
