using System;
using System.Linq;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Drawing;
using System.Drawing.Drawing2D;
namespace Longeron {
partial class SceneView : Control {
 class Tile {public V[] P;public V Normal;public int Group;public double Z;}
 List<Tile> polys=new List<Tile>();
 V pivot,a,d,n;
 internal class Camera {
  internal double roll=.73,turn=.25,zoom=1,dx,dy;
  internal Action Changed;
  public void Reset(){roll=.73;turn=.25;zoom=1;dx=dy=0;}
 }
 public Camera Eye=new Camera();
 public SceneView Peer;
 public bool ShowMarks=true,OutputSide;
 public bool HasData{get{return polys.Count>0;}}
 public int PinCount{get{return marks.Count;}}
 const int Header=41;
 double CenterY{get{return (Height+Header)*.5;}}
 void UpdateView(){if(Eye.Changed!=null)Eye.Changed();else Invalidate();}
 public void Align(Model m){
  if(m==null){a=new V(1,0,0);d=new V(0,1,0);n=new V(0,0,1);}
  else{a=m.A;d=m.W[0].D;n=m.A.Cross(d);if(n.Dot(m.W[1].D)<0)n=-n;}
 }
 void DrawCaption(Graphics g){
  var flags=TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis|TextFormatFlags.SingleLine|TextFormatFlags.VerticalCenter;
  Color hue=OutputSide?Color.FromArgb(0,120,110):Color.FromArgb(15,106,172);
  g.FillRectangle(Brushes.White,0,0,Width,Header);
  using(var accent=new SolidBrush(hue))g.FillRectangle(accent,0,0,Width,3);
  string title=AccessibleName??(OutputSide?"이상화 후":"원본");
  using(var heading=new Font(Font.FontFamily,10.5f,FontStyle.Bold)){
   int tw=TextRenderer.MeasureText(title,heading).Width;
   TextRenderer.DrawText(g,title,heading,new Rectangle(8,3,tw+4,Header-3),hue,flags);
   if(!HasData||Width<=tw+42)return;
   string name=Label??"";
   int sep=name.IndexOf('·');
   if(sep>=0)name=name.Substring(sep+1).Trim();
   TextRenderer.DrawText(g,name,Font,new Rectangle(tw+20,3,Width-tw-26,Header-3),
    Color.FromArgb(75,99,118),flags|TextFormatFlags.Right);
  }
 }
 void DrawEmpty(Graphics g){
  DrawCaption(g);
  int x=Width/2,y=(int)CenterY;
  Color color=OutputSide?Color.FromArgb(72,152,145):Color.FromArgb(78,135,176);
  if(Height-Header>=134){
   // An empty original is a file target; the result is a separate waiting pane.
   int cy=y-30;
   using(var p=new Pen(color,1.7f)){
    p.LineJoin=LineJoin.Round;
    if(OutputSide){
     g.DrawPolygon(p,new[]{new Point(x,cy-19),new Point(x+22,cy-8),new Point(x,cy+3),new Point(x-22,cy-8)});
     g.DrawLines(p,new[]{new Point(x-22,cy),new Point(x,cy+11),new Point(x+22,cy)});
     g.DrawLines(p,new[]{new Point(x-22,cy+8),new Point(x,cy+19),new Point(x+22,cy+8)});
    }else{
     g.DrawPolygon(p,new[]{new Point(x-21,cy-15),new Point(x-6,cy-15),new Point(x,cy-9),new Point(x+21,cy-9),
                           new Point(x+21,cy+16),new Point(x-21,cy+16)});
     g.DrawLine(p,x-6,cy+3,x+6,cy+3);g.DrawLine(p,x,cy-3,x,cy+9);
    }
   }
   y+=18;
  }
  var flags=TextFormatFlags.VerticalCenter|TextFormatFlags.HorizontalCenter|TextFormatFlags.EndEllipsis|TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix;
  string message=string.IsNullOrWhiteSpace(Label)?(OutputSide?"결과 형상 없음":"원본 형상 없음"):Label;
  using(var title=new Font(Font.FontFamily,10,FontStyle.Bold))
   TextRenderer.DrawText(g,message,title,new Rectangle(12,y-23,Width-24,48),Color.FromArgb(62,85,106),flags);
 }

