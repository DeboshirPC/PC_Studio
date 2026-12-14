"""Indexed 3-axis studies. Global XYZ in mm, all cuts open to a stock face."""
from pathlib import Path
from types import SimpleNamespace as NS
from math import hypot,cos,sin,pi,radians
from itertools import combinations
from datetime import datetime,timezone
import re
import shapely as sh
from shapely import Point,box,LineString
from shapely.geometry.polygon import orient
from shapely.affinity import translate,rotate,affine_transform
from project import require,read,write,resolve,ASSETS
from geometry import M,C,union,cyl,fit,box as block
from checks import export_check

def circle(x,y,r):
    require(r>0,'Non-positive radius')
    return Point(x,y).buffer(r,quad_segs=24)
def rings(poly):
    p=orient(poly,1)
    return [list(r.coords)[:-1] for r in [p.exterior,*p.interiors]]
def prism(poly,a,b):
    require(poly.geom_type=='Polygon' and poly.is_valid and b>a,'Invalid solid')
    return M.extrude(C(rings(poly)),b-a).translate((0,0,a))
def near(a,b):return abs(a-b)<1.e-6
def local(face,p,w,h,z0):
    if face=='Z-':return affine_transform(p,[-1,0,0,1,w,0])
    if face=='X-':return affine_transform(p,[-1,0,0,1,h,-z0])
    return p
def perimeter(p):return list(p.exterior.coords)
class Job:
    def __init__(self,cfg):
        self.c=cfg;self.parts={};self.ops=[];self.issues=[];self.notes=[];self.water={}
        self.metrics={};self.data={};self.cut={};self.stock={};self.extras={}
        self.wall=cfg['wall'];require(self.wall>0,'Positive wall required')
    def limit(self,name,value,threshold=None):
        self.metrics[name]=round(float(value),5)
        if threshold is not None and value<threshold-1e-5:self.issues.append(name)
    def plate(self,name,w,h,a,b):
        require(re.fullmatch('[a-zA-Z][a-zA-Z_0-9]{0,30}',name) and name not in self.stock and name not in ('water','plug','assembly','open','channels'),'Bad or duplicate part name')
        require(min(w,h,b-a)>0,'Blank dimensions')
        self.name=name;self.w=w;self.h=h;self.a=a;self.b=b
        self.stock[name]=(w,h,a,b);self.cut[name]=[]
        bed=self.c['bed']
        if not (b-a<=bed[2] and ((w<=bed[0] and h<=bed[1]) or (h<=bed[0] and w<=bed[1]))):self.issues.append(name+'_travel')
    def op(self,key,face,p,end,tool,reach,kind='pocket',diameters=(),start=0,wet=None):
        require(re.fullmatch('[a-zA-Z][a-zA-Z_0-9]{0,45}',key) and not any(o.key==key and o.part==self.name for o in self.ops),'Bad or duplicate feature '+key)
        require(p.is_valid and not p.is_empty and p.geom_type=='Polygon' and tool>0 and reach>0,'Invalid profile '+key)
        if face=='X-':
            depth=end
            s=prism(p,-.1,end).rotate((90,0,90))
            if self.h>self.c['bed'][0] or self.b-self.a>self.c['bed'][1] or self.w>self.c['bed'][2]:self.issues.append(key+'_side_setup_travel')
        else:
            require(face in ('Z+','Z-'),'Unknown face')
            depth=self.b-end if face=='Z+' else end-self.a
            lo,hi=(end,self.b+.1) if face=='Z+' else (self.a-.1,end)
            s=prism(p,lo,hi)
        label=self.name+'_'+key
        require(depth>start-1e-6 and depth<=(self.w if face=='X-' else self.b-self.a)+1e-6,'Depth outside blank '+key)
        self.limit(label+'_reach',reach-depth,0)
        if kind!='face':
            if diameters:
                span=diameters[0] if len(diameters)==1 else (diameters[0]-diameters[1])/2
                self.limit(label+'_tool_fit',span-tool,0)
            else:
                r=tool/2
                access=p.buffer(-r+.002,quad_segs=24)
                if access.is_empty or not access.buffer(r+.006,quad_segs=24).covers(p):self.issues.append(label+'_unreachable_corner')
        if depth/tool>5:self.notes.append(label+' L/D > 5')
        self.cut[self.name].append(s)
        o=NS(key=key,part=self.name,face=face,shape=p,view=local(face,p,self.w,self.h,self.a),kind=kind,depth=depth,start=start,tool=tool,reach=reach,diameters=diameters,solid=s)
        self.ops.append(o)
        if wet:self.water[wet]=s
        return s
    def finish(self):
        for name,(w,h,a,b) in self.stock.items():
            shape=block(w/2,h/2,a,w,h,b-a)-union(self.cut[name])
            if shape.is_empty() or len(shape.decompose())!=1:self.issues.append(name+'_split')
            self.parts[name]=shape
            self.metrics[name+'_mm3']=round(shape.volume(),2)
        for k,v in self.parts.items():
            for n,t in self.parts.items():
                if k<n and (t^v).volume()>1e-5:self.issues.append(k+'_'+n+'_collision')

