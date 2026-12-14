"""Parametric swept cutters and local Darcy estimates. Units mm, L/min, Pa."""
from math import ceil,sin,cos,pi,atan2,asin,sqrt,log10
import numpy as np
from manifold3d import Manifold as M, Mesh64
from project import require

def polygon_area(p):
    return abs(np.sum(p[:,0]*np.roll(p[:,1],-1)-p[:,1]*np.roll(p[:,0],-1)))/2

def profile(circle,w,h,corner):
    require(0<corner<=min(w,h)/2,'Impossible rounding')
    low=np.zeros(len(circle)); high=low+w+h
    for _ in range(32):
        m=(high+low)/2
        e=np.maximum(0,abs(circle*m[:,None])-[w/2,h/2]+corner)
        ok=np.sum(e*e,axis=1)<corner**2
        low[ok]=m[ok]; high[~ok]=m[~ok]
    return circle*low[:,None]

def sweep(rings):
    m,n=len(rings),len(rings[0])
    verts=[p for ring in rings for p in ring]
    faces=[]
    for i in range(m-1):
        for j in range(n):
            a=i*n+j;b=i*n+(j+1)%n
            faces.extend([[a,b,a+n],[b,b+n,a+n]])
    for i in [0,m-1]:
        k=i*n;c=len(verts);verts.append(rings[i].mean(axis=0))
        for j in range(n):
            tri=[c,k+j,k+(j+1)%n]
            faces.append(tri if i else tri[::-1])
    out=M(Mesh64(np.array(verts),np.array(faces,np.uint64)))
    require(out.volume()>0 and not out.is_empty(),'Invalid sweep')
    return out

def route(d,xoff,link,sign,angle=None):
    pitch=d.pitch
    r=d.D4/2+1.5
    straight=17
    z0=d.back+d.W/2
    end=d.port_d/2
    if angle is None: angle=asin(r/pitch)
    circle=np.array([(cos(i*pi/24),sin(i*pi/24)) for i in range(48)])
    start=profile(circle,d.throat_w,d.throat_h,d.rounding)
    A0=polygon_area(start);A1=polygon_area(circle*end)
    def ease(t):
        t=max(0,min(1,t));return t*t*(3-2*t)
    rings=[];samples=[]
    def add(x,z,a,length,pr=None,cy=-r):
        if pr is None:
            t=ease((length-15)/25)
            pr=start*(1-t)+circle*end*t
            pr*=sqrt((A0+(A1-A0)*t)/polygon_area(pr))
        transform=np.array([[cos(angle),-sin(angle),0],[sign*sin(angle),sign*cos(angle),0],[0,0,1]])
        c=transform@[x,cy,z]+[xoff,0,0]
        u=transform@[0,1,0];v=transform@[-sin(a),0,cos(a)]
        ring=c+pr[:,0,None]*u+pr[:,1,None]*v
        rings.append(ring if sign>0 else ring[::-1])
        if length>=0:
            samples.append((length,c,u,v,polygon_area(pr),np.linalg.norm(pr-np.roll(pr,1,axis=0),axis=1).sum()))
    for i in range(24):
        x=-14+i*14/24;t=ease(i/24)
        outer=sqrt((d.lip_id/2-.35)**2-x*x)*(1-t)+(r+d.throat_w/2)*t
        w=4+(d.throat_w-4)*t
        add(x,z0,0,x,profile(circle,w,d.throat_h,min(w/2,d.rounding)),-outer+w/2)
    for x in range(straight+1):add(x,z0,0,x)
    if link:
        total=sqrt(pitch*pitch-r*r)
        bend=d.link_bend; crown=d.link_crown
        dx=total-bend-straight;theta=2*atan2(crown-z0,dx)
        require(0<theta<pi/2 and crown-bend>d.edge,'Check pitch, crown and bend')
        R=dx/(2*sin(theta))
        require(min(R,bend)>end,'Bend too tight')
        for a in np.linspace(0,theta,31)[1:]:
            add(straight+R*sin(a),z0+R*(1-cos(a)),a,straight+R*a)
        for a in np.linspace(theta,0,31)[1:]:
            add(total-bend-R*sin(a),crown-R*(1-cos(a)),a,straight+R*(2*theta-a))
        s=straight+2*R*theta
        for a in np.linspace(0,pi/2,37)[1:]:
            add(total-bend+bend*sin(a),crown-bend*(1-cos(a)),-a,s+bend*a)
        for zz in np.linspace(crown-bend,d.edge-.2,5)[1:]:
            add(total,zz,-pi/2,s+bend*pi/2+crown-bend-zz)
    else:
        R=d.exit_bend
        require(R>end and z0+R<d.roof,'Exit bend exceeds roof')
        for a in np.linspace(0,pi/2,37)[1:]:
            add(straight+R*sin(a),z0+R*(1-cos(a)),a,straight+R*a)
        last=d.link_crown if getattr(d,'has_header',False) else d.roof
        for zz in np.linspace(z0+R,last,max(2,ceil(last-z0-R)+1))[1:]:
            add(straight+R,zz,pi/2,straight+R*pi/2+zz-z0-R)
        add(straight+R,last+1,pi/2,straight+R*pi/2+last+1-z0-R)
    return sweep(rings),samples,np.concatenate(rings)

def loss(samples,fluid):
    q=fluid['lpm']/60000;rho=fluid['rho'];mu=fluid['mu'];rough=fluid['roughness_mm']/1000
    require(q>0 and rho>0 and mu>0 and rough>=0 and fluid['K']>=0,'Check SI fluid inputs')
    pa=0;transition=False;vmax=0
    for row,nxt in zip(samples,samples[1:]):
        l,area,per=row[0],row[4],row[5]
        D=4*area/per*.001; v=q*1e6/area;Re=rho*v*D/mu
        vmax=max(vmax,v)
        transition|=bool(2000<=Re<=4000)
        f=64/Re if Re<2000 else .25/log10(rough/(3.7*D)+5.74/Re**.9)**2
        pa+=rho*v*v/2*f*(nxt[0]-l)*.001/D
    return dict(lpm=fluid['lpm'],friction_Pa=None if transition else round(pa,2),transition=transition,
                local_Pa_at_peak=round(fluid['K']*rho*vmax*vmax/2,2),peak_m_s=round(vmax,3))

def sample_route(body,rows):
    # First wall from the centre. Partial circular profiles at chamber overlap are excluded.
    rays=np.arange(96)*pi/48+.001
    out=[]
    for (l,c,u,v,A,P) in rows:
        if l<17 or c[2]>body.bounding_box()[5]-.001: continue
        rr=[]
        for direction in np.cos(rays)[:,None]*u+np.sin(rays)[:,None]*v:
            hits=body.ray_cast(c,c+25*direction)
            if not hits:break
            rr.append(float(np.linalg.norm(np.array(hits[0].position)-c)))
        area=round(sum(x*y for x,y in zip(rr,rr[1:]+rr[:1]))*.5*sin(pi/48),3) if len(rr)==96 else None
        out.append([round(l,3),*map(lambda a:round(float(a),4),c),round(A,3),area])
    return out
