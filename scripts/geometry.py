"""Parametric stock, rotating envelopes and fit studies. Z points toward fittings."""
from math import pi, sin,cos,radians,hypot
from itertools import combinations
import numpy as np
from manifold3d import Manifold as M, CrossSection as C, OpType
from project import require,read,ASSETS
from routes import route

def cyl(r,a,b,x=0,y=0,n=80):
    require(b>a and r>0,'Invalid cylinder')
    return M.cylinder(b-a,r,r,n).translate((x,y,a))
def box(x,y,z,w,l,h):
    return M.cube((w,l,h)).translate((x-w/2,y-l/2,z))
def union(parts):
    return M.batch_boolean(list(parts),OpType.Add)
def radial(x,r,a):
    return x+r*cos(a),r*sin(a)
def offset(s,x):return s.translate((x,0,0))
def horizontal(a,b,r):
    x,y,z=a;dx,dy,dz=np.subtract(b,a)
    require(abs(dz)<1.e-6,'Manifold must be horizontal')
    return cyl(r,0,hypot(dx,dy)).rotate((0,90,np.degrees(np.arctan2(dy,dx)))).translate(a)
def fit(d):
    def keyed(lo,hi,s=0,angle=0):
        r=d.shaft_D/2
        y=r-d.flat_size-s
        return (cyl(r+s,lo,hi)-box(0,y-6,lo-1,15,12,hi-lo+2)).rotate((0,0,angle))
    tip=d.seat+d.L; tail=tip-d.shaft_L
    top=d.seat-d.washer_t;bottom=tail+d.R+d.washer_t
    require(top>bottom and 0<d.flat_size<d.shaft_D and d.fit>=0,'Check shaft lengths or flat')
    shaft=cyl(d.shaft_D/2,bottom,top)+keyed(top,tip)+keyed(tail,bottom,0,d.shaft_angle)
    def washer(z,a):
        return cyl(d.washer_D/2,z,z+d.washer_t)-keyed(z-1,z+d.washer_t+1,d.fit,a)
    hub=cyl(d.post_od/2,d.seat,d.window)-keyed(d.seat-1,d.seat+d.T,d.fit)
    def sector(r,z1,z2):
        return M.revolve(C([[(d.inner_r,z1),(r,z1),(r,z2),(d.inner_r,z2)]]),120,d.web_angle)
    require(0<d.inner_r<d.post_od/2 and d.web_count==int(d.web_count) and 0<d.web_angle<360/d.web_count,'Check window geometry')
    leg=sector(d.post_od/2,d.window-.2,d.edge+.1)+sector(d.port_d/2+1,d.edge,d.edge+2)
    support=hub+union(leg.rotate((0,0,60+i*360/d.web_count-d.web_angle/2)) for i in range(int(d.web_count)))
    rotor=(cyl(d.D4/2,d.back,d.disc)+cyl(d.D5/2,d.disc-.1,d.M))-cyl(d.D6/2,d.back-1,d.M+1)
    return dict(post=support,shaft=shaft,front=washer(top,0),rear=washer(tail+d.R,d.shaft_angle),rotor=rotor)

def seal(g):
    w=g['width'];cs=g['section'];z=g['depth'];gap=g.get('gap',0)
    mean=g['mean'];id0=g.get('ring_id',mean-cs)
    require(min(w,z,cs,id0,mean-w)>0 and gap>=0,'Check gland dimensions')
    return dict(squeeze_percent=round(100*(1-(z+gap)/cs),3),
                volume_fill_percent=round(100*pi*cs**2*(id0+cs)/(4*mean*w*(z+gap)),3),
                groove_inside=mean-w,groove_outside=mean+w)
def groove(g,z):
    return cyl((g['mean']+g['width'])/2,z-.1,z+g['depth'])-cyl((g['mean']-g['width'])/2,z-1,z+g['depth']+1)
def thread(f):
    major,pitch,angle=f['custom'] if 'custom' in f else read(ASSETS/'library.json')['threads'][f['thread']]
    require(min(major,pitch,angle,f['depth'],f['insertion'],f['od'])>0,'Check thread/fitting')
    return dict(major=major,pitch=pitch,angle=angle,end_clear=f['depth']-f['insertion'],
                turns=f['insertion']/pitch,radial_envelope=max(f['od'],f.get('tool_d',0))/2)