def dual(cfg,profile):
    c=NS(**cfg);d=NS(**resolve(profile));j=Job(cfg)
    side=c.layout=='inline';T=c.land_thickness;R=c.bore/2
    require(d.seat< -d.step_h and d.step_h>0 and near(d.land_gap,0),'Motor land reference')
    require(min(R,c.margin,c.mill,c.inlet_web,c.port_od)>0 and d.lip_id>d.inlet>d.post_od,'Invalid size')
    w=c.margin*2+(c.pitch if side else c.feed_offset+c.exit_offset)
    h=c.margin*2+(c.exit_offset if side else 0)
    A=(c.margin,h-c.margin);B=(w-c.margin,c.margin)
    zmin=d.seat;zmax=T if side else T-d.seat
    j.plate('billet',w,h,zmin,zmax)
    ra=d.lip_id/2;rl=d.lip_od/2;rp=d.post_od/2;rn=d.inlet/2
    j.limit('mount_edge',c.margin-max(rl,d.flange/2),j.wall)
    j.limit('chamber_rim',ra-c.exit_offset-R,0)
    j.limit('post_side',rp-d.shaft_D/2-d.fit,j.wall)
    j.limit('post_to_inlet',c.port_offset-c.inlet_d/2-rp,0)
    j.limit('shaft_tip',d.T-d.L,0)
    for k in ('gap_face','gap_neck','gap_wall','gap_outer','gap_post','shaft_clear'):j.limit(k,getattr(d,k),.0001)
    if side:j.limit('body_spacing',hypot(B[0]-A[0],B[1]-A[1])-d.flange,j.wall)
    j.data.update(centers=[A,B],mount_faces=['Z-','Z-' if side else 'Z+'],land_Z_mm=[0,0 if side else T],route='IN > A > transfer > B > OUT',plugs=int(side),rotation='Axial pickup. Tangential performance unverified.')
    holes=[];sockets=[];motors=[];bores={};mouths=[];ft=fit(d)
    faces=['Z-','Z-' if side else 'Z+']
    def coords(i,z):return z if faces[i]=='Z-' else T-z
    def plane(i,z):return abs(coords(i,z)-(zmin if faces[i]=='Z-' else zmax))
    # Shallow levels are open from the motor face. All profiles use the original stock datum.
    for i,(x,y) in enumerate([A,B]):
        f=faces[i];k='AB'[i];z=lambda v:coords(i,v)
        disc=lambda r:circle(x,y,r)
        outline=box(-c.mill,-c.mill,w+c.mill,h+c.mill)
        all_posts=union_poly([circle(u,v,rp) for u,v in ([A,B] if side else [(x,y)])])
        all_lips=union_poly([circle(u,v,rl) for u,v in ([A,B] if side else [(x,y)])])
        if i==0 or not side:
            j.op(k+'_skim',f,outline-all_posts,z(-d.step_h),c.mill,c.axial_reach,'face')
            j.op(k+'_land',f,outline-all_lips,z(0),c.mill,c.axial_reach,'face',start=plane(i,-d.step_h))
        chamber=j.op(k+'_chamber',f,disc(ra)-disc(rp),z(d.floor),c.mill,c.axial_reach,'ring',(2*ra,2*rp),plane(i,-d.step_h))
        bottom=c.second_recess if side and i else c.boss_recess
        recess=j.op(k+'_eye',f,disc(rn)-disc(rp),z(bottom),c.ring_tool,c.slot_reach,'ring',(2*rn,2*rp),plane(i,d.floor))
        j.limit(k+'_neck_clear',bottom-d.M-d.travel,.1)
        j.limit(k+'_eye_back',T-bottom,j.wall)
        j.water[k+'_eye']=prism(disc(rn)-disc(rp),*sorted([z(d.floor-.05),z(bottom)]))
        j.water[k+'_chamber']=prism(disc(ra)-disc(rp),*sorted([z(-d.step_h),z(d.floor)]))
        # Millable D socket with extra corner clearance next to the flat.
        r=d.shaft_D/2+d.fit;flat=d.shaft_D/2-d.flat_size-d.fit;rt=c.shaft_tool/2
        require(0<rt<r and flat<0,'D cutter')
        inner=(circle(0,0,r-rt)&box(-r,flat+rt,r,r))
        xend=(r*r-flat*flat)**.5+.08
        core=sh.union_all([inner,LineString([(-xend,flat+rt),(xend,flat+rt)])]).convex_hull
        profileD=core.buffer(rt,quad_segs=24)
        nominal=circle(0,0,d.shaft_D/2)&box(-r,flat+d.fit,r,r)
        if not profileD.covers(nominal):j.issues.append(k+'_D_fit')
        j.limit(k+'_D_wall',rp-max(hypot(a,b) for a,b in perimeter(profileD)),j.wall)
        ang=c.shaft_deg[i]
        shape=translate(rotate(profileD,ang,origin=(0,0)),x,y)
        sockets.append(j.op(k+'_D',f,shape,z(d.seat+d.T),c.shaft_tool,c.small_reach,'key'))
        def placed(obj):
            obj=obj.rotate((0,0,ang))
            return obj.translate((x,y,0)) if f=='Z-' else obj.mirror((0,0,1)).translate((x,y,T))
        motors.append(placed(union([ft['shaft'],ft['front'],ft['rear'],ft['rotor']])))
    inn=(A[0]-c.port_offset,A[1]);out=(B[0]+c.exit_offset,B[1])
    link=(A[0],B[1]) if side else (A[0]+c.exit_offset,A[1])
    j.data.update(IN=inn,OUT=out,link=link)
    def hole(key,f,xy,r,end,first=0):
        val=j.op(key,f,circle(*xy,r),end,c.mill,c.axial_reach,'bore',(2*r,),first)
        bores[key]=val
        return val
    inlet=hole('inlet','Z+',inn,c.inlet_d/2,d.floor+c.inlet_web,0 if side else -d.seat)
    outlet=hole('outlet','Z+' if side else 'Z-',out,R,coords(1,d.floor-.2),0 if side else -d.seat)
    if side:
        j.limit('cross_post',c.end_land-rp,0)
        j.limit('cross_roof',T-c.side_z-R,j.wall)
        j.limit('cross_floor',c.side_z-R-d.floor,j.wall)
        j.limit('plug_stop',A[0]-R-c.plug_length,.25)
        require(c.plug_length>0,'Plug length')
        feed=hole('lift','Z-',link,R,c.side_z+R,plane(0,d.floor))
        side_end=B[0]-c.end_land
        cross=j.op('gallery','X-',circle(B[1],c.side_z,R),side_end,c.bore,c.side_reach,'flat_bore',(c.bore,))
        j.extras['plug']=prism(circle(B[1],c.side_z,R),0,c.plug_length).rotate((90,0,90))
        bores['gallery']=cross
        transfer=(cross-j.extras['plug'])+feed
        j.notes.append('Для X− нужны плоское дно, крепление и уплотнение заглушки.')
    else:
        j.limit('feed_post',c.feed_offset-R-rp,0)
        j.limit('between_floors',T-2*d.floor,j.wall)
        transfer=hole('transfer','Z-',link,R,T-d.floor-c.inlet_web,plane(0,d.floor))
    # Clip each opening at the finished faces. Exclude open air on the motor side.
    mask=block(w/2,h/2,0,w,h,T)
    j.water.update(inlet=inlet^mask,outlet=outlet^mask,transfer=transfer^mask)
    allowed=[('inlet','A_eye'),('A_eye','A_chamber'),('A_chamber','transfer'),('transfer','B_eye'),('B_eye','B_chamber'),('B_chamber','outlet')]
    for (a,u),(b,v) in combinations(j.water.items(),2):
        if (a,b) in allowed or (b,a) in allowed:
            j.limit('join_'+a+'_'+b,(u^v).volume(),.001)
        else:j.limit('wall_'+a+'_'+b,u.min_gap(v,20),j.wall)
    j.flow=union(j.water.values())
    if len(j.flow.decompose())!=1:j.issues.append('disconnected')
    for key,s in j.water.items():
        x,y,_,u,v,_=s.bounding_box()
        j.limit(key+'_edge',min(x,y,w-u,h-v),j.wall)
    for i,p in enumerate([inn,out]):
        j.limit('port_edge_'+str(i),min(p[0],w-p[0],p[1],h-p[1])-c.port_od/2,0)
        if not side:
            distance=hypot(p[0]-[B,A][i][0],p[1]-[B,A][i][1])-max(rl,d.flange/2)-c.port_od/2
            j.limit('port_motor_'+str(i),distance,.25)
            if distance<2:j.notes.append(('Вход' if i==0 else 'Выход')+f' · до габарита мотора {distance:g} мм при фитинге Ø{c.port_od:g}. Проверить ключ и реальную форму корпуса.')
    j.limit('fitting_radial_land',(c.port_od-max(c.inlet_d,c.bore))/2,.01)
    j.limit('fitting_spacing',hypot(inn[0]-out[0],inn[1]-out[1])-c.port_od,0)
    # Search a common orientation for each square pattern, then check the solid cutters.
    for i,(x,y) in enumerate([A,B]):
        f=faces[i];k='AB'[i]
        candidates=range(90 if d.bolt_pitch==d.bolt_y else 180) if c.angle[i]=='auto' else [float(c.angle[i])]
        def assess(deg):
            a=radians(deg-45)
            xy=[(x+u*cos(a)-v*sin(a),y+u*sin(a)+v*cos(a)) for u in (-d.bolt_pitch/2,d.bolt_pitch/2) for v in (-d.bolt_y/2,d.bolt_y/2)]
            g=[]
            for u,v in xy:
                g.append(min(u,w-u,v,h-v)-c.pilot/2)
                if not side:
                    port=out if i==0 else inn
                    g.append(hypot(u-port[0],v-port[1])-(c.tool_space+c.port_od)/2)
                if side:
                    g.append(hypot(u-[B,A][i][0],v-[B,A][i][1])-rl-c.tool_space/2)
                    g.extend(hypot(u-a,v-b)-c.tool_space for a,b in holes)
                for obj in bores.values():
                    bb=obj.bounding_box()
                    z0,z1=sorted([coords(i,0),coords(i,c.bolt_depth)])
                    g.append(hypot(max(bb[0]-u,0,u-bb[3]),max(bb[1]-v,0,v-bb[4]),max(bb[2]-z1,0,z0-bb[5]))-c.pilot/2)
            return min(g),-deg,xy
        score,neg,pts=max(assess(a) for a in candidates)
        j.data[k+'_angle']=-neg
        j.limit(k+'_fastener_envelope',score,0)
        j.limit(k+'_tool_lip',min(hypot(u-x,v-y) for u,v in pts)-rl-c.tool_space/2,0)
        j.limit(k+'_bolt_back',T-c.bolt_depth,j.wall)
        for n,(u,v) in enumerate(pts):
            q=j.op(k+'_bolt_'+str(n),f,circle(u,v,c.pilot/2),coords(i,c.bolt_depth),c.pilot,c.bit_reach,'pilot',(c.pilot,),plane(i,0))
            j.limit(k+'_bolt_water_'+str(n),q.min_gap(j.flow,20),j.wall)
            holes.append((u,v))
    j.finish()
    body=j.parts['billet']
    for name,value in [('shaft_rotor_overlap_mm3',sum((body^s).volume() for s in motors)),('flow_overlap_mm3',(body^j.flow).volume())]:
        j.metrics[name]=round(value,6)
        if value>1.e-5:j.issues.append(name)
    for k,obj in j.extras.items():
        if (obj^body).volume()>1e-5:j.issues.append(k+'_overlap')
    fasteners=[o for o in j.ops if o.kind=='pilot']
    j.limit('bolt_to_bolt',min(u.solid.min_gap(v.solid,20) for u,v in combinations(fasteners,2)),j.wall)
    j.limit('bolt_edge',min(min(u.shape.bounds[0],u.shape.bounds[1],w-u.shape.bounds[2],h-u.shape.bounds[3]) for u in fasteners),j.wall)
    j.limit('bolt_tool_spacing',min(u.shape.centroid.distance(v.shape.centroid)-c.tool_space for u,v in combinations(fasteners,2) if u.face==v.face),0)
    for i,k in enumerate('AB'):
        j.limit(k+'_D_to_water',sockets[i].min_gap(j.flow,20),j.wall)
    if side:
        j.limit('gallery_flat_end_to_eye',rn-c.end_land,.2)
        j.limit('plug_gap_A',A[0]-R-c.plug_length,.25)
        if j.flow.bounding_box()[0]<c.plug_length-1e-5 and (j.extras['plug']^j.flow).volume()>1.e-6:j.issues.append('plug_in_flow')
    for s in (d.shaft_D,d.washer_t,d.shaft_L):require(s>0,'Invalid shaft')
    j.notes.append('Обе опоры цельные. Проверьте посадку оси на пробном образце.')
    return j
