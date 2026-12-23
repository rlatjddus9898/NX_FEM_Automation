// Test-only declarations for the CAD region of the NX C# journal. Each cut
// is performed by a separate Open CASCADE process, not by a Siemens kernel.
using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
using PanelCore;
using NXOpen;
using NXOpen.UF;

namespace NXOpen
{
    public enum Tag { Null = 0 }
    public enum FeatureSigns { Nullsign }
    public class NXException : Exception { public NXException(string message) : base(message) {} }
    public struct Point3d
    {
        public double X,Y,Z;
        public Point3d(double x,double y,double z) { X=x; Y=y; Z=z; }
        public Point3d(P v) : this(v.x,v.y,v.z) {}
    }
    public class PartSaveStatus : IDisposable { public int NumberUnsavedParts; public void Dispose(){} }
    public class Edge
    {
        public enum EdgeType { Linear, Circular }
        public Tag Tag;
        public P A, B, Center, Axis;
        public double Length;
        public EdgeType SolidEdgeType;
        public List<Face> Faces = new List<Face>();
        public double GetLength() { return Length; }
        public void GetVertices(out Point3d a, out Point3d b) { a=new Point3d(A); b=new Point3d(B); }
        public Face[] GetFaces() { return Faces.ToArray(); }
        public P At(double distance)
        {
            P x=A-Center, y=Axis.Cross(x);
            return Center+x*Math.Cos(distance/x.Len)+y*Math.Sin(distance/x.Len);
        }
    }
    public class Face
    {
        public enum FaceType { Planar, Other }
        public Tag Tag;
        public P Origin,Normal,Min,Max;
        public double Area;
        public FaceType SolidFaceType;
        public List<Edge> Edges = new List<Edge>();
        public Edge[] GetEdges() { return Edges.ToArray(); }
    }
    public class Body
    {
        public Tag Tag;
        public double Volume;
        public bool IsSolidBody=true, IsSheetBody;
        public string Name="panel";
        public List<Face> Faces = new List<Face>();
        public Face[] GetFaces() { return Faces.ToArray(); }
        public Edge[] GetEdges() { return Faces.SelectMany(f=>f.Edges).ToArray(); }
        public void Blank() {}
    }
    public class Line
    {
        public Tag Tag; public P A,B;
        public void Blank() {}
    }
    public class Part
    {
        public List<Body> Bodies = new List<Body>();
        public Features.FeatureCollection Features = new Features.FeatureCollection();
        public ScRuleFactory ScRuleFactory = new ScRuleFactory();
        public ScCollectorCollection ScCollectors = new ScCollectorCollection();
        public string FullPath;
        public int Copies;
        public PartSaveStatus SaveAs(string path)
        {
            if (++Copies != 1 || path != TestCAD.Target || path == FullPath)
                throw new Exception("Unexpected CAD SaveAs");
            File.Copy(FullPath, path, false);
            FullPath=path;
            return new PartSaveStatus();
        }
        public Part Curves { get { return this; } }
        public Part ComponentAssembly { get { return this; } }
        public Part RootComponent { get { return null; } }
        public Part[] GetChildren() { return new Part[0]; }
        public Line CreateLine(Point3d a, Point3d b)
        {
            TestCAD.CheckTarget();
            var line=new Line { Tag=TestCAD.NewTag(), A=new P(a.X,a.Y,a.Z), B=new P(b.X,b.Y,b.Z) };
            TestCAD.Lines[line.Tag]=line;
            return line;
        }
    }
    public abstract class SelectionIntentRule {}
    public class FaceDumbRule : SelectionIntentRule { internal Face[] Faces; }
    public class BodyDumbRule : SelectionIntentRule { internal Body[] Bodies; }
    public class ScRuleFactory
    {
        public FaceDumbRule CreateRuleFaceDumb(Face[] faces)
        { return new FaceDumbRule { Faces=(Face[])faces.Clone() }; }
        public BodyDumbRule CreateRuleBodyDumb(Body[] bodies, bool includeSheetBodies)
        { return new BodyDumbRule { Bodies=(Body[])bodies.Clone() }; }
    }
    public class ScCollector
    {
        internal SelectionIntentRule Rule;
        public void ReplaceRules(SelectionIntentRule[] rules,bool createRulesWoUpdate)
        {
            if (rules.Length!=1 || createRulesWoUpdate) throw new Exception("Expected one active selection rule");
            Rule=rules[0];
        }
    }
    public class ScCollectorCollection
    {
        public ScCollector CreateCollector() { return new ScCollector(); }
    }
    public class Session
    {
        public enum MarkVisibility { Invisible }
        public List<Body> SetUndoMark(MarkVisibility ignored,string name) { return new List<Body>(TestCAD.Part.Bodies); }
        public void UndoToMark(List<Body> mark,string name) { TestCAD.Part.Bodies=new List<Body>(mark); }
    }
}
namespace NXOpen.GeometricUtilities
{
    public class FaceSetData { public ScCollector FaceCollector = new ScCollector(); }
    public class FacePlaneToolBuilder { public FaceSetData ToolFaces = new FaceSetData(); }
    public class BooleanToolBuilder
    {
        public enum BooleanToolType { FaceOrPlane }
        public BooleanToolType ToolOption;
        public FacePlaneToolBuilder FacePlaneTool = new FacePlaneToolBuilder();
    }
}
namespace NXOpen.Features
{
    public class Feature {}
    public class SplitBody : Feature {}
    public class FeatureCollection
    {
        public SplitBodyBuilder CreateSplitBodyBuilderUsingCollector(SplitBody edit)
        {
            if (edit!=null) throw new Exception("Unexpected edit of existing split");
            return new SplitBodyBuilder();
        }
    }
    public class SplitBodyBuilder
    {
        public GeometricUtilities.BooleanToolBuilder BooleanTool = new GeometricUtilities.BooleanToolBuilder();
        public ScCollector TargetBodyCollector;
        bool disposed;
        public Feature CommitFeature()
        {
            TestCAD.CheckTarget();
            if (disposed || BooleanTool.ToolOption!=GeometricUtilities.BooleanToolBuilder.BooleanToolType.FaceOrPlane)
                throw new Exception("Invalid split builder or tool mode");
            var tool=BooleanTool.FacePlaneTool.ToolFaces.FaceCollector.Rule as FaceDumbRule;
            var selection=TargetBodyCollector.Rule as BodyDumbRule;
            if (tool==null || tool.Faces.Length!=1 || selection==null)
                throw new Exception("Expected a single live tool face and one body selection rule");
            var face=tool.Faces[0];
            var live=TestCAD.Part.Bodies.Where(b=>b.IsSolidBody).ToList();
            if (!live.Any(b=>b.Faces.Contains(face)))
                throw new Exception("Retired target face " + face.Tag);
            // Verify the exact current references, not just the number of
            // bodies or the previous split's tags. The UF shim below also
            // checks that no tag occurs twice.
            if (selection.Bodies.Length!=live.Count || !live.All(b=>Array.IndexOf(selection.Bodies,b)>=0))
                throw new Exception("Face split did not select all current solids");
            File.AppendAllText(TestCAD.Target+".face-calls",face.Tag+" "+face.SolidFaceType+" "+
                selection.Bodies.Length+" "+live.Count+Environment.NewLine);
            // Send the actual tool face's underlying plane to OCC. Its origin
            // and normal come from that live topology, not from a predicted cut.
            if (face.SolidFaceType!=Face.FaceType.Planar)
                throw new NXException("Curved tool unsupported by the planar OCC test adapter");
            var uf=new UFSession();
            Tag plane;
            P o=face.Origin, n=face.Normal;
            uf.CreatePlane(new[]{o.x,o.y,o.z},new[]{n.x,n.y,n.z},out plane);
            var tags=selection.Bodies.Select(b=>b.Tag).ToArray();
            int count;
            Tag[] made;
            uf.SplitBody(tags.Length,tags,plane,out count,out made);
            return count==0 ? null : new SplitBody();
        }
        public void Destroy()
        {
            if (disposed) throw new Exception("Builder destroyed twice");
            disposed=true;
        }
    }
}
namespace NXOpen.UF
{
    public class UFSession
    {
        readonly Dictionary<Tag,string> tools=new Dictionary<Tag,string>();
        public UFSession Modl { get { return this; } }
        public UFSession Eval { get { return this; } }
        public void Initialize2(Tag tag,out IntPtr handle) { handle=(IntPtr)(int)tag; }
        public void Free(IntPtr h) {}
        static Edge Arc(IntPtr h) { return TestCAD.Edges[(Tag)h.ToInt32()]; }
        public void AskLimits(IntPtr h,double[] bounds) { bounds[0]=0; bounds[1]=Arc(h).Length; }
        public void Evaluate(IntPtr h,int n,double u,double[] value,double[] derivative) { Copy(Arc(h).At(u),value); }
        public void CreatePlane(double[] p,double[] n,out Tag tool)
        {
            TestCAD.CheckTarget();
            tool=TestCAD.NewTag();
            tools[tool]="PLANE "+new P(p[0],p[1],p[2])+" "+new P(n[0],n[1],n[2]);
        }
        public void CreateExtruded1(Tag[] lines,string taper,string[] limit,double[] pt,double[] n,FeatureSigns sign,
                                    Tag target,out Tag[] ft)
        {
            var pts=new List<P>{TestCAD.Lines[lines[0]].A};
            foreach(Tag line in lines) pts.Add(TestCAD.Lines[line].B);
            Tag tool=TestCAD.NewTag();
            ft=new[]{tool};
            tools[tool]="SHEET "+(new P(n[0],n[1],n[2])*double.Parse(limit[1]))+" "+
                        String.Join(" ",pts.Select(q=>q.ToString()).ToArray());
        }
        public void AskFeatBody(Tag t,out Tag body) { body=t; }
        public void AskBodyConsistency(Tag t,out int n,out int[] code,out Tag[] errors)
        { n=0;code=new int[0];errors=new Tag[0]; }
        public void AskMassProps3d(Tag[] tags,int n,int mode,int units,double density,int accuracy,double[] acc,double[] mp,double[] stats)
        { mp[1]=tags.Sum(t=>TestCAD.Bodies[t].Volume)*1e-9; }
        static void Copy(P p,double[] a) { a[0]=p.x;a[1]=p.y;a[2]=p.z; }
        public void AskFaceData(Tag tag,out int type,double[] p,double[] dir,double[] box,out double r,out double r2,out int sign)
        {
            Face f=TestCAD.Faces[tag]; type=22; sign=1; r=r2=0;
            Copy(f.Origin,p);Copy(f.Normal,dir);
            box[0]=f.Min.x; box[1]=f.Min.y; box[2]=f.Min.z;
            box[3]=f.Max.x; box[4]=f.Max.y; box[5]=f.Max.z;
        }
        public void SplitBody(int n,Tag[] tags,Tag tool,out int count,out Tag[] made)
        {
            TestCAD.CheckTarget();
            var active=new Dictionary<Tag,bool>();
            foreach (Body b in TestCAD.Part.Bodies)
                if (b.IsSolidBody) active.Add(b.Tag,true);
            if (n!=tags.Length || n==0) throw new Exception("Invalid split target count");
            foreach (Tag tag in tags)
                if (!active.Remove(tag)) throw new Exception("Stale or duplicate split target " + tag);
            // Report the freshly enumerated work-part solids, not a count
            // supplied by the application. Python checks every UF call.
            Console.WriteLine("LIVE "+String.Join(",",TestCAD.Part.Bodies
                .Where(b=>b.IsSolidBody).Select(b=>b.Tag.ToString()).ToArray()));
            Console.WriteLine("CUT "+String.Join(",",tags.Select(t=>t.ToString()).ToArray())+" "+tools[tool]);
            string response=Console.ReadLine();
            // A failed split need not raise an NXException. Keep the original
            // solids live when the kernel returns no new bodies.
            if (response == "NOOP")
            {
                made=new Tag[0]; count=0;
                return;
            }
            if (response.StartsWith("ERROR ")) throw new NXException(response);
            // Some kernels retain all untouched tags, others replace every
            // input tag. Support both, including an all-target NOOP.
            var keep=new List<Tag>();
            if (response.StartsWith("KEEP "))
            {
                foreach(string id in response.Substring(5).Split(','))
                    keep.Add((Tag)int.Parse(id));
                response=Console.ReadLine();
            }
            foreach(Tag tag in tags)
                if(!keep.Contains(tag)) TestCAD.Part.Bodies.Remove(TestCAD.Bodies[tag]);
            made=TestCAD.ReadBodies(response); count=made.Length;
        }
    }
}
public class TestCAD
{
    public static Part Part=new Part();
    public static string Target;
    public static void CheckTarget()
    {
        if (Part.FullPath!=Target) throw new Exception("Attempt to edit input before SaveAs");
    }
    static int last=1000000;
    public static Tag NewTag() { return (Tag)(++last); }
    public static Dictionary<Tag,Line> Lines=new Dictionary<Tag,Line>();
    public static Dictionary<Tag,Body> Bodies=new Dictionary<Tag,Body>();
    public static Dictionary<Tag,Face> Faces=new Dictionary<Tag,Face>();
    public static Dictionary<Tag,Edge> Edges=new Dictionary<Tag,Edge>();
    public static Tag[] ReadBodies(string line=null)
    {
        if (line==null) line=Console.ReadLine();
        if(line.StartsWith("ERROR "))throw new NXException(line);
        var result=new List<Tag>();
        int count=int.Parse(line);
        for (int i=0;i<count;i++)
        {
            string[] head=Console.ReadLine().Split(' ');
            var b=new Body { Tag=(Tag)int.Parse(head[0]), Volume=double.Parse(head[1]), Name=head[4] };
            Bodies[b.Tag]=b;result.Add(b.Tag);Part.Bodies.Add(b);
            for (int j=0;j<int.Parse(head[2]);j++)
            {
                string[] a=Console.ReadLine().Split(' ');
                var e=new Edge { Tag=NewTag(), A=P.Parse(a[0]), B=P.Parse(a[1]), Length=double.Parse(a[2]) };
                if(a.Length>3) { e.SolidEdgeType=Edge.EdgeType.Circular; e.Center=P.Parse(a[3]); e.Axis=P.Parse(a[4]); }
                Edges[e.Tag]=e;
            }
            int first=last-int.Parse(head[2])+1;
            for(int j=0;j<int.Parse(head[3]);j++)
            {
                string[] a=Console.ReadLine().Split(' ');
                var f=new Face { Tag=NewTag(), Area=double.Parse(a[0]), Origin=P.Parse(a[1]), Normal=P.Parse(a[2]),
                                 Min=P.Parse(a[3]), Max=P.Parse(a[4]) };
                if(f.Normal.Len==0) f.SolidFaceType=Face.FaceType.Other;
                Faces[f.Tag]=f; b.Faces.Add(f);
                foreach(string id in a.Skip(5))
                {
                    var e=Edges[(Tag)(first+int.Parse(id))]; f.Edges.Add(e); e.Faces.Add(f);
                }
            }
        }
        return result.ToArray();
    }
}
