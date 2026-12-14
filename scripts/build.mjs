// Build and check the two flat, two-piece Sculta Loop layouts. Node 18+.
import {spawnSync} from 'node:child_process';
import {existsSync, mkdirSync, readFileSync, writeFileSync, mkdtempSync, renameSync, rmSync} from 'node:fs';
import {homedir} from 'node:os';
import {resolve, join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const [kind, dest, custom] = process.argv.slice(2);
if (!['distro','block'].includes(kind) || !dest) {
  console.error('node build.mjs distro|block NEW_FOLDER [edited.sculta]');
  process.exit(2);
}
const src = custom || fileURLToPath(new URL('../assets/'+kind+'.sculta',import.meta.url));
const code = readFileSync(src,'utf8');
const out = resolve(dest);
const cached = join(homedir(),'.cache','sculta-loop','0.4.7','sculta.exe');
const exe = process.env.SCULTA || (existsSync(cached) ? cached : 'sculta');
function check(ok,msg) { if (!ok) throw Error(msg); }
function run(source,...args) {
  const r = spawnSync(exe,['eval','--json','--strict','--no-fs',...args,'-'],
    {input:source,encoding:'utf8',windowsHide:true,timeout:30000});
  if (r.error) throw r.error;
  check(r.status===0,r.stderr+' '+r.stdout);
  const result = JSON.parse(r.stdout);
  check(result.ok && !result.boolean_approximate, result.text);
  for (const [name,p] of Object.entries(result.parts)) {
    check(p.watertight && p.consistent_winding && p.components===1 && p.signed_volume>0 &&
      !p.degenerate_faces && !p.non_manifold_edges && !p.non_manifold_verts, 'Invalid solid '+name);
  }
  return result;
}

// Cancel shared edges on a planar mating face and trace its boundary polygons.
const near = (x,y) => Math.abs(x-y)<0.0001;
function contours(file,z) {
  const b = readFileSync(file), edges = new Map(), next = new Map();
  check(b.length===84+b.readUInt32LE(80)*50,'Expected binary STL');
  for(let i=96;i<b.length;i+=50){
    const t=[i,i+12,i+24].map(p=>[b.readFloatLE(p),b.readFloatLE(p+4),b.readFloatLE(p+8)]);
    if (!t.every(p=>near(p[2],z))) continue;
    const xy=t.map(p=>p.slice(0,2));
    for (let j=0;j<3;j++){
      const a=xy[j], c=xy[(j+1)%3];
      if (!edges.delete(c+'|'+a)) edges.set(a+'|'+c,[a,c]);
    }
  }
  for(const [a,c] of edges.values()){
    check(!next.has(String(a)), 'Ambiguous mating face');
    next.set(String(a),c);
  }
  const rings=[];
  while(next.size){
    const first=next.keys().next().value, pts=[];
    let key=first;
    do {
      check(next.has(key),'Open contour');
      const p=next.get(key);
      pts.push(p); next.delete(key); key=String(p);
    } while(key!==first);
    const xs=pts.map(p=>p[0]), ys=pts.map(p=>p[1]);
    const w=Math.max(...xs)-Math.min(...xs), h=Math.max(...ys)-Math.min(...ys);
    rings.push({pts,x:Math.min(...xs)+w/2,y:Math.min(...ys)+h/2,w,h});
  }
  // These templates have one outer perimeter, with no islands on this plane.
  check(rings.length>1,'Missing mating face');
  return rings.sort((a,b)=>b.w*b.h-a.w*a.h).slice(1);
}
function fits({x,y,w}, {pts}) {
  let inside=false;
  for(let i=0;i<pts.length;i++){
    const [a,b]=pts[i], [c,d]=pts[(i+1)%pts.length], u=c-a, v=d-b;
    if ((b>y)!==(d>y) && x<a+(y-b)*u/v) inside=!inside;
    const t=Math.max(0,Math.min(1,((x-a)*u+(y-b)*v)/(u*u+v*v)));
    if (Math.hypot(x-a-u*t,y-b-v*t)<=w/2) return false;
  }
  return inside;
}
function audit(base,cover,parts) {
  const holes=contours(base,parts.base.bbox_max[2]);
  const lid=contours(cover,0);
  const count=kind==='block'?1:3;
  const bolts=parts.base.genus;
  check(bolts>0 && holes.length===bolts+count && lid.length===bolts+2*count &&
    parts.cover.genus===lid.length,'Unexpected number of openings or pockets');
  const ports=[];
  for(const p of lid){
    check(near(p.w,p.h) && p.pts.every(([x,y])=>near(Math.hypot(x-p.x,y-p.y),p.w/2)),
      'Cover openings must be circular');
    const j=holes.findIndex(q=>near(q.x,p.x)&&near(q.y,p.y)&&near(q.w,p.w)&&near(q.h,p.h));
    if(j>=0) holes.splice(j,1);
    else ports.push(p);
  }
  check(holes.length===count && ports.length===2*count,'Fastener mismatch');
  holes.sort((a,b)=>a.x-b.x || b.y-a.y);
  const routes=holes.map(h=>ports.filter(p=>fits(p,h)).map(p=>[p.x,p.y]).sort(([x,y],[a,b])=>x-a||b-y));
  check(routes.every(pair=>pair.length===2),'Port crosses a wall or pocket does not have two ports');
  return {matched_fasteners:bolts,port_pairs_xy_mm:routes};
}
function build(tmp) {
  const file=name=>join(tmp,name);
  const spread=/^spread\s*=\s*0\s*$/m;
  check(spread.test(code),'Use spread = 0 for assembly');
  const {parts,warnings}=run(code,'--scene','--out',file('assembly.glb'));
  check(Object.keys(parts).length===2 && parts.base && parts.cover &&
    near(parts.base.bbox_max[2],parts.cover.bbox_min[2]),'Check lid placement');
  for(const [name,solid] of [['base','_body'],['cover','_cap']]){
    const {parts:p}=run(code+'\nexported = '+solid+'\n','--out',file(name+'.stl'));
    const a=parts[name], b=p.exported;
    check(near(a.volume,b.volume) && near(b.bbox_min[2],0) &&
      [0,1].every(i=>near(a.bbox_min[i],b.bbox_min[i]) && near(a.bbox_max[i],b.bbox_max[i])),
      'Check local and assembled coordinates of '+name);
  }
  const layout=audit(file('base.stl'),file('cover.stl'),parts);
  run(code.replace(spread,'spread = 1\n'),'--scene','--render',file('open.png'),'--size','1024','--view','iso');
  run(code,'--scene','--render',file('top.png'),'--size','1024','--view','top');
  writeFileSync(file(kind+'.sculta'),code);
  writeFileSync(file('check.json'),JSON.stringify({kind,mockup_only:true,...layout,parts,warnings},null,2));
  console.log(kind,layout, warnings);
}
try {
  check(!existsSync(out),'Choose a new output directory');
  mkdirSync(dirname(out),{recursive:true});
  const tmp=mkdtempSync(out+'.tmp-');
  try { build(tmp); renameSync(tmp,out); }
  catch(e) { rmSync(tmp,{recursive:true,force:true}); throw e; }
} catch(e) { console.error(e.message); process.exitCode=1; }
