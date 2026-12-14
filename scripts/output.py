"""Sculta scenes, export round trip, section drawings and audit records."""
import csv,shutil,subprocess,os,json
from html import escape
from pathlib import Path
import numpy as np
import trimesh
from project import require,write
from geometry import offset,union,cyl
from checks import export_check,port_curve_check

def mesh(s):
    m=s.as_original().simplify(.0001).to_mesh64()
    t=trimesh.Trimesh(vertices=m.vert_properties[:,:3].astype('float32'),faces=m.tri_verts,process=False)
    t.merge_vertices(digits_vertex=7)
    t.update_faces(t.area_faces>0)
    t.remove_unreferenced_vertices()
    require(t.is_volume,'Precision loss in export mesh')
    return t
def sculta(folder,src,*flags):
    cached=Path.home()/'.cache/sculta-loop/0.4.7/sculta.exe'
    exe=os.environ.get('SCULTA') or (str(cached) if cached.exists() else 'sculta')
    run=subprocess.run([exe,'eval','--json','--strict','--scene','--allow-import-dir',str(folder),*flags,src],cwd=folder,encoding='utf8',capture_output=True,timeout=100)
    if run.returncode:raise ValueError((run.stderr+run.stdout)[:800])
    data=json.loads(run.stdout)
    require(data['ok'] and not data.get('boolean_approximate'),'Sculta failed')
    for k,obj in data['parts'].items():
        require(obj['watertight'] and obj['consistent_winding'] and obj['signed_volume']>0 and not obj['non_manifold_edges'],'Invalid scene part '+k)
    return data.get('warnings',[])
def outputs(folder,j,report,sections):
    d=j['d'];centres=j['centres']
    with (folder/'sections.csv').open('w',newline='',encoding='utf8') as f:
        rows=csv.writer(f);rows.writerow(['path','s_mm','x','y','z','nominal_mm2','sample_mm2'])
        for name,ss in sections.items():rows.writerows([[name,*s] for s in ss])
    checks={}
    for name in ('body','water'):
        s=j[name];path=folder/(name+'.stl');mesh(s).export(path)
        checks[name]=export_check(path,s.volume(),s.bounding_box())
        if not checks[name]['ok']:report['issues'].append('reimport_'+name)
    if checks['body']['ok']:
        report['port_sections']=port_curve_check(folder/'body.stl',j)
        if not all(row['ok'] for row in report['port_sections']):report['issues'].append('port_section')
    report['exports']=checks
    report['ok']=not report['issues']
    write(folder/'check.json',report)
    if not report['ok']:return
    colors=dict(body='0.1,0.5,0.55',rotor='1,0.76,0.35',shaft='.65,.69,.79',front='.98,.41,.13',rear='.98,.41,.13',water='.04,.63,.83')
    colors['bushing']='.26,.62,.48'
    extra=['bushing'] if 'bushing' in j['ft'] else []
    parts={name:j[name] for name in ('body','water')}
    for k,v in j['ft'].items():
        if k!='post':parts[k]=union(offset(v,x) for x in centres)
    for k in ['body','water','rotor']:
        pieces=parts[k].split_by_plane((0,1,0),0)
        parts['long_'+k]=pieces[0]
    for k,s in parts.items():mesh(s).export(folder/(k+'.obj'),digits=13)
    def line(k,move=0,alpha=1):
        col=colors[k.split('_')[-1]]
        return f'{k} = load("{k}.obj") | move(0,0,{move}) | color({col},alpha={alpha})'
    def scene(n,lines,view='iso'):
        src=n+'.sculta';(folder/src).write_text('units("mm")\n'+'\n'.join(lines)+'\n',encoding='utf8')
        warnings=sculta(folder,src,'--out',n+'.glb','--render',n+'.png','--view',view,'--size','800')
        if warnings:report.setdefault('warnings',{})[n]=warnings
    scene('assembly',[line('body',alpha=.18)]+[line(k) for k in ['rotor','shaft','front','rear']+extra])
    scene('open',[line('body',33),line('rotor',5)]+[line(k) for k in ['shaft','front','rear']+extra])
    scene('channels',[line('water')])
    scene('long',[line('long_body'),line('long_rotor'),line('shaft')],'front')
    # Avoid very thin facets at coincident edges in the display cut.
    for delta in [.037,-.085,.25,-.32,.62,-.75,1.22]:
        try:
            normal=(1,.018*j['sign'],.012)
            plane=centres[-1]+delta
            for k in ['body','water']:
                s=parts[k].split_by_plane(normal,plane)[1]
                mesh(s).export(folder/('cross_'+k+'.obj'),digits=13)
            scene('cross',[line('cross_body'),line('cross_water')],'right')
            report['display_cut']=dict(normal=normal,offset=plane)
            break
        except ValueError as ex:
            if 'Precision loss' not in str(ex) and 'self-intersecting' not in str(ex) and 'cross_' not in str(ex):raise
            error=ex
    else:raise error
    write(folder/'check.json',report)

