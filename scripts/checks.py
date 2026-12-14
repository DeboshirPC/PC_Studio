"""Independent exports, geometry tests and process-specific screening."""
from itertools import combinations
from math import hypot,pi
from pathlib import Path
import numpy as np
from project import require
from geometry import union,cyl,offset,box
from routes import loss,sample_route

def export_check(file,volume=None,bounds=None,solids=1,tol=.001,linear=.02):
    file=Path(file)
    if file.suffix.lower() in ('.step','.stp'):
        from OCP.STEPControl import STEPControl_Reader
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepGProp import BRepGProp
        from OCP.BRepBndLib import BRepBndLib
        from OCP.Bnd import Bnd_Box
        from OCP.GProp import GProp_GProps
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_SOLID,TopAbs_FACE
        r=STEPControl_Reader()
        r.ReadFile(str(file.resolve()))
        require(r.TransferRoots()>0,'Cannot import STEP')
        s=r.OneShape()
        def count(t):
            e=TopExp_Explorer(s,t);n=0
            while e.More():n+=1;e.Next()
            return n
        b=Bnd_Box();BRepBndLib.AddOptimal_s(s,b,False,False)
        p=GProp_GProps(); BRepGProp.VolumeProperties_s(s,p,1.e-6)
        actual=p.Mass();bb=b.Get();n=count(TopAbs_SOLID);faces=count(TopAbs_FACE)
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.TopoDS import TopoDS
        from OCP.BRep import BRep_Tool
        from OCP.TopAbs import TopAbs_SHELL
        surfaces={};it=TopExp_Explorer(s,TopAbs_FACE)
        while it.More():
            tag=BRepAdaptor_Surface(TopoDS.Face_s(it.Current())).GetType().name
            surfaces[tag]=surfaces.get(tag,0)+1;it.Next()
        it=TopExp_Explorer(s,TopAbs_SHELL);closed=it.More()
        while it.More():
            closed=closed and BRep_Tool.IsClosed_s(it.Current());it.Next()
        valid=closed and BRepCheck_Analyzer(s,True,False,True).IsValid()
    else:
        import trimesh
        mesh=trimesh.load(file,force='mesh',process=False)
        mesh.merge_vertices(merge_tex=True,merge_norm=True,digits_vertex=7)
        actual=float(mesh.volume);bb=mesh.bounds.flatten().tolist()
        parent=list(range(len(mesh.vertices)))
        def root(i):
            while parent[i]!=i:
                parent[i]=parent[parent[i]];i=parent[i]
            return i
        for a,b,c in mesh.faces.tolist():
            t=root(a);parent[root(b)]=t;parent[root(c)]=t
        n=len({root(i) for i in range(len(parent))});faces=len(mesh.faces)
        valid=bool(mesh.is_volume and mesh.nondegenerate_faces(height=1e-8).all())
    ok=valid and n==solids and actual>0
    if volume is not None:ok=ok and abs(actual-volume)<=abs(volume)*tol
    if bounds is not None:ok=ok and np.allclose(bb,bounds,atol=linear,rtol=0)
    result=dict(ok=bool(ok),valid=bool(valid),solids=int(n),faces=faces,volume=actual,bounds=list(bb))
    if file.suffix.lower() in ('.step','.stp'):
        result.update(surfaces=surfaces,closed=closed,only_planes=all('Plane' in x for x in surfaces))
    else:result.update(watertight=mesh.is_watertight,winding=mesh.is_winding_consistent,min_area_mm2=float(mesh.area_faces.min()))
    return result

def port_curve_check(path,j,tolerance=.02):
    # Independent section through the STL, just below the port face.
    import trimesh
    m=trimesh.load(path,force='mesh',process=False)
    depth=min(.5,j['f']['depth']/2) if j['f'] else .5
    lines=trimesh.intersections.mesh_plane(m,[0,0,1],[0,0,j['d'].roof-depth])[:,:,:2]
    target=(j['info']['thread']['major'] if j['f'] else j['d'].port_d)/2
    checks=[]
    for p in j['ports']:
        a=lines-p
        mask=np.max(np.linalg.norm(a,axis=2),axis=1)<target+.5
        a=a[mask]
        require(len(a)>2,'Missing port rim')
        seg=a[:,1]-a[:,0]
        u=np.clip(-(a[:,0]*seg).sum(axis=1)/np.maximum(1e-20,(seg*seg).sum(axis=1)),0,1)
        low=float(np.linalg.norm(a[:,0]+u[:,None]*seg,axis=1).min())
        high=float(np.linalg.norm(a,axis=2).max())
        err=max(target-low,high-target)
        helical=bool(j['f'] and j['f'].get('helical'))
        checks.append(dict(center=p,radial_error_mm=None if helical else round(err,6),
            helical=helical,ok=high<=target+tolerance and (helical or err<=tolerance)))
    return checks

