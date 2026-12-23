using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
namespace Longeron {
internal sealed partial class DummyBeam {
 // Render the same U,W coordinates used by FitRib. No display simplification
 // feeds back into the candidate list, the profile or the native journal.
 void RibReport(string dir,bool keep,List<CrossPatch> faces){
  using(var w=new StreamWriter(Path.Combine(dir,"ribs.html"),false,G.Utf))
   new RibPage(this,w,keep).Write(faces);
 }
 sealed class RibPage {
  readonly DummyBeam beam;
  readonly TextWriter w;
  readonly bool keep;
  const int MaxPairs=1024,MaxSingles=2048,MaxVertices=512,MaxSteps=16;
  int simplified;
  public RibPage(DummyBeam beam,TextWriter writer,bool keep){
   this.beam=beam;w=writer;this.keep=keep;
  }
  static string Html(string text){return WebUtility.HtmlEncode(text??"");}
  static string N(double value){
   if(double.IsNaN(value)||double.IsInfinity(value))return "—";
   return value.ToString(Math.Abs(value)<.01?"0.#####":"0.###",G.CI);
  }
  static string Pixel(double value){return value.ToString("0.##",G.CI);}
  static string Id(int i){return (i+1).ToString("D2",G.CI);}
  bool Accepted(Plate p){return keep&&String.IsNullOrEmpty(p.Skip);}
  string Status(Plate p){return !keep?"보존 꺼짐":!Accepted(p)?"제외":p.Relaxed?"완화 채택":"채택";}
  string Color(Plate p){return !keep?"off":!Accepted(p)?"skip":p.Relaxed?"relax":"ok";}
  string Location(Plate p){
   return !p.EndPlate?"중간":p.Lo<=beam.scan.Length-p.Hi?"시작단":"끝단";
  }
  static string Vector(V v){return N(v.X)+", "+N(v.Y)+", "+N(v.Z);}
  double Fraction(double x){
   double t=x/beam.scan.Length;
   return double.IsNaN(t)?0:Math.Min(1,Math.Max(0,t));
  }

  // One transform for all outlines in a panel. A large ring keeps the most
  // distant point from each chord, retaining sharp corners between long runs.
  void Polygon(string style,V[] ring,double u,double v,double k){
   if(ring==null||ring.Length<3)return;
   int n=ring.Length,steps=Math.Min(n,MaxVertices);
   if(n>MaxVertices)simplified++;
   var points=new StringBuilder(steps*14);
   for(int i=0;i<steps;i++){
    int j=(int)((long)i*n/steps),last=(int)((long)(i+1)*n/steps);
    V q=ring[j];
    if(last>j+1){
     V a=ring[(j+n-1)%n],d=ring[last%n]-a;double far=-1;
     for(int m=j;m<last;m++){
      double h=Math.Abs(d.Cross(ring[m]-a).Z);
      if(h>far){far=h;q=ring[m];}
     }
    }
    if(i!=0)points.Append(' ');
    points.Append(Pixel(150+(q.X-u)*k)).Append(',').Append(Pixel(92-(q.Y-v)*k));
   }
   w.Write("<polygon class='"+style+"' points='"+points+"'/>");
  }
  void Draw(double x,V[] front,V[] back,V[] result,string title,CrossPatch[] steps=null){
   var body=beam.best.At(Fraction(x));
   double a=double.PositiveInfinity,b=double.NegativeInfinity,c=a,d=b;
   var rings=new List<V[]>{body,front,back,result};
   if(steps!=null)rings.AddRange(steps.Select(s=>s.Ring));
   foreach(var ring in rings)if(ring!=null)foreach(V p in ring){
    a=Math.Min(a,p.X);b=Math.Max(b,p.X);c=Math.Min(c,p.Y);d=Math.Max(d,p.Y);
   }
   double u=(a+b)*.5,v=(c+d)*.5,k=Math.Min(274/Math.Max(b-a,G.E),158/Math.Max(d-c,G.E));
   if(double.IsNaN(k+u+v)||double.IsInfinity(k+u+v)){w.Write("<p>단면 표시 불가</p>");return;}
   w.Write("<svg class='plot' viewBox='0 0 300 184' role='img'><title>"+Html(title)+"</title>");
   // Show the beam on top of a full-width plate. It must remain visible
   // when both legs are entirely inside the plate outline.
   Polygon("result",result,u,v,k);Polygon("beam",body,u,v,k);
   if(steps!=null)foreach(var s in steps)Polygon(s.Sign<0?"front level":"back level",s.Ring,u,v,k);
   Polygon("front",front,u,v,k);Polygon("back",back,u,v,k);
   w.Write("</svg>");
  }

