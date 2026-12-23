using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace PanelCore
{
// Build immutable display surfaces on the worker thread. Keep coordinates
// in work-part ABS millimetres until both objects share the same projection.
internal sealed class SweepSurface
{
    internal struct Face
    {
        internal int A, B, C, D, Edges, Tint;
        // Bits 0..3 represent AB, BC, CD, DA. Never outline a triangle
        // diagonal or a tessellation edge on the CAD silhouette.
        internal Face(int a, int b, int c, int d, int edges = 15, int tint=0)
        {
            A = a; B = b; C = c; D = d; Edges = edges; Tint=tint;
        }
    }
    internal readonly P[] Vertices;
    internal readonly Face[] Faces;
    internal readonly Frame Plane;
    internal readonly P Centre;
    internal readonly double Radius;
    public readonly int HexCount, NodeCount;
    public readonly string Caption;

    static P Checked(P p)
    {
        if (!(Math.Abs(p.x) <= 1e8 && Math.Abs(p.y) <= 1e8 && Math.Abs(p.z) <= 1e8))
            throw new InvalidDataException("메시 표시 좌표 오류");
        return p;
    }
    internal SweepSurface(P[] pts, Face[] faces, Frame frame, int cells, int nodes, string caption)
    {
        if (pts.Length == 0 || faces.Length == 0) throw new InvalidDataException("표시할 외곽면이 없습니다.");
        Vertices = pts;
        Faces = faces;
        NodeCount = nodes;
        HexCount = cells;
        Caption = caption;
        P low = Checked(pts[0]), high = low;
        foreach (var v in pts)
        {
            P p = Checked(v);
            low = new P(Math.Min(low.x,p.x),Math.Min(low.y,p.y),Math.Min(low.z,p.z));
            high = new P(Math.Max(high.x,p.x),Math.Max(high.y,p.y),Math.Max(high.z,p.z));
        }
        Plane = frame ?? DisplayAxes(pts,faces);
        Centre = (low + high) * .5;
        double squared = 0;
        foreach (var p in pts)
        {
            P d = p - Centre;
            squared = Math.Max(squared,d.Dot(d));
        }
        Radius = Math.Max(1e-6, Math.Sqrt(squared));
    }

    // A review STL and native NX elements use ABS coordinates only. Estimate
    // the broad side from the area-weighted normal tensor, so opposing skins
    // reinforce each other even if the triangle winding is inconsistent.
    // This is a display basis only. It never changes nodes or sweep targets.
    static Frame DisplayAxes(P[] pts,Face[] faces)
    {
        P x=new P(), y=new P(), z=new P();
        foreach (Face face in faces)
        {
            P area=(pts[face.C]-pts[face.A]).Cross(pts[face.D]-pts[face.B]);
            double len=area.Len;
            if (len<=1e-10) continue;
            x=x+area*(area.x/len);
            y=y+area*(area.y/len);
            z=z+area*(area.z/len);
        }
        P n=x.x>y.y && x.x>z.z ? x : y.y>z.z ? y : z;
        if (n.Len<=1e-10) return new Frame();
        for (int i=0;i<14;i++)
        {
            n=n.Unit;
            n=x*n.x+y*n.y+z*n.z;
        }
        n=n.Unit.Canon;
        P basis=Math.Abs(n.x)<.85 ? new P(1,0) : new P(0,1);
        P v=n.Cross(basis).Unit;
        return new Frame { x=v.Cross(n), y=v, z=n };
    }

    public static SweepSurface FromReview(float[] triangles)
    {
        if (triangles == null || triangles.Length == 0 || triangles.Length % 9 != 0)
            throw new InvalidDataException("I_PRT의 표시 형상이 없습니다.");
        var pts = new P[triangles.Length / 3];
        var faces = new Face[triangles.Length / 9];
        for (int i = 0; i < pts.Length; i++)
            pts[i] = new P(triangles[3*i], triangles[3*i+1], triangles[3*i+2]);
        for (int i = 0; i < faces.Length; i++)
            faces[i] = new Face(3*i,3*i+1,3*i+2,3*i+2,0);
        return new SweepSurface(pts,faces,null,0,0,"I_PRT");
    }

    // Render the verified split profile independently of the FE seeds.
    // Even/odd scan strips fill non-convex caps and leave all openings clear.
    struct Span
    {
        internal P A, B;
        internal double Low, High;
        internal P At(double y) { return A + (B - A) * ((y-Low)/(High-Low)); }
    }
    static void AddPatch(List<P> pts,List<Face> faces,P a,P b,P c,P d,int edges)
    {
        int i = pts.Count;
        // The first and last scan strips often close to triangles. In that
        // case a former quad diagonal is now a real edge of the profile.
        if ((a-b).Len<1e-8)
        {
            pts.Add(b); pts.Add(c); pts.Add(d);
            faces.Add(new Face(i,i+1,i+2,i+2,edges>>1));
        }
        else if ((c-d).Len<1e-8)
        {
            pts.Add(a); pts.Add(b); pts.Add(c);
            faces.Add(new Face(i,i+1,i+2,i+2,(edges&3)|((edges&8)>>1)));
        }
        else
        {
            pts.Add(a); pts.Add(b); pts.Add(c); pts.Add(d);
            faces.Add(new Face(i,i+1,i+2,i+3,edges));
        }
    }
    public static SweepSurface FromDesign(Design model)
    {
        var f = model.f;
        f.Validate();
        var pts = new List<P>();
        var faces = new List<Face>();
        foreach (var zone in model.zones)
        {
            var heights = new SortedSet<double>();
            var sides = new List<Span>();
            foreach (var ring in zone)
            {
                for (int i = 0; i < ring.Count; ++i)
                {
                    P a = ring[i], b = ring.At(i+1);
                    AddPatch(pts,faces,f.World(a,0),f.World(b,0),f.World(b,f.h),f.World(a,f.h),15);
                    // Use oblique scan lines to keep horizontal and vertical
                    // partition seams visible even in a straight top view.
                    double y0 = a.y + .172645*a.x, y1 = b.y + .172645*b.x;
                    heights.Add(y0);
                    if (y0 < y1) sides.Add(new Span { A=a,B=b,Low=y0,High=y1 });
                    if (y1 < y0) sides.Add(new Span { A=b,B=a,Low=y1,High=y0 });
                }
            }
            var sorted = heights.ToArray();
            sides.Sort((a,b)=>a.Low.CompareTo(b.Low));
            var active = new List<Span>();
            int at = 0;
            for (int i = 1; i < sorted.Length; ++i)
            {
                double y0 = sorted[i-1], y1 = sorted[i], mid = .5*(y0+y1);
                while (at < sides.Count && sides[at].Low <= y0) active.Add(sides[at++]);
                active.RemoveAll(e=>e.High<=y0);
                if (y1-y0<1e-9) continue;
                active.Sort((a,b)=>a.At(mid).x.CompareTo(b.At(mid).x));
                if (active.Count%2!=0) throw new InvalidDataException("닫히지 않은 I_PRT 경계입니다.");
                for (int j = 0; j < active.Count; j+=2)
                {
                    var l = active[j]; var r = active[j+1];
                    for (int layer = 0; layer <= 1; ++layer)
                    {
                        double h = layer*f.h;
                        AddPatch(pts,faces,f.World(l.At(y0),h),f.World(r.At(y0),h),
                            f.World(r.At(y1),h),f.World(l.At(y1),h),10);
                    }
                }
            }
        }
        return new SweepSurface(pts.ToArray(),faces.ToArray(),f,0,0,
            "I_PRT  ·  " + model.zones.Count.ToString("N0") + "개 영역");
    }

    // Only two cap grids and the exposed side strips are needed. Never
    // allocate the possibly much larger interior volume just for a preview.
    public static SweepSurface FromNet(Net mesh)
    {
        int n = mesh.N, layers = mesh.L;
        var pts = new List<P>(2*n);
        var faces = new List<Face>(2*mesh.quads.Count);
        var sides = new HashSet<long>();
        for (int i = 0; i < n; ++i) pts.Add(mesh.Position(mesh.Node(i,0)));
        for (int i = 0; i < n; ++i) pts.Add(mesh.Position(mesh.Node(i,layers)));
        foreach (int[] q in mesh.quads)
        {
            faces.Add(new Face(q[0],q[1],q[2],q[3]));
            faces.Add(new Face(q[0]+n,q[1]+n,q[2]+n,q[3]+n));
            for (int i = 0; i < 4; i++)
            {
                int a=q[i], b=q[(i+1)%4];
                long key=((long)Math.Min(a,b)<<32) | (uint)Math.Max(a,b);
                if (!sides.Add(key)) sides.Remove(key);
            }
        }
        foreach (long key in sides)
        {
            int a=(int)(key>>32), b=(int)key;
            P x = pts[a], y = pts[b];
            for (int layer=1; layer<=layers; layer++)
            {
                P u=mesh.Position(mesh.Node(a,layer)), v=mesh.Position(mesh.Node(b,layer));
                AddPatch(pts,faces,x,y,v,u,15);
                x=u; y=v;
            }
        }
        return Solid(pts.ToArray(),faces.ToArray(),mesh.g.f,mesh.quads.Count*layers,n*(layers+1));
    }

    struct FaceKey : IEquatable<FaceKey>
    {
        readonly int a,b,c,d;
        static void Order(ref int lo, ref int hi)
        {
            if (lo > hi) { int tmp = lo; lo = hi; hi = tmp; }
        }
        public FaceKey(int i,int j,int k,int l)
        {
            Order(ref i,ref j); Order(ref k,ref l); Order(ref i,ref k); Order(ref j,ref l); Order(ref j,ref k);
            a=i; b=j; c=k; d=l;
        }
        public bool Equals(FaceKey other)
        {
            return a==other.a && b==other.b && c==other.c && d==other.d;
        }
        public override bool Equals(object other) { return other is FaceKey && Equals((FaceKey)other); }
        public override int GetHashCode() { unchecked { return ((a*397+b)*397+c)*397+d; } }
    }

    // Commuting corner order must not leave internal walls visible. Stream
    // cells rather than retaining a second copy of NX's whole volume mesh.
    sealed class Skin
    {
        readonly Dictionary<FaceKey,Face> shell = new Dictionary<FaceKey,Face>();
        void Side(int a,int b,int c,int d)
        {
            var key = new FaceKey(a,b,c,d);
            if (!shell.Remove(key)) shell.Add(key,new Face(a,b,c,d));
        }
        internal void Add(int[] q,int n)
        {
            if (q==null || q.Length!=8) throw new InvalidDataException("HEXA8 요소 연결 오류");
            for (int i=0; i<8; ++i)
            {
                if (q[i]<0 || q[i]>=n) throw new InvalidDataException("HEXA8 절점 번호 범위 오류");
                for (int j=0; j<i; ++j)
                    if (q[i]==q[j]) throw new InvalidDataException("HEXA8 요소 내부에 중복 절점이 있습니다.");
            }
            Side(q[0],q[1],q[2],q[3]); Side(q[4],q[5],q[6],q[7]);
            for (int i=0; i<4; i++)
            {
                int next = (i+1)%4;
                Side(q[i],q[next],q[next+4],q[i+4]);
            }
        }
        internal Face[] Result() { return shell.Values.ToArray(); }
    }

    static SweepSurface Solid(P[] pts,Face[] faces,Frame f,int cells,int nodes)
    {
        return new SweepSurface(pts,faces,f,cells,nodes,"HEXA8  ·  "+cells.ToString("N0")+"개");
    }
    public static SweepSurface FromCells(P[] worldPoints, int[][] zeroBasedHex8)
    {
        var skin = new Skin();
        foreach (var q in zeroBasedHex8) skin.Add(q,worldPoints.Length);
        return Solid((P[])worldPoints.Clone(),skin.Result(),null,zeroBasedHex8.Length,worldPoints.Length);
    }
    static string[] ReadFields(StreamReader file, int index, int columns)
    {
        string text=file.ReadLine();
        string[] values=text==null ? null : text.Split(',');
        int id;
        if (values==null || values.Length!=columns ||
            !int.TryParse(values[0],NumberStyles.Integer,CultureInfo.InvariantCulture,out id) || id!=index+1)
            throw new InvalidDataException("NX 메시 표시 데이터의 행 또는 순번 오류 · "+(index+1));
        return values;
    }
    public static SweepSurface FromNative(string folder,int nodes,int hexes)
    {
        string nodePath=Path.Combine(folder,"nodes.csv"), corePath=Path.Combine(folder,"core.csv");
        if (nodes<8 || hexes<1 || new FileInfo(nodePath).Length < 7L*nodes ||
            new FileInfo(corePath).Length < 17L*hexes)
            throw new InvalidDataException("NX 메시 절점 또는 요소 개수가 맞지 않습니다.");
        var pts = new P[nodes];
        using (var input = File.OpenText(nodePath))
        {
            var ci = CultureInfo.InvariantCulture;
            for (int i=0; i<nodes; i++)
            {
                string[] row = ReadFields(input,i,4);
                pts[i]=Checked(new P(double.Parse(row[1],NumberStyles.Float,ci),
                                     double.Parse(row[2],NumberStyles.Float,ci),
                                     double.Parse(row[3],NumberStyles.Float,ci)));
            }
            if (input.ReadLine()!=null) throw new InvalidDataException("NX 메시 절점 개수 초과");
        }
        var skin = new Skin();
        using (var input = File.OpenText(corePath))
        {
            int[] q = new int[8];
            for (int i=0; i<hexes; i++)
            {
                var row=ReadFields(input,i,9);
                for (int j=0; j<8; ++j) q[j]=int.Parse(row[j+1],CultureInfo.InvariantCulture)-1;
                skin.Add(q,nodes);
            }
            if (input.ReadLine()!=null) throw new InvalidDataException("NX 메시 요소 개수 초과");
        }
        return Solid(pts,skin.Result(),null,hexes,nodes);
    }
}

// Orthographic depth buffer. Rasterize only the four true element edges,
// with the same barycentric tests as the filled triangles. This hides the
// opposite skin and the far walls of a cutout during rotation and zoom.
internal sealed class SweepRaster
{
    internal const int Background = 0xf5f8fc;
    const float Empty = -1e30f;
    int width, height, samples;
    int[] colours, pixels;
    float[] depth;
    P[] projected;
    bool mesh;
    int tint;
    static int Shade(int red,int green,int blue,double level)
    {
        return ((int)(red*level)<<16) | ((int)(green*level)<<8) | (int)(blue*level);
    }
    void Triangle(P a,P b,P c,bool ab,bool bc,bool ca)
    {
        double ux=b.x-a.x, uy=b.y-a.y, uz=b.z-a.z, vx=c.x-a.x, vy=c.y-a.y, vz=c.z-a.z;
        double nx=uy*vz-uz*vy, ny=uz*vx-ux*vz, nz=ux*vy-uy*vx;
        if (Math.Abs(nz)<1e-9) return;
        int x0=(int)Math.Max(0,Math.Min(width,Math.Ceiling(Math.Min(a.x,Math.Min(b.x,c.x))))),
            y0=(int)Math.Max(0,Math.Min(height,Math.Ceiling(Math.Min(a.y,Math.Min(b.y,c.y))))),
            x1=(int)Math.Max(-1,Math.Min(width-1,Math.Floor(Math.Max(a.x,Math.Max(b.x,c.x))))),
            y1=(int)Math.Max(-1,Math.Min(height-1,Math.Floor(Math.Max(a.y,Math.Max(b.y,c.y)))));
        if (x0>x1 || y0>y1) return;
        double k=(nz<0?-1:1)/Math.Sqrt(nx*nx+ny*ny+nz*nz);
        double light=.51+.29*nz*k+.28*Math.Max(0,(-nx*.25-ny*.58+nz*.77)*k);
        int fill=tint==1 ? Shade(66,189,168,light) :
                 tint==2 ? Shade(238,162,74,light) :
                 tint==3 ? Shade(112,161,220,light) :
                 tint==4 ? Shade(159,180,207,light) :
                 mesh ? Shade(81,192,181,light) : Shade(151,186,219,light);
        // Retain each layer hue even when the grid spacing becomes smaller
        // than a pixel at the minimum window size.
        int wire=tint==1 ? 0x135952 : tint==2 ? 0x804319 : tint==3 ? 0x203f68 :
                 mesh ? 0x19475b : 0x3b607f;
        double factor=(mesh ? .44 : .57)*samples/Math.Abs(nz);
        double sideAB=ab ? Math.Sqrt(ux*ux+uy*uy)*factor : -1;
        double sideCA=ca ? Math.Sqrt(vx*vx+vy*vy)*factor : -1;
        double sideBC=bc ? Math.Sqrt((vx-ux)*(vx-ux)+(vy-uy)*(vy-uy))*factor : -1;
        double dp=vy/nz, dq=-uy/nz;
        for (int y=y0; y<=y1; ++y)
        {
            double p=(vy*(x0-a.x)-vx*(y-a.y))/nz, q=(ux*(y-a.y)-uy*(x0-a.x))/nz;
            int index=y*width+x0;
            for (int x=x0; x<=x1; ++x,++index,p+=dp,q+=dq)
            {
                double r=1-p-q;
                if (p< -1e-8 || q< -1e-8 || r< -1e-8) continue;
                float z=(float)(a.z+uz*p+vz*q);
                if (!(z>depth[index])) continue;
                depth[index]=z;
                colours[index]=q<=sideAB || p<=sideCA || r<=sideBC ? wire : fill;
            }
        }
    }
    int Pixel(int index)
    {
        float d=depth[index];
        if (d==Empty) return Background;
        if (index>=width && index<width*(height-1) && index%width>0 && index%width<width-1)
        {
            // Only silhouette discontinuities; an oblique flat panel may
            // have a steep but constant depth gradient across adjacent pixels.
            if (d-depth[index-1]>3 && depth[index+1]-d<1 ||
                d-depth[index+1]>3 && depth[index-1]-d<1 ||
                d-depth[index-width]>3 && depth[index+width]-d<1 ||
                d-depth[index+width]>3 && depth[index-width]-d<1)
                return 0x254761;
        }
        return colours[index];
    }
    internal int[] Render(SweepSurface model, Frame frame, P centre, Camera37 camera, int w, int h,
                          bool grid, bool showBoundaries)
    {
        mesh=grid;
        samples=camera.Moving || (long)w*h>950000 ? 1 : 2;
        width=w*samples; height=h*samples;
        int count=checked(width*height);
        if (depth==null || depth.Length<count)
        {
            depth=new float[count]; colours=new int[count];
        }
        if (pixels==null || pixels.Length<w*h) pixels=new int[w*h];
        for (int i=0;i<count;i++) depth[i]=Empty;
        if (projected==null || projected.Length<model.Vertices.Length)
            projected=new P[model.Vertices.Length];
        double co=Math.Cos(camera.Yaw), si=Math.Sin(camera.Yaw);
        double se=Math.Sin(camera.Elevation), ce=Math.Cos(camera.Elevation);
        double scale=.456*Math.Min(w,h)*samples*camera.Zoom/camera.Radius;
        double ox=width*.5+samples*camera.OffsetX, oy=height*.5+samples*camera.OffsetY;
        P baseY=frame.x*si-frame.y*co;
        P right=(frame.x*co+frame.y*si)*scale, down=(baseY*se-frame.z*ce)*scale,
          normal=(baseY*ce+frame.z*se)*scale;
        for (int i=0;i<model.Vertices.Length;i++)
        {
            P p=model.Vertices[i]-centre;
            projected[i]=new P(ox+right.Dot(p),oy+down.Dot(p),normal.Dot(p));
        }
        foreach (var face in model.Faces)
        {
            P a=projected[face.A], b=projected[face.B], c=projected[face.C], d=projected[face.D];
            tint=face.Tint;
            int mask=showBoundaries ? face.Edges : 0;
            Triangle(a,b,c,(mask&1)!=0,(mask&2)!=0,face.C==face.D && (mask&4)!=0);
            if (face.C!=face.D) Triangle(a,c,d,false,(mask&4)!=0,(mask&8)!=0);
        }
        for (int y=0;y<h;y++)
            for (int x=0;x<w;x++)
            {
                int j=samples*(y*width+x);
                int a=Pixel(j);
                if (samples==2)
                {
                    int b=Pixel(j+1), c=Pixel(j+width), d=Pixel(j+width+1);
                    a=((((a&0xff00ff)+(b&0xff00ff)+(c&0xff00ff)+(d&0xff00ff))>>2)&0xff00ff) |
                        ((((a&0xff00)+(b&0xff00)+(c&0xff00)+(d&0xff00))>>2)&0xff00);
                }
                pixels[y*w+x]=a|unchecked((int)0xff000000);
            }
        return pixels;
    }
}

internal sealed class SweepView : UserControl
{
    readonly SweepRaster renderer=new SweepRaster();
    readonly Camera37 camera=new Camera37();
    readonly Font heading=Home.Ft(10,true), small=Home.Ft(9);
    SweepSurface geometry,elements;
    string geoCaption,meshCaption,geoHint,meshHint;
    Point anchor;
    MouseButtons drag;
    Frame frame = new Frame();
    internal string SingleTitle;
    internal double InitialElevation=1.04;
    bool Single {get{return SingleTitle!=null;}}
    internal void SingleModel(string title,SweepSurface surface,string detail,double elevation)
    {
        SingleTitle=title;
        InitialElevation=elevation;
        geometry=null;elements=null;
        if(surface==null)ClearMesh(detail);
        else SetElements(surface,detail);
    }
    public SweepView()
    {
        DoubleBuffered=ResizeRedraw=true;
        BackColor=Color.FromArgb(255,245,248,252);
        Cursor=Cursors.Hand;
        TabStop=true;
        Clear();
    }
    public void Clear(string hint=null)
    {
        SetGeometry(null);
        geoHint=hint;
    }
    public void ClearMesh(string hint=null)
    {
        elements=null;
        meshCaption=null;
        meshHint=hint;
        Invalidate();
    }
    public void SetDesign(Design model) { SetGeometry(SweepSurface.FromDesign(model)); }
    public void SetMesh(Net model) { SetElements(SweepSurface.FromNet(model)); }
    public void SetMesh(P[] worldPoints,int[][] zeroBasedHex8)
    {
        SetElements(SweepSurface.FromCells(worldPoints,zeroBasedHex8));
    }
    public void SetGeometry(SweepSurface model,string caption=null)
    {
        geometry=model; geoCaption=caption; geoHint=null;
        ClearMesh();
        Fit();
    }
    public void SetElements(SweepSurface model,string caption=null)
    {
        bool first = geometry==null && elements==null;
        elements=model; meshCaption=caption; meshHint=null;
        if (first) Fit();
        else Invalidate();
    }
    public void Fit()
    {
        SweepSurface main=geometry??elements;
        frame=main!=null && main.Plane!=null ? main.Plane : new Frame();
        camera.Radius=main==null ? 1 : main.Radius;
        camera.Elevation=InitialElevation; camera.Yaw=.36;
        camera.Zoom=1; camera.OffsetX=camera.OffsetY=0;
        Invalidate();
    }
    protected override void Dispose(bool disposing)
    {
        if (disposing) { heading.Dispose(); small.Dispose(); }
        base.Dispose(disposing);
    }
    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        if (e.Button==MouseButtons.None) return;
        Focus();
        Capture=true;
        drag=e.Button;
        anchor=e.Location;
        camera.Moving=true;
    }
    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        base.OnMouseCaptureChanged(e);
        if (!Capture) { drag=MouseButtons.None; camera.Moving=false; Invalidate(); }
    }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        base.OnMouseUp(e);
        Capture=false;
    }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (drag==MouseButtons.None) return;
        int dx=e.X-anchor.X,dy=e.Y-anchor.Y;
        anchor=e.Location;
        if (drag==MouseButtons.Left)
        {
            camera.Yaw+=dx*.009;
            camera.Elevation+=dy*.009;
        }
        else
        {
            camera.OffsetX+=dx;
            camera.OffsetY+=dy;
        }
        Invalidate();
    }
    protected override void OnMouseWheel(MouseEventArgs e)
    {
        base.OnMouseWheel(e);
        double ratio=Math.Min(120,Math.Max(.08,camera.Zoom*Math.Pow(1.18,e.Delta/120.0)))/camera.Zoom;
        double cx=Width*(Single ? .5 : e.X<Width/2 ? .25 : .75), cy=(Height+Header-Footer)*.5;
        camera.OffsetX+=(e.X-cx-camera.OffsetX)*(1-ratio);
        camera.OffsetY+=(e.Y-cy-camera.OffsetY)*(1-ratio);
        camera.Zoom*=ratio;
        Invalidate();
    }
    protected override void OnDoubleClick(EventArgs e)
    {
        base.OnDoubleClick(e);
        Fit();
    }
    int Header {get{return Single?31:42;}}
    int Footer {get{return Single?26:32;}}
    static readonly TextFormatFlags Flags=TextFormatFlags.NoPrefix|TextFormatFlags.VerticalCenter|
        TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis;
    void Pane(Graphics g,Rectangle area,bool mesh)
    {
        SweepSurface model=mesh ? elements : geometry??elements;
        string label=Single ? SingleTitle : mesh ? "3D 메시" : "이상화 후";
        string info=mesh ? meshCaption : geometry==null && elements!=null ? "메시 외곽" : geoCaption;
        var tone=mesh ? Home.Teal : Home.Blue;
        int x=area.X, width=area.Width;
        g.FillRectangle(Brushes.White,x,0,width,Header);
        TextRenderer.DrawText(g,label,heading,new Rectangle(x+12,0,91,Header),tone,Flags);
        if (model!=null)
        {
            TextRenderer.DrawText(g,info??model.Caption,small,new Rectangle(x+102,0,width-114,Header),
                                  Home.Muted,Flags|TextFormatFlags.Right);
            int[] pixels=renderer.Render(model,frame,(geometry??elements).Centre,camera,width,area.Height,
                                         mesh,mesh || geometry!=null && model.HexCount==0);
            using (var image=new Bitmap(width,area.Height,PixelFormat.Format32bppRgb))
            {
                var data=image.LockBits(new Rectangle(0,0,width,area.Height),ImageLockMode.WriteOnly,image.PixelFormat);
                try { Marshal.Copy(pixels,0,data.Scan0,width*area.Height); }
                finally { image.UnlockBits(data); }
                g.DrawImageUnscaled(image,area.Location);
            }
        }
        else
        {
            string message=mesh ? meshHint??"메시 크기를 선택하세요." : geoHint??"I_PRT를 선택하세요.";
            TextRenderer.DrawText(g,message,small,new Rectangle(x+8,area.Top,width-16,area.Height),Home.Muted,
                                  TextFormatFlags.NoPrefix|TextFormatFlags.HorizontalCenter|
                                  TextFormatFlags.VerticalCenter|TextFormatFlags.WordBreak|TextFormatFlags.EndEllipsis);
        }
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        int width=(Width-1)/2, height=Height-Header-Footer;
        if ((Single ? Width<165 : width<125) || height<18) return;
        var g=e.Graphics;
        if(Single)Pane(g,new Rectangle(0,Header,Width,height),true);
        else
        {
            Pane(g,new Rectangle(0,Header,width,height),false);
            Pane(g,new Rectangle(Width-width,Header,width,height),true);
        }
        using (var pen=new Pen(Home.Line))
        {
            if(!Single)g.DrawLine(pen,width,0,width,Height-Footer);
            g.DrawLine(pen,0,Header,Width,Header);
            g.DrawLine(pen,0,Height-Footer,Width,Height-Footer);
        }
        var footer=new Rectangle(8,Height-Footer,Width-16,Footer);
        TextRenderer.DrawText(g,Single ? "드래그 회전   ·   휠 확대   ·   더블 클릭 맞춤" : "회전  드래그     ·     이동  오른쪽 드래그     ·     확대·축소  휠     ·     맞춤  더블 클릭",
                              small,footer,Home.Muted,Flags|TextFormatFlags.HorizontalCenter);
    }
}
}
