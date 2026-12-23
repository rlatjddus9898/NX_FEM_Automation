using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Drawing;
using System.Collections.Generic;
using System.Windows.Forms;
namespace Longeron {
// Read the immutable display assets written by NX ASSY 3.7. Display triangles
// never enter Solid.Read, Model.Detect or the solver mesh.
class ReviewScene {
 public string Title,MeshFile,Changes,Summary;
 public override string ToString(){return Title;}
 public static IEnumerable<ReviewScene> List(string index){
  foreach(var item in CompareBook.Final(index)){
   if(item.Before!=null)yield return item.Before;
   if(item.After!=null&&!item.Same)yield return item.After;
  }
 }
}
partial class SceneView {
 class Dot37 {public V P;public int ColorIndex;}
 List<Dot37> marks=new List<Dot37>();
 bool review,split;
 static double Number37(BinaryReader reader){
  double x=reader.ReadSingle();
  G.Require(Math.Abs(x)<=1e8,"3.7 비교 좌표 오류");return x;
 }
 static V Point37(BinaryReader reader){return new V(Number37(reader),Number37(reader),Number37(reader));}
 public void LoadReview(ReviewScene source){
  picked=null;screen=null;var faces=new List<Tile>();var points=new List<Dot37>();
  using(var r=new BinaryReader(File.OpenRead(source.MeshFile))){
   long length=r.BaseStream.Length;
   G.Require(length>0&&length<=150000*36&&length%36==0,"3.7 표시용 형상 길이 오류");
   while(r.BaseStream.Position<length){
    V p=Point37(r),q=Point37(r),t=Point37(r);
    V normal=(q-p).Cross(t-p);
    if(normal.Len<=1e-10)continue;
    faces.Add(new Tile{P=new[]{p,q,t},Normal=normal.Unit});
   }
  }
  G.Require(faces.Count>0,"표시할 삼각형이 없습니다.");
  bool limited=false;
  if(source.Changes!=null&&File.Exists(source.Changes)){
   using(var r=new BinaryReader(File.OpenRead(source.Changes))){
    long len=r.BaseStream.Length;
    G.Require(len%48==0&&len<=48000000,"3.7 위치 데이터 길이 오류");
    while(r.BaseStream.Position<len&&points.Count<5000){
     int k=r.ReadInt32(),result=r.ReadInt32();
     Number37(r);V pt=Point37(r);
     r.BaseStream.Seek(24,SeekOrigin.Current);
     points.Add(new Dot37{P=pt,ColorIndex=result>2?3:k==2?1:k==3?2:k==6||k==7?4:k==8?5:0});
    }
    limited=r.BaseStream.Position<len;
   }
  }

  review=true;split=false;IsMesh=false;polys=faces;marks=points;
  Label=source.Title+(limited?"   ·   처음 5,000개":"");
  a=new V(1,0,0);d=new V(0,1,0);n=new V(0,0,1);
  pivot=V.Avg(polys.SelectMany(t=>t.P));
  Invalidate();
 }
 // Per-pixel depth avoids painting the back of a hole over the front wall.
 int[] pixels;
 float[] depth;
 int[] owners;
 static readonly Color[] bodyColors={
  Color.FromArgb(63,192,174),Color.FromArgb(247,178,83),Color.FromArgb(110,158,229),
  Color.FromArgb(225,132,145),Color.FromArgb(130,194,117),Color.FromArgb(171,137,218),
  Color.FromArgb(77,184,217),Color.FromArgb(243,149,100),Color.FromArgb(102,157,175),
  Color.FromArgb(209,182,98),Color.FromArgb(110,131,209)
 };
 // Draw boundaries only between visible bodies. Depth-tested ownership
 // keeps internal split planes and display triangulation out of the seams.
 void BodyEdges(int w,int h){
  int edge=Color.FromArgb(22,55,75).ToArgb();
  for(int y=1;y<h-1;y++)for(int x=1;x<w-1;x++){
   int i=y*w+x,id=owners[i];
   if(id!=0&&(id!=owners[i+1]||id!=owners[i+w]||owners[i-1]==0||owners[i-w]==0))pixels[i]=edge;
  }
 }
 void Surface(Graphics g,Func<V,PointF> project,V direction,V light){
  int w=Width,h=Height;
  if(pixels==null||pixels.Length!=w*h){pixels=new int[w*h];depth=new float[w*h];}
  else Array.Clear(pixels,0,pixels.Length);
  if(split){
   if(owners==null||owners.Length!=w*h)owners=new int[w*h];
   else Array.Clear(owners,0,owners.Length);
  }
  for(int i=0;i<depth.Length;i++)depth[i]=float.NegativeInfinity;
  foreach(var face in polys){
   if(split&&direction.Dot(face.Normal)<=0)continue;
   V u=face.P[0],v=face.P[1],t=face.P[2];
   var p=project(u);var q=project(v);var r=project(t);
   int x0=Math.Max(0,(int)Math.Floor(Math.Min(p.X,Math.Min(q.X,r.X))));
   int x1=Math.Min(w-1,(int)Math.Ceiling(Math.Max(p.X,Math.Max(q.X,r.X))));
   int y0=Math.Max(0,(int)Math.Floor(Math.Min(p.Y,Math.Min(q.Y,r.Y))));
   int y1=Math.Min(h-1,(int)Math.Ceiling(Math.Max(p.Y,Math.Max(q.Y,r.Y))));
   if(x1<x0||y1<y0)continue;
   double bx=q.X-p.X,by=q.Y-p.Y,cx=r.X-p.X,cy=r.Y-p.Y,det=bx*cy-cx*by;
   if(Math.Abs(det)<1e-9)continue;
   double du=cy/det,dv=-by/det,z=(u-pivot).Dot(direction),zu=(v-u).Dot(direction),zv=(t-u).Dot(direction);
   double brightness=Math.Abs(light.Dot(face.Normal))*.75+Math.Abs(direction.Dot(face.Normal))*.25;
   int shade;
   if(split){
    var c=bodyColors[(face.Group-1)%bodyColors.Length];double f=.65+.35*brightness;
    shade=Color.FromArgb((int)(f*c.R),(int)(f*c.G),(int)(f*c.B)).ToArgb();
   }else{
    int level=Math.Min(26,(int)(brightness*27));
    shade=(OutputSide?Color.FromArgb(21+4*level,88+5*level,91+5*level):Color.FromArgb(49+5*level,83+5*level,112+5*level)).ToArgb();
   }
   if(face==picked)shade=Color.Orange.ToArgb();
   for(int y=y0;y<=y1;y++){
    double a0=((x0+.5-p.X)*cy-(y+.5-p.Y)*cx)/det;
    double b0=((y+.5-p.Y)*bx-(x0+.5-p.X)*by)/det;
    for(int x=x0;x<=x1;x++,a0+=du,b0+=dv){
     if(a0< -1e-6||b0< -1e-6||a0+b0>1.000001)continue;
     int idx=y*w+x;float here=(float)(z+a0*zu+b0*zv);
     if(here>depth[idx]){pixels[idx]=shade;depth[idx]=here;if(split)owners[idx]=face.Group;}
    }
   }
  }
  if(split)BodyEdges(w,h);
  var format=System.Drawing.Imaging.PixelFormat.Format32bppArgb;
  using(var bmp=new Bitmap(w,h,format)){
   var bits=bmp.LockBits(new Rectangle(0,0,w,h),System.Drawing.Imaging.ImageLockMode.WriteOnly,format);
   try{System.Runtime.InteropServices.Marshal.Copy(pixels,0,bits.Scan0,pixels.Length);}finally{bmp.UnlockBits(bits);}
   g.DrawImageUnscaled(bmp,0,0);
  }
 }
 void PaintReview(Graphics g,Func<V,PointF> project,V direction,int height){
  Color[] colors={Color.FromArgb(0,112,110),Color.FromArgb(226,133,30),Color.FromArgb(118,57,172),Color.FromArgb(204,47,45),Color.FromArgb(46,86,185),Color.FromArgb(164,77,18)};
  Brush[] pins=colors.Select(c=>new SolidBrush(c)).ToArray();
  try{
   Surface(g,project,direction,(direction+a*.48+n*.72).Unit);
   g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
   if(ShowMarks)foreach(var dot in marks){
    PointF p=project(dot.P);
    if(p.X<0||p.X>Width||p.Y<0||p.Y>Height)continue;
    g.FillEllipse(pins[dot.ColorIndex],p.X-4,p.Y-4,8,8);g.DrawEllipse(Pens.White,p.X-4,p.Y-4,8,8);
   }
   DrawCaption(g);
   var labels=new[]{"홀","블렌드","음각","실패","단차","모따기"};int left=10;
   if(ShowMarks)for(int i=0;i<5;i++)if(marks.Any(p=>p.ColorIndex==i)){
    g.FillEllipse(pins[i],left,height-25,10,10);
    TextRenderer.DrawText(g,labels[i],Font,new Point(left+14,height-31),Color.FromArgb(43,73,94));
    left+=TextRenderer.MeasureText(labels[i],Font).Width+19;
   }
  }finally{foreach(var brush in pins)brush.Dispose();}
 }
}
}