  void Position(double lo,double hi,string cls,string title,string id){
   double a=Fraction(lo)*1000,b=Fraction(hi)*1000;
   double width=Math.Max(2,b-a),x=Math.Max(0,Math.Min(1000-width,(a+b-width)*.5));
   w.Write("<a href='#"+id+"'><rect class='"+cls+"' x='"+Pixel(x)+"' width='"+Pixel(width)+"' height='20'><title>"+
    Html(title)+"</title></rect></a>");
  }
  void Map(List<int> indices,List<CrossPatch> singles){
   w.Write("<section class='map'><h2>길이축 위치 <small>mm</small></h2>");
   for(int row=0;row<3;row++){
    w.Write("<div class='lane'><b>"+(row==0?"채택":row==1?"제외":"짝 없음")+
     "</b><svg viewBox='0 0 1000 20' preserveAspectRatio='none'>");
    if(row<2)foreach(int i in indices){
     Plate p=beam.plates[i];
     if(Accepted(p)==(row==0))Position(p.Lo,p.Hi,Color(p),"면 쌍 "+Id(i)+" · "+Location(p)+" · "+Status(p)+" · "+N(p.Lo)+" – "+N(p.Hi)+" mm","p"+i);
    }
    else for(int i=0;i<singles.Count;i++){
     var f=singles[i];Position(f.X,f.X,"off","면 "+Id(i)+" · "+N(f.X)+" mm","s"+i);
    }
    w.Write("</svg></div>");
   }
   w.Write("<div class='scale'>");
   for(int j=0;j<=4;j++)w.Write("<span>"+N(beam.scan.Length*j/4)+"</span>");
   w.Write("</div><p>막대를 누르면 해당 단면으로 이동합니다. 얇은 판은 위치를 알아보기 쉽게 최소 폭으로 표시합니다.</p></section>");
  }
  // Levels describe the physical faces that have been extended to the
  // selected outer plane. Show both source stations and the final datum.
  void Datums(Plate p,CrossPatch[] steps){
   w.Write("<table><thead><tr><th>면</th><th>원본 위치 (mm)</th><th>채택 위치 (mm)</th></tr></thead><tbody>");
   for(int side=0;side<2;side++){
    var primary=side==0?p.Face:p.Other;
    var stations=steps.Where(s=>(s.Sign<0)==(side==0)).Select(s=>s.X).ToList();
    if(primary!=null)stations.Add(primary.X);
    string values=String.Join(", ",stations.OrderBy(s=>s).Select(N).Distinct());
    w.Write("<tr><th>"+(side==0?"앞면":"뒷면")+"</th><td>"+(values==""?"—":values)+"</td><td>"+N(side==0?p.Lo:p.Hi)+"</td></tr>");
   }
   w.Write("</tbody></table>");
  }
  void Pair(int index){
   Plate p=beam.plates[index];
   string caption="면 쌍 "+Id(index)+" · "+Location(p),status=Status(p);
   var back=p.Other;
   var steps=p.Levels==null?new CrossPatch[0]:p.Levels.Where(s=>s!=null&&s!=p.Face&&s!=back)
    .Distinct().Take(MaxSteps+1).ToArray();
   bool truncated=steps.Length>MaxSteps;
   if(truncated)Array.Resize(ref steps,MaxSteps);
   if(Accepted(p)){
    if(p.Wrap)caption+=" · 대형 보강판";
    if(p.Flattened)caption+=" · 단차 통합";
   }
   w.Write("<article id='p"+index+"'><h3>"+caption+" <span class='"+Color(p)+"'>"+status+"</span></h3><div class='pair'>");
   Draw(p.Lo,p.Face.Ring,back==null?null:back.Ring,Accepted(p)?p.Start:null,caption+" · "+status,steps);
   w.Write("<div><dl><dt>시작</dt><dd>"+N(p.Lo)+" mm</dd><dt>끝</dt><dd>"+N(p.Hi)+
    " mm</dd><dt>두께</dt><dd>"+N(p.Thickness)+" mm</dd></dl>");
   if(Accepted(p)&&p.Wrap&&p.Start!=null&&p.Start.Length>=3){
    var outline=p.Start;
    double width=outline.Max(v=>v.X)-outline.Min(v=>v.X),height=outline.Max(v=>v.Y)-outline.Min(v=>v.Y);
    w.Write("<p>판의 투영 범위 (U × W)<br><b>"+N(width)+" × "+N(height)+" mm</b></p>");
   }else w.Write("<p>원본 외곽 면적 (mm²)<br>앞 "+N(p.Face.Area)+"　뒤 "+(back==null?"—":N(back.Area))+"</p>");
   w.Write("</div></div>");
   if(Accepted(p)&&(p.Wrap||p.EndPlate||p.Flattened||steps.Length>0))Datums(p,steps);
   if(truncated)w.Write("<p class='notice'>원본 단차면은 "+MaxSteps+"개까지만 표시합니다. 양쪽 채택 위치에는 모든 판정 결과가 반영됩니다.</p>");
   if(!keep)w.Write("<p>수직 보강판 보존을 꺼서 생성 대상에서 제외했습니다.</p>");
   if(!String.IsNullOrWhiteSpace(p.Skip))w.Write("<p><b>제외 사유</b>　"+Html(p.Skip)+"</p>");
   if(!String.IsNullOrWhiteSpace(p.Reason))w.Write("<p><b>"+(p.Relaxed?"완화 근거":"판정 근거")+"</b>　"+Html(p.Reason)+"</p>");
   w.WriteLine("</article>");
  }
  void Single(CrossPatch f,int index){
   string caption="면 "+Id(index),normal=f.Sign<0?"−A":"+A";
   w.Write("<article id='s"+index+"'><h3>"+caption+" <small>법선 "+normal+"</small></h3>");
   Draw(f.X,f.Sign<0?f.Ring:null,f.Sign<0?null:f.Ring,null,caption+" · 짝 없음");
   w.WriteLine("<b>"+N(f.X)+" mm</b><p>외곽 면적 "+N(f.Area)+" mm²</p></article>");
  }
  public void Write(List<CrossPatch> faces){
   var paired=new HashSet<CrossPatch>();
   var indices=new List<int>();
   int accepted=0,relaxed=0,count=beam.plates.Count,ends=0,flat=0,wrap=0;
   for(int i=0;i<count;i++){
    Plate p=beam.plates[i];
    paired.Add(p.Face);if(p.Other!=null)paired.Add(p.Other);
    if(p.Levels!=null)foreach(var f in p.Levels)if(f!=null)paired.Add(f);
    if(!Accepted(p))continue;
    accepted++;if(p.Relaxed)relaxed++;
    if(p.EndPlate)ends++;if(p.Flattened)flat++;if(p.Wrap)wrap++;
    if(indices.Count<MaxPairs)indices.Add(i);
   }
   // Bound the SVG/DOM footprint. Give planned geometry priority, then
   // restore source numbering so the full CSV remains easy to cross-check.
   for(int i=0;i<count&&indices.Count<MaxPairs;i++)if(!Accepted(beam.plates[i]))indices.Add(i);
   indices.Sort();
   var singles=new List<CrossPatch>();int unmatched=0;
   foreach(var face in faces)if(face!=null&&!paired.Contains(face)){
    unmatched++;if(singles.Count<MaxSingles)singles.Add(face);
   }
   var s=beam.scan;
   w.Write(Top);
   w.Write("<header><b>RAILPLANE 0.3.2</b><h1>수직 보강판 판정</h1><p>주축 길이 "+N(s.Length)+" mm　·　수직 보강판 보존 "+(keep?"켜짐":"꺼짐")+"</p></header>");
   w.Write("<nav><a href='#pairs'>면 쌍 <b>"+count+"</b></a><span>채택 <b>"+accepted+"</b> (완화 "+relaxed+
    ")</span><span>제외 <b>"+(count-accepted)+"</b></span><a href='#singles'>짝 없는 면 <b>"+unmatched+"</b></a></nav>");
   if(ends+wrap+flat>0)w.Write("<p>시작단·끝단의 판 "+ends+"개　·　대형 보강판 "+wrap+"개　·　단차를 통합한 판 "+flat+"개</p>");
   if(indices.Count<count||singles.Count<unmatched)
    w.Write("<p class='notice'>표시량을 줄이기 위해 위치 막대와 그림에는 채택한 항목부터 면 쌍 "+indices.Count+"개와 짝 없는 면 "+singles.Count+"개를 담았습니다. 위 집계는 전체 기준입니다.</p>");
   if(count+unmatched>0)Map(indices,singles);
   w.Write("<details><summary>기준점과 방향 확인</summary><p>시작점 (mm)　"+Vector(s.O)+"<br>길이축 A　"+Vector(s.A)+
    "<br>오른쪽 U　"+Vector(s.U)+"<br>위쪽 W　"+Vector(s.W)+"</p></details>");
   w.Write("<p>각 그림은 길이축을 따라 본 단면입니다. 시작단은 0 mm, 끝단은 "+N(s.Length)+" mm입니다. 판과 본체를 같은 배율로 겹쳐 표시합니다.</p>");
   if(flat>0)w.Write("<p>단차를 제거하고 원본 두께 측정값 또는 직접 지정한 값을 적용했습니다. 끝단 돌출부가 덱 접촉면을 정하면 끝판을 그 위치로 맞춥니다. 아래 표에서 통합 전후의 축 방향 위치를 비교하세요.</p>");
   w.Write(Keys);
   w.Write("<section id='pairs'><h2>면 쌍 <small>"+count+"개</small></h2>");
   if(count==0)w.Write("<p>보강판의 앞뒤로 연결된 수직면이 없습니다.</p>");
   w.Write("<div class='cards'>");foreach(int i in indices)Pair(i);
   w.Write("</div></section><section id='singles'><h2>짝 없는 면 <small>"+unmatched+"개</small></h2>");
   w.Write(unmatched==0?"<p>짝 없는 수직면이 없습니다.</p>":"<p>반대쪽 면과 연결되지 않아 두께를 정할 수 없습니다. 각 면의 위치와 법선 방향을 표시합니다.</p>");
   w.Write("<div class='cards singles'>");for(int i=0;i<singles.Count;i++)Single(singles[i],i);
   w.Write("</div></section>");
   if(simplified>0)w.Write("<p class='notice'>정점이 많은 윤곽 "+simplified+"개는 그림에서만 간략화했습니다. 판정과 치수는 원본 좌표 기준입니다.</p>");
   w.Write("<footer><a href='#top'>맨 위로</a></footer></main></body></html>");
  }