def process(cfg,d,j):
    name=cfg['process']
    advice={
        'FDM':['Проверь нависания в отводах и мосты у опор. Исключи запертые поддержки.','Сопоставь усадку и толщину линий с посадочным образцом.'],
        'SLA':['Ориентируй полости к сливу, проверь доступ для промывки и засветки.','Проверь коробление на пробном фланце.'],
        'SLS':['Проверь выход порошка с обоих концов каналов и в окнах.'],
        'MJF':['Проверь доступ для удаления порошка и очистки под стойкой.'],
        'CNC':['Закрытые отводы имеют поднутрения. Раздели по слоям и проверь фрезу, радиусы, крепёж и уплотнение стыка.'],
        'acrylic':['Раздели закрытый канал на фрезеруемые слои. Проверь глубину резьб и перемычки возле отверстий на пробнике из того же акрила.']}
    require(name in advice,'Unknown process')
    b=j['body'].bounding_box();size=np.subtract(b[3:],b[:3])
    bed=cfg['settings'].get('bed')
    return dict(name=name,dimensions_mm=size.tolist(),fits_xyz=None if not bed else bool(np.all(size<=bed)),
                fits_swapped_xy=None if not bed else bool(np.all(size[[1,0,2]]<=bed)),
                needs_split_for_3axis=name in ('CNC','acrylic'),checks=advice[name])

