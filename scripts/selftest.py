"""Forward tests for local models, no downloads or modifications to user projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import xml.etree.ElementTree as ET
from project import init,load,read,resolve,change,save,estimate,require
from checks import check,export_check
from geometry import construct,seal,box,thread
from output import outputs,guide,drawing,mesh
from hardware import helix
def run():
    with TemporaryDirectory() as td:
        root=Path(td);p=root/'pump'
        init(p,'SC1000','series')
        c=load(p)
        change(c,'M','13,2','user','test');save(p,c,'edit')
        require(resolve(load(p))['gap_face']==1.1,'Formula not refreshed')
        c['formulas']['M2']='M2+1'
        try:resolve(c)
        except ValueError:pass
        else:raise AssertionError('cycle')
        pts=dict(plane_px=[[1,1],[5,1],[4,3],[2,3]],plane_mm=[[0,0],[4,0],[4,3],[0,3]],segments_px=[[[1,1],[4,3]]])
        require(estimate(pts)['mm']==[5],'Perspective')
        require(estimate(dict(segments_px=pts['segments_px'],ref_px=1,ref_mm=2))['mm']==[7.2111],'Scale')
        print('Project, formulas, scale, perspective OK',flush=True)
        for mode in ('single','series','parallel','distro'):
            cfg=read(p/'revisions'/sorted(q.name for q in (p/'revisions').iterdir())[0]/'snapshot.json')
            cfg['mode']=mode
            d=SimpleNamespace(**resolve(cfg));j=construct(d,cfg)
            r,s=check(d,cfg,j)
            require(r['ok'],str(r['issues']))
            out=root/mode;out.mkdir()
            outputs(out,j,r,s)
            require(r['ok'],str(r['exports']))
            drawing(out,j,r);guide(out,j,r)
            for k in ('layout','measure'):ET.parse(out/(k+'.svg'))
            require(not export_check(out/'body.stl',volume=1)['ok'],'Volume mismatch')
            print(mode,'geometry, hydraulics, STL, SVG and 5 Sculta scenes OK',flush=True)
            if mode=='series':
                j['water']+=box(0,0,29,75,5,4)
                require('wrong_connectivity' in check(d,cfg,j)[0]['issues'],'Bypass not detected')
                cfg['settings']['bolt_angle']=45
                bad=check(d,cfg,construct(d,cfg))[0]
                require('water_to_bolts' in bad['issues'] and bad['close_bolts'],'Bolt clash')
                print('Bypass and fastener collision detected',flush=True)
        c=load(p);c['rotation']='CW';c['settings']['volute']=True
        change(c,'volute_growth',1.3,'design','test')
        d=SimpleNamespace(**resolve(c))
        j=construct(d,c);r,_=check(d,c,j)
        require(j['volutes'] and r['ok'],str(r['issues']))
        c2=load(p)
        change(c2,'M',13,'user','test')
        c2['rotation']='CW'
        d2=SimpleNamespace(**resolve(c2));m=construct(d2,c2)
        rc,sc=check(d2,c2,m);out=root/'mirror';out.mkdir()
        outputs(out,m,rc,sc)
        require(rc['ok'],str(rc['issues']))
        change(c,'travel',2,'design','test')
        d=SimpleNamespace(**resolve(c))
        require('gap_face' in check(d,c,construct(d,c))[0]['issues'],'Travel not detected')
        require(seal(dict(mean=54,width=2.8,depth=1.6,section=2))['squeeze_percent']==20,'Seal')
        for k in ['G1/4','G1/8','M3','M4','M5','M6']:
            t=thread(dict(thread=k,depth=6,insertion=5,od=20))
            require(mesh(helix(t['major'],t['pitch'],t['angle'],3)).is_volume,k)
        print('CW volute, travel, seal and six helices OK')
