using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Web.Script.Serialization;
namespace Longeron {
internal sealed partial class DummyBeam {
 // Compare the projected span to the rail in the same direction. A low
 // crossbar can span the rail even when its height is below 1 mm.
 bool Across(V[] ring,V[] stock){
  V axis=new V();double length=0;
  for(int i=0;i<ring.Length;i++){
   var edge=ring[(i+1)%ring.Length]-ring[i];
   if(edge.Len>length){length=edge.Len;axis=edge.Unit;}
  }
  if(length<=G.E)return false;
  double a=-MaxProjection(ring,-axis),b=MaxProjection(ring,axis);
  double lo=-MaxProjection(stock,-axis),hi=MaxProjection(stock,axis);
  return b-a>=(hi-lo)*.5;
 }
 void SeparatePlates(){
  var lands=cuts.Where(c=>!plates.Any(p=>p.Skip==""&&c.T*scan.Length>=p.Lo&&c.T*scan.Length<=p.Hi)).ToArray();
  var stock=Perimeter(datum??(lands.Length==0?cuts.ToArray():lands).SelectMany(c=>c.Points).ToArray());
  foreach(var p in plates.Where(p=>p.Skip!=""&&Across(p.Shape.Ring,stock))){
   p.Skip="";Broaden(p,"폭 방향 판");
  }
  // Include partial caps and paired oblique faces BEFORE estimating the rail.

  scan.Rough=true;
  try{
   FindPartialEnd(true);FindPartialEnd(false);
   var extra=scan.Additional.Where(f=>f.X>G.E&&f.X<scan.Length-G.E&&
    !observed.Any(p=>p==f||Math.Abs(p.X-f.X)<RimTol&&p.Sign==f.Sign&&Covers(p.Ring,f.Ring))&&
    !plates.Any(p=>p.Wrap&&p.Lo<=f.X&&f.X<=p.Hi)&&Across(f.Ring,stock)).OrderBy(f=>f.X).ToList();
   foreach(var a in extra.Where(p=>p.Sign<0)){
    var b=extra.FirstOrDefault(p=>p.Sign>0&&!reserved.Contains(p)&&p.X>a.X+G.E&&Similar(a,p));
    if(b==null)continue;
    var plate=new Plate{Lo=a.X,Hi=b.X,Face=a,Other=b,Shape=a};
    Broaden(plate,"경사판 중심에서 수직화");plates.Add(plate);reserved.Add(b);
    interior.Add(a);interior.Add(b);
   }
  }finally{scan.Rough=false;}
  scan.InteriorPlanes=interior.Count;
  plates.Sort((a,b)=>a.Lo.CompareTo(b.Lo));
  foreach(var p in plates.Where(r=>r.Skip=="")){
   p.EndPlate=p.Lo==0||p.Hi==scan.Length;
   if(p.Wrap)continue;
   // Fill machined perimeter notches without bridging a concave flange.
   var hull=Perimeter(p.Shape.Ring);
   if(datum!=null&&datum.Any(v=>StrictlyInside(v,hull,RimTol)&&!StrictlyInside(v,p.Shape.Ring,RimTol)))continue;
   if(hull.Length>=3&&Area(hull)>p.Shape.Area*1.001&&Area(hull)<=1.3*p.Shape.Area){
    p.Shape=new CrossPatch{X=p.Shape.X,Sign=p.Shape.Sign,Ring=hull,Area=Area(hull)};
    Broaden(p,"판 외곽 단차 정리");
   }
  }
 }
 void SavePanels(string dir,Action<string> log){
  var panels=new List<Solid>();
  foreach(var p in plates.Where(p=>p.Skip=="")){
   try{panels.Add(PanelSolid(p,panels.Count+1,p.Shape.Ring));}
   catch(InvalidDataException ex){p.Skip="판 외곽 오류 · "+ex.Message;}
  }
  if(panels.Count>0)new Step().Save(Path.Combine(dir,"plates.step"),panels);
  log("본체 생성 전 독립 수직판 "+panels.Count+"개");
 }
 Solid PanelSolid(Plate p,int number,V[] ring){
  var s=new Solid("PLATE_"+number);
  var a=ring.Select(q=>World(q,p.Lo/scan.Length)).ToArray();
  var b=a.Select(q=>q+scan.A*p.Thickness).ToArray();
  s.Faces.Add(new Face("FRONT",a));s.Faces.Add(new Face("BACK",b));
  for(int i=0;i<a.Length;i++){
   int k=(i+1)%a.Length;
   s.Faces.Add(new Face("EDGE_"+i,a[i],a[k],b[k],b[i]));
  }
  s.Check();return s;
 }
 void SaveParts(string dir,Solid beam,Action<string> log){
  var solids=new List<Solid>{beam};
  foreach(var p in plates.Where(p=>p.Skip=="")){
   try{Recover(p);solids.Add(PanelSolid(p,solids.Count,p.Tool));}
   catch(InvalidDataException ex){p.Skip="독립 판 생성 실패 · "+ex.Message;}
  }
  new Step().Save(Path.Combine(dir,"separate.step"),solids);
  log("결합 전 독립 솔리드 · 본체 1개 · 수직판 "+(solids.Count-1)+"개");
  var js=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
  var data=js.Serialize(solids.Select(s=>s.Faces.Select(f=>f.P.Select(p=>new[]{(p-scan.O).Dot(scan.A),(p-scan.O).Dot(scan.U),(p-scan.O).Dot(scan.W)}))));
  File.WriteAllText(Path.Combine(dir,"separate.html"),@"<!doctype html><meta charset=utf-8><title>RailPlane 0.3.2</title>
<style>body{font:16px system-ui;background:#f3f6fa;color:#183149;margin:3%}canvas{width:100%;height:70vh;touch-action:none;background:white;border-radius:12px}label{margin-right:20px;font-weight:bold}input{vertical-align:middle}</style>
<h2>결합 전 형상 · RailPlane 0.3.2</h2><p><label style='color:#24689a'><input id=rail type=checkbox checked>본체</label><label style='color:#b35010'><input id=plates type=checkbox checked>수직판 "+(solids.Count-1)+@"개</label>분리 간격 <input id=gap type=range value=0 min=0 max=100></p>
<canvas id=scene></canvas><p>휠 드래그 회전 · 휠+오른쪽 이동 · 휠+왼쪽 줌 · 휠 더블클릭 맞춤 · <a href='ribs.html'>판별 결합 결과</a> · <a href='separate.step'>분리 STEP</a></p>
<script>const parts="+data+@";let yaw=.38,pitch=.45,C=document.querySelector('canvas'),ctx=C.getContext('2d'),drag,dx=0,dy=0,zoom=1,selected=null,hit=[],combo=false;
const plates=document.getElementById('plates'),rail=document.getElementById('rail'),gap=document.getElementById('gap');
function fit(){yaw=.38;pitch=.45;dx=dy=0;zoom=1;draw()}
function draw(){let w=C.width=C.clientWidth*2,h=C.height=C.clientHeight*2,polys=[],l=Infinity,r=-Infinity,b=-Infinity,t=Infinity;
parts.forEach((part,i)=>part.forEach(face=>{let z=0,ps=face.map(([x,y,v])=>{v+=i?gap.value*"+G.F(scale/50)+@":0;
let u=x*Math.cos(yaw)-y*Math.sin(yaw),q=x*Math.sin(yaw)+y*Math.cos(yaw),a=q*Math.sin(pitch)-v*Math.cos(pitch);
z+=q*Math.cos(pitch)+v*Math.sin(pitch);l=Math.min(l,u);r=Math.max(r,u);t=Math.min(t,a);b=Math.max(b,a);return [u,a]});
if(i?plates.checked:rail.checked)polys.push({i,ps,face,z:z/ps.length})}));
let k=zoom*.88*Math.min(w/(r-l),h/(b-t));hit=[];
for(let {ps,i,face} of polys.sort((a,b)=>a.z-b.z)){let path=new Path2D();ps.forEach(([x,y])=>path.lineTo(w/2+dx+k*(x-(l+r)/2),h/2+dy+k*(y-(b+t)/2)));path.closePath();hit.push([face,path]);ctx.fillStyle=selected===face?'#ffcd28':i?'#f6933cdb':'#559bceac';ctx.strokeStyle=i?'#823710':'#184264';ctx.lineWidth=1.6;ctx.fill(path);ctx.stroke(path)}}
function zoomTo(x,y,s){let z=Math.max(.05,Math.min(160,zoom*s));dx+=(x*2-C.width/2-dx)*(1-z/zoom);dy+=(y*2-C.height/2-dy)*(1-z/zoom);zoom=z}
let menu=document.createElement('div');menu.style.cssText='position:fixed;background:white;padding:10px;box-shadow:0 1px 8px #0004;display:none';document.body.append(menu);
for(let [label,fn] of [['화면 맞춤',fit],['선택 해제',()=>{selected=null;draw()}]]){let b=document.createElement('button');b.textContent=label;b.onclick=()=>{fn();menu.style.display='none'};menu.append(b)}
C.oncontextmenu=e=>e.preventDefault();C.onmousedown=e=>{e.preventDefault();menu.style.display='none';if(!drag)combo=false;else combo=true;drag=[e.clientX,e.clientY];if(e.button==1&&e.detail>1)fit()};
window.onmousemove=e=>{if(!drag)return;let x=e.clientX-drag[0],y=e.clientY-drag[1];drag=[e.clientX,e.clientY];if(!(e.buttons&4))return;
if(e.buttons&2){dx+=2*x;dy+=2*y}else if(e.buttons&1){zoomTo(e.offsetX,e.offsetY,Math.exp(-y*.012))}else{yaw+=x*.009;pitch+=y*.009}draw()};
window.onmouseup=e=>{if(!drag)return;if(!combo&&e.target===C){if(e.button===2){menu.style.left=e.clientX+'px';menu.style.top=e.clientY+'px';menu.style.display='block'}if(e.button===0){selected=null;for(let [f,path] of hit)if(ctx.isPointInPath(path,e.offsetX*2,e.offsetY*2))selected=f;draw()}}if(!e.buttons)drag=null};
C.onwheel=e=>{e.preventDefault();zoomTo(e.offsetX,e.offsetY,Math.exp(e.deltaY*.0012));draw()};
window.onblur=()=>drag=null;window.onresize=document.oninput=draw;draw()</script>",G.Utf);
 }
}
}