def bolt_points(d,centres,deg):
    a=radians(deg-45)
    return [(x+u*cos(a)-v*sin(a),u*sin(a)+v*cos(a)) for x in centres
            for u in (-d.bolt_pitch/2,d.bolt_pitch/2) for v in (-d.bolt_y/2,d.bolt_y/2)]
def score(d,centres,deg,cloud,bounds):
    pts=bolt_points(d,centres,deg)
    r=d.bolt_d/2
    g=min(hypot(x-u,y-v)-max(d.tool_d,d.bolt_d) for (x,y),(u,v) in combinations(pts,2))
    x0,y0,x1,y1=bounds
    X,Y,Z=cloud.T
    dz=np.maximum(Z-d.bolt_depth,0)**2
    for x,y in pts:
        g=min(g,min(x-x0,y-y0,x1-x,y1-y)-r,min(hypot(x-c,y) for c in centres)-d.lip_od/2-d.tool_d/2)
        a=np.maximum(np.sqrt((X-x)**2+(Y-y)**2)-r,0)
        g=min(g,float(np.sqrt((a*a+dz).min())))
    return g
def volute(d,angle,sign):
    # Partial spiral cut only above the seal land. The tongue ends in the outlet.
    r=d.lip_id/2
    t=np.linspace(0,1,160)
    a=angle-pi/2+.24+t*(2*pi-.24)
    rr=r+d.volute_growth*t
    pts=np.column_stack([rr*np.cos(a),sign*rr*np.sin(a)])
    if sign<0:pts=pts[::-1]
    return M.extrude(C([pts]),d.throat_h).translate((0,0,(d.back+d.disc-d.throat_h)/2))

