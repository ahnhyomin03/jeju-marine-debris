import json,math,pandas as pd
import os
S=os.path.dirname(os.path.abspath(__file__))+'/'
R=os.path.abspath(S+'..')+'/'
base=json.load(open(S+'built.json'))
LON0,LAT0=126.10,33.62;c=math.cos(math.radians(33.35));K=1450
P=lambda lo,la:((lo-LON0)*c*K,(LAT0-la)*K)
cent=pd.read_csv(R+'data/gis/jeju_coastline_centroids.csv',encoding='utf-8-sig').set_index('segment_id')
g=json.load(open(R+'data/gis/jeju_coastline_segments.geojson'))
r=pd.read_csv(R+'data/processed/optimization/optimized_routes.csv',encoding='utf-8-sig')
sch=pd.read_csv(R+'data/processed/optimization/recommended_schedule.csv',encoding='utf-8-sig')
zones={}
def view(pts,m=28):
    xs=[p[0] for p in pts];ys=[p[1] for p in pts]
    x0,x1,y0,y1=min(xs)-m,max(xs)+m,min(ys)-m,max(ys)+m
    w,h=x1-x0,y1-y0
    if w/h<1.25: cx=(x0+x1)/2;w=h*1.25;x0=cx-w/2;x1=cx+w/2
    if w/h>1.9: cy=(y0+y1)/2;h=w/1.9;y0=cy-h/2;y1=cy+h/2
    return x0,y0,x1,y1
def coastpath(x0,y0,x1,y1):
    d=[]
    for f in g['features']:
        co=f['geometry']['coordinates'];pp=[P(*q) for q in co[::3]]
        if not pp or not any(x0-100<=x<=x1+100 and y0-100<=y<=y1+100 for x,y in pp): continue
        d.append('M'+'L'.join(f'{x:.1f},{y:.1f}' for x,y in pp))
    return ''.join(d)
for z,gz in r.groupby('depot_zone'):
    rounds={}
    for rd,gr in gz.groupby('round'):
        gr=gr.sort_values('visit_order')
        pts=[P(cent.loc[s,'lon'],cent.loc[s,'lat']) for s in gr.segment_id]
        row=sch[(sch.zone==z)&(sch['라운드']==rd)].iloc[0]
        x0,y0,x1,y1=view(pts)
        rounds[int(rd)]=dict(pts=[[round(x),round(y)] for x,y in pts],bbox=[round(x0),round(y0),round(x1-x0),round(y1-y0)],coast=coastpath(x0,y0,x1,y1),n=len(pts),date=row['추천 수거일'],minutes=float(row['예상 소요시간(분)']),cost=int(row['예상 비용(원, 인건비+장비비)']),people=int(row['투입인원(명)']))
    sr=sch[sch.zone==z].iloc[0]
    zones[z]=dict(rounds=rounds,rank=int(sr['우선순위 순위']),conf=sr['데이터 신뢰도(실측/추정)'])
other=[dict(zone=row['zone'],rank=int(row['우선순위 순위']),cost=int(row['예상 비용(원, 인건비+장비비)']),people=int(row['투입인원(명)']),conf=row['데이터 신뢰도(실측/추정)']) for _,row in sch[sch['라운드'].isna()].iterrows()]
south=json.load(open(S+'south.json'))
pos2={'대정읍':(33.225,126.250),'안덕면':(33.245,126.320),'예래동':(33.245,126.400),'남원읍':(33.275,126.700),'표선면':(33.325,126.830),'성산읍':(33.440,126.920)}
for a in south:
    a['x'],a['y']=[round(v) for v in P(pos2[a['name']][1],pos2[a['name']][0])]
json.dump(dict(coast=base['coast'],areas=base['areas'],south=south,zones=zones,reduced=other),open(S+'data.json','w'),ensure_ascii=False,separators=(',',':'))
import os;print(os.path.getsize('data.json'),{z:{r:v['bbox'] for r,v in zz['rounds'].items()} for z,zz in zones.items()})