 public string Label="";public bool IsMesh;
 public SceneView(){
  DoubleBuffered=true;ResizeRedraw=true;BackColor=Color.FromArgb(246,249,252);Cursor=Cursors.Default;
  Navigation();
 }
 public void ResetView(){Eye.Reset();UpdateView();}
 // The plane splitter emits closed convex cells. Triangulate each planar
 // face for the depth buffer and retain its body id across every triangle.
 public void LoadSplit(Model model,List<Solid> bodies,string title){
  LoadScene(model,null,null,title);
  for(int i=0;i<bodies.Count;i++)foreach(var face in bodies[i].Faces){
   V normal=face.N;
   for(int j=2;j<face.P.Count;j++)
    polys.Add(new Tile{Group=i+1,Normal=normal,P=new[]{face.P[0],face.P[j-1],face.P[j]}});
  }
  if(HasData)pivot=V.Avg(polys.SelectMany(p=>p.P));
  split=true;Invalidate();
 }
 public void LoadScene(Model m,List<Solid> bodies,Mesh mesh,string label){
  screen=null;picked=null;review=split=false;marks.Clear();Label=label;polys.Clear();IsMesh=mesh!=null;
  Align(m);
  if(mesh!=null){
   int stride=Math.Max(1,(int)Math.Ceiling(mesh.Q.Count/35000.0));
   foreach(var q in mesh.Q)if(q.Id%stride==0||!q.Good)polys.Add(new Tile{P=q.N.Select(i=>mesh.Nodes[i-1]).ToArray(),Group=!q.Good?5:q.Region.StartsWith("R")?2:q.T<4?3:q.Region=="F2"?1:0});
   if(stride>1)Label+="   ·   일부 요소 표시";
  }else if(bodies!=null){
   int idx=0;foreach(var s in bodies){
    foreach(var f in s.Faces){
     int group=s.Name.StartsWith("R")||f.Name=="RIB"||f.Name=="WEB"?2:s.Name.StartsWith("F2")||s.Name=="B2"?1:0;
     if(f.Name.StartsWith("RAMP"))group=5;else if(f.Name.Contains("ASM_STEP"))group=4;else if(f.Name.Contains("LIGHT"))group=3;
     else if(f.Name=="END")group=6;else if(s.Name=="B3")group=2;
     polys.Add(new Tile{Group=group,P=f.P.ToArray()});
    }idx++;
   }
  }
  if(polys.Count>0)pivot=V.Avg(polys.SelectMany(p=>p.P));Invalidate();
 }
 public void ShowKept(Model model,List<Tuple<int,double,double,string>> ranges){
  if(model==null||ranges.Count==0)return;
  // Station distances use the same local axis as the split planes, including rotated rails.
  var intervals=ranges.GroupBy(t=>t.Item1).ToDictionary(g=>g.Key,g=>g.OrderBy(t=>t.Item2).ToArray());
  foreach(var tile in polys){
   Tuple<int,double,double,string>[] spans;
   if(tile.Group>1||!intervals.TryGetValue(tile.Group,out spans))continue;
   double first=tile.P.Min(p=>(p-model.O).Dot(model.A)),last=tile.P.Max(p=>(p-model.O).Dot(model.A));
   if(spans.Any(r=>Math.Min(last,r.Item3)-Math.Max(first,r.Item2)>G.E))tile.Group=4;
  }
  Invalidate();
 }
 protected override void OnPaint(PaintEventArgs e){
  base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
  int w=Width,h=Height;if(w<30||h<40)return;
  if(polys.Count==0){DrawEmpty(g);return;}
  using(var pen=new Pen(Color.FromArgb(222,232,237)))for(int x=w/2%24;x<w;x+=24)for(int y=h/2%24;y<h;y+=24)g.DrawLine(pen,x,y,x+.7f,y);
  double roll=Eye.roll,turn=Eye.turn,zoom=Eye.zoom,tilt=.40;
  double cr=Math.Cos(roll),sr=Math.Sin(roll),ct=Math.Cos(turn),st=Math.Sin(turn);
  V up=d*(-sr)+n*cr,toward=d*cr+n*sr,side=a*ct-toward*st,front=a*st+toward*ct;
  V xdir=side*Math.Cos(tilt)-up*Math.Sin(tilt),ydir=side*Math.Sin(tilt)+up*Math.Cos(tilt);
  double xmin=1e30,xmax=-1e30,ymin=1e30,ymax=-1e30;
  V origin=Peer!=null&&Peer.HasData&&OutputSide?Peer.pivot:pivot;
  // Use the same projection, union of extents and pixel scale on both sides.
  for(int k=0;k<(Peer==null?1:2);k++){
   // Split and input geometry use the pixel depth buffer, never painter sorting.
   bool sort=k==0&&!split&&!review;
   foreach(var tile in k==0?polys:Peer.polys){
    double z=0;
    foreach(var pt in tile.P){V q=pt-origin;
     double x=q.Dot(xdir),y=q.Dot(ydir);if(sort)z+=q.Dot(front);
     xmin=Math.Min(xmin,x);xmax=Math.Max(xmax,x);ymin=Math.Min(ymin,y);ymax=Math.Max(ymax,y);
    }
    if(sort)tile.Z=z/tile.P.Length;
   }
  }
  // Keep the same title and legend allowance on both sides, including split solids.
  double scale=zoom*Math.Min((w-30)/Math.Max(.001,xmax-xmin),(h-Header-68)/Math.Max(.001,ymax-ymin));if(scale<=0)return;
  double cx=w*.5+Eye.dx,cy=CenterY+Eye.dy;
  Func<V,PointF> px=q=>new PointF((float)(cx+((q-origin).Dot(xdir)-(xmax+xmin)/2)*scale),(float)(cy-((q-origin).Dot(ydir)-(ymax+ymin)/2)*scale));
  screen=px;cameraNormal=front;
  if(split){Surface(g,px,front,(front+a*.48+n*.72).Unit);DrawCaption(g);return;}
  if(review){PaintReview(g,px,front,h);return;}
  Color[] palette={Color.FromArgb(84,177,177),Color.FromArgb(104,151,196),Color.FromArgb(245,171,72),Color.FromArgb(168,211,206),Color.FromArgb(152,101,195),Color.FromArgb(222,78,66),Color.FromArgb(47,99,121)};
  Brush[] brushes=palette.Select(c=>new SolidBrush(c)).ToArray();
  using(var pen=new Pen(Color.FromArgb(180,21,59,80),IsMesh?.82f:1.15f)){
   foreach(var t in polys.OrderBy(i=>i.Z)){
    var loop=Array.ConvertAll(t.P,q=>px(q));g.FillPolygon(t==picked?Brushes.Orange:brushes[t.Group],loop);g.DrawPolygon(pen,loop);
   }
  }
  DrawCaption(g);
  string[] legends=IsMesh&&polys.Any(p=>p.Group==3)?new[]{"","","","QUAD4"}:IsMesh?new[]{"F1","F2","보강재","t < 4 mm","","품질 미달"}:new[]{"F1","F2","보강재","경량화","보존","경사"};
  int left=12;
  for(int i=0;i<legends.Length;i++)if(legends[i]!=""&&polys.Any(p=>p.Group==i)){
   if(left+TextRenderer.MeasureText(legends[i],Font).Width+16>w)break;
   g.FillRectangle(brushes[i],left,h-25,10,10);TextRenderer.DrawText(g,legends[i],Font,new Point(left+14,h-31),Color.FromArgb(43,73,94));
   left+=TextRenderer.MeasureText(legends[i],Font).Width+21;
  }
  foreach(var b in brushes)b.Dispose();
 }
}
}
