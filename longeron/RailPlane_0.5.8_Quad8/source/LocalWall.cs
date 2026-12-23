using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Longeron {
partial class Job {
 // For a local cut into the fold, a continuous inner hinge may no longer
 // exist. Edit the actual ramp loop and its incident planes instead of
 // manufacturing a rail of constant section or guessing a new shell.
 sealed class LocalWall {
  public V Center,Normal,Land;
  public double Start,End,Station,VolumeError;
 }
 readonly List<LocalWall> localWalls=new List<LocalWall>();
 static bool Lock(Face f){return new Span(0,1,1,1,f.Name).Locked;}
 static Solid LocalCandidate(Solid s,int index,V axis,V origin,out LocalWall proof){
  proof=null;
  var ramp=s.Faces[index];
  double dot=ramp.N.Dot(axis);
  if(Math.Abs(dot)<G.E||Math.Abs(dot)>1-1e-9||Lock(ramp)||ramp.P.Count!=4)return null;
  V land=(ramp.N-axis*dot).Unit;
  Func<V,double> x=p=>(p-origin).Dot(axis);
  double a=ramp.P.Min(x),b=ramp.P.Max(x);
  if(b-a<4*G.E||ramp.P.Count(p=>G.Eq(x(p),a))!=2||ramp.P.Count(p=>G.Eq(x(p),b))!=2)return null;
  var moved=new HashSet<V>(ramp.P);
  var nearby=s.Faces.Where(f=>f!=ramp&&f.P.Any(moved.Contains)).ToList();
  // Moving the shared vertices in the axial direction must not rotate
  // any side plane or drag an attachment through a thickness transition.
  if(nearby.Any(f=>Lock(f)||Math.Abs(f.N.Dot(axis))>1e-8))return null;
  foreach(double end in new[]{a,b}){
   var edge=ramp.P.Where(p=>G.Eq(x(p),end)).ToList();
   if(!nearby.Any(f=>f.N.Near(land)&&edge.All(f.P.Contains)))return null;
  }
  V across=axis.Cross(land).Unit;
  // Require an opposite skin behind both lands. This excludes changes
  // of rail width, unsupported ridges and the fixed corner itself.
  var back=s.Faces.Where(f=>f.N.Near(-land)).ToList();
  foreach(double end in new[]{a,b}){
   V p=V.Avg(ramp.P.Where(q=>G.Eq(x(q),end)));
   if(!back.Any(f=>{
    double t=(p-f.P[0]).Dot(land);
    double width=f.P.Max(v=>v.Dot(across))-f.P.Min(v=>v.Dot(across));
    return t>G.E&&2*t<=width+G.E&&SolidProof.OnFace(f,p-land*t,-land);
   }))return null;
  }
  // For this straight extrusion the signed volume is affine in the new
  // station. Evaluate two trial solids to solve for its exact zero.
  Func<double,Solid> move=station=>{
   var result=new Solid(s.Name);
   foreach(Face f in s.Faces){
    var next=new Face(f.Name,f.P.Select(p=>moved.Contains(p)?p+axis*(station-x(p)):p).ToArray());
    next.SourceId=f.SourceId;
    result.Faces.Add(next);
   }
   return result;
  };
  double l=a+.25*(b-a),r=b-.25*(b-a);
  double dv1=move(l).Vol-s.Vol,dv2=move(r).Vol-s.Vol;
  if(Math.Abs(dv1-dv2)<1e-9)return null;
  double pos=l-dv1*(r-l)/(dv2-dv1);
  if(pos<=a+G.E||pos>=b-G.E)return null;
  var updated=move(pos);
  updated.Check();
  double error=updated.Vol-s.Vol;
  if(Math.Abs(error)>Math.Max(.00001,s.Vol*1e-10))return null;
  for(int j=0;j<s.Faces.Count;j++){
   var f=s.Faces[j];var g=updated.Faces[j];
   if(j!=index&&!g.N.Near(f.N))return null;
   if(f.P.Any(moved.Contains)&&PlanarLoops.Read(g.Name,g.Edges().ToList(),new Snap()).Count!=1)return null;
  }
  var wall=updated.Faces[index];
  V normal=axis*Math.Sign(dot);
  if(!wall.N.Near(normal))return null;
  proof=new LocalWall{Center=V.Avg(wall.P),Normal=normal,Land=land,Start=a,End=b,Station=pos,VolumeError=error};
  return updated;
 }
 List<string> InspectLocal(List<Solid> bodies){
  var rows=new List<string>{"start_mm,end_mm,wall_mm,wall_angle_deg,volume_error_mm3"};
  foreach(var t in localWalls){
   var f=bodies.SelectMany(s=>s.Faces).FirstOrDefault(p=>SolidProof.OnFace(p,t.Center,t.Normal));
   G.Require(f!=null&&Math.Abs(G.Angle(f.N,t.Land)-90)<.001,"국부 경사 단차 직각화 확인 실패");
   rows.Add(G.Csv(t.Start,t.End,t.Station,G.Angle(f.N,t.Land),t.VolumeError));
  }
  return rows;
 }
 internal List<Solid> DirectWalls(List<Solid> source){
  if(!Cfg.KeepWalls||!Cfg.Square||Cfg.Stage<1||source.Count!=1||Cfg.Position!=0)return null;
  Solid s=source[0];
  V axis=Model.Dominant(source);
  V origin=s.Points.OrderBy(p=>p.Dot(axis)).First();
  double length=s.Points.Max(p=>(p-origin).Dot(axis));
  if(!HasAxialTransition(s,axis)||s.Points.Any(p=>(p-origin).Cross(axis).Len*2>length+G.E))return null;
  var walls=new List<LocalWall>();
  for(int i=0;i<s.Faces.Count;i++){
   LocalWall wall;Solid next;
   try{next=LocalCandidate(s,i,axis,origin,out wall);}catch(InvalidDataException){continue;}
   if(next==null)continue;
   walls.Add(wall);s=next;
  }
  // Unsupported ramps must not be reported as a completed replacement.
  if(walls.Count==0||HasAxialTransition(s,axis))return null;
  localWalls.AddRange(walls);
  Audit.Ramps+=walls.Count;
  foreach(var wall in walls)Audit.Events.Add(G.Csv("rectify","local",wall.Start,wall.End,wall.Station,"","",wall.VolumeError,"90 deg"));
  Audit.Warn("국부 경사 "+walls.Count+"곳 직각화 · 연속 기준면을 확정하지 못해 셸 생성 보류");
  return new List<Solid>{s};
 }
 void ExportLocal(List<Solid> bodies,Action publishSolid,Action publishFlat,Action publishSplit){
  Export(1,bodies);
  var rows=InspectLocal(bodies);
  File.WriteAllLines(PathOf("rectification.csv"),rows,G.Utf);
  Solid.Write(PathOf("rectified_expected.poly"),bodies);
  if(publishSolid!=null&&Cfg.RectifiedOnly)publishSolid();
  File.WriteAllLines(PathOf("changes.csv"),Audit.Events,G.Utf);
  if(Cfg.Stage>=2){
   Export(2,bodies);
   File.WriteAllLines(PathOf("final_walls.csv"),rows,G.Utf);
   if(publishFlat!=null)publishFlat();
  }
  if(Cfg.Stage>=3&&Cfg.Split)SplitSolids(bodies,new CutPlane[0],publishSplit);
  Status="국부 단차벽 직각화 · "+localWalls.Count+"곳 · 셸 검토 필요";
  Log(Status);
 }
}
}
