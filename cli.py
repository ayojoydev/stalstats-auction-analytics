"""Terminal dashboard using the local analytics API; Python standard library only."""
import argparse
import json
from urllib.parse import urlencode
from urllib.request import urlopen


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--item', default='q0ng6', help='Item API ID; default: large gift')
    p.add_argument('--region',default='RU')
    p.add_argument('--clusters',default='1,10,100,500')
    p.add_argument('--step',type=int,default=1000)
    p.add_argument('--quantity',type=int,default=0,help='Exact sale lot size; 0 means all')
    p.add_argument('--units',action='store_true',help='Histogram counts units instead of transactions')
    p.add_argument('--base',default='http://127.0.0.1:8010')
    args=p.parse_args()
    def get(path,**params):
        with urlopen(args.base.rstrip('/')+path+'?'+urlencode(params),timeout=15) as r:
            return json.load(r)
    try:
        names=get('/api/items')
        print('\n'+names.get(args.item,args.item)+' | '+args.region.upper())
        print('Collector:',json.dumps(get('/api/collector'),ensure_ascii=False))
        print('\nCURRENT OFFERS (unit prices)')
        print(f'{"Size":>8} {"Median":>14} {"Minimum":>14} {"Lots":>8}  Updated (UTC)')
        for size in dict.fromkeys(int(q.strip()) for q in args.clusters.split(',')):
            if size<=0:raise ValueError('Cluster sizes must be positive')
            rows=get('/api/current',item=args.item,region=args.region,quantity=size)
            if rows:
                r=rows[-1]
                print(f'{size:>8} {r["median"]:>14,.2f} {r["minimum"]:>14,.2f} {r["lots"]:>8}  {r["time"]}')
            else:print(f'{size:>8}  No complete snapshot')
        data=get('/api/sales',item=args.item,region=args.region,step=args.step,quantity=args.quantity)
        print('\nSALES LAST HOUR | '+('units' if args.units else 'transactions'))
        print('Sales collector:',json.dumps(data['status'],ensure_ascii=False))
        metric='units' if args.units else 'sales'
        maximum=max((b[metric] for b in data['bins']),default=1) or 1
        for b in data['bins']:
            label=f'{b["low"]:,.0f} <= price < {b["high"]:,.0f}'
            print(f'{label:>32} | {"#"*max(1,round(b[metric]/maximum*40))} {b[metric]:,}')
        if not data['bins']:print('No sales available for this filter yet.')
        print('\nPrices per unit; expensive outliers excluded. API records may be delayed.\n')
    except (OSError,ValueError,KeyError) as exc:
        p.exit(1,'Analytics unavailable: '+str(exc)+'\n')

if __name__=='__main__':main()
