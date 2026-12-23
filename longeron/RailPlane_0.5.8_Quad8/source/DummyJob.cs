using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
namespace Longeron {
partial class Job {
 const string DummyVersion="0.3.2";
 string DummyRibMode { get{return !Cfg.KeepRibs?"off":Cfg.RelaxRibs?(Cfg.Separate?"separate":Cfg.Rough?"rough":"relaxed"):"strict";} }
 string DummyRibModeText { get{return !Cfg.KeepRibs?"꺼짐":Cfg.RelaxRibs?(Cfg.Separate?"기준 평면 및 수직판":Cfg.Rough?"돌출부 추가":"기본 판 탐색"):"엄격 (3.3)";} }
 // A dummy is a new, single closed solid. It must never enter the shell/FEM path.
 sealed class DummyResult {
  public RailPart Part;
  public string Basis="",StepPath="",Recovery="";
  public string RecoveryText { get{return Recovery==""?"":" · "+Recovery+" · STEP "+StepPath;} }
  public double Length,Original,Volume,Delta,OriginalU,OriginalW,FinalU,FinalW;
  public int Faces,Ribs,InteriorPlanes,RecoveredRibs,Ends,Wraps,Flat; public bool Taper,Deck;
  public string RibText { get{return "수직 보강판 "+Ribs+"개";} }
  public string RibCounts { get{return "원본 중간 수직면 "+InteriorPlanes+"개 · "+RibText+" · 완화 기준으로 보존 "+RecoveredRibs+"개 · 끝판 "+Ends+"개 · 본체를 감싼 판 "+Wraps+"개 · 단차 통합 "+Flat+"개";} }
  public bool Warning { get{return Volume>0&&Math.Abs(Delta)>10;} }
 }
 string RibGuidance(DummyResult r){
  if(!Cfg.KeepRibs||r.Ribs!=0||r.InteriorPlanes==0)return "";
  return "보강판으로 채택한 형상이 없습니다. 원본 수직면과 보강판 판정 기록을 확인하세요."+
   (Cfg.RelaxRibs?"":" 필요하면 매우 러프를 선택해 다시 실행하세요.");
 }
 static double ProjectedSpan(IEnumerable<V> points,V axis){
  double low=double.PositiveInfinity,high=double.NegativeInfinity;
  foreach(V p in points){
   double at=p.Dot(axis);
   low=Math.Min(low,at);high=Math.Max(high,at);
  }
  return high-low;
 }
 static string SpanText(DummyResult r){
  return string.Format(G.CI,"U × W  {0:0.###} × {1:0.###} → {2:0.###} × {3:0.###} mm",r.OriginalU,r.OriginalW,r.FinalU,r.FinalW);
 }
 void RunDummy(){
  string[] inputs=Cfg.Targets??new[]{Cfg.Input};
  var results=new List<DummyResult>();
  int savedRibs=0;
  WaitingForIdealizer=true;
  try{
   Phase=Status="외형 더미 생성 중";
   Log("Longeron "+DummyVersion+" · 외형 더미 · 길이 방향 평면 교차로 재구성 · "+inputs.Length+"개 부품"+(Cfg.Cad?"":" · STL 좌표는 mm 기준"));
   Log("수직 보강판 보존 · "+DummyRibModeText);
   foreach(string file in inputs){
    var p=new RailPart{Id=Parts.Count+1,Dummy=true,Master=file,Source=file,Name=Path.GetFileName(file),OriginalStatus="원본"};
    Parts.Add(p);
    var result=new DummyResult{Part=p};results.Add(result);
    if(stopRequested){Mark(p,"미실행","중지 요청",true);continue;}
    Log("["+p.Id+"/"+inputs.Length+"]   "+file);
    try{
     Phase="원본 확인";
     if(inputs.Length==1)p.Work=Dir;else PrepareWork(p);
     G.Require(HasData(file),"원본 파일이 없거나 비어 있습니다. "+file);
     var job=new Job{Dir=p.Work,Cfg=Cfg.ForPart(file,p.Work,p.ComponentDir),Update=Update};
     if(p.Work!=Dir)job.Update=Log;
     ProcessDummy(job,result);
     if(p.Ready)savedRibs+=result.Ribs;
    }catch(Exception ex){
     Mark(p,stopRequested?"중지":"실패",Phase+" • "+ex.Message+(result.Faces>0?" · "+result.RibText:"")+result.RecoveryText,true);
     if(Directory.Exists(p.Work))File.WriteAllText(Path.Combine(p.Work,"failure.log"),p.Note+Environment.NewLine+ex,G.Utf);
    }
    Log(p.Outcome+"   /   "+p.Note);
    Status=p.Id+" / "+inputs.Length+"   ·   더미 "+Completed+"건 저장 · 수직 보강판 "+savedRibs+"개";
   }
   Failed=Completed==0||Errors!=0||stopRequested;
   int warnings=0;
   foreach(var r in results)if(r.Warning&&r.Part.Ready)warnings++;
   Status=(stopRequested?"중지":Completed==0?"생성 실패":Failed?"일부 완료":"완료")+"   ·   더미 "+Completed+"건   /   수직 보강판 "+savedRibs+"개   /   체적 검토 "+warnings+"건   /   오류 "+Errors+"건";
   AssemblyFinished=true;
   WriteDummyReport(results);Log(Status+"   /   "+Dir);
  }finally{WaitingForIdealizer=false;}
 }
 void ProcessDummy(Job job,DummyResult r){
  var p=r.Part;
  bool stl=!job.Cfg.Cad;
  string raw=stl?p.Master:job.PathOf("dummy.tri");
  p.Fingerprint=HashFile(p.Master);
  if(!stl){
   Phase="원본 경계 추출";
   job.InvokeNX("dummyread");
   G.Require(HasData(raw),"NX 원본 삼각형 경계가 없습니다.");
  }
  G.Require(!stopRequested,"중지 요청");
  Phase="길이축 및 기준 평면 추출";
  bool separate=job.Cfg.KeepRibs&&job.Cfg.Separate;
  var scan=DummyScan.Read(raw,stl,job.Cfg.KeepRibs&&job.Cfg.RelaxRibs&&job.Cfg.Rough,true);
  job.Log("원본 경계 직접 사용 · 사전 홀/블렌드 삭제 생략");
  scan.Separate=separate;scan.EndGauge=job.Cfg.EndGauge;scan.MiddleGauge=job.Cfg.MiddleGauge;
  G.Require(HashFile(p.Master)==p.Fingerprint,"읽는 중 원본이 변경되었습니다. 다시 실행하세요.");
  if(!stl)p.DummyPreview=DummyScene(raw,job.PathOf("preview.tri"),p.Name);
  r.Basis="mesh";
  string volumeFile=job.PathOf("dummy.volume");
  if(!stl&&HasData(volumeFile)){
   double exact;
   if(double.TryParse(File.ReadAllText(volumeFile).Trim(),NumberStyles.Float,G.CI,out exact)&&exact>0&&!double.IsInfinity(exact)){
    scan.Volume=exact;r.Basis="NX";
   }else job.Log("NX 체적 정보 오류 · 삼각형 경계의 추정 체적 사용");
  }
  r.Length=scan.Length;r.Original=scan.Volume;
  r.OriginalU=ProjectedSpan(scan.Vertices,scan.U);r.OriginalW=ProjectedSpan(scan.Vertices,scan.W);
  p.Reason="길이 "+r.Length.ToString("0.###",G.CI)+" mm · 평면 후보 "+scan.Planes.Count+"개";
  job.Log(p.Reason+" · 축 ("+scan.A+") · 원본 "+VText(r.Original)+" ("+r.Basis+")");
  G.Require(!stopRequested,"중지 요청");
  Phase="플랜지 기준면 교차 및 접합";
  Solid solid=DummyBeam.FromPlanes(scan,p.Work,job.Log,job.Cfg.KeepRibs,job.Cfg.RelaxRibs,job.Cfg.Balance);
  solid.Check();
  r.Ribs=scan.RibCount;r.InteriorPlanes=scan.InteriorPlanes;r.RecoveredRibs=scan.RecoveredRibs;
  r.Deck=scan.Deck;r.Taper=scan.Taper;r.Ends=scan.EndPlates;r.Wraps=scan.WrapPlates;r.Flat=scan.FlatPlates;
  job.Log(DummyRibModeText+" · "+r.RibCounts);
  string guidance=RibGuidance(r);
  if(guidance!="")job.Log(guidance);
  // Transverse plates add their own faces to the same closed solid.
  G.Require(solid.Faces.Count>=6&&(scan.Deck||r.Ribs>0||solid.Faces.Count<=10),"기본 더미의 평면 수가 6~10개 범위를 벗어났습니다.");
  double first=double.PositiveInfinity,last=double.NegativeInfinity;
  foreach(V point in solid.Points){
   double station=(point-scan.O).Dot(scan.A);
   first=Math.Min(first,station);last=Math.Max(last,station);
  }
  G.Require(Math.Abs(first)<=G.E&&Math.Abs(last-r.Length)<=G.E,"원본과 더미의 축 방향 양 끝 위치가 다릅니다.");
  r.FinalU=ProjectedSpan(solid.Points,scan.U);r.FinalW=ProjectedSpan(solid.Points,scan.W);
  job.Log(SpanText(r)+" · U ("+scan.U+") · W ("+scan.W+")");
  p.Orientation=new Model{O=scan.O,A=scan.A,L=scan.Length};
  p.Orientation.W[0].D=scan.U;p.Orientation.W[1].D=scan.W;
  var expected=new List<Solid>{solid};
  r.Volume=solid.Vol;r.Delta=G.Pct(r.Original,r.Volume);r.Faces=Step.FaceCount(solid);
  string summary=p.Reason+scan.Adjustment+" · "+r.RibText+" · 평면 "+r.Faces+"개 · 체적 "+VText(r.Original)+" → "+VText(r.Volume)+
    " ("+r.Delta.ToString("+0.##;-0.##;0",G.CI)+"%)"+(r.Warning?" · 경고 ‒ 체적 차이 10% 초과":"");
  job.Log(summary);
  G.Require(!stopRequested,"중지 요청");
  Phase="더미 STEP 저장";
  Solid.Write(job.PathOf("dummy_expected.poly"),expected);
  string step=job.PathOf("dummy.step");
  new Step().Save(step+".part",expected);
  File.Move(step+".part",step);r.StepPath=step;
  job.Log("더미 STEP   "+step);
  if(stl){
   p.FlatBodies=expected;p.FlatPrt=step;
  }else{
   Phase="더미 PRT 저장 및 재개방 검사";
   G.Require(!stopRequested,"중지 요청");
   Job writer=WriteDummyPrt(job,r);
   // Read only the result of the successful invocation. A bad readback must
   // never trigger another method or authorize an earlier attempt's PRT.
   string staged=writer.PathOf("dummy.prt"),poly=writer.PathOf("dummy.poly");
   G.Require(HasData(staged)&&HasData(poly)&&HashFile(staged)!=p.Fingerprint,"더미 PRT 재개방 경계 또는 신규 솔리드를 확인할 수 없습니다.");
   var reopened=Solid.Read(poly);
   SolidProof.MatchBodies(expected,reopened);
   G.Require(HashFile(p.Master)==p.Fingerprint,"PRT 저장 중 원본이 변경되었습니다. 다시 실행하세요.");
   G.Require(!stopRequested,"중지 요청");
   p.FlatPrt=MoveSolid(staged,p,"_dummy.prt");
   p.FlatBodies=reopened;
   if(r.Recovery!="")r.Recovery+=" 복구 및 재개방 검사 통과";
   job.Log("더미 PRT 재개방 검사 통과 · 폐합 솔리드 1개   "+p.FlatPrt);
  }
  p.Ready=true;
  Mark(p,r.Warning?"저장 · 체적 검토":"저장",summary+r.RecoveryText);
 }
 Job WriteDummyPrt(Job job,DummyResult r){
  if(!r.Deck&&job.Cfg.Separate&&r.Ribs>0){
   var native=new Job{Dir=job.PathOf("plate_union"),Cfg=job.Cfg,Update=job.Log};
   Directory.CreateDirectory(native.Dir);
   foreach(string name in new[]{"dummy.step","dummy_expected.poly","profile.csv","ribs.dat"}){
    string src=name=="profile.csv"&&HasData(job.PathOf("native_profile.csv"))?"native_profile.csv":name;
    File.Copy(job.PathOf(src),native.PathOf(name));
   }
   try{
    job.Log("NX 본체 생성 및 수직판별 돌출 결합");
    native.InvokeNX("dummy","native",r.Taper);
    return native;
   }catch(InvalidDataException ex){
    G.Require(!stopRequested&&HashFile(r.Part.Master)==r.Part.Fingerprint,"중지 또는 원본 변경");
    job.Log("NX 직접 결합 실패 · 별도 STEP 경로로 재시도 · "+ex.Message);
   }catch(DummyJournalFailure ex){
    G.Require(!stopRequested&&HashFile(r.Part.Master)==r.Part.Fingerprint,"중지 또는 원본 변경");
    job.Log("NX 직접 결합 실패 · STEP 재시도 · "+ex.Message);
   }
  }
  try{
   job.InvokeNX("dummy");return job;
  }catch(DummyJournalFailure ex){
   if(!ex.Zero)throw;
   r.Recovery="direct · "+ex.Message;
   job.Log(r.Recovery+" · STEP "+r.StepPath);
  }
  foreach(string method in r.Deck?new[]{"sew"}:new[]{"sew","native"}){
   G.Require(!stopRequested,"중지 요청");
   bool taper=method=="native"&&r.Taper;
   G.Require(HashFile(r.Part.Master)==r.Part.Fingerprint,"복구 중 원본이 변경되었습니다. 다시 실행하세요.");
   string label=method=="sew"?"sew · STEP 면 봉합":taper?"native · NX 로프트":"native · NX 직선 돌출";
   if(method=="native"&&r.Ribs>0)label+=" 및 수직 보강판 결합";
   Phase="더미 복구 · "+label;
   r.Recovery+=" → "+label;
   var attempt=new Job{Dir=job.PathOf("recover_"+method),Cfg=job.Cfg,Update=job.Log};
   G.Require(!Directory.Exists(attempt.Dir),"복구 폴더가 이미 있습니다. "+attempt.Dir);
   Directory.CreateDirectory(attempt.Dir);
   foreach(string name in new[]{"dummy.step","dummy_expected.poly","profile.csv","ribs.dat"}){
    if(name=="ribs.dat"&&r.Ribs==0)continue;
    if((name=="profile.csv"||name=="ribs.dat")&&!File.Exists(job.PathOf(name)))continue;
    string input=name;
    if(method=="native"&&name=="profile.csv"&&r.Wraps>0&&r.Ends>0&&HasData(job.PathOf("native_profile.csv")))
     input="native_profile.csv";
    File.Copy(job.PathOf(input),attempt.PathOf(name));
   }
   if(method=="native"&&r.Ribs>0)G.Require(HasData(attempt.PathOf("ribs.dat")),"수직 보강판을 복구할 형상 데이터가 없습니다.");
   job.Log(Phase+"   "+attempt.Dir);
   G.Require(!stopRequested,"중지 요청");
   try{
    attempt.InvokeNX("dummy",method,taper);
    Phase=label+" · PRT 재개방 검사";
    return attempt;
   }catch(DummyJournalFailure ex){
    if(method=="native")throw;
    r.Recovery+=" 실패 · "+ex.Message;
    job.Log(label+" 실패 · "+ex.Message);
   }
  }
  throw new InvalidDataException("NX 더미 복구 실패");
 }
 // Keep every triangle for reconstruction. Thin the display copy only, to the
 // existing ReviewScene limit of 150,000 triangle records (9 floats each).
 static ReviewScene DummyScene(string raw,string preview,string name){
  const int bytes=36,limit=150000;
  long count=new FileInfo(raw).Length/bytes;
  if(count>limit){
   using(var input=new BinaryReader(File.OpenRead(raw)))
   using(var output=new FileStream(preview,FileMode.CreateNew,FileAccess.Write)){
    // Read in blocks. Random seeks are expensive on a network share.
    long sample=0;
    for(long start=0;start<count;start+=2048){
     int n=(int)Math.Min(2048,count-start);
     byte[] block=input.ReadBytes(n*bytes);
     if(block.Length!=n*bytes)throw new EndOfStreamException("원본 표시 데이터가 누락되었습니다.");
     while(sample<limit){
      long offset=sample*(count-1)/(limit-1)-start;
      if(offset>=n)break;
      output.Write(block,(int)offset*bytes,bytes);sample++;
     }
    }
   }
  }
  return new ReviewScene{Title="원본   ·   "+name+(count>limit?"   ·   간략 표시":""),MeshFile=count>limit?preview:raw};
 }
 void WriteDummyReport(List<DummyResult> results){
  var csv=new List<string>{"id,source,status,length_mm,volume_source,original_mm3,dummy_mm3,delta_pct,faces,step,prt,detail,original_u_mm,original_w_mm,dummy_u_mm,dummy_w_mm,rib_count,version,rib_mode,interior_planes,recovered_ribs,end_plates,enclosing_plates,leveled_plates"};
  using(var w=new StreamWriter(PathOf("report.html"),false,G.Utf)){
   w.WriteLine(@"<!doctype html><html lang='ko'><meta charset='utf-8'><title>Longeron "+DummyVersion+@" · 외형 더미</title>
<style>body{font:15px/1.65 'Malgun Gothic',sans-serif;background:#eff3f6;color:#153249}main{max-width:1200px;margin:2em auto;background:white;padding:32px}a,b{color:#006d66}.rib-view a{display:inline-block;padding:6px 12px;margin:8px 0 0;border-radius:5px;background:#006d66;color:white;text-decoration:none;font-weight:bold}.rib-view a:hover,.rib-view a:focus{background:#034944;text-decoration:underline}header{border-bottom:2px solid #087975}th,td{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid #dae6eb;overflow-wrap:anywhere}th{background:#e7f2f4}table{width:100%;border-collapse:collapse}small{color:#46687b}strong{color:#af3e28}</style><main>");
   w.WriteLine("<header><b>LONGERON "+DummyVersion+" · 외형 더미</b><h1>"+H(Path.GetFileName(Cfg.Input))+"</h1><h2>"+H(Status)+"</h2></header>");
   w.WriteLine("<p><a href='dummy.csv'>부품별 CSV</a> &nbsp; <a href='run.log'>실행 로그</a></p>");
   w.WriteLine("<p>길이축과 나란한 평면의 교선에서 모서리를 복원해 하나의 폐합 솔리드를 만듭니다. 국부 두께와 접촉면은 보존되지 않습니다. 체적 차이가 10%를 넘으면 검토가 필요합니다.</p>");
   w.WriteLine("<p><b>수직 보강판 보존 · "+DummyRibModeText+"</b></p>");
   w.WriteLine(Cfg.KeepRibs?"<p>길이축에 수직으로 돌출된 보강판과 플랜지는 본체에 결합합니다. 작은 단차는 제거하며, 보강판이 있으면 평면 수가 10개를 넘을 수 있습니다.</p>":"<p>수직 보강판 보존이 꺼져 있어 보의 기본 외곽만 재구성했습니다.</p>");
   w.WriteLine("<p>끝판·본체를 감싼 판·단차 통합 수량은 중복될 수 있습니다. 원본 중간 수직면 수에는 짝을 찾지 못한 면도 포함됩니다. 완화 기준으로 보존한 판은 전체 보강판 수에 포함됩니다.</p>");
   w.WriteLine("<p>U와 W는 길이축에 수직인 두 직교 방향입니다. 같은 방향으로 측정한 전체 폭을 원본 → 더미 순서로 표시합니다.</p>");
   w.WriteLine(Cfg.Cad?"<p>PRT는 NX 재개방 검사 후 게시합니다. 실패한 부품의 STEP은 검사 전 중간 결과입니다.</p>":"<p>STL 좌표는 mm로 해석했습니다. NX 재개방 검사 없이 STEP을 저장했습니다.</p>");
   w.WriteLine("<table><tr><th>설계 부품</th><th>판정</th><th>길이와 체적</th><th>수직면과 보강판</th><th>결과 및 검사 자료</th></tr>");
   foreach(var r in results){
    var p=r.Part;
    string prt=Cfg.Cad&&p.Ready?p.FlatPrt:"";
    csv.Add(G.Csv(p.Id,Safe(p.Master),Safe(p.Outcome),r.Length>0?(object)r.Length:"",r.Basis,r.Original>0?(object)r.Original:"",
     r.Volume>0?(object)r.Volume:"",r.Volume>0?(object)r.Delta:"",r.Faces>0?(object)r.Faces:"",Safe(r.StepPath),Safe(prt),Safe(p.Note),
     r.OriginalU>0?(object)r.OriginalU:"",r.OriginalW>0?(object)r.OriginalW:"",r.FinalU>0?(object)r.FinalU:"",r.FinalW>0?(object)r.FinalW:"",r.Faces>0?(object)r.Ribs:"",
     DummyVersion,DummyRibMode,r.Faces>0?(object)r.InteriorPlanes:"",r.Faces>0?(object)r.RecoveredRibs:"",r.Ends,r.Wraps,r.Flat));
    string tag=p.Error||r.Warning?"strong":"b";
    string links=LocalLink(prt,"더미 PRT")+LocalLink(r.StepPath,p.Ready?"더미 STEP":"검사 전 STEP");
    if(p.Work!=null){
     links+=LocalLink(Path.Combine(p.Work,"widths.csv"),"체결부 폭")+LocalLink(Path.Combine(p.Work,"plates.step"),"독립 판 STEP")+LocalLink(Path.Combine(p.Work,"separate.html"),"결합 전 비교")+LocalLink(Path.Combine(p.Work,"separate.step"),"분리 STEP")+LocalLink(Path.Combine(p.Work,"planes.csv"),"기준 평면")+LocalLink(Path.Combine(p.Work,"outlines.csv"),"원본 외곽")+LocalLink(Path.Combine(p.Work,"profile.csv"),"더미 윤곽")+
      LocalLink(Path.Combine(p.Work,"vertical_faces.csv"),"원본 수직면 (짝 없는 면 포함)")+LocalLink(Path.Combine(p.Work,"transverse.csv"),"수직 보강판 판정")+
      LocalLink(Path.Combine(p.Work,"ribs.dat"),"보강판 형상 데이터")+
      LocalLink(Path.Combine(p.Work,"NX.log"),"NX 기록")+LocalLink(Path.Combine(p.Work,"nx_runner.log"),"저널 기록")+LocalLink(Path.Combine(p.Work,"failure.log"),"실패 기록");
     if(r.Recovery!="")foreach(string method in r.Deck?new[]{"sew"}:new[]{"sew","native"}){
      string folder=Path.Combine(p.Work,"recover_"+method);
      links+=LocalLink(Path.Combine(folder,"NX.log"),method+" NX 기록")+LocalLink(Path.Combine(folder,"nx_runner.log"),method+" 저널 기록");
     }
    }
    string basis=r.Basis=="NX"?"NX 질량 특성":r.Basis=="mesh"?"삼각형 경계 추정":"";
    string metrics=r.Volume>0?H(p.Reason)+"<br>"+SpanText(r)+"<br>"+VText(r.Original)+" → "+VText(r.Volume)+" ("+r.Delta.ToString("+0.##;-0.##;0",G.CI)+"%) · 평면 "+r.Faces+"개":H(p.Reason);
    string detail=p.Error?p.Note:r.Recovery==""?"":r.Recovery+" · STEP "+r.StepPath;
    string ribs=r.Faces>0?H(r.RibCounts):"미측정";
    string guidance=RibGuidance(r);
    if(guidance!="")ribs+="<br><small>"+H(guidance)+"</small>";
    string compare=p.Work==null?"":LocalLink(Path.Combine(p.Work,"ribs.html"),"보강판 단면 비교");
    if(compare!="")ribs+="<div class='rib-view'>"+compare+"</div>";
    w.WriteLine("<tr><td title='"+H(p.Master)+"'>"+H(p.Name)+"</td><td><"+tag+">"+H(p.Outcome)+"</"+tag+">"+(detail==""?"":"<br>"+H(detail))+"</td><td>"+metrics+"<br><small>"+basis+"</small></td><td>"+ribs+"</td><td>"+links+"</td></tr>");
   }
   w.WriteLine("</table></main></html>");
  }
  File.WriteAllLines(PathOf("dummy.csv"),csv,G.Utf);
 }
}
}
