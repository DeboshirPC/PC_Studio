"""Local pump project commands. All geometry is in millimetres."""
import os,sys,json,shutil,hashlib,base64,re
from pathlib import Path
from types import SimpleNamespace
from html import escape
from project import ASSETS,init,change,read,write,save,load,resolve,estimate,require
if os.name=='nt' and 'LOCALAPPDATA' in os.environ:
    cache=Path(os.environ['LOCALAPPDATA'])/'sculta-loop'/('deps-py%d%d'%sys.version_info[:2])
    if cache.is_dir() and sys.prefix==sys.base_prefix:sys.path.insert(0,str(cache))
USAGE="""loop.py cnc init DIR opposed|inline|plate|panel [POM|COPPER|PMMA]
  cnc build DIR | cnc check DIR | cnc test
  init DIR [SC1000|PROFILE.json] [single|series|parallel|distro]
  set DIR PARAM NUMBER user|cad|photo|assumed|design [NOTE]
  option DIR mode|rotation|process|settings.KEY VALUE_OR_@JSONFILE
  ref DIR FILE   | build DIR | diff DIR REV1 REV2 | profile DIR NEW.json
  estimate POINTS.json | audit MODEL [EXPECTED.json] | library | envelope D5|DDC DIR
  thread G1/4|G1/8|M3|M4|M5|M6 LENGTH_MM DIR | ring GROOVE.json | selftest"""
def emit(x):print(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False))
def build(p):
    cfg=load(p)
    from geometry import construct
    from checks import check
    from output import outputs,drawing,guide
    d=SimpleNamespace(**resolve(cfg))
    rev=save(p,cfg,'build').name
    folder=p/'exports'/rev;folder.mkdir()
    status=dict(revision=rev,path='exports/'+rev,ok=False)
    write(p/'latest.json',status)
    try:
        j=construct(d,cfg)
        r,sections=check(d,cfg,j)
        if r['ok']:outputs(folder,j,r,sections)
        drawing(folder,j,r);guide(folder,j,r)
        for k in ['layout','measure']:shutil.copyfile(folder/(k+'.svg'),p/'drawings'/(rev+'-'+k+'.svg'))
    except Exception as err:
        r={'ok':False,'issues':[type(err).__name__+' '+str(err)]}
        raise
    finally:
        if 'r' in locals():
            write(folder/'check.json',r);write(p/'validation'/(rev+'.json'),r)
            status.update(ok=r['ok'],issues=r['issues']);write(p/'latest.json',status)
    emit(status)
    return r['ok']
def diff(p,a,b):
    def get(k):
        require(re.fullmatch(r'[0-9]{8}T[0-9]{12}Z',k),'Expected revision ID')
        x=read(p/'revisions'/k/'snapshot.json')
        return {key:v for key,v in x.items() if key!='change'}
    def flatten(obj,path=''):
        if not isinstance(obj,dict):return {path:obj}
        return {k:v for t,o in obj.items() for k,v in flatten(o,(path+'.' if path else '')+t).items()}
    x=flatten(get(a));y=flatten(get(b))
    delta={k:[x.get(k),y.get(k)] for k in sorted(x.keys()|y.keys()) if x.get(k)!=y.get(k)}
    page=['<!doctype html><meta charset="utf-8"><title>Sculta Loop</title><style>body{font:16px Segoe UI,sans-serif;margin:2em;color:#173044}figure{display:inline-block;width:49%;margin:0}img{width:100%}td,th{padding:.45em;text-align:left;border-bottom:1px solid #ccc}</style><h1>Сравнение ревизий</h1>']
    for k in (a,b):
        page.append('<figure>'+k)
        for f in ('layout.svg','channels.png'):
            src=p/'exports'/k/f
            if src.exists():
                mime='svg+xml' if f.endswith('svg') else 'png'
                page.append('<img src="data:image/'+mime+';base64,'+base64.b64encode(src.read_bytes()).decode()+'">')
        page.append('</figure>')
    page.append('<table><tr><th>Параметр</th><th>'+a+'</th><th>'+b+'</th></tr>')
    for k,v in delta.items():page.append('<tr>'+''.join('<td>'+escape(str(t))+'</td>' for t in (k,*v))+'</tr>')
    path=p/'drawings'/(a+'--'+b+'.html')
    path.write_text(''.join(page)+'</table>',encoding='utf8')
    emit(dict(path=str(path),changes=delta))
def option(cfg,k,s):
    fields=k.split('.')
    require(k in ('mode','rotation','process') or fields[0]=='settings' and len(fields)>1,'Invalid option')
    obj=cfg
    for part in fields[:-1]:obj=obj[part]
    require(fields[-1] in obj or k=='settings.min_area_ratio','Unknown option')
    if s.startswith('@'):v=read(s[1:])
    else:
        try:v=json.loads(s)
        except ValueError:v=s
    obj[fields[-1]]=v
def main(argv):
    if not argv or argv[0] in ('-h','--help'):print(USAGE);return True
    cmd,*args=argv
    if cmd=='cnc':
        from cnc_output import cli
        return cli(args)
    if cmd=='library':emit(read(ASSETS/'library.json'));return True
    if cmd=='selftest':
        from selftest import run
        run();return True
    if cmd=='thread':
        from hardware import tool
        tool(args[0],float(args[1]),Path(args[2]).resolve());return True
    if cmd=='envelope':
        from hardware import envelope
        envelope(args[0],Path(args[1]).resolve());return True
    path,*args=args;p=Path(path).resolve()
    if cmd=='estimate':emit(estimate(read(p)));return True
    if cmd=='ring':
        from geometry import seal
        emit(seal(read(p)));return True
    if cmd=='audit':
        from checks import export_check
        result=export_check(p,**(read(args[0]) if args else {}));emit(result);return result['ok']
    if cmd=='init':print(init(p,args[0] if args else 'SC1000',args[1] if len(args)>1 else None).name);return True
    if cmd=='diff':diff(p,*args);return True
    if cmd=='build':return build(p)
    cfg=load(p)
    if cmd=='set':change(cfg,*args[:3],' '.join(args[3:]))
    elif cmd=='option':option(cfg,*args)
    elif cmd=='ref':
        src=Path(args[0]);digest=hashlib.sha256(src.read_bytes()).hexdigest()
        target=p/'references'/(digest[:12]+'-'+src.name)
        if not target.exists():shutil.copyfile(src,target)
        cfg.setdefault('references',{})[target.name]=digest
    elif cmd=='profile':
        out=Path(args[0]);require(not out.exists(),'Profile exists')
        cfg.pop('references',None);write(out,cfg);return True
    else:raise ValueError(USAGE)
    print(save(p,cfg,cmd+' '+args[0]).name)
    return True
if __name__=='__main__':
    try:sys.exit(0 if main(sys.argv[1:]) else 1)
    except Exception as ex:
        print(type(ex).__name__,str(ex),file=sys.stderr);sys.exit(2)
