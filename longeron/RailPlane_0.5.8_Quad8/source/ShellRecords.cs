using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;

namespace Longeron {
partial class Job {
 string ReferenceText(){
  return string.Join("   ·   ",Shell.Patches.Where(p=>p.Region.StartsWith("F")).GroupBy(p=>p.Region)
   .Select(g=>g.Key+" "+(g.First().Inner?"Inner +t/2":"Mid")));
 }

 // Keep raw CAD stations independent of the final cuts. A removed seat may
 // occupy just part of one patch, so a single centre sample loses information.
 void WriteShellRecords(){
  var all=Shell.Patches;
  File.WriteAllLines(PathOf("shell_regions.csv"),new[]{"id,region,station_mm,thickness_start_mm,thickness_end_mm,reference,point1_mm,point2_mm,point3_mm,point4_mm"}
    .Concat(all.Select((p,i)=>G.Csv(i+1,p.Region,p.X,p.T,p.U,p.Inner?"Inner":"Mid",p.P[0],p.P[1],p.P[2],p.P[3]))),G.Utf);
  var axis=Final==null?(all[0].P[1]-all[0].P[0]).Unit:Final.A;
  var origin=Final==null?all[0].P[0]:Final.O;
  File.WriteAllLines(PathOf("shell_planes.csv"),new[]{"station_mm,origin_x_mm,origin_y_mm,origin_z_mm,nx,ny,nz,reason"}
   .Concat(Shell.Plan.OrderBy(item=>item.Key).Select(item=>{
    V v=origin+axis*item.Key;return G.Csv(item.Key,v.X,v.Y,v.Z,axis.X,axis.Y,axis.Z,item.Value);
   })),G.Utf);
  if(Audit.KeptSteps.Count>0)File.WriteAllLines(PathOf("kept_steps.csv"),new[]{"region,start_mm,end_mm,reason"}
   .Concat(Audit.KeptSteps.Select(k=>G.Csv("F"+(k.Item1+1),k.Item2,k.Item3,k.Item4))),G.Utf);
  using(var w=new StreamWriter(PathOf("thickness.csv"),false,G.Utf)){
   w.WriteLine("patch_id,region,start_mm,end_mm,cad_start_mm,cad_end_mm,shell_start_mm,shell_end_mm,offset_start_mm,offset_end_mm,source_role");
   for(int i=0;i<all.Count;i++){
    Patch p=all[i];bool rib=p.Region.StartsWith("R");
    double x0=p.X,x1=rib?x0:(p.P[1]-origin).Dot(axis);
    if(rib||Start==null||WidthStock!=null){
     if(!rib&&Audit.Merges>0)
      w.WriteLine(G.Csv(i+1,p.Region,x0,x1,"","",p.T,p.U,p.Inner?p.T*.5:0,p.Inner?p.U*.5:0,"filled:variable"));
     else w.WriteLine(G.Csv(i+1,p.Region,x0,x1,p.T,p.U,p.T,p.U,p.Inner?p.T*.5:0,p.Inner?p.U*.5:0,rib?"rib":"constant"));
     continue;
    }
    G.Require(x1>x0,"셸 두께 구간 방향 오류");
    var profile=Start.W[int.Parse(p.Region.Substring(1),G.CI)-1].Profile;
    int low=0,high=profile.Count;
    while(low<high){int k=(low+high)/2;if(profile[k].B<=x0)low=k+1;else high=k;}
    double coverage=0;
    for(int j=low;j<profile.Count&&profile[j].A<x1;j++){
     Span raw=profile[j];double l=Math.Max(raw.A,x0),r=Math.Min(raw.B,x1);
     if(r-l<=1e-9)continue;
     double t=G.Mix(p.T,p.U,(l-x0)/(x1-x0)),u=G.Mix(p.T,p.U,(r-x0)/(x1-x0));
     w.WriteLine(G.Csv(i+1,p.Region,l,r,raw.H(l),raw.H(r),t,u,p.Inner?t*.5:0,p.Inner?u*.5:0,Safe(raw.Tag)));
     coverage+=r-l;
    }
    G.Require(G.Eq(coverage,x1-x0),"셸 면 "+(i+1)+"의 원본 두께 범위가 일치하지 않습니다.");
   }
  }
 }
}
}