def construct(d,cfg):
    mode=cfg['mode'];opts=cfg['settings'];sign={'CCW':1,'CW':-1}[cfg['rotation']]
    require(mode in ('single','series','parallel','distro'),'Unknown mode')
    d.has_header=mode in ('parallel','distro')
    dual=mode in ('series','parallel')
    centres=[-d.pitch/2,d.pitch/2] if dual else [0]
    require(not dual or d.pitch>d.flange,'Motor envelopes overlap')
    require(min(d.throat_h,d.throat_w,d.wall,d.bolt_d,d.tool_d,d.port_d)>0 and d.port_d<=d.inlet and d.port_d>d.post_od,'Check port, seat and support proportions')
    z=d.roof; r=d.port_d/2; end_y=-sign*(d.D4/2+1.5)
    datum=d.land_gap
    ft=fit(d)
    sleeve=opts.get('bushing')
    if sleeve:
        lo=d.seat-d.washer_t-sleeve['front_gap']-sleeve['length']
        hi=lo+sleeve['length']
        require(sleeve['front_gap']>=0 and sleeve['od']>d.rotor_bore,'Check bushing')
        ft['bushing']=cyl(sleeve['od']/2,lo,hi)-cyl(d.rotor_bore/2,lo-.1,hi+.1)
    ducts=[];paths={};cloud=[];inlets=[];outlets=[];volutes=[]
    chambers=[];pockets=[];supports=[];supply=[]
    for i,x in enumerate(centres):
        link=mode=='series' and i==0
        angle=0 if mode=='parallel' else np.arcsin((d.D4/2+1.5)/d.pitch)
        duct,samples,pts=route(d,x,link,sign,angle)
        if mode in ('parallel','distro'):
            duct=duct^box(0,0,-1,500,500,d.link_crown+1)
        ducts.append(duct);cloud.append(pts)
        paths['link' if link else 'exit'+str(i+1)]=samples
        chamber=cyl(d.lip_id/2,datum-d.step_h-1,d.floor,x)
        if opts.get('volute') and d.volute_growth>0:
            volutes.append(offset(volute(d,angle,sign),x))
            chamber=chamber+volutes[-1]
        pocket=cyl(d.inlet/2,d.floor-.1,d.edge,x)
        chambers.append(chamber);pockets.append(pocket)
        supports.append(offset(ft['post'],x))
        if mode!='series' or i==0:
            inlets.append((x,0))
            supply.append(cyl(r,d.edge-.2,(d.link_crown if mode in ('parallel','distro') else z+1),x))
        if not link:outlets.append(tuple(map(float,samples[-1][1][:2])))
    headers=[]
    if mode in ('parallel','distro'):
        h=d.link_crown;mr=1.28*r
        require(h>d.exit_bend+(d.back+d.disc)/2 and h+mr<z,'Header height')
        def header(a,b,ports):return union([horizontal((*a,h),(*b,h),mr)]+[cyl(r,h,z+1,*p) for p in ports]+[M.sphere(mr,48).translate((*p,h)) for p in (a,b)])
        if mode=='parallel':
            ins=[(0,0)];outs=[(17+d.exit_bend,end_y)]
            headers=[header(*inlets,ins),header(*outlets,outs)]
        else:
            ins=[(-33.,0.)];outs=[(outlets[0][0],end_y-sign*29),(outlets[0][0],end_y+sign*50)]
            headers=[header(ins[0],inlets[0],ins),header(*outs,outs)]
        inlets=ins;outlets=outs
    ports=inlets+outlets
    x0=min(centres)-max(37,d.flange/2+6);x1=max(centres)+max(55,d.flange/2+6)
    y0=-36;y1=36
    if mode=='distro':x0-=15;y0=-66;y1=66
    bounds=(x0,y0,x1,y1)
    blank=box((x0+x1)/2,(y0+y1)/2,datum,x1-x0,y1-y0,z-datum)
    stock=blank+union(cyl(d.lip_od/2,datum-d.step_h,datum+.3,x) for x in centres)
    arr=np.concatenate(cloud)
    opt=opts['bolt_angle']
    candidates=range(90 if d.bolt_pitch==d.bolt_y else 180) if opt=='auto' else [float(opt)]
    quality,deg=max((score(d,centres,a,arr,bounds),-a) for a in candidates)
    deg=-deg
    bolts=bolt_points(d,centres,deg)
    holes=union(cyl(d.bolt_d/2,datum-1,datum+d.bolt_depth,x,y,48) for x,y in bolts)
    tools=union(cyl(d.tool_d/2,datum-25,datum+.1,x,y,48) for x,y in bolts)
    routes=union(ducts+headers+supply+chambers+pockets)
    obstacles=union(supports)
    shell=(stock-routes)+obstacles
    filled=obstacles+union(cyl(d.post_od/2-.2,d.seat,d.window-.05,x) for x in centres)
    water=(stock^routes)-filled
    g=opts.get('groove');f=opts.get('fitting')
    cuts=[holes];info={}
    require(opts['seal'] in ('stock','custom') and (opts['seal']=='custom')==bool(g),'Specify custom groove and seal together')
    if g:
        info['ring']=seal(g)
        require(opts['seal']=='custom','Choose custom seal before cutting')
        glands=union(offset(groove(g,datum),x) for x in centres)
        require(g['mean']-g['width']>=d.lip_od,'Custom groove touches stepped lip. Move to planar land.')
        cuts.append(glands)
        info['gland_water_wall']=glands.min_gap(water,10)
        info['gland_bolt_wall']=glands.min_gap(holes,10)
    if f:
        info['thread']=th=thread(f)
        taps=[cyl(th['major']/2,z-f['depth'],z+1,*p) for p in ports]
        if f.get('helical'):
            from hardware import helix
            root=th['major']-2*th['pitch']*(.640327 if th['angle']==55 else .541266)
            require(d.port_d<=root,'Reduce bore for helix root. Use a separate stepped port profile for wider waterways.')
            tap=helix(th['major'],th['pitch'],th['angle'],f['depth']+.1)
            cuts+=[tap.translate((x,y,z-f['depth'])) for x,y in ports]
        else:cuts+=taps
        info['tool_space']=min(hypot(a-c,b-e)-2*th['radial_envelope'] for (a,b),(c,e) in combinations(ports,2))
        info['thread_wall']=min(min(x-x0,x1-x,y-y0,y1-y)-th['major']/2 for x,y in ports)
        info['thread_other_water']=min(t.min_gap(water-cyl(th['major']/2+d.wall+1,z-f['depth']-d.wall-1,z+2,*p),20) for p,t in zip(ports,taps))
        info['thread_bolt']=union(taps).min_gap(holes,20)
        info['thread_straight_depth']=min(z-(d.link_crown+1.28*r if headers else d.exit_bend+(d.disc+d.back)/2),z-d.edge)-f['depth']
    body=shell-union(cuts)
    if f:
        # Fill the port with fluid up to the face, preserving thread detail.
        water=water+((union(taps)^stock)-body)
    return locals()