  const string Keys=@"<input id='body' type='checkbox' checked><label for='body'>본체</label>
<input id='front' type='checkbox' checked><label for='front'>원본 앞면 (−A)</label><br class='wrap'>
<input id='back' type='checkbox' checked><label for='back'>원본 뒷면 (+A)</label>
<input id='result' type='checkbox' checked><label for='result'>채택한 판</label>";
  const string Top=@"<!doctype html><html lang='ko'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'><title>RailPlane 0.3.2 · 수직 보강판 판정</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#eff3f6;color:#153249;font:15px/1.6 'Malgun Gothic',sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1220px;padding:26px;margin:auto}header,nav,article,.map{background:white;border:1px solid #d6e2e8;border-radius:8px}
header{padding:19px 24px;background:#153249;color:white;border:0}header b{font-size:13px;color:#8fe2d8;letter-spacing:2px}header p{color:#dcf0ff}
h1,h2,h3,p,dl,dd{margin:0}h1{font-size:26px}h2{font-size:19px;margin-bottom:9px}h3{font-size:16px;display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
a{color:#006d66;font-weight:bold}p,small,dt,summary{color:#496277;font-size:14px}p{margin-top:8px;overflow-wrap:anywhere}small{font-weight:normal}
nav{display:flex;flex-wrap:wrap;padding:12px 22px}nav>*{margin-right:32px}nav b{font-size:19px;margin-left:7px}
.map{padding:14px 22px;margin:14px 0}section,footer{margin-top:22px}.lane{display:flex;align-items:center;margin:6px 0}
.lane b{width:65px;flex:none;font-size:13px}.lane svg{flex:1;height:15px;min-width:0;background:linear-gradient(90deg,#c5d5de 1px,#edf3f6 1px);background-size:25%}
.scale{display:flex;justify-content:space-between;margin-left:65px;color:#496277;font-size:12px}.map p{font-size:13px}
.ok{color:#00685d;fill:#078379;background:#def5ed}.relax{color:#11578b;fill:#226fa9;background:#e0f0ff}
.skip{color:#a33721;fill:#c05a39;background:#ffede4}.off{color:#43596b;fill:#7b8e9c;background:#edf3f6}
summary,label{cursor:pointer}input{margin:12px 5px 0 0;accent-color:#087975}label{display:inline-block;font-size:14px;font-weight:bold;margin-right:18px}
label:before{content:'';display:inline-block;width:19px;vertical-align:middle;border-top:4px solid #405c73;margin-right:6px}
label[for=front]:before{border-color:#b95309}label[for=back]:before{border-color:#6338ac;border-top-style:dashed}
label[for=result]:before{border-color:#088579}input:not(:checked)+label{opacity:.5}
#body:not(:checked)~section .beam,#front:not(:checked)~section .front,#back:not(:checked)~section .back,#result:not(:checked)~section .result{display:none}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:14px}.singles{grid-template-columns:repeat(auto-fill,minmax(205px,1fr))}
article{padding:16px;min-width:0;break-inside:avoid}article:target{outline:3px solid #21897c}article span{font-size:13px;padding:3px 10px;border-radius:5px}
.pair{display:grid;grid-template-columns:minmax(0,1.42fr) minmax(184px,1fr);align-items:center;gap:18px}
dl{display:grid;grid-template-columns:auto 1fr;gap:4px}dd{text-align:right;font-weight:bold}.singles .plot{margin-bottom:6px}
.plot{display:block;width:100%;height:auto;background:#f5f8fa;border-radius:5px;stroke-linejoin:round;fill:none}
.beam{fill:#728ea6;stroke:#304e67;stroke-width:1.5}.front{stroke:#b95309;stroke-width:2.3}
.back{stroke:#6338ac;stroke-width:2.5;stroke-dasharray:7 5}.result{fill:#a6e5d4;fill-opacity:.8;stroke:#088579;stroke-width:5.5}
.level{stroke-width:1.5}.front.level{fill:#f49144;fill-opacity:.22}.back.level{fill:#9c79d7;fill-opacity:.2}
table{border-collapse:collapse;width:100%;margin:12px 0 4px;font-size:14px}th,td{padding:6px 8px;text-align:right}
th:first-child{text-align:left;white-space:nowrap}thead{background:#edf3f6;color:#36536a}tbody tr{border-bottom:1px solid #dae6ed}
td:last-child{font-weight:bold;color:#006d66}h3{flex-wrap:wrap;gap:4px}p{word-break:keep-all}
.notice{padding:10px 15px;background:#fff2db;color:#804118}footer{text-align:right}
@media(max-width:930px){.cards:not(.singles){grid-template-columns:1fr}.pair .plot{max-width:375px}}
.wrap{display:none}@media(max-width:680px){.wrap{display:inline}label{margin-right:8px}}
@media(max-width:530px){nav>*{min-width:50%;margin:0}main{padding:12px}.pair{grid-template-columns:1fr}.map{padding:12px}.scale span:nth-child(even){display:none}.lane b{width:55px}.scale{margin-left:55px}}
@media(max-width:325px){label{width:82%}}
@media print{main{padding:0}body{background:white}header,header p,header b{background:white;color:#153249}*{print-color-adjust:exact}footer{display:none}}
</style></head><body><main id='top'>";
 }
}
}
