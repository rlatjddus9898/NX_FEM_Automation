using System;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
partial class Model {
 // T and U are signed distances to this flange's inner plane, measured
 // along its unit normal in Detect(). Rectification moves the boundaries
 // along the rail, without changing the heights of the landing planes.
 static bool Landing(Wing wing,Span s){
  return s.Flat&&(s.Src==null||s.Src.N.Dot(wing.N)>1-1e-9);
 }
 static void KeepStep(Audit audit,int i,Span s,double outer,string reason,bool review){
  audit.KeptSteps.Add(Tuple.Create(i,s.A,s.B,reason));
  audit.Add("step",i,s,s.A,s.T,outer,0,reason);
  if(!review)return;
  audit.Review++;
  audit.Warn("F"+(i+1)+" x="+G.F(s.A)+" ~ "+G.F(s.B)+" mm · 단차 유지 · "+reason);
 }
 static double ReplacePlane(Wing wing,Span s,int i,double outer,Audit audit){
  double low=Math.Min(s.T,s.U);
  if(outer-low<=G.E)return 0;
  G.Require(Math.Max(s.T,s.U)<=outer+G.E,"최외곽 평면을 넘어선 돌출부는 채울 수 없습니다.");
  double delta=wing.Integrate(s.A,s.B,x=>outer)-wing.Integrate(s.A,s.B,s.H);
  string original=s.Flat?G.F(s.T):"경사 "+G.F(s.T)+" ~ "+G.F(s.U);
  audit.Add("replace",i,s,s.A,low,outer,delta,original+" mm · 최외곽 평면까지 최대 법선 거리 "+G.F(outer-low)+" mm");
  audit.Merges++;audit.AddedVolume+=delta;
  audit.Log("F"+(i+1)+" x="+G.F(s.A)+" ~ "+G.F(s.B)+" mm · 단차 통합 "+original+" → "+G.F(outer)+" mm");
  // Rebuild both lateral surfaces and trim the end walls at this level
  // in Model.Make. Removing a redundant station removes its step wall.
  s.T=s.U=outer;s.Tag="MERGED";s.Src=null;
  return delta;
 }
 // Rectify needs two matching flat lands. A V-shaped pocket, a partial
 // bevel ending at a vertical shoulder, or a run reaching a physical end
 // can instead be filled directly. Only an actual flat land sets the datum.
 static bool[] Fillable(Wing w,bool square){
  var p=w.Profile;
  var use=p.Select(s=>!s.Locked&&Landing(w,s)).ToArray();
  if(!square)return use;
  for(int k=0;k<p.Count;k++){
   if(p[k].Flat)continue;
   int first=k;
   while(k+1<p.Count&&!p[k+1].Flat&&G.Eq(p[k].B,p[k+1].A))k++;
   bool left=first>0&&use[first-1]&&G.Eq(p[first-1].B,p[first].A);
   bool right=k+1<p.Count&&use[k+1]&&G.Eq(p[k].B,p[k+1].A);
   // A contact, gap or invalid neighboring face is never a rail end.
   if((!left&&!right)||(!left&&first>0)||(!right&&k+1<p.Count))continue;
   double datum=Math.Max(left?p[first-1].T:0,right?p[k+1].T:0);
   // The low land next to an end bevel can itself be a stepped floor.
   // Find its outer land without crossing a lock or another incline.
   if(!left||!right){
    int dir=left?-1:1;
    for(int j=left?first-1:k+1;j>=0&&j<p.Count&&use[j]&&p[j].Flat;j+=dir){
     if(!G.Eq(dir<0?p[j].B:p[j].A,dir<0?p[j+1].A:p[j-1].B))break;
     datum=Math.Max(datum,p[j].T);
    }
   }
   bool safe=true;
   for(int j=first;j<=k;j++)if(p[j].Locked||Math.Max(p[j].T,p[j].U)>datum+G.E)safe=false;
   if(safe)for(int j=first;j<=k;j++)use[j]=true;
  }
  return use;
 }
 // Each connected strip of editable outer faces has its own datum.
 // Transverse webs attach to the unchanged inner planes. Their presence
 // does not prevent extending the outer skin across a weight relief.
 static void FlattenSteps(Wing w,int i,Settings cfg,Audit audit){
  var p=w.Profile;var use=Fillable(w,cfg.Square);
  int relief=0,assembly=0,other=0;double added=0;
  for(int first=0;first<p.Count;){
   var start=p[first];
   if(!use[first]){
    KeepStep(audit,i,start,start.U,start.Locked?"체결·방열·보강 등 보호면":"평행 기준면을 확정할 수 없는 경사",!start.Locked);
    first++;continue;
   }
   int last=first;double outer=start.Flat?start.T:0;
   // A newly squared axial transition separates two independent
   // reference planes. Never grow the high plane over its lower land.
   while(last+1<p.Count&&G.Eq(p[last].B,p[last+1].A)&&use[last+1]&&
         !(cfg.KeepWalls&&(p[last].EndWall||p[last+1].StartWall))){
    last++;if(p[last].Flat)outer=Math.Max(outer,p[last].T);
   }
   if(cfg.KeepWalls){
    // A local boss must not reset the plane of a previously squared land.
    var pinned=p.GetRange(first,last-first+1).Where(s=>s.StartWall||s.EndWall).ToList();
    if(pinned.Count!=0){
     if(pinned.Any(s=>!G.Eq(s.T,pinned[0].T))){
      for(int k=first;k<=last;k++)if(!p[k].RectifiedLand)
       KeepStep(audit,i,p[k],p[k].T,"양쪽 직각벽의 기준 높이가 다름",true);
      first=last+1;continue;
     }
     outer=pinned[0].T;
    }
   }
   var reference=p.GetRange(first,last-first+1).Where(s=>s.Flat&&G.Eq(s.T,outer))
     .OrderByDescending(s=>s.B-s.A).FirstOrDefault();
   bool changed=false;
   for(int k=first;k<=last;k++){
    // Treat a compound bevel as one feature. Never fill the shallow
    // facets of a V and leave an isolated deep facet in its center.
    int from=k;
    double low=Math.Min(p[k].T,p[k].U);
    while(!p[k].Flat&&k<last&&!p[k+1].Flat){
     k++;low=Math.Min(low,Math.Min(p[k].T,p[k].U));
    }
    if(p.GetRange(from,k-from+1).Any(q=>Math.Max(q.T,q.U)>outer+G.E)){
     KeepStep(audit,i,p[from],outer,"직각벽 기준면 위 돌출부",true);continue;
    }
    double depth=outer-low;
    if(depth<=G.E)continue;
    var region=from==k?p[k]:new Span(p[from].A,p[k].B,low,low);
    // A positive limit always applies to the final elevation, even when
    // several smaller steps lead there. Zero means unlimited in this mode.
    if(cfg.StepLimit>0&&depth>cfg.StepLimit+1e-8){
     KeepStep(audit,i,region,outer,"법선 거리 "+G.F(depth)+" mm · 한계 "+G.F(cfg.StepLimit)+" mm 초과",true);
     continue;
    }
    // On a tapered flange with a slanted tip the extension must leave
    // a positive width at both ends and at every intervening width knot.
    double offset=w.RootOffset+(w.M+w.Tip)*outer;
    if(offset<0&&w.Widths.Any(v=>v.B>region.A&&v.A<region.B&&
       Math.Min(v.H(Math.Max(region.A,v.A)),v.H(Math.Min(region.B,v.B)))+offset<=G.E)){
     KeepStep(audit,i,region,outer,"최외곽 평면까지 확장하면 플랜지 폭이 사라짐",true);continue;
    }
    for(int j=from;j<=k;j++){
     var s=p[j];string reason;
     if(!s.Flat||s.RectifiedFloor||s.Protected){relief++;reason=s.Flat?"경량화 단차":"경사 전이부";}
     else if(s.AssemblyStep){assembly++;reason="조립 단차";}
     else{other++;reason="일반 단차";}
     G.Require(reference!=null,"실제 기준면 없이 단차를 변경할 수 없습니다.");
     audit.Add("candidate",i,s,s.A,Math.Min(s.T,s.U),outer,0,reason+" · 기준면 x="+G.F(reference.A)+" ~ "+G.F(reference.B));
     added+=ReplacePlane(w,s,i,outer,audit);changed=true;
    }
   }
   // Retire inferred and named relief boundaries only on the level we
   // actually merged. Otherwise Join can propagate a deleted floor's tag
   // over the entire flange and leave artificial split stations behind.
   if(changed)for(int k=first;k<=last;k++){
    var s=p[k];if(!s.Flat||!G.Eq(s.T,outer))continue;
    if(cfg.KeepWalls&&s.RectifiedLand)continue;
    s.RectifiedLand=s.RectifiedFloor=false;
    if(s.Protected||s.AssemblyStep)s.Tag="MERGED";
   }
   first=last+1;
  }
  w.Simplify();
  if(relief+assembly+other>0)audit.Log("F"+(i+1)+" 평탄화 · 경량화 "+relief+"곳 / 조립 "+assembly+"곳 / 일반 "+other+"곳 · 추가 체적 "+G.F(added)+" mm³");
 }
 void EvaluateStep(Wing w,int i,int first,int last,double outer,bool tagged,Settings cfg,Audit audit){
  var p=w.Profile;
  double a=p[first].A,b=p[last].B,length=b-a;
  double depth=outer-p.GetRange(first,last-first+1).Min(s=>s.T);
  if(depth<G.E){
   if((first>0&&p[first-1].U<outer-G.E)||(last+1<p.Count&&p[last+1].T<outer-G.E))
    for(int k=first;k<=last;k++)KeepStep(audit,i,p[k],outer,"지정 면이 최외곽 · 인접 면 확장 범위 불확실",true);
   return;
  }
  string keep=null;
  if(p.GetRange(first,last-first+1).Any(s=>s.RectifiedLand&&!G.Eq(s.T,outer)))keep="직각화 기준 평면";
  else if(depth>cfg.StepLimit+1e-8)keep="법선 거리 "+G.F(depth)+" mm · 한계 "+G.F(cfg.StepLimit)+" mm 초과";
  else if(Ribs.Any(r=>a<=r.X+r.T*.5+G.E&&b>=r.X-r.T*.5-G.E))keep="수직 보강재 접합 구간";
  else if(!tagged){
   // An unnamed depression is accepted only between two matching, wider
   // lands. Deep or broad hollows may be weight relief. Neither a lone
   // raised boss nor an end taper establishes a new flange thickness.
   double width=Math.Min(w.W(a),w.W(b));
   if(length>width*.5+G.E||depth>outer/3+G.E)keep="경량화 영역 가능성 · 폭 또는 깊이 확인";
   else if(first==0||last+1>=p.Count||!G.Eq(p[first-1].T,outer)||!G.Eq(p[last+1].T,outer)
     ||p[first-1].B-p[first-1].A<length-G.E||p[last+1].B-p[last+1].A<length-G.E)
    keep="양단 기준면 불확실";
  }
  for(int k=first;k<=last;k++){
   var s=p[k];
   if(G.Eq(s.T,outer))continue;
   if(outer-s.T<=cfg.StepLimit+1e-8)audit.Add("candidate",i,s,s.A,s.T,outer,0,tagged?"조립 단차 지정":"동일 플랜지 평행면");
   if(keep!=null)KeepStep(audit,i,s,outer,keep,true);
   else ReplacePlane(w,s,i,outer,audit);
  }
 }
 public Model Merge(Settings cfg,Audit audit){
  var m=Copy();
  for(int i=0;i<m.W.Length;i++){
   var w=m.W[i];w.Simplify();
   if(!cfg.Replace)continue;
   if(cfg.Flatten){FlattenSteps(w,i,cfg,audit);continue;}
   if(cfg.StepLimit==0)continue;
   var p=w.Profile;
   // The short, shallow interval left by two squared ramps can otherwise
   // look exactly like an assembly seat. Keep it out of both candidate scans.
   Func<int,bool> eligible=j=>j>=0&&j<p.Count&&Landing(w,p[j])&&!p[j].Protected&&!p[j].RectifiedFloor;
   // Explicit marks describe a local set, even if a raised boss elsewhere
   // on the same flange is higher. Never use the opposite wing as a datum.
   var treated=new bool[p.Count];
   for(int j=0;j<p.Count;j++){
    var s=p[j];
    if(s.Protected||s.RectifiedFloor){
     KeepStep(audit,i,s,s.T,s.Locked?"체결·방열·보강 등 보호면":s.RectifiedFloor?"직각화된 경량화 바닥면":"경량화 보호면",false);continue;
    }
    if(!Landing(w,s)){
     KeepStep(audit,i,s,s.U,"평행 기준면을 확정할 수 없는 경사",true);continue;
    }
    if(!s.AssemblyStep)continue;
    int first=j;
    while(j+1<p.Count&&eligible(j+1)&&p[j+1].AssemblyStep)j++;
    double outer=p.GetRange(first,j-first+1).Max(r=>r.T);
    if(eligible(first-1))outer=Math.Max(outer,p[first-1].T);
    if(eligible(j+1))outer=Math.Max(outer,p[j+1].T);
    for(int k=first;k<=j;k++)treated[k]=true;
    m.EvaluateStep(w,i,first,j,outer,true,cfg,audit);
   }
   // Find local valleys independently, retaining the measured datum on
   // both sides. A multi-level chain is tested against the final plane
   // as a whole, so several small rises cannot bypass the height limit.
   for(int j=0;j<p.Count;j++){
    if(!eligible(j)||treated[j])continue;
    int first=j;
    while(eligible(j+1)&&!treated[j+1])j++;
    int last=j;
    for(int k=first;k<last;){
     var left=p[k];
     int next=k+1;
     if(next<last&&left.T+G.E<p[next].T&&G.Eq(left.T,p[next+1].T)&&
        p[next].B-p[next].A<Math.Min(left.B-left.A,p[next+1].B-p[next+1].A)){
      KeepStep(audit,i,p[next],p[next].T,"국부 돌출부 · 조립 또는 보강 용도 확인",true);
      k=next+1;continue;
     }
     if(left.T>p[next].T+G.E){
      while(next<=last&&p[next].T<left.T-G.E)next++;
      if(next<=last&&G.Eq(p[next].T,left.T)){
       m.EvaluateStep(w,i,k+1,next-1,left.T,false,cfg,audit);
       k=next;continue;
      }
     }
     if(!G.Eq(left.T,p[k+1].T)){
      var lower=left.T<p[k+1].T?left:p[k+1];
      var outer=Math.Max(left.T,p[k+1].T);
      if(outer-lower.T<=cfg.StepLimit+1e-8)audit.Add("candidate",i,lower,lower.A,lower.T,outer,0,"동일 플랜지 평행면");
      KeepStep(audit,i,lower,outer,outer-lower.T>cfg.StepLimit+1e-8?"허용 단차 높이 초과":"단부 또는 돌출부 · 조립 용도 불확실",true);
     }
     k++;
    }
   }
   w.Simplify();
  }
  return m;
 }
}
}
