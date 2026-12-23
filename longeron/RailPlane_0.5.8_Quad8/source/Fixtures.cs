using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
partial class Model {
 public static Model Fixture(double angle,bool rotate=false,bool tri=false){
  var m=new Model{A=rotate?new V(3,-5,2).Unit:new V(1,0,0),O=rotate?new V(-80,14,221):new V(),L=540};
  V d=new V(0,0,1).Cross(m.A).Unit,v=m.A.Cross(d);
  double h=angle*Math.PI/180;
  m.W[0].D=d;m.W[1].D=d*Math.Cos(h)+v*Math.Sin(h);
  m.W[0].N=-v;m.W[1].N=m.A.Cross(m.W[1].D);
  foreach(var w in m.W)w.M=1/Math.Tan(h*.5);
  var p=m.W[0];p.Widths.AddRange(new[]{new Span(0,270,60,60),new Span(270,450,60,70),new Span(450,540,70,70)});
  var b=m.W[1];b.Widths.Add(new Span(0,540,48,48));
  double r=3/Math.Sqrt(3),s=3*Math.Sqrt(3);
  p.Profile.AddRange(new[]{new Span(0,50,6,6),new Span(50,50+r,6,3,"RAMP120"),new Span(50+r,145,3,3,"LIGHT"),
    new Span(145,145+s,3,6,"RAMP150"),new Span(145+s,230,6,6),new Span(230,258,4,4,"ASM_STEP"),
    new Span(258,330,6,6),new Span(330,330+s,6,3,"RAMP150"),new Span(330+s,410,3,3,"LIGHT"),
    new Span(410,410+r,3,6,"RAMP120"),new Span(410+r,540,6,6)});
  b.Profile.AddRange(new[]{new Span(0,180,6,6),new Span(180,205,5,5,"THERMAL_CONTACT"),new Span(205,475,6,6),
   new Span(475,499,4,4,""),new Span(499,540,6,6)});
  var rib=new Rib{X=294,T=4,Y=40,Z=32,Tri=tri,Body=new Solid("RIB")};m.Ribs.Add(rib);
  V c=m.O+m.A*(rib.X-rib.T/2),u=m.W[0].D*rib.Y,t=m.W[1].D*rib.Z,z=m.A*rib.T;
  V[] loop=tri?new[]{c,c+u,c+t}:new[]{c,c+u,c+u+t,c+t};
  rib.Body.Add("RIB",-m.A,loop);rib.Body.Add("RIB",m.A,loop.Select(x=>x+z).ToArray());
  for(int j=0;j<loop.Length;j++){var x=loop[j];var y=loop[(j+1)%loop.Length];rib.Body.Add("WEB",(y-x).Cross(z),x,y,y+z,x+z);}
  rib.Body.Check();return m;
 }
}
}
