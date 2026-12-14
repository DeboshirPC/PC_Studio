"""Local millimetre projects, no eval or user code execution."""
import ast, json, math, operator, os, re, shutil, sys, tempfile
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'assets'
def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def write(p,x):
    p=Path(p)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=p.parent,delete=False) as t:
        t.write(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    os.replace(t.name,p)
def require(cond,msg):
    if not cond: raise ValueError(msg)
def num(x):
    require(type(x) in (float,int) and math.isfinite(x),'Expected finite number')
    return x
def timestamp():
    return datetime.now(timezone.utc).isoformat()
def key(k):
    require(re.fullmatch('[a-zA-Z][a-zA-Z_0-9]*',k),'Invalid parameter name')
    return k
def resolve(cfg):
    raw=cfg['measurements']|cfg['assumptions']
    rules=cfg['formulas']
    require(len(raw)==len(cfg['measurements'])+len(cfg['assumptions']) and not raw.keys()&rules.keys(),'Conflicting parameter sources')
    d={key(k):num(obj['value']) for k,obj in raw.items()}
    active=set()
    ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
    def expr(n):
        if isinstance(n,ast.Constant): return num(n.value)
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub): return -expr(n.operand)
        if isinstance(n,ast.Name): return calc(n.id)
        if isinstance(n,ast.BinOp) and type(n.op) in ops: return ops[type(n.op)](expr(n.left),expr(n.right))
        raise ValueError('Only numbers, names and + - * /')
    def calc(k):
        if k in d:return d[k]
        require(k in rules and k not in active,'Unknown or circular dependency '+k)
        active.add(k)
        d[k]=round(num(expr(ast.parse(rules[k],mode='eval').body)),9)
        active.remove(k)
        return d[k]
    for k in rules:calc(key(k))
    return d

def load(p):
    cfg=read(p/'project.json')
    for k in ('measurements','assumptions'):cfg[k]=read(p/(k+'.json'))
    return cfg
def save(p,cfg,why):
    d=resolve(cfg)
    rev=p/'revisions'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    rev.mkdir()
    write(rev/'snapshot.json',dict(cfg,resolved=d,change=why))
    for k in ['measurements','assumptions']:write(p/(k+'.json'),cfg[k])
    write(p/'project.json',{k:v for k,v in cfg.items() if k not in ('measurements','assumptions')})
    write(p/'resolved.json',d)
    return rev
def init(p,profile,mode):
    src=ASSETS/'SC1000.json' if profile=='SC1000' else Path(profile)
    cfg=read(src)
    if mode:cfg['mode']=mode
    resolve(cfg)
    p.mkdir(parents=True,exist_ok=False)
    for k in 'references components revisions drawings validation exports'.split():(p/k).mkdir()
    shutil.copyfile(ASSETS/'library.json',p/'components/library.json')
    return save(p,cfg,'init')
def change(cfg,k,v,source,note):
    key(k)
    require(source in ('user','cad','photo','assumed','design'),'source user/cad/photo/assumed/design')
    require(k not in cfg['formulas'],'Change the input of this formula instead')
    for cat in ['measurements','assumptions']:cfg[cat].pop(k,None)
    cat='measurements' if source in ('user','cad') else 'assumptions'
    cfg[cat][k]=dict(value=num(float(str(v).replace(',','.'))),source=source,note=note,date=timestamp())
def estimate(data):
    import numpy as np
    pairs=np.asarray(data['segments_px'],float)
    require(pairs.ndim==3 and pairs.shape[1:]==(2,2),'segments_px must be pairs')
    if 'plane_mm' in data:
        a=[]
        for (x,y),(u,v) in zip(data['plane_px'],data['plane_mm'],strict=True):
            a.extend([[x,y,1,0,0,0,-u*x,-u*y,-u],[0,0,0,x,y,1,-v*x,-v*y,-v]])
        require(len(a)>=8 and np.linalg.matrix_rank(a)>=8,'Need 4 non-collinear control points')
        H=np.linalg.svd(a)[2][-1].reshape(3,3)
        xy=np.c_[pairs.reshape(-1,2),np.ones(pairs.size//2)]@H.T
        require(np.min(abs(xy[:,2]))>1e-10,'Points at infinity')
        pairs=(xy[:,:2]/xy[:,2:]).reshape(-1,2,2)
    else:
        require(data['ref_px']>0 and data['ref_mm']>0,'Scale must be positive')
        pairs=pairs*data['ref_mm']/data['ref_px']
    return dict(source='photo',coplanar_only=True,mm=np.linalg.norm(pairs[:,1]-pairs[:,0],axis=1).round(4).tolist())
