"""Nominal thread visualizations. No tolerance, lead-in or tap relief."""
from project import ASSETS,read,write,require
import numpy as np
from math import pi,tan,radians,ceil
from routes import sweep
def helix(major,pitch,angle,length):
    depth=pitch*(.640327 if angle==55 else .541266)
    flank=depth*tan(radians(angle/2))/pitch
    require(0<depth<major/2 and 0<flank<.5 and 0<length/pitch<=100,'Check thread profile')
    phase=np.arange(64)/64
    circles=np.column_stack([np.cos(phase*2*pi),np.sin(phase*2*pi)])
    rings=[]
    for z in np.linspace(0,length,ceil(32*length/pitch)+1):
        f=np.abs((phase-z/pitch+.5)%1-.5)
        height=np.clip((.25+flank/2-f)/flank,0,1)
        radius=major/2-depth+depth*height
        rings.append(np.column_stack([circles*radius[:,None],np.full(len(radius),z)]))
    return sweep(rings)
def deliver(obj,p,data):
    from output import mesh
    from checks import export_check
    p.mkdir(parents=True,exist_ok=False)
    m=p/'reference.stl'
    mesh(obj).export(m)
    result=export_check(m,obj.volume(),obj.bounding_box())
    write(p/'check.json',dict(reference=data,check=result))
    require(result['ok'],'Invalid reference export')
    print(m)
def envelope(name,p):
    from geometry import box
    row=read(ASSETS/'library.json')[name]
    deliver(box(0,0,0,*row['bounds']),p,row)
def tool(name,length,p):
    row=read(ASSETS/'library.json')['threads'][name]
    deliver(helix(*row,length),p,dict(thread=name,length=length,profile=row,scope='Illustrative male helix with flat truncation'))