def check(d,cfg,j):
    body=j['body'];water=j['water'];centres=j['centres'];issues=[];metrics={}
    def test(name,val,limit=0,strict=False):
        metrics[name]=round(float(val),5)
        if val<limit-1e-6 or (strict and val<=limit):issues.append(name)
    for k in ('gap_face','gap_neck','gap_post','gap_outer','gap_wall','material','shaft_clear','span'):
        test(k,getattr(d,k),strict=True)
    test('gap_end',d.gap_end)
    test('washer_to_neck',(d.D6-d.washer_D)/2-d.runout,strict=True)
    test('post_socket_side',(d.post_od-d.shaft_D)/2-d.fit,d.wall)
    test('shaft_flat_depth',d.shaft_D-d.flat_size,strict=True)
    test('lip_width',(d.lip_od-d.lip_id)/2,strict=True)
    test('bolt_roof',d.roof-d.land_gap-d.bolt_depth,d.wall)
    require(min(d.runout,d.travel,d.land_gap)>=0,'Travel, runout and land gap must be nonnegative')
    for label,obj in [('body',body),('water',water)]:
        if len(obj.decompose())!=1 or obj.volume()<=0:issues.append(label+'_components')
    # Isolate all suction throats, then identify the remaining hydraulic components by probes.
    test_z=d.floor+d.E/2
    pieces=(water-union(cyl(d.inlet/2+.1,test_z-.1,test_z+.1,x) for x in centres)).decompose()
    probes=[cyl(.55,d.roof-2,d.roof-1,*p) for p in j['ports']]
    probes += [cyl(.5,d.disc-1,d.disc,x+16) for x in centres]
    probes += [cyl(.5,d.edge+.2,d.edge+.5,x) for x in centres]
    groups=sorted(sorted(i for i,p in enumerate(probes) if (s^p).volume()>1e-6) for s in pieces)
    expected={'single':[[0,3],[1,2]],'series':[[0,4],[1,3],[2,5]],'parallel':[[0,4,5],[1,2,3]],'distro':[[0,4],[1,2,3]]}[cfg['mode']]
    if groups!=expected:issues.append('wrong_connectivity')
    def gap(a,b):return a.min_gap(b,max(4,d.wall+.1))
    test('water_to_bolts',gap(water,j['holes']),d.wall)
    test('tool_to_lips',gap(j['tools'],union(cyl(d.lip_od/2,-1,.1,x) for x in centres)),strict=True)
    test('tool_spacing',min(hypot(a-c,b-e)-d.tool_d for (a,b),(c,e) in combinations(j['bolts'],2)),strict=True)
    x0,y0,x1,y1=j['bounds']
    test('bolt_edge',min(min(x-x0,y-y0,x1-x,y1-y)-d.bolt_d/2 for x,y in j['bolts']),d.wall)
    # Omit intended terminal openings; check exterior planes of rectangular billet.
    b=water.bounding_box()
    test('outer_wall_xy',min(b[0]-x0,b[1]-y0,x1-b[3],y1-b[4]),d.wall)
    test('under_outlets',min(a.bounding_box()[2] for a in j['ducts'])-d.land_gap,d.wall)
    test('roof_above_high_runs',d.roof-max([d.edge]+([d.link_crown+1.28*d.port_d/2] if j['headers'] else [o.bounding_box()[5] for o in j['ducts'][:-1]])),d.wall)
    if j['volutes']:test('volute_bottom',min(a.bounding_box()[2] for a in j['volutes'])-d.land_gap,d.wall)
    if len(centres)>1:
        test('between_ducts',gap(*j['ducts']),d.wall)
        test('between_chambers',gap(*j['chambers']),d.wall)
        test('link_to_next_chamber',gap(j['ducts'][0],j['chambers'][1]),d.wall)
    if j['headers']:test('header_wall',gap(*j['headers']),d.wall)
    for i,duct in enumerate(j['ducts']):
        test(f'duct{i}_to_own_inlet',gap(duct,j['pockets'][i]),d.wall)
    test('rotating_envelope',min(gap(body,offset(j['ft']['rotor'],x)) for x in centres),strict=True)
    shaft=union(offset(union([j['ft'][name] for name in ('shaft','front','rear')]),x) for x in centres)
    if 'bushing' in j['ft']:
        sleeve=j['sleeve']
        test('front_travel',sleeve['front_gap']-d.travel)
        test('rear_travel',d.span-sleeve['length']-sleeve['front_gap']-d.travel)
        bush=j['ft']['bushing']
        test('bushing_to_body',min(gap(body,offset(bush,x)) for x in centres),d.runout,strict=True)
        if any((bush^j['ft'][k]).volume()>1e-6 for k in ('shaft','front','rear')):issues.append('bushing_intersection')
    if (shaft^body).volume()>1.e-6:issues.append('shaft_intersection')
    for k,v in j['info'].items():
        if isinstance(v,(float,int)):test(k,v,0 if k=='tool_space' else d.wall)
    if 'thread' in j['info']:test('fitting_end_clear',j['info']['thread']['end_clear'])
    if 'ring' in j['info']:
        g=j['info']['ring']
        if not (0<g['squeeze_percent']<100 and g['volume_fill_percent']<100):issues.append('seal_geometry')
    sections={};hydro={}
    close_bolts=[]
    for i,(x,y) in enumerate(j['bolts']):
        dist=gap(water,cyl(d.bolt_d/2,d.land_gap-1,d.land_gap+d.bolt_depth,x,y,48))
        if dist<d.wall:close_bolts.append(dict(index=i,x=x,y=y,gap_mm=round(dist,4)))
    for name,rows in j['paths'].items():
        if name!='link':rows=rows[:-1]
        flow=cfg['settings']['fluid'].copy()
        if cfg['mode']=='parallel':flow['lpm']/=2
        hydro[name]=loss(rows,flow)
        to_scan=[q for q in rows if q[1][2]+abs(q[3][2])*d.port_d/2+.1<d.link_crown-1.28*d.port_d/2] if j['headers'] else rows
        samples=sample_route(body,to_scan)
        scan={v[0]:v for v in samples}
        sections[name]=[scan.get(round(l,3),[round(l,3),*map(lambda a:round(float(a),4),c),round(A,3),None]) for l,c,u,v,A,P in rows]
        valid=[q for q in samples if q[-1] is not None]
        if len(valid)!=len(samples):issues.append(name+'_open_section')
        if not valid:issues.append(name+'_no_samples')
        if valid:
            worst=min(valid,key=lambda q:q[-1])
            hydro[name]['tightest_mm_xyz']=worst[1:4]
            hydro[name]['area_jumps_s_mm']=[b[0] for a,b in zip(valid,valid[1:]) if abs(b[-1]-a[-1])>.15*a[-1]]
            hydro[name]['measured_samples']=len(valid)
            test(name+'_min_mm2',min(q[-1] for q in valid),strict=True)
            test(name+'_min_ratio',min(q[-1]/q[-2] for q in valid),cfg['settings'].get('min_area_ratio',.7))
    return dict(mockup_only=True,issues=issues,ok=not issues,metrics=metrics,bolt_angle_deg=j['deg'],
        close_bolts=close_bolts,groups=groups,ports=j['ports'],fasteners=j['bolts'],process=process(cfg,d,j),accessories=j['info'],
        hydraulics=hydro,fluid_assumptions=cfg['settings']['fluid'],gap_search_cap_mm=max(4,d.wall+.1),scope='Sweeps only. No efficiency, seal, strength or production certification.'),sections