def union_poly(polys):return sh.union_all(polys)

def panels(cfg):
    j=Job(cfg);w,h=cfg['size'];z=0;plans=cfg['plates'];features={};ports=[];seals=[]
    require(plans and (cfg['layout']!='plate' or len(plans)==1),'Check plate count')
    for index,row in enumerate(plans):
        name=row['name'];t=row['thickness'];j.plate(name,w,h,z,z+t)
        edge=box(0,0,w,h);cuts=[]
        for i,xy in enumerate(cfg['bolts']):
            q=circle(*xy,cfg['bolt_d']/2)
            j.op('bolt_'+str(i),'Z+',q,z,*cfg['tools']['hole'],'hole',(cfg['bolt_d'],))
            cuts.append(('bolt_'+str(i),q,0,t))
        for f in row['features']:
            key=f['id'];side=f['face'];kind=f['kind'];dims=()
            require(key not in features and side in ('Z+','Z-'),'Unique feature ID and Z face required')
            if kind=='slot':
                require(f['width']>0 and LineString(f['path']).length>0,'Slot path')
                q=LineString(f['path']).buffer(f['width']/2,quad_segs=24)
            elif kind=='rect':
                x,y=f['xy'];u,v=f['size'];r=f['radius']
                require(0<=r<min(u,v)/2,'Pocket radius')
                q=box(x-u/2+r,y-v/2+r,x+u/2-r,y+v/2-r).buffer(r,quad_segs=24)
            elif kind=='hole':
                q=circle(*f['xy'],f['d']/2);dims=(f['d'],)
            else:raise ValueError('Unknown feature '+kind)
            depth=t if f['depth']=='through' else f['depth']
            lo,hi=(t-depth,t) if side=='Z+' else (0,depth)
            if f['depth']!='through':j.limit(key+'_floor',t-depth,j.wall)
            end=z+(lo if side=='Z+' else hi)
            j.op(key,side,q,end,*cfg['tools'][f['tool']],kind,dims)
            features[key]=(index,q,z+lo,z+hi)
            cuts.append((key,q,lo,hi))
            if 'to' in f:ports.append((key,f['to']))
            if 'seal' in f:
                g=f['seal'];r=g['width']/2;depth=g['depth'];mate=index+(1 if side=='Z+' else -1)
                require(0<=mate<len(plans) and g['land']>0 and g['section']>0 and r>0,'Seal without mating plate or dimensions')
                band=q.buffer(g['land']+2*r,quad_segs=24)-q.buffer(g['land'],quad_segs=24)
                j.op(key+'_seal',side,band,z+(t-depth if side=='Z+' else depth),*cfg['tools'][g['tool']],'seal')
                cuts.append((key+'_seal',band,t-depth if side=='Z+' else 0,t if side=='Z+' else depth))
                seals.append((key,band,mate,z+(t if side=='Z+' else 0)))
                j.limit(key+'_seal_floor',t-depth,j.wall)
                j.data[key+'_seal']=dict(centerline_mm=round(q.buffer(g['land']+r,quad_segs=24).length,3),
                    squeeze_pct=round(100*(1-depth/g['section']),2),fill_pct=round(100*pi*g['section']**2/(8*r*depth),2))
                if depth>=g['section'] or j.data[key+'_seal']['fill_pct']>=100:j.issues.append(key+'_seal_fit')
        for k,q,lo,hi in cuts:
            j.limit(name+'_'+k+'_edge',q.distance(edge.boundary) if edge.covers(q) else -1,j.wall)
        for (k,a,lo,hi),(m,b,L,H) in combinations(cuts,2):
            j.limit(name+'_'+k+'_'+m,hypot(a.distance(b),max(0,L-hi,lo-H)),j.wall)
        z+=t
    j.limit('bolt_reach',cfg['tools']['hole'][1]-max(p['thickness'] for p in plans),0)
    for k,target in ports:
        i,a,lo,hi=features[k];m,b,L,H=features[target]
        if abs(i-m)!=1 or not (near(hi,L) or near(lo,H)) or not b.covers(a):j.issues.append(k+'_port_alignment')
    for (k,(i,a,lo,hi)),(m,(u,b,L,H)) in combinations(features.items(),2):
        if abs(i-u)==1 and (near(hi,L) or near(lo,H)) and a.intersects(b) and (k,m) not in ports and (m,k) not in ports:j.issues.append(k+'_'+m+'_unexpected_join')
    for key,band,mate,zface in seals:
        for other,(idx,q,lo,hi) in features.items():
            if idx==mate and (near(zface,hi) or near(zface,lo)):j.limit(key+'_'+other+'_seal_land',band.distance(q),j.wall)
    j.data.update(layer_order=[p['name'] for p in plans],stack_mm=z,bolt_count=len(cfg['bolts']),port_map=ports)
    j.finish()
    return j

def design(cfg,profile=None):
    if cfg['layout'] in ('opposed','inline'):return dual(cfg,profile)
    require(cfg['layout'] in ('panel','plate'),'Unknown layout')
    return panels(cfg)