def drawing(folder,j,report):
    d=j['d'];x0,y0,x1,y1=j['bounds']
    scale=min(870/(x1-x0),462/(y1-y0))
    def xy(x,y):return (475+(x-(x0+x1)/2)*scale,332-(y-(y0+y1)/2)*scale)
    a=['<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="656" viewBox="0 0 1280 656">',
    '<defs><marker id="arrow" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto-start-reverse"><path fill="#075a69" d="M0 1L11 6L0 11Z"/></marker></defs>',
    '<style>text{font-family:Segoe UI,Arial,sans-serif;font-size:19px;fill:#173044}.title{font-size:27px;font-weight:bold}.num{font-weight:bold;paint-order:stroke;stroke:white;stroke-width:6}</style>',
    '<rect width="1280" height="656" fill="#f3f7fa"/>']
    def txt(x,y,t,k='',anchor='start'):
        a.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" class="{k}">{escape(str(t))}</text>')
    def line(p,q,dim=False,color='#075a69',w=2):
        attr='marker-end="url(#arrow)"'+(' marker-start="url(#arrow)"' if dim else '')
        a.append(f'<path d="M{p[0]} {p[1]}L{q[0]} {q[1]}" {attr} fill="none" stroke="{color}" stroke-width="{w}"/>')
    def circ(x,y,r,fill):
        u,v=xy(x,y);a.append(f'<circle cx="{u}" cy="{v}" r="{r*scale}" fill="{fill}" stroke="#145467" stroke-width="1.5"/>')
    txt(34,46,'SCULTA LOOP   /   '+j['cfg']['name']+'   ·   '+j['mode']+'   ·   '+j['cfg']['rotation'],'title')
    l,t=xy(x0,y1);r,b=xy(x1,y0)
    a.append(f'<rect x="{l}" y="{t}" width="{r-l}" height="{b-t}" fill="#dbe8ee" stroke="#7997a5" rx="3"/>')
    for x in j['centres']:
        for diam,col in [(d.lip_od,'#91cfc2'),(d.lip_id,'#eff6fa'),(d.D4,'#ffe0a2'),(d.post_od,'#098498')]:circ(x,0,diam/2,col)
    for x,y in j['bolts']:circ(x,y,d.bolt_d/2,'#345163')
    for k,path in j['paths'].items():
        pts=[xy(*p[1][:2]) for p in path]
        col='#1994ad' if k=='link' else '#d4783d'
        a.append('<polyline points="'+' '.join(f'{x},{y}' for x,y in pts)+'" stroke="'+col+'" stroke-width="'+str(d.port_d*scale)+'" stroke-linecap="round" fill="none"/>')
        line(pts[0],pts[len(pts)//2],color='white',w=3)
    if j['headers']:
        for k,header in enumerate(j['headers']):
            for poly in header.project().to_polygons():
                a.append('<polygon fill="'+('#9dcee0' if not k else '#f7be80')+'" points="'+' '.join('%f,%f'%xy(*p) for p in poly)+'"/>')
            src=j['inlets'][0] if not k else j['paths']['exit1'][-1][1][:2]
            targets=[(x,0) for x in j['centres']] if not k else j['outlets']
            for p in targets:line(xy(*src),xy(*p))
    for bolt in report['close_bolts']:circ(bolt['x'],bolt['y'],d.bolt_d/2+.8,'#da283c')
    for k,p in enumerate(j['ports']):
        if 'thread' in j['info']:
            circ(*p,j['info']['thread']['radial_envelope'],'#fbc58b')
            circ(*p,j['info']['thread']['major']/2,'#145467')
        circ(*p,d.port_d/2,'#fff');u,v=xy(*p);txt(u,v+6,'IN' if k==0 else 'OUT','num','middle')
    line((l,b+24),(r,b+24),True);txt(475,b+30,f'{x1-x0:g} мм','num','middle')
    metrics=[('Фланец',d.flange),('Камера',d.lip_id),('Диск',d.D4),('Стойка',d.post_od),('Порт',d.port_d),('Ступенька',d.step_h),('Высота от фланца',d.M),('Зазор у диска',d.gap_face),('Вокруг стойки',d.gap_post)]
    txt(945,117,'Размеры, мм','title')
    for i,(tag,value) in enumerate(metrics):
        txt(944,163+40*i,tag);txt(1230,163+40*i,f'{value:g}','num','end')
    txt(945,555,'Проверка  ·  '+('OK' if report['ok'] else 'есть замечания'),'num')
    if 'thread' in j['info']:
        th=j['info']['thread']
        txt(944,511,f"Гнездо Ø{th['major']:g} × {j['f']['depth']:g} мм",'num')
    if report['issues']:
        txt(944,589,report['issues'][0][:29],'num')
    txt(34,636,'Вид от портов. Стрелки показывают схему соединений. Размеры фланца, камеры, диска, стойки и порта даны по диаметру.')
    (folder/'layout.svg').write_text('\n'.join(a+['</svg>']),encoding='utf8')


def guide(folder,j,report):
    d=j['d']
    a=['<svg xmlns="http://www.w3.org/2000/svg" width="1180" height="730" viewBox="0 0 1180 730">',
       '<defs><marker id="end" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto-start-reverse"><path fill="#007367" d="M0 0L6 3L0 6Z"/></marker></defs>',
       '<rect width="1180" height="730" fill="#f3f7fa"/>',
       '<style>text{font:20px Segoe UI,Arial;fill:#143845;paint-order:stroke;stroke:#f3f7fa;stroke-width:6px} .head{font-size:27px;font-weight:bold}</style>']
    def label(x,y,t,k=''):
        a.append(f'<text x="{x}" y="{y}" text-anchor="middle" class="{k}">{escape(t)}</text>')
    def dim(x,y,u,v,name,w,dx=0,dy=-10):
        a.append(f'<path d="M{x} {y}L{u} {v}" stroke="#007367" stroke-width="2" marker-end="url(#end)" marker-start="url(#end)"/>')
        label((x+u)/2+dx,(y+v)/2+dy,f'{name}  {w:g}')
    def circle(x,y,r,col):
        a.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}" stroke="#123b47" stroke-width="2"/>')
    label(590,45,j['cfg']['name']+'   /   Проверка размеров в мм','head')
    label(290,95,'Фланец мотора со стороны крыльчатки')
    x=290;y=370;s=390/max(d.flange,d.bolt_pitch,d.bolt_y)
    for diam,col in [(d.flange,'#a2bfcc'),(d.D4,'#ffe1a3'),(d.D5,'#ffb650'),(d.D6,'#eff5fb')]:circle(x,y,s*diam/2,col)
    h=s*d.bolt_pitch/2;k=s*d.bolt_y/2
    for i in [-1,1]:
        for m in [-1,1]:circle(x+i*h,y+m*k,11,'white')
    dim(x-h,y-k,x+h,y-k,'B',d.bolt_pitch)
    dim(x-d.flange*s/2,y,x+d.flange*s/2,y,'A',d.flange)
    dim(x-d.D4*s/2,y+22,x+d.D4*s/2,y+22,'D4',d.D4,0,29)
    label(290,620,'A — наружный диаметр без ушек')
    label(290,653,'B — от центра до центра отверстий')
    label(855,95,'Съёмный шток с двумя шайбами')
    s=480/d.shaft_L;x=615;y=235
    def rect(x,y,w,h,col):
        a.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{col}" stroke="#123b47" stroke-width="2"/>')
    rect(x,y-d.shaft_D*s/2,480,d.shaft_D*s,'#bad0de')
    for start in [d.L,d.shaft_L-d.R-d.washer_t]:
        rect(x+start*s,y-d.washer_D*s/2,d.washer_t*s,d.washer_D*s,'#ffbd76')
    dim(x,y-95,x+480,y-95,'Длина',d.shaft_L)
    dim(x,y+88,x+s*d.L,y+88,'L',d.L,0,28)
    dim(x+480-s*d.R,y+88,x+480,y+88,'R',d.R,0,28)
    label(850,316,f'Шайбы  Ø{d.washer_D:g} × {d.washer_t:g}')
    r=94;h=r*(2*d.flat_size/d.shaft_D-1);dx=(max(0,r*r-h*h))**.5
    x=850;y=494
    a.append(f'<path d="M{x-dx} {y+h} A{r} {r} 0 {int(h>0)} 1 {x+dx} {y+h} Z" fill="#bad0de" stroke="#143845" stroke-width="2"/>')
    dim(x-r,y,x+r,y,'Ø',d.shaft_D)
    dim(x,y-r,x,y+h,'По лыске',d.flat_size,108,38)
    label(855,620,'Мерить от плоского среза до противоположной дуги')
    label(855,653,'L и R — от торца штока до внешней стороны шайбы')
    label(590,704,'Схема для замеров. Положение отверстий условное. Масштаб для печати не задан.')
    (folder/'measure.svg').write_text('\n'.join(a+['</svg>']),encoding='utf8')
