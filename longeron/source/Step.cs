using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
namespace Longeron {
class Step {
 StreamWriter file;int id;
 Dictionary<string,string> points=new Dictionary<string,string>(),vertices=new Dictionary<string,string>(),edges=new Dictionary<string,string>();
 string Add(string x){var k="#"+(++id);file.WriteLine(k+"="+x+";");return k;}
 static string Num(double x){var s=G.F(x);return s.Contains(".")?s:s+".";}
 string Vec(V v){return "("+Num(v.X)+","+Num(v.Y)+","+Num(v.Z)+")";}
 string Pt(V v){string k=v.Key;if(!points.ContainsKey(k))points[k]=Add("CARTESIAN_POINT('',"+Vec(v)+")");return points[k];}
 string Dir(V v){return Add("DIRECTION('',"+Vec(v.Unit)+")");}
 string Vertex(V v){if(!vertices.ContainsKey(v.Key))vertices[v.Key]=Add("VERTEX_POINT('',"+Pt(v)+")");return vertices[v.Key];}
 string Edge(V a,V b){
  string key=a.Key+"/"+b.Key,rev=b.Key+"/"+a.Key;
  bool backward=edges.ContainsKey(rev);
  if(!backward&&!edges.ContainsKey(key)){
   string line=Add("LINE('',"+Pt(a)+","+Add("VECTOR('',"+Dir(b-a)+",1.)")+")");
   edges[key]=Add("EDGE_CURVE('',"+Vertex(a)+","+Vertex(b)+","+line+",.T.)");
  }
  return Add("ORIENTED_EDGE('',*,*,"+(backward?edges[rev]+",.F.":edges[key]+",.T.")+")");
 }
 string Axis(V o,V n,V u){return Add("AXIS2_PLACEMENT_3D('',"+Pt(o)+","+Dir(n)+","+Dir(u)+")");}
 string Surface(Face f){
  string l=Add("EDGE_LOOP('',("+String.Join(",",f.Edges().Select(e=>Edge(e.Item1,e.Item2)))+"))");
  string b=Add("FACE_OUTER_BOUND('',"+l+",.T.)");
  string p=Add("PLANE('',"+Axis(f.P[0],f.N,f.P[1]-f.P[0])+")");
  string name=new string(f.Name.Where(c=>c>=32&&c<=126&&c!='\''&&c!='\\').Take(64).ToArray());
  return Add("ADVANCED_FACE('"+name+"',("+b+"),"+p+",.T.)");
 }
 public void Save(string path,IEnumerable<Solid> solids,bool sheets=false){
  using(file=new StreamWriter(path,false,Encoding.ASCII)){
   file.WriteLine("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Longeron planar geometry'),'2;1');");
   file.WriteLine("FILE_NAME('Longeron','"+DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss")+"',('Engineering'),('Longeron'),'Longeron 2.4.1','Longeron','');");
   file.WriteLine("FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;");
   var app=Add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')");
   Add("APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,"+app+")");
   var product=Add("PRODUCT('01','Longeron','',("+Add("PRODUCT_CONTEXT('',"+app+",'mechanical')")+"))");
   var def=Add("PRODUCT_DEFINITION('design','',"+Add("PRODUCT_DEFINITION_FORMATION('1','',"+product+")")+","+Add("PRODUCT_DEFINITION_CONTEXT('part definition',"+app+",'design')")+")");
   var shape=Add("PRODUCT_DEFINITION_SHAPE('','',"+def+")");
   var mm=Add("(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))");
   var rad=Add("(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))");
   var sr=Add("(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT())");
   var err=Add("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-6),"+mm+",'distance_accuracy_value','')");
   var ctx=Add("(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(("+err+")) GLOBAL_UNIT_ASSIGNED_CONTEXT(("+mm+","+rad+","+sr+")) REPRESENTATION_CONTEXT('','3D'))");
   var all=new List<string>{Axis(new V(),new V(0,0,1),new V(1,0,0))};
   foreach(var s in solids){
    edges.Clear();vertices.Clear();
    var ids=s.Faces.Select(Surface).ToArray();
    if(sheets){
     string sh=Add("OPEN_SHELL('',("+String.Join(",",ids)+"))");
     all.Add(Add("SHELL_BASED_SURFACE_MODEL('Sheet',("+sh+"))"));
    }else{
     string shell=Add("CLOSED_SHELL('',("+string.Join(",",ids)+"))");
     all.Add(Add("MANIFOLD_SOLID_BREP('Solid',"+shell+")"));
    }
   }
   string rep=Add((sheets?"MANIFOLD_SURFACE_SHAPE_REPRESENTATION":"ADVANCED_BREP_SHAPE_REPRESENTATION")+"('',("+String.Join(",",all)+"),"+ctx+")");
   Add("SHAPE_DEFINITION_REPRESENTATION("+shape+","+rep+")");
   file.WriteLine("ENDSEC;\nEND-ISO-10303-21;");
  }
 }
}
}
