using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Globalization;

public struct RV {
 public double X,Y,Z;
 public RV(double x,double y,double z){X=x;Y=y;Z=z;}
 public double Dot(RV v){return X*v.X+Y*v.Y+Z*v.Z;}
 public RV Cross(RV b){return new RV(Y*b.Z-Z*b.Y,Z*b.X-X*b.Z,X*b.Y-Y*b.X);}
 public double Len{get{return Math.Sqrt(Dot(this));}}
 public RV Unit{get{if(!(Len>1e-10))throw new InvalidDataException("zero normal");return this*(1/Len);}}
 public static RV operator *(RV p,double t){return new RV(p.X*t,p.Y*t,p.Z*t);}
 public static RV operator -(RV p,RV q){return new RV(p.X-q.X,p.Y-q.Y,p.Z-q.Z);}
 public double[] A(){return new[]{X,Y,Z};}
 public override string ToString(){return RailPlan.F(X)+" "+RailPlan.F(Y)+" "+RailPlan.F(Z);}
}
public class RF {
 public RV N; public double D,Area; public List<RV> P=new List<RV>();
 public double Lo(RV a){double lo=double.PositiveInfinity;foreach(RV p in P)lo=Math.Min(lo,p.Dot(a));return lo;}
 public double Hi(RV a){double hi=double.NegativeInfinity;foreach(RV p in P)hi=Math.Max(hi,p.Dot(a));return hi;}
 public double Size(RV a){return Hi(a)-Lo(a);}
 public bool Same(RF b){if(N.Dot(b.N)<=0.999999)return false;
  foreach(RV p in b.P)if(Math.Abs(p.Dot(N)-D)>=RailPlan.Tol)return false;
  return true;}
}
public class RailPlan {
 public const double Tol=.001;
 public RV Z;public RF A,B;public List<RF> Ribs=new List<RF>();
 public List<double> Cuts=new List<double>();public double Start,End;
 public static string F(double x){return x.ToString("R",CultureInfo.InvariantCulture);}
 static RF Match(List<RF> set,RF f){
  foreach(RF candidate in set)if(candidate.Same(f))return candidate;
  return null;
 }
 public static List<RF> Groups(IEnumerable<RF> faces){
  var groups=new List<RF>();
  foreach(var f in faces){
   if(f.P.Count<3||!(f.Area>0))continue;
   RF g=Match(groups,f);
   if(g==null){g=new RF{N=f.N,D=f.D};groups.Add(g);}
   g.Area+=f.Area;g.P.AddRange(f.P);
  }
  return groups;
 }
 // Split is independent of rail recognition. Keep a single physical plane
 // even when opposite faces or existing internal interfaces describe it.
 public static List<RF> Tools(IEnumerable<RF> raw){
  var result=new List<RF>();
  foreach(var f in raw){
   if(f.Area<=0)continue;
   bool seen=false;
   foreach(var x in result){
    double dot=x.N.Dot(f.N);
    if(Math.Abs(dot)<.999999999999)continue;
    if(Math.Abs(x.D-(dot>0?f.D:-f.D))>Tol)continue;
    bool fits=true;
    foreach(RV p in f.P)if(Math.Abs(p.Dot(x.N)-x.D)>Tol){fits=false;break;}
    if(fits){seen=true;break;}
   }
   if(!seen)result.Add(f);
  }
  return result;
 }
 // Opposite sides of an internal cut contribute equal and opposite area.
 // Remove matched fragments before measuring remaining exterior extents.
 static bool Twin(RF f,RF g){
  if(f.N.Dot(g.N)>-.999999999 || Math.Abs(f.D+g.D)>Tol || Math.Abs(f.Area-g.Area)>Math.Max(1e-6,f.Area*1e-8))return false;
  foreach(RV p in f.P){
   bool hit=false;
   foreach(RV q in g.P)if((p-q).Len<Tol){hit=true;break;}
   if(!hit)return false;
  }
  return true;
 }
 public static List<RF> Exterior(IEnumerable<RF> raw){
  var faces=new List<RF>(raw);
  var removed=new bool[faces.Count];
  for(int i=0;i<faces.Count;i++)if(!removed[i]){
   for(int k=i+1;k<faces.Count;k++)if(!removed[k]&&Twin(faces[i],faces[k])&&Twin(faces[k],faces[i])){
    removed[i]=removed[k]=true;break;
   }
  }
  var skin=new List<RF>();
  for(int i=0;i<faces.Count;i++)if(!removed[i])skin.Add(faces[i]);
  var all=Groups(skin);var result=new List<RF>();
  foreach(var g in all){
   double net=g.Area;
   foreach(var h in all)if(h.N.Dot(g.N)<-.999999999&&Math.Abs(g.D+h.D)<Tol)net-=h.Area;
   if(net>Math.Max(1e-7,g.Area*1e-8))result.Add(new RF{N=g.N,D=g.D,P=g.P,Area=net});
  }
  return result;
 }
 static RF Outer(List<RF> groups,RF x,RF y,RV axis,double len){
  double mid=x.D;
  RV n=x.N*((y.Hi(x.N)-mid)>(mid-y.Lo(x.N))?-1:1);
  RF best=null;
  foreach(RF g in groups)if(g.N.Dot(n)>.999999 && g.Size(axis)>Tol &&
       (best==null||g.D>best.D))best=g;
  if(best==null)throw new InvalidDataException("외측 기준면 없음 · "+n);
  return best;
 }
 static double Gauge(List<RF> groups,RF outer,RV axis,double length){
  RF inner=null;
  foreach(RF g in groups)if(g.N.Dot(outer.N)<-.999999 && g.Size(axis)>Tol && outer.D+g.D>Tol
                           &&(inner==null||g.Area>inner.Area))inner=g;
  return inner==null?0:outer.D+inner.D;
 }
 static bool InSkin(RV pt,RF wall,double gauge){
  double depth=wall.D-pt.Dot(wall.N);
  return depth>=-Tol && depth<=gauge+Tol;
 }
 static bool Beyond(RF cap,RF a,RF b,double ga,double gb){
  if(ga<=0||gb<=0)return true;
  for(int i=1;i<cap.P.Count;i+=2){
   RV p=cap.P[i-1],q=cap.P[i];
   foreach(double x in new[]{0.0,.25,.5,.75,1.0}){
    RV sample=p-(p-q)*x;
    if(!InSkin(sample,a,ga)&&!InSkin(sample,b,gb))return true;
   }
  }
  return false;
 }
 public static RailPlan Analyze(IEnumerable<RF> raw){
  // Keep original order when areas are equal.
  var groups=new List<RF>();
  foreach(RF g in Exterior(raw)){
   int pos=groups.Count;
   while(pos>0&&groups[pos-1].Area<g.Area)pos--;
   groups.Insert(pos,g);
  }
  var largest=groups;
  var r=new RailPlan();double best=0;
  foreach(var x in largest)foreach(var y in largest){
   var z=x.N.Cross(y.N);if(z.Len<.15)continue;
   z=z.Unit;
   double l=Math.Min(x.Size(z),y.Size(z));
   if(l<Math.Max(x.Size(z.Cross(x.N)),y.Size(z.Cross(y.N))))continue;
   double score=Math.Sqrt(x.Area*y.Area)*l;
   if(score<=best)continue;
   best=score;r.Z=z;r.A=x;r.B=y;
  }
  if(best==0)throw new InvalidDataException("서로 꺾인 두 장축 플랜지를 식별할 수 없습니다.");
  RV axis=r.Z;double pivot=axis.X;
  foreach(double v in axis.A())if(Math.Abs(v)>Math.Abs(pivot))pivot=v;
  if(pivot<0)axis=r.Z=axis*(-1);
  r.Start=double.PositiveInfinity;r.End=double.NegativeInfinity;
  foreach(RF g in groups){r.Start=Math.Min(r.Start,g.Lo(axis));r.End=Math.Max(r.End,g.Hi(axis));}
  double length=r.End-r.Start;
  var one=r.A;var two=r.B;
  r.A=Outer(groups,one,two,axis,length);r.B=Outer(groups,two,one,axis,length);
  double ga=Gauge(groups,r.A,axis,length),gb=Gauge(groups,r.B,axis,length);
  var sections=new List<RF>();
  var stations=new List<double>();
  foreach(RF g in groups)if(Math.Abs(g.N.Dot(axis))>.999999){
   int pos=sections.Count;double d=g.Lo(axis);
   while(pos>0&&stations[pos-1]>d)pos--;
   sections.Insert(pos,g);stations.Insert(pos,d);
  }
  // Opposing split caps cancel, so an already split I_PRT can be run again.
  RF entry=null;double entryArea=0;
  foreach(var s in sections){
   double k=s.Lo(axis),sign=s.N.Dot(axis);
   double area=s.Area;
   if(sign<0){entry=s;entryArea=area;continue;}
   if(entry==null)continue;
   double a=entry.Lo(axis),thick=k-a;
   if(thick>Tol && !(a<=r.Start+Tol && k>=r.End-Tol)){
    var pick=entryArea>=area?entry:s;
    // End caps also include the two flange cross sections.
    bool first=a<=r.Start+Tol,last=k>=r.End-Tol;
    if(first)pick=entry;if(last)pick=s;
    if(Beyond(entry,r.A,r.B,ga,gb)||Beyond(s,r.A,r.B,ga,gb))r.Ribs.Add(pick);
   }
   entry=null;
  }


  stations.Sort();
  foreach(double k in stations)if(k>r.Start+Tol && k<r.End-Tol && (r.Cuts.Count==0 || k-r.Cuts[r.Cuts.Count-1]>Tol))r.Cuts.Add(k);
  return r;
 }
 public string Targets(IEnumerable<RF> split,int count,double volume){
  var g=Groups(split);
  var rows=new List<string>{"MODEL "+count+" "+F(volume),"AXIS "+Z};
  int i=0;
  var selected=new List<RF>{A,B};selected.AddRange(Ribs);
  foreach(RF f in selected){
   RF m=Match(g,f);
   if(m==null)throw new InvalidDataException("Split 후 기준면 누락 · "+f.N);
   rows.Add((i<2?"FLANGE":"RIB")+i+" "+m.N+" "+F(m.D)+" "+F(m.Area));
   i++;
  }
  foreach(double k in Cuts)rows.Add("CUT "+F(k));
  return String.Join(Environment.NewLine,rows.ToArray());
 }
}
