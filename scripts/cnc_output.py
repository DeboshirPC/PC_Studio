"""Setup-local contour drawings, model, inspection sheets, and revision history."""
from pathlib import Path
import math,csv,shutil,json
from html import escape as esc
import ezdxf
from shapely import box
from cnc import design,rings,NS,datetime,timezone,require,ASSETS,read,write,export_check
from output import mesh,sculta

materials={
'POM':'Уточните марку POM-C или POM-H и состояние заготовки. Контролируйте нагрев и деформацию от зажима. Проверьте плоскостность и размеры после раскрепления и стабилизации температуры.',
'COPPER':'Укажите марку и состояние меди. Проверьте отвод стружки, заусенцы на выходе во внутренние каналы, нагрузку на крепление и совместимость материалов контура.',
'PMMA':'Уточните тип акрила и фактическую толщину. Проверьте напряжения, опору на выходе инструмента, совместимость охлаждающей жидкости и состояние кромок до стяжки.'}
axes={'Z+':'U = X · V = Y · врезание −Z','Z-':'U = W − X · V = Y · врезание +Z','X-':'U = H − Y · V = Z − Zmin · врезание +X'}
def fmt(a):return ('%.4f'%a).rstrip('0').rstrip('.')
def setups(folder,j):
    groups={}
    for o in j.ops:groups.setdefault((o.part,o.face),[]).append(o)
    pages=[];table=[]
    for (name,face),ops in groups.items():
        w,h,z0,z1=j.stock[name]
        if face=='X-':w,h=h,z1-z0
        base=name+'_'+face.replace('+','plus').replace('-','minus')
        dx=ezdxf.new('R2010');dx.units=4;space=dx.modelspace()
        dx.layers.add('REF_BLANK',color=8);dx.layers.get('REF_BLANK').dxf.plot=0
        space.add_lwpolyline(rings(box(0,0,w,h))[0],close=True,dxfattribs={'layer':'REF_BLANK'})
        svg=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-12 -9 {w+25} {h+21}"><rect width="{w}" height="{h}" rx=".3" fill="#f3f7fa" stroke="#647889" stroke-width=".28"/>']
        def label(x,y,t,col='#132e42'):
            svg.append(f'<text x="{x}" y="{y}" text-anchor="middle" fill="{col}" font-size="3.1" font-family="Segoe UI,Arial" stroke="white" stroke-width=".65" paint-order="stroke">{esc(t)}</text>')
        label(w/2,-3,fmt(w)+' mm · '+base)
        label(-6,h/2,fmt(h));label(0,h+5,'0,0')
        label(w,h+5,'+U');label(0,-3,'+V')
        refs=[];expected=1;rows=[]
        for i,o in enumerate(ops,1):
            code='OP%02d'%i
            layer=code+'_'+o.key+'_D'+fmt(o.depth).replace('.','p')
            dx.layers.add(layer,color=[5,4,3,6,2][(i-1)%5])
            attr={'layer':layer}
            u,v=o.view.centroid.coords[0]
            if o.diameters:
                for dia in o.diameters:space.add_circle((u,v),dia/2,dxfattribs=attr);expected+=1
            else:
                for ring in rings(o.view):space.add_lwpolyline(ring,close=True,dxfattribs=attr);expected+=1
            col={'pilot':'#33455d','hole':'#33455d','key':'#8346a6','seal':'#c97513','face':'#648b95','bore':'#007990','flat_bore':'#007990'}.get(o.kind,'#268888')
            polys=rings(o.view)[1:] if o.kind=='face' else rings(o.view)
            path=' '.join('M'+' '.join(fmt(x)+','+fmt(h-y) for x,y in a)+'Z' for a in polys)
            opacity='.04' if o.kind=='face' else '.21'
            svg.append(f'<path d="{path}" stroke="{col}" stroke-width=".25" fill="{col}" fill-opacity="{opacity}" fill-rule="evenodd"/>')
            if o.kind in ('pilot','hole','bore','flat_bore','key'):refs.append((u,h-v,str(i),col))
            dims='/'.join(fmt(d) for d in o.diameters) or 'DXF'
            xy=['',''] if o.kind in ('face','key','seal','slot') else [fmt(u),fmt(v)]
            row=[code,o.key,o.kind,*xy,dims,fmt(o.start),fmt(o.depth),fmt(o.tool),fmt(o.reach)]
            rows.append('<tr>'+''.join('<td>'+esc(s)+'</td>' for s in row)+'</tr>')
            table.append([name,face,layer]+row)
        for ref in refs:label(*ref)
        image=''.join(svg+['</svg>'])
        (folder/(base+'.svg')).write_text(image,encoding='utf8')
        target=folder/(base+'.dxf');dx.set_modelspace_vport(height=h*1.35,center=(w/2,h/2));dx.saveas(target)
        verify=ezdxf.readfile(target)
        require(verify.units==4 and not verify.audit().has_errors and len(verify.modelspace())==expected,'DXF readback '+base)
        pages.append('<section><h2>'+esc(name)+' · '+face+'</h2><p>'+axes[face]+' · '+f'{fmt(w)} × {fmt(h)} мм</p><a href="{base}.dxf">DXF</a>'+image+
            '<table><tr><th>Слой</th><th>Элемент</th><th>Тип</th><th>U</th><th>V</th><th>Ø</th><th>От</th><th>До</th><th>Ø инстр.</th><th>Вылет</th></tr>'+''.join(rows)+'</table></section>')
    with (folder/'operations.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow('part face layer op feature kind center_u center_v diameter from_depth to_depth tool_d reach'.split());writer.writerows(table)
    return pages

def scenes(folder,j,report):
    report['exports']={}
    solids=j.parts|j.extras
    if j.water:solids['water']=j.flow
    for name,obj in solids.items():
        m=mesh(obj);stl=folder/(name+'.stl');m.export(stl)
        result=export_check(stl,obj.volume(),obj.bounding_box())
        report['exports'][name]=result
        require(result['ok'],'STL readback '+name)
        m.export(folder/(name+'.obj'),digits=13)
    def scene(label,values,view='iso'):
        lines=['units("mm")']
        for k,shift,opacity,col in values:
            dx,dz=(shift,0) if k=='plug' else (0,shift)
            turn=' | rotate(180,0,0)' if label=='open' and len(parts)==1 else ''
            lines.append(f'{k} = load("{k}.obj") | move({dx},0,{dz}){turn} | color({col},alpha={opacity})')
        (folder/(label+'.sculta')).write_text('\n'.join(lines)+'\n',encoding='utf8')
        report.setdefault('scene_notes',{})[label]=sculta(folder,label+'.sculta','--out',label+'.glb','--render',label+'.png','--view',view,'--size','1000')
    material=j.c['material']
    col={'POM':'.24,.32,.4','COPPER':'.88,.46,.25','PMMA':'.42,.77,.82'}[material]
    parts=[(k,0,.42 if material=='PMMA' else 1,col) for k in j.parts]
    if j.extras:parts.append(('plug',0,1,'.92,.58,.21'))
    scene('assembly',parts)
    if j.water:
        water=('water',0,1,'.06,.64,.92')
        scene('channels',[water])
        scene('inside',[(k,0,.14 if k!='plug' else 1,c) for k,z,alpha,c in parts]+[water])
    scene('open',[(k,-20 if k=='plug' else i*24,1,c) for i,(k,z,alpha,c) in enumerate(parts)])
def section(folder,j):
    w,h,z0,z1=j.stock['billet']
    marks=[c[1] for c in j.data['centers']]
    art=[]
    for y in dict.fromkeys(marks):
        view=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -10 {w+8} {z1-z0+22}">']
        view.append(f'<text x="0" y="-4" font-family="Segoe UI,Arial" font-size="3.3" fill="#132f47">Y = {fmt(y)} mm    /    X →    Z ↑</text>')
        for obj,color in [(j.parts['billet'],'#344e65'),(j.flow,'#2fb7d2')]+[(g,'#e59842') for g in j.extras.values()]:
            polys=obj.rotate((90,0,0)).slice(y).to_polygons()
            if polys:
                paths=' '.join('M'+' '.join(fmt(x)+','+fmt(z1+minus_z) for x,minus_z in p)+'Z' for p in polys)
                view.append(f'<path fill-rule="evenodd" d="{paths}" fill="{color}" stroke="#113043" stroke-width=".08"/>')
        for k,pos in zip('AB',j.data['centers']):
            if abs(pos[1]-y)<1.e-5:
                view.append(f'<text x="{pos[0]}" y="{z1-z0+6}" font-family="Segoe UI,Arial" font-size="3.4" text-anchor="middle" fill="#132f47">{k} · {j.data["mount_faces"]["AB".index(k)]}</text>')
        view.append('</svg>');art.append(''.join(view))
    for i,svg in enumerate(art):(folder/f'section_{i+1}.svg').write_text(svg,encoding='utf8')
    return '<section><h2>Разрез по осям</h2><p>Тёмный цвет обозначает корпус, голубой — полость без мотора. Под осями указаны стороны установки помп.</p>'+''.join(art)+'</section>'
def report_page(folder,j,rep,pages):
    c=j.c;layout=c['layout'];mat=c['material']
    title={'opposed':'Дуалтоп · встречные моторы','inline':'Дуалтоп · моторы рядом','panel':'Панель · сборка','plate':'Панель · одна плита'}[layout]
    body=['<!doctype html><html lang="ru"><meta charset="utf-8"><title>'+title+'</title>',
    '''<style>body{font:16px/1.5 Segoe UI,Arial;color:#193044;background:#f0f4f6;max-width:1050px;margin:32px auto;padding:0 12px}section{background:white;border-radius:12px;padding:20px;margin:18px 0;overflow:auto}h1,h2{line-height:1.2}small,a{color:#02707c}img{width:49%}svg{display:block;width:94%;max-height:490px;margin:10px auto}table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;border-bottom:1px solid #d5e0e8;padding:7px}th{background:#e2edf0}b{color:#914b14}@media print{section{break-before:page}section:first-of-type{break-before:auto}tr{break-inside:avoid}svg{max-height:320px}body{font-size:12px}td,th{font-size:11px;padding:3px}}</style>''',
    '<section><small>SCULTA LOOP  /  CNC   ·   '+mat+'  ·  мм</small><h1>'+title+'</h1><b>Проверка компоновки. Перед обработкой требуется подготовка и симуляция в CAM.</b>',
    '<p>'+materials[mat]+'</p>']
    for k,(w,h,a,b) in j.stock.items():
        body.append(f'<p>{k} · {fmt(w)} × {fmt(h)} × {fmt(b-a)} мм · Z от {fmt(a)} до {fmt(b)} · без припуска</p>')
    if layout in ('inline','opposed'):
        body.append('<p>Вход в центр A через смещённый подвод → периферия A → переход → центр B → периферия B → выход. Внешние порты гладкие. D-гнёзда имеют разгрузку углов. Показаны полости без крыльчаток.</p>')
        body.append('<p>'+('Оба мотора снизу. Боковое сверление X− с плоским дном. Оранжевый цилиндр задаёт габарит заглушки. Удержание и уплотнение проектируются отдельно.' if layout=='inline' else 'Мотор A снизу, B сверху. Вход сверху, выход снизу. Межкамерный канал выполнен со стороны A. Боковых отверстий нет.')+'</p>')
    if rep['ok']:
        body.append('<img src="assembly.png"><img src="'+('inside' if j.water else 'open')+'.png">')
    if rep['ok'] and j.water:
        diam=j.c['bore']
        body.append(f"<p><b>Гладкие отверстия</b> · вход Ø{fmt(j.c['inlet_d'])}, переход и выход Ø{fmt(diam)}. Принятый габарит фитинга Ø{fmt(j.c['port_od'])}. Места под резьбы и торцевые уплотнения требуют проверки.</p>")
    body.append('<p>Система координат каждого вида локальная. Начало слева внизу. Глубины от и до отсчитываются от одной исходной грани заготовки, положительное направление внутрь. Ø инструмента и вылет условные. Для боковой грани ноль по V соответствует Zmin.</p>')
    body.append('<p>В DXF слой REF_BLANK справочный. Слои OP содержат границы выборок без компенсации. Сначала проверьте базирование и зажим после переворота, переходы глубин и доступ державки. Последовательность строк описывает геометрию, порядок переходов определяет технолог.</p>')
    body.append('<p>Контроль · '+('пройден' if rep['ok'] else esc(', '.join(rep['issues'])))+'</p><p>'+esc(' · '.join(j.notes))+'</p></section>')
    if rep['ok'] and j.water:body.append(section(folder,j))
    (folder/'index.html').write_text(''.join(body+pages+['</html>']),encoding='utf8')

def make(c,profile,folder):
    j=design(c,profile);require(c['material'] in materials,'Material POM, COPPER or PMMA')
    rep=dict(ok=not j.issues,issues=j.issues,notes=j.notes,material=c['material'],layout=c['layout'],stock_xyzminmax=j.stock,
        data=j.data,metrics=j.metrics,units='mm',review_only=True,assumptions='Flat bottom tools. No cutting parameters, clamping, pressure rating or CAM verification.')
    pages=[]
    if rep['ok']:
        try:
            pages=setups(folder,j)
            scenes(folder,j,rep)
        except Exception as e:
            rep['issues'].append(str(e)[:700]);rep['ok']=False
    write(folder/'check.json',rep);report_page(folder,j,rep,pages)
    return rep
def cli(args):
    action,*args=args
    if action=='test':
        from cnc_test import test
        test();return True
    p=Path(args[0]).resolve()
    if action=='init':
        mode=args[1];require(mode in ('inline','opposed','panel','plate'),'Select opposed, inline, panel or plate')
        c=read(ASSETS/('cnc-'+mode+'.json'))
        if len(args)>2:c['material']=args[2].upper()
        require(c['material'] in materials,'Unknown material')
        p.mkdir(parents=True,exist_ok=False);write(p/'cnc.json',c)
        if 'profile' in c:shutil.copyfile(ASSETS/'SC1000.json',p/'profile.json')
        print(p);return True
    require(action in ('build','check'),'cnc init DIR opposed|inline|panel|plate [POM|COPPER|PMMA] / cnc build DIR / cnc check DIR / cnc test')
    c=read(p/'cnc.json');profile=read(p/'profile.json') if c['layout'] in ('opposed','inline') else None
    if action=='check':
        j=design(c,profile);print(json.dumps(dict(issues=j.issues,notes=j.notes,data=j.data),ensure_ascii=False,indent=2));return not j.issues
    folder=p/'revisions'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');folder.mkdir(parents=True)
    write(folder/'cnc.json',c)
    if profile:write(folder/'profile.json',profile)
    try:rep=make(c,profile,folder)
    except Exception as e:
        rep={'ok':False,'issues':[str(e)]};write(folder/'check.json',rep)
    summary=dict(revision=folder.name,ok=rep['ok'],issues=rep['issues'])
    write(p/'latest.json',summary)
    print(folder);print(summary);return rep['ok']
