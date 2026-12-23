using System;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;
using System.Drawing.Drawing2D;
namespace Longeron {
partial class SceneView {
 MouseButtons held;
 Point start,down;
 bool chord;
 Tile picked;
 Func<V,PointF> screen;
 V cameraNormal;
 void ZoomAt(Point p,double ratio){
  double z=Math.Max(.05,Math.Min(160,Eye.zoom*ratio));
  Eye.dx+=(p.X-Width*.5-Eye.dx)*(1-z/Eye.zoom);
  Eye.dy+=(p.Y-CenterY-Eye.dy)*(1-z/Eye.zoom);
  Eye.zoom=z;UpdateView();
 }
 void SelectAt(Point p){
  picked=null;
  if(screen==null||p.Y<Header){Invalidate();return;}
  double nearest=double.NegativeInfinity;
  foreach(var t in polys){
   var u=t.P[0];var a=screen(u);
   for(int i=2;i<t.P.Length;i++){
    var v=t.P[i-1];var w=t.P[i];var b=screen(v);var c=screen(w);
    double det=(b.X-a.X)*(c.Y-a.Y)-(b.Y-a.Y)*(c.X-a.X);
    if(Math.Abs(det)<1e-6)continue;
    double x=((p.X-a.X)*(c.Y-a.Y)-(p.Y-a.Y)*(c.X-a.X))/det;
    double y=((p.Y-a.Y)*(b.X-a.X)-(p.X-a.X)*(b.Y-a.Y))/det;
    if(x<0||y<0||x+y>1)continue;
    double z=(u+(v-u)*x+(w-u)*y).Dot(cameraNormal);
    if(z>nearest){nearest=z;picked=t;}
   }
  }
  Invalidate();
 }
 void Navigation(){
  var menu=new ContextMenuStrip();
  menu.Items.Add("화면 맞춤    F",null,(s,e)=>ResetView());
  menu.Items.Add("선택 해제    Esc",null,(s,e)=>{picked=null;Invalidate();});
  menu.Items.Add("확대",null,(s,e)=>ZoomAt(new Point(Width/2,(int)CenterY),1.35));
  menu.Items.Add("축소",null,(s,e)=>ZoomAt(new Point(Width/2,(int)CenterY),1/1.35));
  Disposed+=(s,e)=>menu.Dispose();
  KeyDown+=(s,e)=>{if(e.KeyCode==Keys.F)ResetView();if(e.KeyCode==Keys.Escape){picked=null;Invalidate();}};
  MouseDown+=(s,e)=>{
   Focus();
   if(held==MouseButtons.None){down=e.Location;chord=false;}else chord=true;
   held|=e.Button;start=e.Location;Capture=true;
  };
  MouseUp+=(s,e)=>{
   bool click=!chord&&held==e.Button&&Math.Abs(e.X-down.X)+Math.Abs(e.Y-down.Y)<5;
   held&=~e.Button;
   if(held==MouseButtons.None)Capture=false;
   if(click&&e.Button==MouseButtons.Right)menu.Show(this,e.Location);
   if(click&&e.Button==MouseButtons.Left)SelectAt(e.Location);
  };
  MouseCaptureChanged+=(s,e)=>{if(!Capture)held=MouseButtons.None;};
  MouseMove+=(s,e)=>{
   if((held&MouseButtons.Middle)==0)return;
   int x=e.X-start.X,y=e.Y-start.Y;start=e.Location;
   if((held&MouseButtons.Right)!=0){Eye.dx+=x;Eye.dy+=y;}
   else if((held&MouseButtons.Left)!=0){ZoomAt(down,Math.Exp(-.012*y));return;}
   else{Eye.turn+=x*.008;Eye.roll+=y*.012;}
   UpdateView();
  };
  MouseWheel+=(s,e)=>ZoomAt(e.Location,Math.Pow(1.14,-e.Delta/120.0));
  MouseDoubleClick+=(s,e)=>{if(e.Button==MouseButtons.Middle)ResetView();};
 }
}
}
