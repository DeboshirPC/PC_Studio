"""Forward/reverse setup, channel, wall and artifact regression checks."""
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from cnc_output import make,design,Path,require,ASSETS,read

def test():
    p=read(ASSETS/'SC1000.json')
    def inp(layout):return read(ASSETS/('cnc-'+layout+'.json'))
    with TemporaryDirectory() as t:
        for name,n in [('opposed',2),('inline',3),('plate',2),('panel',2)]:
            c=inp(name);folder=Path(t)/name;folder.mkdir()
            if name=='inline':c['material']='COPPER'
            r=make(c,p,folder)
            require(r['ok'],str(r['issues']))
            require(len(list(folder.glob('*.dxf')))==n,name+' setup count')
            for f in folder.glob('*.svg'):ET.parse(f)
            if name in ('opposed','inline'):
                j=design(c,p)
                for o in j.ops:
                    if o.face=='Z-':require(abs(o.view.centroid.x+o.shape.centroid.x-j.w)<.001,'Z- flip')
                    if o.face=='X-':require(abs(o.view.centroid.y-c['side_z']+j.a)<.001,'X- origin')
                require(r['exports']['billet']['solids']==1 and r['exports']['water']['solids']==1,'Parts')
                require(('plug' in r['exports'])==(name=='inline'),'Plug')
            print(name,'OK',flush=True)
    for name,key,v,err in [
        ('opposed','inlet_web',.3,'wall_'),
        ('opposed','ring_tool',4.5,'tool_fit'),
        ('opposed','small_reach',4,'D_reach'),
        ('opposed','port_od',8,'fitting_radial_land'),
        ('opposed','port_od',26,'port_motor'),
        ('inline','bed',[300,200,130],'side_setup_travel'),
        ('inline','plug_length',37,'plug_stop'),
        ('inline','end_land',4,'cross_post'),
        ('inline','side_reach',70,'gallery_reach')]:
        c=inp(name);c[key]=v;j=design(c,p)
        require(any(err in k for k in j.issues),str((key,j.issues)))
    c=inp('plate');c['plates'][0]['features'][0]['radius']=.2
    require(any('corner' in k for k in design(c,p).issues),'Sharp internal corner')
    c=inp('plate');c['plates'][0]['features'][1]['depth']=8
    require(any('pocket_slot' in k for k in design(c,p).issues),'Thin web')
    c=inp('panel');c['plates'][1]['features'][0]['xy']=[22,22]
    require('in_port_alignment' in design(c,p).issues,'Port registration')
    print('12 negative tests OK')
