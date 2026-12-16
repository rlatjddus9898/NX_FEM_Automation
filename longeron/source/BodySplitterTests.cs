using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
namespace Longeron {
static class BodySplitterTests {
 static Solid Box(double x,double y,double length){
  V o=new V(x,y,0),a=new V(length,0,0),b=new V(0,10,0),c=new V(0,0,10);
  var s=new Solid("BOX");
  s.Add("base",-a,o,o+b,o+b+c,o+c);
  s.Add("end",a,o+a,o+a+b,o+a+b+c,o+a+c);
  s.Add("left",-b,o,o+a,o+a+c,o+c);
  s.Add("right",b,o+b,o+b+a,o+b+a+c,o+b+c);
  s.Add("bottom",-c,o,o+a,o+a+b,o+b);
  s.Add("top",c,o+c,o+c+a,o+c+a+b,o+c+b);
  s.Check();return s;
 }

 // One BRep with a 120 degree L and an integral transverse web. The notched
 // inner faces are concave; the web is never supplied as a separate solid.
 static Solid Ribbed(V o,V axis){
  var body=new Solid("RIBBED");
  V u=new V(0,0,1).Cross(axis).Unit,v=u*(-.5)+axis.Cross(u)*(Math.Sqrt(3)*.5);
  Func<double,double,double,V> p=(x,y,z)=>o+axis*x+u*y+v*z;
  Action<V[]> face=pts=>body.Faces.Add(new Face("",pts));
  V[] start={p(0,-1,-1),p(0,8,-1),p(0,8,0),p(0,0,0),p(0,0,7),p(0,-1,7)};
  V[] end=start.Select(q=>q+axis*10).ToArray();
  face(start);face(end);
  foreach(int i in new[]{0,1,4,5}){
   int j=(i+1)%6;
   face(new[]{start[i],start[j],end[j],end[i]});
  }
  face(new[]{start[2],end[2],end[3],p(6,0,0),p(6,5,0),p(4,5,0),p(4,0,0),start[3]});
  face(new[]{start[4],end[4],end[3],p(6,0,0),p(6,0,3),p(4,0,3),p(4,0,0),start[3]});
  foreach(int x in new[]{4,6})face(new[]{p(x,0,0),p(x,5,0),p(x,5,3),p(x,0,3)});
  face(new[]{p(4,5,0),p(6,5,0),p(6,5,3),p(4,5,3)});
  face(new[]{p(4,0,3),p(6,0,3),p(6,5,3),p(4,5,3)});
  body.Check();return body;
 }
 static void HistoricalPlanes(Action<bool,string> check){
  List<CutPlane> used;
  V x=new V(1,0,0),z=new V(0,0,1);
  var filled=new List<Solid>{Box(0,0,10)};
  // The original 4 mm land and both ramps are gone from the filled solid.
  // Their extended planes must still cut it, in addition to axial stations.
  var planes=new List<CutPlane>{
   new CutPlane(z*4,z,"original:floor"),
   new CutPlane(x*4+z*4,x*2+z,"original:down"),
   new CutPlane(x*6+z*4,-x*2+z,"original:up")
  };
  foreach(int station in new[]{2,3,4,6,7,8})planes.Add(new CutPlane(x*station,x,"station"));
  var parts=BodySplitter.Split(filled,planes,out used);
  check(used.Count==15&&used.Count(p=>p.Cuts>0)==9&&parts.Count==1+used.Sum(p=>p.Cuts)&&
        G.Eq(parts.Sum(s=>s.Vol),1000)&&filled[0].Faces.Count==6&&
        planes.All(p=>parts.All(s=>s.Points.Min(p.Distance)>=-G.E||s.Points.Max(p.Distance)<=G.E)&&
          parts.Any(s=>s.Faces.Any(f=>f.P.All(q=>Math.Abs(p.Distance(q))<G.E)))),
        "both removed ramps and the floor cut the filled volume together with axial stations");
  V mid=new V(5000,5,5);
  var near=new[]{new CutPlane(mid,x,"center"),new CutPlane(mid,new V(-1,1e-6,0),"reversed"),
                 new CutPlane(mid+x*(2*G.E),x,"narrow")};
  parts=BodySplitter.Split(new List<Solid>{Box(0,0,10000)},near,out used);
  check(parts.Count==3&&used.Count==8&&used.Any(p=>p.Reason=="center+reversed")&&
        G.Eq(parts.Min(s=>s.Vol),200*G.E)&&G.Eq(parts.Sum(s=>s.Vol),1000000),
        "slender rail merges equivalent planes over its actual width and retains a resolvable narrow slab");
  V center=new V(5,5,5);
  parts=BodySplitter.Split(filled,new[]{new CutPlane(center,x,"center"),
    new CutPlane(center,new V(1,4e-6,0),"shallow")},out used);
  check(parts.Count==4&&used.Count(p=>p.Cuts>0)==2&&parts.All(s=>s.Vol>0)&&
        G.Eq(parts.Sum(s=>s.Vol),1000),"distinct shallow intersections retain both thin wedges");
 }
 public static void Run(Action<bool,string> check){
  HistoricalPlanes(check);
  List<CutPlane> used;
  var box=Box(0,0,10);
  var input=new List<Solid>{box};
  var parts=BodySplitter.Split(input,null,out used);
  check(used.Count==6&&used.All(p=>p.Cuts==0)&&parts.Count==1&&G.Eq(parts.Single().Vol,1000),
   "only exterior support planes leave a rectangular solid intact");
  V x=new V(1,0,0);
  var cuts=new[]{new CutPlane(x*5,x,"station"),new CutPlane(new V(5,3,4),-x,"reverse"),
   new CutPlane(new V(),new V(0,1,-1),"diagonal"),new CutPlane(x*10,x,"tangent")};
  parts=BodySplitter.Split(input,cuts,out used);
  check(used.Count==8&&used.Single(p=>p.Reason.Contains("station")).Reason.Contains("reverse")&&
   used.Single(p=>p.Reason.Contains("tangent")).Cuts==0&&used.Sum(p=>p.Cuts)==3&&
   parts.Count==4&&parts.All(s=>G.Eq(s.Vol,250))&&box.Faces.Count==6,
   "coincident and tangent planes merge, oblique plane through existing edges cuts both halves");
  input.Add(Box(2,20,5));
  parts=BodySplitter.Split(input,null,out used);
  check(parts.Count==4&&used.Count(p=>p.Cuts>0)==2&&
   parts.Select(s=>s.Vol).OrderBy(v=>v).Zip(new double[]{200,300,500,500},G.Eq).All(v=>v),
   "planes of a remote body extend through the complete first solid");
  Directory.CreateDirectory("tests");
  string path=Path.Combine("tests","two_boxes.poly");
  Solid.Write(path,input);
  var job=new Job();job.Execute(new Settings{Input=path,Stage=3,Output="tests"});
  check(!job.Failed&&job.Start==null&&job.Audit.Warnings.Count>0&&File.Exists(job.PathOf("04_split.step"))&&
    File.Exists(job.PathOf("split_planes.csv"))&&Solid.Read(job.PathOf("split_expected.poly")).Count==4,
    "non-rail solids split by every existing plane without claiming flange removal");
  V o=new V(-260,12,156),axis=new V(3,-5,2).Unit;
  var rail=Ribbed(o,axis);
  parts=BodySplitter.Split(new List<Solid>{rail},new[]{new CutPlane(o+axis*5,axis,"web center")},out used);
  check(used.Count==13&&used.Count(p=>p.Cuts>0)==7&&used.Sum(p=>p.Cuts)==21&&
   parts.Count==22&&parts.All(s=>s.Vol>0)&&G.Eq(parts.Sum(s=>s.Vol),95*Math.Sqrt(3)),
   "rotated 120 degree ribbed L partitions into twenty flange cells and two web cells");
  check(parts.All(s=>used.All(p=>s.Points.Min(p.Distance)>=-G.E||s.Points.Max(p.Distance)<=G.E))&&
    used.All(p=>parts.Any(s=>s.Faces.Any(f=>f.P.All(q=>Math.Abs(p.Distance(q))<G.E)))),
   "all face and station planes become physical boundaries with no straddling solids");
  SolidProof.MatchBodies(parts,parts.AsEnumerable().Reverse().ToList());
  var duplicate=parts.ToList();duplicate[0]=parts[1];
  bool rejected=false;
  try{SolidProof.MatchBodies(parts,duplicate);}catch(InvalidDataException){rejected=true;}
  check(rejected,"reordered split bodies match while a missing piece replaced by a duplicate is rejected");
 }
}
}
