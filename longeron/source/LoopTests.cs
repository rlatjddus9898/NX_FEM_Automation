using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
namespace Longeron {
static class LoopTests {
 static IEnumerable<Tuple<V,V>> Edges(params V[] points){return new Face("",points).Edges();}
 static bool Reject(IEnumerable<Tuple<V,V>> edges){
  try{PlanarLoops.Read("invalid",edges.ToList(),new Snap());return false;}
  catch(InvalidDataException){return true;}
 }
 public static void Run(Action<bool,string> check){
  V o=new V(10,61,-42),x=new V(1,2,3).Unit,z=x.Cross(new V(0,1,0)).Unit,y=z.Cross(x);
  Func<double,double,V> p=(a,b)=>o+x*a+y*b;
  V[] outer={p(0,0),p(20,0),p(20,12),p(0,12)};
  V[] hole={p(2,2),p(5,2),p(5,6),p(2,6)};
  V[] triangle={p(9,1),p(14,1),p(12,5)};
  V[] island={p(3,3),p(4,3),p(4,4),p(3,4)};
  var rings=new[]{hole,triangle,outer};
  var edges=rings.SelectMany(r=>Edges(r)).ToList();
  var nested=PlanarLoops.Read("island",edges.Concat(Edges(island)).ToList(),new Snap());
  check(G.Eq(nested.Sum(f=>f.Area),219),"nested island alternates polygon material independently of loop winding");
  var lines=new List<string>{"B|plate"};
  Action<string,IEnumerable<Tuple<V,V>>> emit=(label,list)=>{
   lines.Add("F|"+label);
   int i=0;foreach(var e in list)lines.Add(i++%2==0?"E|"+e.Item2+"|"+e.Item1:"E|"+e.Item1+"|"+e.Item2);
  };
  V rise=z*3;
  emit("lower",edges.OrderBy(e=>e.Item1.X));
  emit("upper",edges.Select(e=>Tuple.Create(e.Item1+rise,e.Item2+rise)).Reverse());
  foreach(var e in edges)emit("side",Edges(e.Item1,e.Item2,e.Item2+rise,e.Item1+rise));
  Directory.CreateDirectory("tests");
  string path=Path.Combine("tests","loop_plate.poly");
  File.WriteAllLines(path,lines,G.Utf);
  var plate=Solid.Read(path).Single();
  check(G.Eq(plate.Vol,654)&&plate.Faces.Where(f=>f.Name=="upper").All(f=>f.SourceId==2&&f.N.Dot(z)>.999999)&&
   plate.Faces.Where(f=>f.Name=="lower").All(f=>f.SourceId==1&&f.N.Dot(z)<-.999999),
   "rotated closed plate with two through apertures retains area, outward normals and source face IDs");
  List<CutPlane> planes;
  var cells=BodySplitter.Split(new List<Solid>{plate},null,out planes);
  check(cells.Count>1&&G.Eq(cells.Sum(b=>b.Vol),654),"through apertures survive all-plane body splitting");
  check(Reject(edges.Skip(1))&&Reject(edges.Concat(Edges(island).Take(1)))&&Reject(edges.Concat(edges.Take(1))),
        "open, dangling and duplicate edges rejected");
  check(Reject(Edges(p(0,0),p(9,6),p(1,7),p(7,0)))&&
        Reject(edges.Concat(Edges(p(4,3),p(6,3),p(6,4),p(4,4))))&&
        Reject(edges.Concat(Edges(p(0,3),p(1,4),p(1,2)))),
        "self-intersection, crossing holes and touching loops rejected");
  check(Reject(edges.Concat(Edges(p(21,2),p(23,3),p(21,4))))&&
        Reject(edges.Concat(Edges(p(7,2),p(8,3)+z,p(7,4)))),
        "disjoint outer loops and nonplanar inner loops rejected");
 }
}
}
