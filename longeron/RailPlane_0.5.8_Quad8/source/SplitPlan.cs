using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
partial class Model {
 Dictionary<double,string> stationReasons;
 public string StationReason(double x){
  string reason;
  return stationReasons!=null&&stationReasons.TryGetValue(x,out reason)?reason:"";
 }
}

// Axial coordinates are measured along the detected unit vector A. Each
// common plane through O + A*x is perpendicular to A, including on rotated rails.
static class SplitPlan {
 const int MaxCuts=50000;
 public static List<double> Structural(Model m,Settings cfg,Audit audit,out Dictionary<double,string> reasons){
  var marks=new List<KeyValuePair<double,string>>();
  Action<double,string> mark=(x,label)=>{
   G.Require(x>=-G.E&&x<=m.L+G.E,"분할 위치가 부품 길이 범위를 벗어났습니다.");
   marks.Add(new KeyValuePair<double,string>(G.Eq(x,0)?0:G.Eq(x,m.L)?m.L:x,label));
  };
  mark(0,"end");mark(m.L,"end");
  for(int i=0;i<m.W.Length;i++){
   var wing=m.W[i];string name="F"+(i+1)+":";
   foreach(var width in wing.Widths.Skip(1))mark(width.A,name+"width");
   for(int j=1;j<wing.Profile.Count;j++){
    var a=wing.Profile[j-1];var b=wing.Profile[j];
    mark(b.A,name+(!G.Eq(a.U,b.T)?"step":(!a.Flat||!b.Flat)?"slope":"boundary"));
    if(a.Protected||b.Protected)mark(b.A,name+"protected");
   }
  }
  // A transverse rib meets both shell faces at its physical centre plane.
  for(int i=0;i<m.Ribs.Count;i++)mark(m.Ribs[i].X,"R"+(i+1)+":joint");
  var cuts=new List<double>();reasons=new Dictionary<double,string>();
  foreach(var entry in marks.OrderBy(t=>t.Key)){
   double x=entry.Key;
   if(cuts.Count>0&&G.Eq(x,cuts.Last())){
    // Only merge positions within the CAD tolerance. Never move a real joint
    // to accommodate a chosen element size.
    reasons[cuts.Last()]+="+"+entry.Value;continue;
   }
   cuts.Add(x);reasons.Add(x,entry.Value);
  }
  G.Require(cuts.Count>=2&&cuts.Count<=MaxCuts,"공통 분할 위치 개수를 확인하세요.");
  for(int j=1;j<cuts.Count;j++){
   double a=cuts[j-1],b=cuts[j];
   if(b-a>=cfg.MinEdge-G.E)continue;
   string issue="필수 분할 간격 "+G.F(b-a)+" mm  /  x="+G.F(a)+" ~ "+G.F(b)+
    " mm ("+reasons[a]+", "+reasons[b]+") • 최소 모서리 "+G.F(cfg.MinEdge)+" mm 미만";
   audit.Warn(issue);
   throw new System.IO.InvalidDataException(issue+" • 단차 및 접합 위치를 유지하고 분할을 중단합니다.");
  }
  audit.Log("공통 단면 "+cuts.Count+"개   /   "+(cfg.Split?"솔리드 분할":"솔리드 유지, 셸에 필수 경계 적용"));
  return cuts;
 }

 // A long patch can be mapped using multiple axial cells. Bound the block
 // length by the narrower projected strip (including partial rib footprints)
 // without turning every individual element row into a separate CAD face.
 static int Divisions(double length,double full,double strip,Settings cfg){
  G.Require(full>G.E&&strip>0&&length>0,"분할면의 길이 또는 유효 폭이 0입니다.");
  if(!cfg.Split)return 1;
  double goal=Math.Max(Math.Max(4*cfg.Size,3*cfg.MinEdge),Math.Min(2*full,strip*cfg.Aspect));
  double count=Math.Max(1,Math.Ceiling(length/goal-1e-9));
  G.Require(count<=MaxCuts,"분할 면이 너무 많습니다. 요소 크기를 확인하세요.");
  return (int)count;
 }
 public static List<double> Parallel(List<double> cuts,double width,Settings cfg){
  var result=new List<double>{cuts[0]};
  for(int i=1;i<cuts.Count;i++){
   double a=cuts[i-1],b=cuts[i];
   G.Require(b-a>=cfg.MinEdge&&width>=cfg.MinEdge,"직선 레일의 필수 모서리가 최소 길이 미만입니다.");
   int n=Divisions(b-a,width,width,cfg);
   G.Require(result.Count+n<=MaxCuts,"직선 레일 분할 면이 너무 많습니다.");
   for(int k=1;k<n;k++)result.Add(G.Mix(a,b,k/(double)n));
   result.Add(b);
  }
  return result;
 }

 public static List<double> Mapped(Model m,List<double> cuts,List<double>[] fractions,Settings cfg,Audit audit,
                                   Dictionary<double,string> plan=null){
  var output=new List<double>();
  var gap=fractions.Select(f=>f.Zip(f.Skip(1),(a,b)=>b-a).Min()).ToArray();
  if(plan!=null)plan.Clear();
  Action<double,string> append=(x,reason)=>{
   G.Require(output.Count<MaxCuts,"셸 분할 면이 너무 많습니다. 요소 크기와 보강재 위치를 확인하세요.");
   output.Add(x);if(plan!=null)plan.Add(x,reason);
  };
  Action<double> boundary=x=>{
   string label=m.StationReason(x);
   append(x,label.Length==0?"reference:transition":label);
  };
  boundary(cuts[0]);
  for(int j=1;j<cuts.Count;j++){
   double a=cuts[j-1],b=cuts[j],full=double.MaxValue,strip=double.MaxValue;
   for(int i=0;i<2;i++){
    double baseWidth=Math.Min(m.W[i].W(a),m.W[i].W(b));
    full=Math.Min(full,baseWidth);strip=Math.Min(strip,baseWidth*gap[i]);
   }
   int n=Divisions(b-a,full,strip,cfg);
   for(int k=0;k<n;k++){
    double l=G.Mix(a,b,k/(double)n),r=G.Mix(a,b,(k+1)/(double)n);
    if(k>0)append(l,strip*cfg.Aspect<2*full?"mapped:strip":"mapped:aspect");
    if(!cfg.Split)continue;
    // Width varies linearly between the preserved geometric knots. A 1.5:1
    // width change within a block triggers additional common cuts. Distribute
    // cuts in geometric progression to avoid dense subdivisions at the wide end.
    var extra=new List<double>();
    double minSpacing=Math.Max(cfg.MinEdge+G.E,cfg.Size*.5);
    if(r-l<2*minSpacing)continue;
    foreach(var w in m.W){
     double wl=w.W(l),wr=w.W(r),ratio=wr/wl;
     int pieces=(int)Math.Ceiling(Math.Abs(Math.Log(ratio))/Math.Log(1.5)-1e-9);
     for(int s=1;s<pieces;s++){
      double x=G.Mix(l,r,(Math.Pow(ratio,s/(double)pieces)-1)/(ratio-1));
      if(x-l>=minSpacing&&r-x>=minSpacing)extra.Add(x);
     }
    }
    foreach(double x in extra.OrderBy(q=>q))
     if(x-output.Last()>=minSpacing)append(x,"mapped:taper");
   }
   boundary(b);
  }
  return output;
 }
}
}
