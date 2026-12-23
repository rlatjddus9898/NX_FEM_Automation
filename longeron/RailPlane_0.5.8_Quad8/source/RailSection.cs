using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
partial class Job {
 // Named rails can also be straight open channels or thin flat strips.
 // Their opposite end loops must be congruent translations. Both paths
 // through the section have to agree on every wall, including both tips.
 internal static Shell ConstantSection(List<Solid> solids,Settings cfg,Solid original=null){
  if(solids.Count!=1)return null;
  Solid s=solids[0];
  foreach(var face in s.Faces.OrderBy(f=>f.Area)){
   var p=face.P;int n=p.Count;
   if(n<4||n%2!=0||n>48||s.Faces.Count!=n+2)continue;
   V axis=-face.N;double len=s.Points.Max(q=>(q-p[0]).Dot(axis));
   double span=p.Max(x=>p.Max(y=>(x-y).Len));
   if(len<2*span)continue;
   V sweep=axis*len;
   var opposite=s.Faces.FirstOrDefault(f=>f.N.Dot(axis)>.999999&&f.P.Count==n&&p.All(x=>f.P.Any(y=>(x+sweep).Near(y))));
   if(opposite==null||s.Faces.Any(f=>f!=face&&f!=opposite&&(f.P.Count!=4||Math.Abs(f.N.Dot(axis))>G.E)))continue;
   if(!s.Points.All(x=>p.Any(y=>x.Near(y)||x.Near(y+sweep))))continue;
   for(int i=0;i<n/2;i++){
    var a=Enumerable.Range(0,n/2).Select(k=>p[(i+1+k)%n]).ToArray();
    var b=Enumerable.Range(0,n/2).Select(k=>p[(i-k+n)%n]).ToArray();
    double al=0,bl=0;bool valid=true;
    var normals=new List<V>();var thick=new List<double>();double vol=0;
    for(int k=1;k<a.Length;k++){
     var u=a[k]-a[k-1];var v=b[k]-b[k-1];
     if(u.Unit.Dot(v.Unit)<1-1e-9){valid=false;break;}
     V gap=b[k-1]-a[k-1],normal=gap-u.Unit*gap.Dot(u.Unit);
     double t=normal.Len;
     if(t<=G.E||t>.5*Math.Min(u.Len,v.Len)){valid=false;break;}
     if((k==1&&Math.Abs(gap.Dot(u.Unit))>G.E)||(k==a.Length-1&&Math.Abs((b[k]-a[k]).Dot(u.Unit))>G.E)){valid=false;break;}
     al+=u.Len;bl+=v.Len;vol+=len*t*.5*(u.Len+v.Len);
     normals.Add(normal.Unit);thick.Add(t);
    }
    if(!valid||Math.Abs(vol-s.Vol)>Math.Max(.001,s.Vol*1e-6))continue;
    var sh=new Shell();
    bool inner=cfg.Reference!=1&&Math.Abs(al-bl)>G.E;
    for(int k=0;k<a.Length-1;k++){
     V first=inner?(al<bl?a[k]:b[k]):(a[k]+b[k])*.5;
     V end=inner?(al<bl?a[k+1]:b[k+1]):(a[k+1]+b[k+1])*.5;
     sh.Patches.Add(new Patch{Region="F"+(k+1),X=0,Inner=inner,T=thick[k],U=thick[k],
      Normal=normals[k]*(inner&&bl<al?-1:1),P=new[]{first,first+sweep,end+sweep,end}});
    }
    var marks=new List<double>{0,len};
    if(original!=null&&cfg.Split)
     marks=G.Dist(marks.Concat(original.Points.Select(q=>Math.Max(0,Math.Min(len,(q-p[0]).Dot(axis))))));
    var cuts=Shell.Blocks(marks,sh.Patches.Min(x=>x.Length(1)),cfg);
    foreach(var x in cuts)sh.Plan[x]=G.Eq(x,0)||G.Eq(x,len)?"end":marks.Contains(x)?"edge":"mapped:aspect";
    var faces=new List<Patch>();
    foreach(Patch patch in sh.Patches)for(int j=1;j<cuts.Count;j++){
     double u=cuts[j-1]/len,v=cuts[j]/len;
     faces.Add(new Patch{Region=patch.Region,X=cuts[j-1],T=patch.T,U=patch.U,Inner=patch.Inner,Normal=patch.Normal,
      P=new[]{patch.Map(u,0),patch.Map(v,0),patch.Map(v,1),patch.Map(u,1)}});
    }
    sh.Patches=faces;return sh;
   }
  }
  return null;
 }
 bool Prismatic(List<Solid> source,Action publishSplit=null,Action publishFlat=null){
  Shell=ConstantSection(source,Cfg);
  var raw=source;
  if(Shell==null){
   Solid filled;
   try{filled=RecoverSection(source,Cfg);}
   catch(InvalidDataException ex){Audit.Warn("기준 단면 복원 보류 • "+ex.Message);return false;}
   if(filled==null)return false;
   source=new List<Solid>{filled};
   Shell=RecoveredSection(source,Cfg,raw[0]);
   if(Shell==null)return false;
   Audit.Merges++;Audit.AddedVolume=filled.Vol-raw[0].Vol;
   Audit.Events.Add(G.Csv("fill","section",0,Shell.Plan.Keys.Max(),"","","",Audit.AddedVolume,"기준 단면 복원 · 원본 재료 포함 확인"));
   Log("국부 단차 통합 · 기준 단면 복원 · 추가 체적 "+G.F(Audit.AddedVolume)+" mm³");
   File.WriteAllLines(PathOf("changes.csv"),Audit.Events,G.Utf);
  }
  if(Scenes.Count==0)Export(0,raw);
  if(raw!=source||Cfg.Stage==2||NxLevels>0)Export(2,source);
  if(publishFlat!=null&&Audit.Merges+NxLevels>0)publishFlat();
  if(Cfg.Stage==2){Status="단차 처리 완료";return true;}
  var start=Shell.Patches[0].P;
  V axis=(start[1]-start[0]).Unit;
  SplitSolids(source,Shell.Plan.OrderBy(k=>k.Key).Select(k=>new CutPlane(start[0]+axis*k.Key,axis,k.Value)),publishSplit);
  if(Cfg.SolidOnly||Cfg.Stage==3){Status="바디 분할 완료";return true;}
  WriteShellRecords();
  Export(4,Shell.Geometry());
  Audit.Log("직선 레일의 일정한 두께와 단면을 확인했습니다.");
  string side=Shell.Patches[0].Inner?"Inner":"Mid";
  if(Cfg.Reference==0&&side=="Mid")Audit.Warn("유일한 내측면이 없어 중앙면을 사용했습니다.");
  if(Cfg.Stage<5){
   Status="이상화 완료";Shell.Write(PathOf("shell.map"));
   Log(Status+" · 분할 기준면 "+Shell.Patches.Count+"개");return true;
  }
  Mesh=Mesh.Generate(Shell,Cfg,Audit);Deck.Save(Dir,Mesh,Cfg);
  double vol=source[0].Vol,eq=Mesh.Q.Sum(q=>q.T*q.Area),err=Math.Abs(G.Pct(vol,eq));
  Failed=!Mesh.Good||err>Cfg.ShellTol;
  Status=Failed?"검증 실패":"검토 필요";
  File.WriteAllText(PathOf("report.html"),"<!doctype html><html lang='ko'><meta charset='utf-8'><title>레일 단면</title><main style='max-width:800px;margin:50px auto;font:16px/1.8 sans-serif'><h1>직선 레일 · "+Status+"</h1><p>평행한 벽 "+Shell.Patches.Count+"개 · "+side+" 기준 · "+Mesh.Nodes.Count+" 노드 · "+Mesh.Q.Count+" QUAD</p><p>솔리드 "+G.F(vol)+" mm³ · 셸 등가 "+G.F(eq)+" mm³ · 차이 "+G.F(err)+"%<br>셸 질량 허용값 "+Cfg.ShellTol+"% · 품질 미달 "+Mesh.Failed+"개 · 연결 성분 "+Mesh.Components+"</p><p>"+string.Join("<br>",Audit.Warnings.Select(H))+"</p><a href='quality.csv'>요소 품질</a> · <a href='interfaces.csv'>경계</a> · <a href='05_sheets.step'>기준면</a></main></html>",G.Utf);
  return true;
 }
}
}
