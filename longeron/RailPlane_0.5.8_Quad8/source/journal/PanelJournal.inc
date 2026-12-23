using System;
using System.IO;
using System.Text;
using Enumerable = PanelCore.JournalSeq;
using System.Globalization;
using System.Collections.Generic;
using NXOpen;
using NXOpen.UF;
using NXOpen.Assemblies;
using NXOpen.Features;
#if PANEL_FEM
using NXOpen.CAE;
#endif
using NXOpen.Utilities;
using PanelCore;
using Region = PanelCore.Region;
using Patch = PanelCore.Patch;
using Frame = PanelCore.Frame;
using Axis = PanelCore.Axis;
using Design = PanelCore.Design;
using Cut = PanelCore.Cut;
using Wall = PanelCore.Wall;
using File = System.IO.File;
using Path = System.IO.Path;
using Session = NXOpen.Session;

public class PanelJournal
{
    static Session session;
    static UFSession uf;
    static Part part;
    static string dir;
    static Dictionary<string, string> cfg = new Dictionary<string, string>();
    static Dictionary<Tag, string> label = new Dictionary<Tag, string>();

    static string FileAt(string key)
    {
        return Path.Combine(dir, key);
    }
    static string Val(string key)
    {
        return cfg.ContainsKey(key) ? cfg[key] : "";
    }
    static double Num(string key)
    {
        return double.Parse(Val(key), CultureInfo.InvariantCulture);
    }
    static bool Flag(string key)
    {
        return Val(key) == "True";
    }
    static bool Has(string key, string id)
    {
        return Array.IndexOf(Val(key)
            .ToUpperInvariant()
            .Split(new[] { ',', ' ', ';' }, StringSplitOptions.RemoveEmptyEntries), id) >= 0;
    }
    static void Log(string s)
    {
        File.AppendAllText(FileAt("nx.log"), DateTime.Now.ToString("HH:mm:ss") + "  " + s + Environment.NewLine,
                           Encoding.UTF8);
    }
    static void Need(bool ok, string why)
    {
        if (!ok)
            throw new Exception(why);
    }
    static double[] A(P p)
    {
        return new[] { p.x, p.y, p.z };
    }
    static P V(double[] v)
    {
        return new P(v[0], v[1], v[2]);
    }
    static P V(Point3d v)
    {
        return new P(v.X, v.Y, v.Z);
    }
    static Point3d Pt(P v)
    {
        return new Point3d(v.x, v.y, v.z);
    }
    static Body BodyOf(Tag t)
    {
        return (Body)NXObjectManager.Get(t);
    }
    static Body Result(Tag ft)
    {
        Tag t;
        uf.Modl.AskFeatBody(ft, out t);
        return BodyOf(t);
    }
    static void Save(BasePart p)
    {
        bool close = Val("Action") == "derive" || Val("Action") == "fem";
        using (PartSaveStatus status = p.Save(BasePart.SaveComponents.False,
                   close ? BasePart.CloseAfterSave.True : BasePart.CloseAfterSave.False))
        {
            Need(status == null || (status.NumberUnsavedParts == 0 && status.NumberUnsavedObjects == 0),
                 "NX Save 오류");
        }
    }
    // Only the initial open is retryable. Each attempt runs in a new NX process,
    // so an earlier partial assembly can never satisfy a later component lookup.
    sealed class LoadRetry : Exception
    {
        public readonly string Next;
        public LoadRetry(string next, string why) : base(why) { Next = next; }
    }
    static string LoadStrategy()
    {
        string mode = Val("LoadStrategy");
        return mode == "" ? "Direct" : mode;
    }
    static Exception LoadFailure(string why, bool missing)
    {
        string mode = LoadStrategy();
        string message = why + " · 상세 기록 " + FileAt("nx.log");
        if (missing && (mode == "Direct" || mode == "Nested"))
            return new LoadRetry(mode == "Direct" ? "Nested" : "AsSaved", message);
        return new Exception(message);
    }
    static bool ChildReference(string name, string opened)
    {
        if (String.IsNullOrEmpty(opened)) return false;
        string key=ComponentName.Key(name);
        if (key=="") return false;
        foreach (string required in new[]{opened,Val("Source"),Val("WorkPart"),Val("MasterPath"),Val("Output")})
            if (String.Equals(key,ComponentName.Key(required),StringComparison.OrdinalIgnoreCase)) return false;
        // NX can omit unloaded hardware from the occurrence list entirely.
        if (ComponentName.HardwareReference(key)) return true;
        foreach (string alias in Val("ChildParts").Split('|'))
            if (String.Equals(key,alias,StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }
    static void Loaded(PartLoadStatus st, string phase, bool opening, string opened = "")
    {
        if (st == null)
            return;
        using (st)
        {
            string missing = null, fatal = null;
            int failures = 0;
            for (int i = 0; i < st.NumberUnloadedParts; i++)
            {
                int code = st.GetStatus(i);
                string name = "", reason = "";
                try { name = st.GetPartName(i); }
                catch (NXException ex) { Log("파일명 조회 실패 · " + ex.Message); }
                try { reason = st.GetStatusDescription(i) ?? ""; }
                catch (NXException ex) { reason = "상태 설명 조회 실패 · " + ex.Message; }
                string detail = phase + " · NX " + code + " · " +
                                (String.IsNullOrWhiteSpace(name) ? "(파일명 없음)" : name) + " · " + reason;
                Log(detail);
                bool notFound = code == 641044 ||
                    (reason.IndexOf("find file using current search options", StringComparison.OrdinalIgnoreCase) >= 0 &&
                     reason.IndexOf("unloaded", StringComparison.OrdinalIgnoreCase) >= 0);
                // Only an identified child occurrence can be absent. Never
                // waive a bad file, an unknown external link or the parent.
                if (notFound && (code==641044 || code==0) && ChildReference(name,opened))
                {
                    Log("하위 파일 없음 · 건너뜀 · "+detail);
                    continue;
                }
                // Like the 3.7 idealizer, distinguish read-only notifications from failed loads.
                if (!notFound && (code == 0 || code == 641058)) continue;
                failures++;
                if (notFound) missing = missing ?? detail;
                else fatal = fatal ?? detail;
            }
            if (failures != 0)
                throw LoadFailure("부품 로드 실패 " + failures + "건 · " + (fatal ?? missing),
                                  opening && fatal == null);
        }
    }
    static bool SamePath(string actual, string expected)
    {
        return !String.IsNullOrWhiteSpace(actual) && !String.IsNullOrWhiteSpace(expected) &&
               String.Equals(Path.GetFullPath(actual), Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase);
    }
    static BasePart OpenDocument(string path, bool isFem)
    {
        string phase = (isFem ? "FEM 재열기" : "PRT 열기") + " · " + Path.GetFileName(path);
        Log(phase + " · " + path);
        try
        {
            PartLoadStatus st;
            BasePart doc = isFem ? session.Parts.OpenBaseDisplay(path, out st) : session.Parts.OpenDisplay(path, out st);
            bool same = doc != null && SamePath(doc.FullPath, path);
            Loaded(st, phase, true, same ? path : "");
            Need(same, phase + " · 요청한 파일과 NX가 연 파일이 다릅니다.");
            if (!doc.IsFullyLoaded)
                Loaded(isFem ? doc.LoadFully() : ((Part)doc).LoadThisPartFully(),
                       phase + " · 자체 형상 로드", true, path);
            Need(doc.IsFullyLoaded, phase + " · 부분 로드 상태입니다. " + path);
            return doc;
        }
        catch (NXException e)
        {
            throw LoadFailure(phase + " · NX " + e.ErrorCode + " · " + e.Message, e.ErrorCode == 641044);
        }
    }
    static Part Open(string path)
    {
        return (Part)OpenDocument(path, false);
    }
    static Unit len, area;
    static void CheckUnits()
    {
        Need(part != null && part.PartUnits == BasePart.Units.Millimeters, "mm Part만 지원합니다.");
        len = part.UnitCollection.GetBase("Length");
        area = part.UnitCollection.GetBase("Area");
        Need(len != null && area != null && !String.IsNullOrEmpty(len.Measure) && !String.IsNullOrEmpty(area.Measure),
             "Unit / Measure 참조 오류");
        Log("Unit " + len.TypeName + " " + len.Measure + " / " + area.TypeName + " " + area.Measure);
    }
    static double Area(Face f)
    {
        using (MeasureFaces m =
                   part.MeasureManager.NewFaceProperties(area, len, .9999, new IParameterizedSurface[] { f }))
        {
            Need(m != null && m.Area > 0, "MeasureFaces " + f.Tag);
            return m.Area;
        }
    }
    static double Volume(IEnumerable<Body> bodies)
    {
        Tag[] tags = bodies.Select(b => b.Tag).ToArray();
        double[] acc = new double[11], mp = new double[47];
        acc[0] = .99999;
        uf.Modl.AskMassProps3d(tags, tags.Length, 1, 4, 1, 1, acc, mp, new double[13]);
        return mp[1] * 1e9;
    }
    static void Valid(Body b)
    {
        int n;
        int[] code;
        Tag[] errors;
        uf.Modl.AskBodyConsistency(b.Tag, out n, out code, out errors);
        if (n != 0)
            for (int i = 0; i < n; i++)
                Log("Body " + b.Tag + " fault " + code[i] + " entity " + errors[i]);
        Need(b.IsSolidBody && n == 0, "Solid consistency " + b.Tag);
    }
    static Patch Data(Face f, bool full)
    {
        int type, sign;
        double rad, extra;
        double[] origin = new double[3], axis = new double[3];
        uf.Modl.AskFaceData(f.Tag, out type, origin, axis, new double[6], out rad, out extra, out sign);
        Patch a = new Patch { n = V(axis) * (sign < 0 ? -1 : 1), p = V(origin), id = f.Tag.ToString() };
        if (full)
        {
            a.area = Area(f);
            foreach (Edge e in f.GetEdges())
            {
                Point3d u, v;
                e.GetVertices(out u, out v);
                a.vertices.Add(V(u));
                a.vertices.Add(V(v));
                if (e.SolidEdgeType == Edge.EdgeType.Linear)
                    a.dirs.Add(V(v) - V(u));
                foreach (Face other in e.GetFaces())
                    if (other.Tag != f.Tag)
                        a.side.Add(other.Tag.ToString());
            }
        }
        return a;
    }
    static List<Patch> Planar(IEnumerable<Body> bs)
    {
        return bs.SelectMany(b => b.GetFaces())
            .Where(f => f.SolidFaceType == Face.FaceType.Planar)
            .Select(f => Data(f, true))
            .ToList();
    }
    static void Gather(Component c, List<Body> bs)
    {
        if (c.IsSuppressed)
            return;
        Part src = c.Prototype as Part;
        Need(src != null, "Component 로드 오류 " + c.DisplayName);
        if (!src.IsFullyLoaded)
            Loaded(src.LoadThisPartFully(), "하위 부품 · " + c.DisplayName, false);
        Need(src.IsFullyLoaded, "하위 부품 부분 로드 · " + c.DisplayName);
        foreach (Body b in src.Bodies.ToArray().Where(t => t.IsSolidBody))
        {
            Body occ = c.FindOccurrence(b) as Body;
            if (occ == null)
                continue;
            bs.Add(occ);
            label[occ.Tag] = c.DisplayName + " " + b.Name;
        }
        foreach (Component child in c.GetChildren())
            Gather(child, bs);
    }
    static List<Body> Select(bool direct)
    {
        List<Body> all = part.Bodies.ToArray().Where(b => b.IsSolidBody).ToList();
        foreach (Body b in all)
            label[b.Tag] = b.Name ?? "";
        // An occurrence belongs to its prototype. It must never be edited as
        // though it were a local solid in an I_PRT.
        if (!direct)
        {
            var root = part.ComponentAssembly.RootComponent;
            if (root != null)
                foreach (var c in root.GetChildren())
                    Gather(c, all);
        }
        List<Body> targets = new List<Body>();
        int i = 0;
        double largest = 0;
        var score = new Dictionary<Tag, double>();
        foreach (Body b in all)
        {
            string k = "B" + (++i);
            string name = label[b.Tag];
            Log(k + " " + name + " / " + Rules.Role(name) + " / Tag " + b.Tag);
            if (Val("Bodies").Length > 0 ? !Has("Bodies", k) : !Rules.PanelBody(name))
                continue;
            double a = 0;
            foreach (Face face in b.GetFaces())
                if (face.SolidFaceType == Face.FaceType.Planar)
                    a = Math.Max(a, Area(face));
            if (a == 0)
                continue;
            largest = Math.Max(largest, a);
            score[b.Tag] = a;
            targets.Add(b);
        }
        if (!direct && Val("Bodies").Length == 0)
            targets = targets.Where(b => score[b.Tag] > .5 * largest).ToList();
        Need(targets.Count > 0 || (Val("Action") == "ideal" && Val("Bodies") == ""),
             "현재 PRT에 편집 가능한 패널 Solid가 없습니다. 하위 PRT 또는 대상 Body를 확인하십시오.");
        return targets;
    }
    static List<P> Sample(Edge e, Frame f)
    {
        Point3d a, b;
        e.GetVertices(out a, out b);
        if (e.SolidEdgeType == Edge.EdgeType.Linear)
            return new List<P> { f.Local(V(a)).Flat, f.Local(V(b)).Flat };
        IntPtr eval;
        uf.Eval.Initialize2(e.Tag, out eval);
        try
        {
            double[] lim = new double[2];
            uf.Eval.AskLimits(eval, lim);
            int n = Math.Max(4, (int)Math.Ceiling(e.GetLength() / Math.Max(.1, Num("Local") * 1.5)));
            if ((V(a) - V(b)).Len < 1e-5)
                n = Math.Max(n, 24);
            else if (e.SolidEdgeType == Edge.EdgeType.Circular)
                n = Math.Max(n, 12);
            var points = new List<P>();
            for (int i = 0; i <= n; i++)
            {
                double[] v = new double[3];
                uf.Eval.Evaluate(eval, 0, lim[0] + (lim[1] - lim[0]) * i / n, v, new double[3]);
                points.Add(f.Local(V(v)).Flat);
            }
            return points;
        }
        finally
        {
            uf.Eval.Free(eval);
        }
    }
    sealed class Arc
    {
        public P c;
        public double radius, angle;
        public bool Same(Arc other)
        {
            return other != null && Math.Sign(angle) == Math.Sign(other.angle) &&
                   (c - other.c).Len < .00001 && Math.Abs(radius - other.radius) < .00001;
        }
        public static Arc Fit(List<P> samples)
        {
            if (samples.Count < 4) return null;
            P a = samples[0], u = samples[samples.Count / 3] - a, v = samples[2 * samples.Count / 3] - a;
            double den = 2 * u.Det(v);
            if (Math.Abs(den) < 1e-12) return null;
            P center = a + new P(u.Dot(u) * v.y - v.Dot(v) * u.y,
                                 v.Dot(v) * u.x - u.Dot(u) * v.x) / den;
            double r = (a - center).Len, turn = 0;
            for (int i = 1; i < samples.Count; ++i)
            {
                P x = samples[i - 1] - center, y = samples[i] - center;
                if (Math.Abs(y.Len - r) > .00001) return null;
                turn += Math.Atan2(x.Det(y), x.Dot(y));
            }
            return new Arc { c = center, radius = r, angle = turn };
        }
    }
    // A cylindrical seam can split a quadrant into a long arc and a tiny
    // arc. Join adjacent arcs of the same circle before discretisation, so
    // the arbitrary location of that seam doesn't force microscopic cells.
    static Ring SampleLoop(List<List<P>> chain, Dictionary<List<P>, bool> circular)
    {
        var arcs = chain.Select(e => circular[e] ? Arc.Fit(e) : null).ToList();
        int n = chain.Count, start = 0;
        while (start < n && arcs[start] != null && arcs[start].Same(arcs[(start + n - 1) % n])) ++start;
        if (start == n) start = 0;
        var loop = new Ring();
        for (int j = 0; j < n; ++j)
        {
            int idx = (start + j) % n;
            Arc arc = arcs[idx];
            List<P> edge = chain[idx];
            if (arc == null)
            {
                loop.AddRange(edge.Take(edge.Count - 1));
                continue;
            }
            double turn = arc.angle;
            while (j + 1 < n && arc.Same(arcs[(start + j + 1) % n]))
            {
                ++j;
                turn += arcs[(start + j) % n].angle;
            }
            bool closed = Math.Abs(Math.Abs(turn) - 2 * Math.PI) < .00001;
            // A full circle has no physical starting vertex. Use the same
            // local angular origin on both caps, even for different seams.
            double angle = closed ? 0 : Math.Atan2(edge[0].y - arc.c.y, edge[0].x - arc.c.x);
            int count = Math.Max(4, (int)Math.Ceiling(Math.Abs(turn) * 12 / Math.PI - .000001));
            count = Math.Max(count, (int)Math.Ceiling(Math.Abs(turn) * arc.radius /
                                                       Math.Max(.1, Num("Local")) - .000001));
            if (closed) count = ((count + 3) / 4) * 4;
            for (int k = 0; k < count; ++k)
            {
                double t = angle + turn * k / count;
                loop.Add(k == 0 && !closed ? edge[0] : arc.c + new P(Math.Cos(t), Math.Sin(t)) * arc.radius);
            }
        }
        return loop;
    }
    static Face[] Caps(Body b, Frame f, double height)
    {
        return b.GetFaces()
            .Where(t =>
                   {
                       if (t.SolidFaceType != Face.FaceType.Planar)
                           return false;
                       Patch p = Data(t, false);
                       return Math.Abs(f.z.Dot(p.n)) > .999999 && Math.Abs(f.Local(p.p).z - height) < .001;
                   })
            .ToArray();
    }
    static Region Boundary(string id, Face[] faces, Frame f, bool captureWalls = false, System.Action<Face> capture = null)
    {
        Need(faces.Length > 0, id + " 기준면 없음");
        var lines = new List<List<P>>();
        var curved = new Dictionary<List<P>, bool>();
        var circular = new Dictionary<List<P>, bool>();
        var sourceEdges = new Dictionary<List<P>, Edge>();
        foreach (var group in faces.SelectMany(t => t.GetEdges()).GroupBy(e => e.Tag))
            if (group.Count == 1)
            {
                Edge e = group.First();
                try
                {
                    List<P> line = Sample(e, f);
                    lines.Add(line);
                    sourceEdges[line] = e;
                    curved[line] = e.SolidEdgeType != Edge.EdgeType.Linear;
                    circular[line] = e.SolidEdgeType == Edge.EdgeType.Circular;
                }
                catch (Exception ex)
                {
                    throw new Exception(id + " Edge " + e.Tag + " " + ex.Message);
                }
            }
        var loops = new List<Ring>();
        var chains = new Dictionary<Ring,List<List<P>>>();
        while (lines.Count > 0)
        {
            var chain = new List<List<P>> { lines[0] };
            Ring a = new Ring(lines[0]) { linearOnly = !curved[lines[0]] };
            lines.RemoveAt(0);
            while ((a.Last() - a[0]).Len > .0001)
            {
                int i = lines.FindIndex(r => (r[0] - a.Last()).Len < .0001 || (r.Last() - a.Last()).Len < .0001);
                Need(i >= 0, id + " 열린 Edge chain @ " + a.Last());
                var next = lines[i];
                if (curved[next]) a.linearOnly = false;
                if ((next[0] - a.Last()).Len > .0001)
                    next.Reverse();
                chain.Add(next);
                a.AddRange(next.Skip(1));
                lines.RemoveAt(i);
            }
            Ring ring = SampleLoop(chain, circular);
            ring.linearOnly = a.linearOnly;
            ring = ring.Clean();
            loops.Add(ring);
            chains[ring] = chain;
        }
        Region r0 = new Region(id, loops);
        foreach (Ring a in r0.Skip(1))
        {
            Need(r0[0].Inside(a[0]), "분리된 패치 " + id);
            if (capture!=null)
                foreach (List<P> line in chains[a])
                    foreach (Face side in sourceEdges[line].GetFaces())
                        if (!faces.Any(cap=>cap.Tag==side.Tag)) capture(side);
            if (captureWalls)
            {
                a.walls = new List<Wall>();
                foreach (List<P> edge in chains[a])
                {
                    P start = edge[0], end = edge.Last();
                    if ((end-start).Len < .0001) continue;
                    foreach (Face face in sourceEdges[edge].GetFaces())
                    {
                        if (face.SolidFaceType != Face.FaceType.Planar) continue;
                        Patch side = Data(face,false);
                        if (Math.Abs(side.n.Dot(f.z)) > 1e-6) continue;
                        P dir = new P(-side.n.Dot(f.y),side.n.Dot(f.x)).Unit.Canon;
                        if (!edge.All(q => Math.Abs(dir.Det(q-f.Local(side.p).Flat)) < .00001)) continue;
                        // Merge touching fragments of one planar wall without
                        // ever bridging a gap between disconnected windows.
                        var w = new Wall { a=start, b=end, along=dir, face=side.id };
                        for (int k=a.walls.Count-1;k>=0;--k)
                        {
                            Wall prev = a.walls[k];
                            if (Math.Abs(prev.along.Det(dir)) > 1e-6 || Math.Abs(dir.Det(prev.a-start)) > .00001 ||
                                Math.Min(prev.a.Dist(w.a,w.b),prev.b.Dist(w.a,w.b)) > .0001) continue;
                            var pts = new[]{w.a,w.b,prev.a,prev.b}.OrderBy(q => q.Dot(dir));
                            w.a=pts.First(); w.b=pts.Last();
                            w.face += "+" + prev.face;
                            a.walls.RemoveAt(k);
                        }
                        a.walls.Add(w);
                        break;
                    }
                }
                foreach (Wall w in a.walls) Log("InnerWall Face " + w.face + " @ " + w.a + " -> " + w.b);
            }
            Log(id + " " + a.Shape + " @ " + a.Center + " area ≈ " + a.Area);
        }
        return r0;
    }
    static void StopIfRequested()
    {
        if (File.Exists(FileAt(Val("Action") + ".stop")))
            throw new OperationCanceledException("NX 작업 중지");
    }
    // The finite cutter can start or end at a vertex, touch an existing edge
    // or cross a void. Only split solids whose *interior* the path traverses.
    static bool Crosses(Region r, List<P> path)
    {
        for (int i = 1; i < path.Count; ++i)
        {
            P a = path[i - 1], d = path[i] - a;
            var ts = new List<double> { 0, 1 };
            foreach (Ring loop in r)
                for (int j = 0; j < loop.Count; ++j)
                {
                    P b = loop[j], e = loop.At(j + 1) - b;
                    double den = d.Det(e);
                    if (Math.Abs(den) < 1e-12) continue;
                    double t = (b - a).Det(e) / den, u = (b - a).Det(d) / den;
                    if (t > 0 && t < 1 && u >= -1e-8 && u <= 1 + 1e-8) ts.Add(t);
                }
            ts.Sort();
            for (int j = 1; j < ts.Count; ++j)
            {
                if ((ts[j] - ts[j-1]) * d.Len < .001) continue;
                P p = a + d * ((ts[j] + ts[j-1]) * .5);
                if (r.ContainsPoint(p) && r.All(loop => loop.Distance(p) > .0001)) return true;
            }
        }
        return false;
    }
    static Region Footprint(Body b, Frame f, Dictionary<Tag,Region> cache)
    {
        Region boundary;
        if (!cache.TryGetValue(b.Tag, out boundary))
        {
            // SweptCaps already checked both ends. Sample curved edges as well
            // as vertices and cache the projected cap until this body is cut.
            var heights = b.GetFaces().Where(t => t.SolidFaceType == Face.FaceType.Planar)
                .Select(t => Data(t,false)).Where(p => Math.Abs(p.n.Dot(f.z)) > .999999)
                .Select(p => f.Local(p.p).z).ToList();
            Need(heights.Count > 0, "분할 대상 기준면 없음 " + b.Tag);
            boundary = Boundary("검사 " + b.Tag, Caps(b,f,heights.Min()), f);
            cache[b.Tag] = boundary;
        }
        return boundary;
    }
    static Tag ExtrudedCutter(Frame f, Cut c, double reach)
    {
        // Keep lateral endpoints fixed for O-grid diagonals and connected
        // fan segments. Overtravel through the entire thickness only.
        List<P> path = c.path;
        if (path == null)
        {
            path = new List<P> { c.p - c.d * reach, c.p + c.d * reach };
        }
        double margin = Math.Max(reach, Math.Max(1, f.h * .05));
        var edges = new List<Tag>();
        for (int i = 1; i < path.Count; ++i)
        {
            P a = f.World(path[i - 1], -margin), b = f.World(path[i], -margin);
            Need((a - b).Len > .0001, "분할 도구 길이 오류");
            var line = part.Curves.CreateLine(Pt(a), Pt(b));
            edges.Add(line.Tag);
            line.Blank();
        }
        Tag[] ft;
        uf.Modl.CreateExtruded1(edges.ToArray(), "0",
            new[] { "0", (f.h + 2 * margin).ToString("G12", CultureInfo.InvariantCulture) },
            A(f.World(path[0], -margin)), A(f.z), FeatureSigns.Nullsign, Tag.Null, out ft);
        Need(ft != null && ft.Length == 1, "연속된 Split Sheet 생성 실패");
        Body sheet = Result(ft[0]);
        Need(sheet.IsSheetBody, "Split cutter sheet 생성 실패");
        sheet.Blank();
        return sheet.Tag;
    }
    static List<Body> LiveSolids()
    {
        // part.Bodies is the work part, not an assembly occurrence traversal.
        // A split tool may add hidden sheets, which are never target solids.
        return part.Bodies.ToArray().Where(b => b.IsSolidBody).ToList();
    }
    // An auxiliary solid can lack planar faces or lie outside the panel's
    // thickness band. These world bounds are used to span the fallback sheet
    // and to trace ownership, never to pre-filter the Ctrl+A selection.
    sealed class StockBox
    {
        P lo = new P(double.MaxValue,double.MaxValue,double.MaxValue);
        P hi = new P(double.MinValue,double.MinValue,double.MinValue);
        public StockBox(Body b)
        {
            foreach (Face face in b.GetFaces())
            {
                int type, sign;
                double r, extra;
                var box = new double[6];
                uf.Modl.AskFaceData(face.Tag,out type,new double[3],new double[3],box,out r,out extra,out sign);
                Add(new P(box[0],box[1],box[2]));
                Add(new P(box[3],box[4],box[5]));
            }
            Need(lo.x <= hi.x, "Solid 경계 없음 " + b.Tag);
        }
        void Add(P p)
        {
            lo = new P(Math.Min(lo.x,p.x),Math.Min(lo.y,p.y),Math.Min(lo.z,p.z));
            hi = new P(Math.Max(hi.x,p.x),Math.Max(hi.y,p.y),Math.Max(hi.z,p.z));
        }
        public bool Covers(StockBox child)
        {
            const double tol = .001;
            return child.lo.x >= lo.x-tol && child.lo.y >= lo.y-tol && child.lo.z >= lo.z-tol &&
                   child.hi.x <= hi.x+tol && child.hi.y <= hi.y+tol && child.hi.z <= hi.z+tol;
        }
        public double Reach(P p)
        {
            return ((hi+lo)*.5-p).Len + (hi-lo).Len*.5 + 1;
        }
    }
    // Check both sides after NX has cut the stock. Non-panel bodies need
    // not be prisms and cannot be passed to the cap/sweep reader.
    static bool BothSides(Body b, Frame f, Cut c)
    {
        bool minus = false, plus = false;
        foreach (Edge edge in b.GetEdges())
            foreach (P point in Sample(edge,f))
            {
                double side = c.Side(point);
                minus |= side < -.001;
                plus |= side > .001;
                if (minus && plus) return true;
            }
        return false;
    }
    static bool SameVolume(double a, double b)
    {
        return Math.Abs(a-b) <= Math.Max(.001,Math.Abs(a)*1e-5);
    }
    static Tag SplitTool(Frame f, Cut c, bool sheet, double reach)
    {
        if (sheet) return ExtrudedCutter(f,c,reach);
        Tag plane;
        P normal = f.z.Cross(f.x * c.d.x + f.y * c.d.y).Unit;
        uf.Modl.CreatePlane(A(f.World(c.p)), A(normal), out plane);
        return plane;
    }
    sealed class SplitStock
    {
        public Tag[] tags;
        public readonly Dictionary<Tag,bool> panel = new Dictionary<Tag,bool>();
        public readonly Dictionary<Tag,bool> mustCut = new Dictionary<Tag,bool>();
        readonly Dictionary<Tag,StockBox> boxes = new Dictionary<Tag,StockBox>();
        readonly double volume, panelVolume;
        public double reach;
        public int expected;

        readonly bool curved;
        public SplitStock(List<Body> targets, Frame f, Cut c, bool curve = false)
        {
            curved=curve;
            var stock = LiveSolids();
            tags = stock.Select(b=>b.Tag).ToArray();
            volume = Volume(stock);
            panelVolume = targets.Count == stock.Count ? volume : Volume(targets);
            var caps = new Dictionary<Tag,Region>();
            foreach (Body b in stock)
            {
                bool member = targets.Any(t=>t.Tag == b.Tag);
                panel[b.Tag] = member;
                // This prediction is a postcondition, not the selection list.
                bool crossing = false;
                if (!curved)
                {
                    if (c.path!=null) crossing=member && Crosses(Footprint(b,f,caps),c.path);
                    else
                    {
                        try { crossing=BothSides(b,f,c); }
                        catch (NXException e) { Log("교차 예상 생략 · 전체 선택 유지 · "+e.Message); }
                    }
                }
                mustCut[b.Tag] = crossing;
                if (crossing) ++expected;
                var box = new StockBox(b);
                if (targets.Count != stock.Count) boxes[b.Tag] = box;
                reach = Math.Max(reach,box.Reach(f.World(c.p)));
            }
        }
        // A successful NX operation can change tags on both split and
        // unchanged bodies. Never feed auxiliary geometry into Mapped FEM.
        public List<Body> Check(Frame f, Cut c, Dictionary<Tag,bool> known, bool partial=false)
        {
            var live = LiveSolids();
            Need(SameVolume(volume,Volume(live)), "Split 전체 Solid 체적 불일치 " + c);
            if (!partial && live.Count < tags.Length + expected) return null;
            var cells = new List<Body>();
            foreach (Body b in live)
            {
                if (!partial && !curved && c.path == null)
                {
                    try { if (BothSides(b,f,c)) return null; }
                    catch (NXException e) { Log("교차 사후 검사 · "+e.Message); return null; }
                }
                bool active = true;
                if (boxes.Count != 0 && !known.TryGetValue(b.Tag,out active))
                {
                    var now = new StockBox(b);
                    bool inside = boxes.Any(pair => panel[pair.Key] && pair.Value.Covers(now));
                    bool outside = boxes.Any(pair => !panel[pair.Key] && pair.Value.Covers(now));
                    // Overlapping envelopes do not establish ancestry. Retry
                    // the same plane per solid to get unambiguous provenance.
                    if (inside == outside) return null;
                    active = inside;
                }
                if (!active)
                {
                    Valid(b);
                    continue;
                }
                Valid(b);
                cells.Add(b);
            }
            if (cells.Count==0 || !SameVolume(panelVolume,Volume(cells))) return null;
            Log("전체 Solid " + tags.Length + " → " + live.Count + " · 패널 검증 대상 " + cells.Count);
            return cells;
        }
    }
    static bool InvokeSplit(Tag[] tags, Tag tool)
    {
        int count;
        Tag[] made;
        uf.Modl.SplitBody(tags.Length,tags,tool,out count,out made);
        return made != null && count > 0;
    }
    static List<Body> WholeSplit(SplitStock stock, Frame f, Cut c, bool sheet)
    {
        string name = sheet ? "All solids sheet" : "All solids plane";
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible,name);
        try
        {
            Tag tool = SplitTool(f,c,sheet,stock.reach);
            // Refresh after making the tool and after every split/undo.
            // Pass every local Solid, including adjacent, tangential and
            // disjoint bodies. The kernel decides which ones it can cut.
            var all = LiveSolids().Select(b=>b.Tag).ToArray();
            Need(all.Length==stock.tags.Length && all.All(t=>stock.panel.ContainsKey(t)), "절단 전 Solid 목록 불일치");
            Log("Ctrl+A · " + name + " · " + all.Length + "개 · " + String.Join(",",all.Select(t=>t.ToString()).ToArray()));
            bool changed = InvokeSplit(all,tool);
            if (changed || stock.expected == 0)
            {
                var cells = stock.Check(f,c,stock.panel);
                if (cells != null) return cells;
            }
            Log(name + " · 일부 미분할 또는 소속 확인 필요");
        }
        catch (NXException e) { Log(name + " · " + e.Message); }
        session.UndoToMark(mark,name);
        return null;
    }
    // Some kernels reject a mixed selection if even one solid only touches
    // the cutter. After rolling back BOTH all-body attempts, replay the same
    // full sheet on each original solid. Verify the complete stock again.
    static List<Body> IndividualSplit(SplitStock stock, Frame f, Cut c, List<string> issues=null)
    {
        Log("전체 선택 원복 · 같은 도구로 모든 Solid 개별 재시도");
        var known = new Dictionary<Tag,bool>(stock.panel);
        bool partial=false;
        foreach (Tag tag in stock.tags)
        {
            StopIfRequested();
            Need(LiveSolids().Any(b=>b.Tag==tag),"재시도 Solid 없음 " + tag);
            string name = "Split retry " + tag;
            var mark = session.SetUndoMark(Session.MarkVisibility.Invisible,name);
            bool done;
            try
            {
                done = InvokeSplit(new[]{tag},SplitTool(f,c,true,stock.reach));
            }
            catch (NXException e)
            {
                Log(name + " · " + e.Message);
                done = false;
            }
            var live = LiveSolids();
            if (!done || live.Count == known.Count)
            {
                session.UndoToMark(mark,name);
                if (stock.mustCut[tag])
                {
                    string error="분할 실패 · "+c.why+" · 교차 Solid "+tag;
                    if (issues==null) throw new InvalidOperationException(error);
                    Diagnostic(error);
                    issues.Add(error);
                    partial=true;
                }
                continue;
            }
            known.Remove(tag);
            Need(known.Keys.All(t=>live.Any(b=>b.Tag==t)), "개별 분할 중 이전 Solid 소실");
            foreach (Body b in live)
                if (!known.ContainsKey(b.Tag)) known[b.Tag] = stock.panel[tag];
        }
        return stock.Check(f,c,known,partial);
    }
    static void Split(List<Body> targets, Frame f, List<Cut> cuts)
    {
        foreach (Cut c in cuts)
        {
            StopIfRequested();
            Log("Split " + c);
            var stock = new SplitStock(targets,f,c);
            var cells = WholeSplit(stock,f,c,c.path!=null);
            if (cells == null && c.path == null)
            {
                Log("Plane no split / sheet cutter");
                cells = WholeSplit(stock,f,c,true);
            }
            if (cells == null && stock.tags.Length > 1) cells = IndividualSplit(stock,f,c);
            Need(cells != null,"전체 Solid 분할 검증 실패 " + c);
            targets.Clear();
            targets.AddRange(cells);
        }
    }
    static double[] Band(Body b, Frame f)
    {
        var points = Planar(new[] { b }).SelectMany(a => a.vertices).Select(p => f.Local(p).z).ToList();
        double lo = points.Min(), hi = points.Max();
        return new[] { lo, hi, Caps(b, f, lo).Sum(t => Area(t)) };
    }
    static List<Body> slabs = new List<Body>();
    // Compare on both faces; following only the lower vertices misses e.g.
    // a re-entrant cut on the opposite side. Full circular loops may start at
    // arbitrary seam angles, so compare their centres and radii directly.
    static bool Matches(Ring a, Ring b)
    {
        P ca, cb;
        double ra, rb;
        if (a.TryCircle(out ca, out ra) && b.TryCircle(out cb, out rb))
            return (ca - cb).Len < .002 && Math.Abs(ra - rb) < .002;
        return a.All(p => b.Distance(p) < .02) && b.All(p => a.Distance(p) < .02);
    }
    static bool Matches(Region a, Region b)
    {
        if (a.Count != b.Count || !Matches(a[0], b[0])) return false;
        var unmatched = b.Skip(1).ToList();
        for (int i = 1; i < a.Count; ++i)
        {
            int n = unmatched.FindIndex(r => Matches(a[i], r));
            if (n < 0) return false;
            unmatched.RemoveAt(n);
        }
        return true;
    }
    static void Diagnostic(string detail)
    {
        Log(detail);
        File.AppendAllText(FileAt(Val("Action") + ".diagnostics.txt"), detail + Environment.NewLine, Encoding.UTF8);
    }
    static void ThicknessChanges(Body b, Frame f, double low, double high)
    {
        foreach (Face face in b.GetFaces())
        {
            if (face.SolidFaceType != Face.FaceType.Planar) continue;
            Patch patch = Data(face, false);
            double z = f.Local(patch.p).z;
            if (Math.Abs(patch.n.Dot(f.z)) < .999999 || z <= low + .001 || z >= high - .001) continue;
            Patch full = Data(face, true);
            double remaining = patch.n.Dot(f.z) > 0 ? z - low : high - z;
            Diagnostic("국부 두께 변화 · Body " + b.Tag + " Face " + face.Tag + " · z=" + z +
                " · 반대쪽 기준면까지 " + remaining + " mm · A=" + full.area +
                " · 로컬 경계 " + String.Join(" ", full.vertices.Select(p => f.Local(p).ToString()).ToArray()));
        }
    }
    static string OpeningMismatch(Body body, Ring opening, Frame f, bool lower, double low, double high)
    {
        // Positive identification requires a floor facing the opening and
        // matching its footprint. A counterbore still has an inner loop.
        foreach (Face face in body.GetFaces())
        {
            if (face.SolidFaceType != Face.FaceType.Planar) continue;
            Patch patch = Data(face, false);
            double level = f.Local(patch.p).z;
            if ((lower ? -1 : 1) * patch.n.Dot(f.z) < .999999 ||
                level <= low + .001 || level >= high - .001) continue;
            Region floor = Boundary("포켓 바닥 " + face.Tag, new[] { face }, f);
            if (floor.Count == 1 && Matches(opening, floor[0]))
                return "Blind Pocket · 바닥 Face " + face.Tag + " · 깊이 " +
                    (lower ? level - low : high - level).ToString("G8") + " mm";
        }
        return "비대응 개구부 · 두께 방향 형상 검토";
    }
    static Region SweptCaps(Body b, Frame f, double low, double high)
    {
        Valid(b);
        string id = "Body_" + b.Tag;
        ThicknessChanges(b, f, low, high);
        var bot = Caps(b, f, low);
        var top = Caps(b, f, high);
        Region src = Boundary(id + " 하부", bot, f, true), dst = Boundary(id + " 상부", top, f);
        src.id = id;
        bool mismatch = false, blind = false;
        foreach (Region side in new[] { src, dst })
        {
            Region opposite = side == src ? dst : src;
            foreach (Ring loop in side.Skip(1))
            {
                if (opposite.Skip(1).Any(r => Matches(loop, r)))
                {
                    if (side == src) Log(id + " 관통 개구부 · " + loop.Shape + " " + loop.Center);
                    continue;
                }
                mismatch = true;
                string detail = OpeningMismatch(b, loop, f, side == src, low, high);
                if (detail.StartsWith("Blind Pocket", StringComparison.Ordinal)) blind = true;
                Diagnostic(id + (side == src ? " 하부 " : " 상부 ") + detail + " · " + loop.Shape + " " + loop.Center);
            }
        }
        double a = bot.Sum(t => Area(t)), at = top.Sum(t => Area(t));
        double volume = Volume(new[] { b }), prism = a * (high - low);
        bool sweep = !mismatch && Matches(src, dst) && Math.Abs(a - at) < a * .0001 &&
                     Math.Abs(volume - prism) < Math.Max(.001, prism * .0001);
        Log(id + " A=" + a + " V=" + volume + " min edge=" + b.GetEdges().Min(e => e.GetLength()) +
            " min face=" + b.GetFaces().Min(t => Area(t)) + " 논리 경계=" + Cut.LogicalSides(src[0]) +
            " Sweep=" + sweep);
        if (!sweep)
        {
            string reason = blind ? "Blind Pocket" : mismatch ? "비대응 개구부" : "국부 두께 변화 또는 상하 경계 불일치";
            Diagnostic(id + " " + reason + " · A0=" + a + " A1=" + at + " V=" + volume + " 예상=" + prism);
            throw new InvalidOperationException(id + " " + reason + " · 분할 전 형상을 검토하세요.");
        }
        return src;
    }
    static Design ReadShape(List<Body> bs, Frame f)
    {
        var d = new Design { f = f };
        var bands = new Dictionary<Body, double[]>();
        foreach (Body body in bs)
            bands.Add(body, Band(body, f));
        var groups = bs.GroupBy(b => Math.Round(bands[b][0], 3) + "|" + Math.Round(bands[b][1], 3))
                         .OrderBy(group => bands[group.First()][0]).ToList();
        var table = groups.Select(group => new[] { bands[group.First()][0], bands[group.First()][1],
                                                  group.Sum(b => bands[b][2]) }).ToArray();
        if (groups.Count == 3 && Rules.Layers(table, out d.upper, out d.lower))
        {
            slabs = groups[1].ToList();
            Need(groups.All(g => g.Count == slabs.Count), "세 적층의 분할 수 불일치");
        }
        else
        {
            if (groups.Count != 1)
                foreach (double[] row in table)
                    Diagnostic("별도 두께 구간 · z=" + row[0] + "~" + row[1] + " · A=" + row[2]);
            Need(groups.Count == 1, "적층 불일치 또는 복수 두께 후보입니다. Body를 지정하십시오.");
            slabs = bs.ToList();
        }
        f.o = f.o + f.z * table[0][0];
        f.h = table[table.Length - 1][1] - table[0][0];
        f.Validate();
        Log("O " + f.o + " X " + f.x + " Y " + f.y + " Z " + f.z + " Thickness " + f.h);
        foreach (Body b in slabs)
            d.zones.Add(SweptCaps(b, f, d.lower, f.h - d.upper));
        if (d.upper > 0)
        {
            foreach (int k in new[] { 0, 2 })
            {
                var used = new bool[slabs.Count];
                foreach (Body b in groups[k])
                {
                    Region cap = SweptCaps(b, f, k == 0 ? 0 : f.h - d.upper, k == 0 ? d.lower : f.h);
                    int idx = d.zones.FindIndex(r => Matches(r, cap));
                    Need(idx >= 0 && !used[idx], "Facesheet / Core 접합 불일치 " + b.Tag);
                    used[idx] = true;
                }
            }
        }
        return d;
    }
    static void StockAudit(string action, Frame f, double before)
    {
        var stock = LiveSolids();
        double v = Volume(stock);
        Need(SameVolume(before,v),"분할 전후 전체 Solid 체적 불일치");
        // Only this operation's new directory owns the stock record. An old
        // verified I_PRT can supply the frame even when a new copy was split.
        if (action == "read")
            foreach (string stage in new[]{"ideal","split"})
            {
                if (!File.Exists(FileAt(stage+".stock"))) continue;
                string[] values = File.ReadAllText(FileAt(stage+".stock")).Trim().Split(',');
                Need(values.Length == 2 && stock.Count == int.Parse(values[0],CultureInfo.InvariantCulture) &&
                    SameVolume(double.Parse(values[1],CultureInfo.InvariantCulture),v),"재열기 후 전체 Solid 수 또는 체적 불일치");
                string walls = FileAt(stage+".walls");
                if (File.Exists(walls))
                    foreach (string line in File.ReadAllLines(walls))
                    {
                        string[] pair = line.Split(' ');
                        var c = new Cut { p = P.Parse(pair[0]), d = P.Parse(pair[1]) };
                        Need(stock.All(b=>!BothSides(b,f,c)),"재열기 후 개구면을 가로지르는 Solid 잔존 " + line);
                    }
            }
        Log("전체 Solid 검증 · " + stock.Count + "개 · " + v + " mm³");
        File.WriteAllText(FileAt(action + ".stock"),String.Format(CultureInfo.InvariantCulture,"{0},{1:R}",stock.Count,v));
    }
    // Detect the sweep reference independently of the stock selection. A
    // separate plate can share either skin plane without matching thickness.
    // In a three-layer stack no individual slab spans the full frame.
    static List<Body> SweepMembers(List<Body> candidates, Frame f)
    {
        var full = new List<Body>();
        var layers = new List<Body>();
        var spans = new Dictionary<Body,double[]>();
        foreach (Body b in candidates)
        {
            var faces = Planar(new[]{b});
            var points = faces.SelectMany(face=>face.vertices).Select(p=>f.Local(p).z).ToList();
            if (points.Count == 0) continue;
            double lo = points.Min(), hi = points.Max();
            if (lo < -.001 || hi > f.h+.001 || hi-lo <= .0001) continue;
            double area = faces.Where(t=>Math.Abs(t.n.Dot(f.z))>.999999 &&
                                         Math.Abs(f.Local(t.p).z-lo)<.001).Sum(t=>t.area);
            spans[b] = new[]{lo,hi,area};
            layers.Add(b);
            if (Math.Abs(lo) < .001 && Math.Abs(hi-f.h) < .001) full.Add(b);
        }
        var stack = full.Count > 0 ? full : layers.Count > 0 ? layers : candidates;
        // A small adjacent part can span both outer planes of a sandwich.
        // Compare its cap support with complete, contiguous layer groups.
        // ReadShape will still verify exact upper/core/lower correspondence.
        double best = full.Sum(b=>spans[b][2]);
        var groups = layers.GroupBy(b=>Math.Round(spans[b][0],3)+"|"+Math.Round(spans[b][1],3))
            .Select(g=>new { bodies=g, band=new[]{spans[g.First()][0],spans[g.First()][1],g.Sum(b=>spans[b][2])} })
            .Where(g=>g.band[2] > 0).ToList();
        foreach (var low in groups.Where(g=>Math.Abs(g.band[0])<.001))
        foreach (var mid in groups.Where(g=>Math.Abs(g.band[0]-low.band[1])<.001))
        foreach (var high in groups.Where(g=>Math.Abs(g.band[1]-f.h)<.001 && Math.Abs(g.band[0]-mid.band[1])<.001))
        {
            double up,down;
            if (mid.band[2] <= best || !Rules.Layers(new[]{low.band,mid.band,high.band},out up,out down)) continue;
            best = mid.band[2];
            stack = low.bodies.Concat(mid.bodies).Concat(high.bodies).ToList();
        }
        if (stack.Count != candidates.Count)
            Log("별도 두께 Solid " + (candidates.Count-stack.Count) + "개 · 전체 분할 포함 / 메시 검증 분리");
        return stack;
    }
    static void Shift(Face[] cap, double amount)
    {
        if (Math.Abs(amount) < 1e-8)
            return;
        Need(cap.Length > 0, "Offset 대상 면 없음");
        Tag ft;
        uf.Modl.CreateFaceOffset(amount.ToString("G12", CultureInfo.InvariantCulture), cap.Select(t => t.Tag).ToArray(),
                                 out ft);
    }
    static void MarkSheet(Body body,int layer)
    {
        string key="SheetMat"+layer;
        string[] values=Val(key+"Values").Split(',');
        string[] titles={"THICKNESS_MM","RHO_KG_M3","CP_J_KGK","KX_W_MK","KY_W_MK","KZ_W_MK","SOLAR_ALPHA","IR_EPSILON"};
        var delay=NXOpen.Update.Option.Later;
        body.SetUserAttribute("PL_LAYER",-1,new[]{"CORE","UPPER","LOWER"}[layer],delay);
        body.SetUserAttribute("PL_MATERIAL",-1,Val(key+"Name"),delay);
        foreach(string axis in new[]{"X","Y","Z"})
            body.SetUserAttribute("PL_AXIS_"+axis,-1,Val("Sheet"+axis),delay);
        for(int i=layer==0?1:0;i<titles.Length;i++)
            body.SetUserAttribute("PL_"+titles[i],-1,double.Parse(values[i],CultureInfo.InvariantCulture),delay);
        body.SetUserAttribute("PL_OFFSET_MM",-1,layer==0?0.0:(layer==1?1:-1)*Num("SheetOffset"),NXOpen.Update.Option.Now);
    }
    static void Derived(Design d, List<Body> bodies)
    {
        Frame f = d.f;
        var coreBodies = new List<Body>(slabs);
        var geometry = new Dictionary<Tag,string>();
        foreach (Body core in coreBodies) geometry.Add(core.Tag,"Solid");
        double down = Num("Down"), up = Num("Up"), glue = Num("Glue");
        bool keep=Flag("StandaloneSheets");
        if(keep)
        {
            Need(d.upper==0 && d.lower==0 && Num("SheetOffset")>0,"기존 적층 또는 잘못된 오프셋");
            down=up=glue=0;
        }
        double bot = down + glue, top = f.h - up - glue;
        if (d.upper > 0)
            foreach (Body b in bodies.Where(t => !slabs.Contains(t)))
                b.Blank();
        foreach (var b in coreBodies)
        {
            if (keep) MarkSheet(b,0);
            if (!keep && d.upper == 0)
            {
                Shift(Caps(b, f, 0), -bot);
                Shift(Caps(b, f, f.h), -(up + glue));
            }
            Valid(b);
            foreach (bool high in new[] { false, true })
            {
                Face[] cap = Caps(b, f, high ? top : bot);
                Need(cap.Length > 0, "Core offset 높이 불일치 " + b.Tag);
                double h = high ? up : down;
                double gap = keep ? Num("SheetOffset") : glue + (Val("Surface") == "Outer" ? h : Val("Surface") == "Mid" ? h * .5 : 0);
                foreach (Face t in cap)
                {
                    Tag sh;
                    uf.Modl.ExtractFace(t.Tag, 0, out sh);
                    Body body = BodyOf(sh);
                    Need(body.IsSheetBody, "Extract sheet 실패 " + t.Tag);
                    body.SetName(high ? "UPPER_SHEET" : "LOWER_SHEET");
                    geometry.Add(body.Tag,"Sheet");
                    if (gap > 0)
                        Shift(body.GetFaces(), gap);
                    if(keep) MarkSheet(body,high?1:2);
                    Need(Caps(body, f, high ? top + gap : bot - gap).Length > 0, "Shell offset 위치 불일치 " + t.Tag);
                }
            }
        }
        double actual = Volume(coreBodies);
        Log("Derived Core Volume " + actual);
        Need(Math.Abs(actual - d.Area * (keep?f.h:Num("Core"))) < .01 * actual, "Core 체적 불일치");
        // Persist the exact collection indices for the new work part. NX
        // object tags are session-local. Split tools and hardware can still
        // be present in this part and must not become FEM geometry.
        var selected = new List<string>();
        Body[] entries = part.Bodies.ToArray();
        for (int i = 0; i < entries.Length; ++i)
            if (geometry.ContainsKey(entries[i].Tag))
                selected.Add((i+1).ToString(CultureInfo.InvariantCulture) + "," + geometry[entries[i].Tag]);
        Need(selected.Count == geometry.Count, "FEM 대상 Body 누락");
        File.WriteAllLines(FileAt("derive.geometry"), selected.ToArray(), Encoding.UTF8);
        StopIfRequested();
        Log("FEM 적층 PRT 저장과 닫기 · " + part.FullPath);
        Save(part);
    }
    // Keep face geometry, not cached NX objects. A successful split can
    // replace every feature/face tag, even on a body which did not change.
    sealed class ExistingFace
    {
        public Tag tag;
        public Face.FaceType kind;
        public bool planar;
        public P point, normal, center, extent;
        double radius;
        public ExistingFace(Face face)
        {
            tag=face.Tag;
            kind=face.SolidFaceType;
            planar=kind==Face.FaceType.Planar;
            int type,sign;
            double extra;
            var p=new double[3]; var n=new double[3]; var box=new double[6];
            uf.Modl.AskFaceData(tag,out type,p,n,box,out radius,out extra,out sign);
            point=V(p);
            normal=planar ? V(n).Unit : V(n);
            P low=new P(box[0],box[1],box[2]), high=new P(box[3],box[4],box[5]);
            center=(low+high)*.5;
            extent=high-low;
        }
        public bool SamePlane(ExistingFace other)
        {
            return planar && other.planar && normal.Cross(other.normal).Len<1e-9 &&
                   Math.Abs(normal.Dot(point-other.point))<1e-7;
        }
        public Face Current()
        {
            // Most original tags survive. Check cheap tags first and stop
            // querying bodies as soon as the live support is confirmed.
            // Never retain NX wrappers across a commit or an undo.
            var faces=new List<Face>();
            foreach(Body body in LiveSolids())
            {
                foreach(Face current in body.GetFaces())
                {
                    if(current.Tag==tag && current.SolidFaceType==kind &&
                        (!planar || SamePlane(new ExistingFace(current))))return current;
                    faces.Add(current);
                }
            }
            Face match=null;
            double best=double.MaxValue;
            foreach (Face face in faces)
            {
                if(face.SolidFaceType!=kind)continue;
                var next=new ExistingFace(face);
                if (planar ? !SamePlane(next) :
                    (Math.Abs(next.radius-radius)>.000001 || (next.center-center).Len>.00001 ||
                     (next.extent-extent).Len>.00001)) continue;
                double score=(next.center-center).Len;
                if (score<best) { best=score; match=face; }
            }
            return match;
        }
        public Frame Basis()
        {
            if (!planar) return new Frame { o=center,h=1 };
            P helper=Math.Abs(normal.x)<.8 ? new P(1,0) : new P(0,1);
            P along=normal.Cross(helper).Unit;
            return new Frame {o=point,x=along,y=normal,z=along.Cross(normal),h=1};
        }
        public Cut Wall(Frame f)
        {
            if (!planar || f==null || Math.Abs(normal.Dot(f.z))>1e-8) return null;
            return new Cut { p=f.Local(point).Flat, d=new P(-normal.Dot(f.y),normal.Dot(f.x)).Unit.Canon,
                             why="wall Face "+tag };
        }
    }
    static List<ExistingFace> OriginalFaces(List<Body> stock)
    {
        var tools=new List<ExistingFace>();
        var planes=new List<ExistingFace>();
        var seen=new Dictionary<Tag,bool>();
        System.Action<Face> add=delegate(Face face)
        {
            if (seen.ContainsKey(face.Tag)) return;
            seen[face.Tag]=true;
            var item=new ExistingFace(face);
            // One infinite support suffices for exactly coincident planar
            // faces, including the same wall in all three sandwich layers.
            if (item.planar)
            {
                if(planes.Any(t=>t.SamePlane(item)))return;
                planes.Add(item);
            }
            tools.Add(item);
        };
        foreach (Body b in stock)
        {
            StopIfRequested();
            var faces=b.GetFaces();
            if (Flag("AllFaces"))
            {
                foreach (Face face in faces) add(face);
                continue;
            }
            // Read the original inner loops independently of panel naming,
            // the chosen FEM body IDs, thickness, opposing caps or sweepability.
            var groups=new List<List<Face>>();
            var basis=new List<ExistingFace>();
            foreach (Face face in faces)
            {
                if (face.SolidFaceType!=Face.FaceType.Planar) continue;
                var side=new ExistingFace(face);
                int i=basis.FindIndex(old=>old.SamePlane(side));
                if (i<0) { i=groups.Count; groups.Add(new List<Face>()); basis.Add(side); }
                groups[i].Add(face);
            }
            for (int i=0;i<groups.Count;i++)
            {
                var group=groups[i];
                Frame axes=basis[i].Basis();
                Frame cap=new Frame {o=axes.o,x=axes.x,y=axes.z*(-1),z=axes.y,h=1};
                try { Boundary("원본 Face "+group[0].Tag,group.ToArray(),cap,false,add); }
                catch (Exception error)
                {
                    Log("원본 면 경계 확인 · "+group[0].Tag+" · "+error.Message);
                    if (group.Count>1)
                        foreach (Face face in group)
                            try { Boundary("원본 Face "+face.Tag,new[]{face},cap,false,add); }
                            catch (Exception e) { Log("원본 Face "+face.Tag+" · "+e.Message); }
                }
            }
        }
        // Curved tools cannot be reconstructed as planes. Use their original
        // faces first, then resolve planar fragments by their exact supports.
        return tools.OrderBy(t=>t.planar ? 1 : 0).ToList();
    }
    static void CommitFace(Face face)
    {
        var builder=part.Features.CreateSplitBodyBuilderUsingCollector(null);
        try
        {
            var tool=builder.BooleanTool;
            tool.ToolOption=NXOpen.GeometricUtilities.BooleanToolBuilder.BooleanToolType.FaceOrPlane;
            tool.FacePlaneTool.ToolFaces.FaceCollector.ReplaceRules(
                new SelectionIntentRule[]{part.ScRuleFactory.CreateRuleFaceDumb(new[]{face})},false);
            // Do this only after selecting the tool. The target list is a new
            // Ctrl+A on each pass, including all descendants of previous cuts.
            Body[] all=LiveSolids().ToArray();
            var collector=part.ScCollectors.CreateCollector();
            collector.ReplaceRules(new SelectionIntentRule[]{part.ScRuleFactory.CreateRuleBodyDumb(all,false)},false);
            builder.TargetBodyCollector=collector;
            Log("Ctrl+A · Face "+face.Tag+" · "+all.Length+"개 · "+String.Join(",",all.Select(b=>b.Tag.ToString()).ToArray()));
            builder.CommitFeature();
        }
        finally { builder.Destroy(); }
    }
    static List<Body> UseActualFace(SplitStock stock, Frame f, Cut c, ExistingFace tool)
    {
        string name="기존 Face "+tool.tag;
        var mark=session.SetUndoMark(Session.MarkVisibility.Invisible,name);
        try
        {
            Face face=tool.Current();
            if (face!=null)
            {
                CommitFace(face);
                var updated=stock.Check(f,c,stock.panel);
                if (updated!=null) return updated;
                Log(name+" · 전체 관통 여부 또는 Body 소속 다시 확인");
            }
            else Log(name+" · 원래 면 태그 소실");
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception e) { Log(name+" · "+e.Message); }
        session.UndoToMark(mark,name);
        return null;
    }
    static void FacePass(List<Body> targets, Frame panel, List<ExistingFace> tools,
                         List<Cut> walls, List<string> issues)
    {
        foreach (var tool in tools)
        {
            StopIfRequested();
            string name="Split wall Face "+tool.tag;
            Log(name);
            var mark=session.SetUndoMark(Session.MarkVisibility.Invisible,name);
            var membership=targets.Select(b=>b.Tag).ToArray();
            try
            {
                // In this face-local basis x is in the face, y is the actual
                // normal and z is the through direction of the fallback sheet.
                var f=tool.Basis();
                var c=new Cut { p=new P(),d=new P(1,0),why=name };
                var stock=new SplitStock(targets,f,c,!tool.planar);
                var cells=UseActualFace(stock,f,c,tool);
                if (cells==null && tool.planar && stock.expected>0)
                {
                    Log("Face no split / sheet cutter · "+tool.tag);
                    cells=WholeSplit(stock,f,c,true);
                    if (cells==null && stock.tags.Length>1) cells=IndividualSplit(stock,f,c,issues);
                }
                if (cells==null && stock.expected==0)
                {
                    Log(name+" · NX에서 분할된 영역 없음");
                    // An unsuccessful NX feature may have retired wrappers
                    // before rollback even when no solid crossed the plane.
                    targets.Clear();
                    targets.AddRange(Recover(membership));
                    continue;
                }
                Need(cells!=null,"교차 Solid 미분할");
                Cut wall=tool.Wall(panel);
                if (wall!=null && cells.Count>membership.Length) walls.Add(wall);
                targets.Clear();
                targets.AddRange(cells);
                Log(name+" · 전체 "+stock.tags.Length+" → "+LiveSolids().Count);
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception e)
            {
                // Undo only this tool. Never discard a previous successful face
                // or skip the remaining faces on a bad/unusable intersection.
                session.UndoToMark(mark,name);
                targets.Clear();
                targets.AddRange(Recover(membership));
                string why="분할 실패 · Face "+tool.tag+" · "+e.Message;
                Diagnostic(why);
                issues.Add(why);
            }
        }
    }
    static void CAD(string action)
    {
        bool ideal = action == "ideal", edit = action == "split" || ideal, derive = action == "derive";
        Need(edit || derive || action == "read" || action=="stock", "지원하지 않는 FEM 작업");
        part = Open(Val("Source"));
        CheckUnits();
        if (!ideal && (edit || derive))
        {
            string file = Val("Output");
            Need(!File.Exists(file), "출력 파일이 존재합니다.");
            using (PartSaveStatus status = part.SaveAs(file))
                Need(status == null || status.NumberUnsavedParts == 0, "Save As 실패");
            Need(String.Equals(Path.GetFullPath(part.FullPath), Path.GetFullPath(file),
                               StringComparison.OrdinalIgnoreCase), "FEM 복사본 확인 실패");
        }
        if (action=="stock")
        {
            var saved=LiveSolids();
            Need(saved.Count>0,"저장한 Solid 없음");
            foreach (Body body in saved) Valid(body);
            StockAudit(action,null,Volume(saved));
            return;
        }
        var live=LiveSolids();
        if (ideal && live.Count==0) { SkipPart("로컬 Solid 없음"); return; }
        string frameFile = Val("FrameFile");
        if (frameFile == "" && (action == "read" || derive))
            foreach (string prev in new[] { "ideal", "split", "read" })
                if (File.Exists(FileAt(prev + ".boundary")))
                {
                    frameFile = FileAt(prev + ".boundary");
                    break;
                }
        // Take the tool inventory before attempting any FEM interpretation.
        var tools=edit ? OriginalFaces(live) : new List<ExistingFace>();
        var bs=live.ToList();
        Frame f=null;
        Design result=null;
        var issues=new List<string>();
        double stockBefore=Volume(live);
        bool accessory=ideal && Val("Bodies")=="" && !Rules.PanelBody(Path.GetFileNameWithoutExtension(Val("Source")));
        try
        {
            bs=Select(true);
            accessory |= ideal && bs.Count==0;
            if (bs.Count==0) bs=live.ToList();
            f=derive && Flag("StandaloneSheets") ?
                new Frame{x=P.Parse(Val("SheetX")),y=P.Parse(Val("SheetY")),z=P.Parse(Val("SheetZ")),h=1} :
                frameFile!="" && !ideal ? Design.Read(frameFile).f : Axis.Detect(Planar(bs), Flag("Flip"));
            if (edit && bs.Count>1 && Val("Bodies")=="") bs=SweepMembers(bs,f);
            result=ReadShape(bs,f);
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception e)
        {
            if (!edit) throw;
            // Probe failure does not prevent a CAD edit. Keep the error for
            // the FEM eligibility decision AFTER all tool faces have run.
            Diagnostic("FEM 사전 검사 · "+e.Message);
            issues.Add(e.Message);
            bs=live.ToList();
        }
        if (edit)
        {
            int openingCount=result==null ? 0 : (int)result.zones.Sum(zone=>zone.Count-1);
            int initial=bs.Count;
            double before=Volume(bs);
            if (Flag("OpeningsOnly") && tools.Count==0 && openingCount==0)
                throw new InvalidOperationException("남은 관통 개구부가 없습니다. 이미 분할되었거나 메워진 형상입니다.");
            Log("기존 분할면 "+tools.Count+"개 · 시작 Solid "+live.Count+"개");
            var walls=new List<Cut>();
            FacePass(bs,f,tools,walls,issues);
            if (accessory && tools.Count==0) { SkipPart("FEM 대상 외 부속품 · 분할 도구 없음"); return; }
            if (accessory) issues.Add("부속품 · 패널 FEM 제외");
            if (issues.Count==0)
            {
                try
                {
                    // The support planes already cut the full stock. Never
                    // run the scored opening planner over those faces again.
                    result=ReadShape(bs,f);
                    bool unsupported=result.zones.Any(r=>r.Count>1);
                    bool hasPlanes=tools.Any(t=>t.planar);
                    if (unsupported || !Flag("AllFaces") && (!hasPlanes || !String.IsNullOrWhiteSpace(Val("Lines"))))
                    {
                        bs=Supplemental(bs,f,result,hasPlanes);
                        result=ReadShape(bs,f);
                    }
                    Need(SameVolume(before,Volume(bs)),"분할 전후 패널 체적 불일치");
                    int remaining=(int)result.zones.Sum(r=>r.Count-1);
                    if (remaining!=0) throw new InvalidOperationException("FEM 미분할 개구부 "+remaining+"개");
                    SaveWallCuts(walls.Where(c=>c.SharedBoundary(result)).ToList());
                    Log("관통 개구부 "+openingCount+" → "+remaining+" · Solid "+initial+" → "+bs.Count);
                    File.WriteAllText(FileAt(action+".openings"),openingCount+","+remaining+","+initial+","+bs.Count);
                    var ids = new List<string>();
                    int n=0;
                    foreach (Body body in LiveSolids())
                    {
                        ++n;
                        if (bs.Any(b=>b.Tag==body.Tag)) ids.Add("B"+n);
                    }
                    Need(ids.Count==bs.Count,"분할 후 대상 Body 확인 실패");
                    File.WriteAllText(FileAt(action+".bodies"),String.Join(",",ids.ToArray()));
                }
                catch (OperationCanceledException) { throw; }
                catch (Exception e) { issues.Add(e.Message); }
            }
            StopIfRequested();
            foreach (Body body in LiveSolids()) Valid(body);
            StockAudit(action,f,stockBefore);
            Save(part);
            if (issues.Count!=0)
            {
                string detail=String.Join(Environment.NewLine,issues.ToArray());
                File.AppendAllText(FileAt(action+".warnings.txt"),detail+Environment.NewLine,Encoding.UTF8);
                Diagnostic("CAD 저장 · FEM 제외 · "+detail);
                if (!ideal) throw new InvalidOperationException("분할 사본 저장 · FEM 제외 · "+detail);
                File.WriteAllText(FileAt("ideal.status"),"cad_only");
                return;
            }
        }
        if (action == "read") StockAudit(action,f,stockBefore);
        result.Write(FileAt(action + ".boundary"));
        File.WriteAllText(FileAt(action + ".validation"), String.Format(CultureInfo.InvariantCulture,
            "{0},{1:R},{2:R},{3:R}", bs.Count, Volume(bs), result.Area, result.f.h));
        if (derive)
            Derived(result, bs);
        if (ideal) File.WriteAllText(FileAt("ideal.status"), "ok");
    }
    // Optional subdivisions for circles and unstructured outlines, only
    // after the last real face. This transaction never owns earlier cuts.
    static List<Body> Supplemental(List<Body> bs, Frame f, Design result, bool hasPlanes)
    {
        int openingCount=(int)result.zones.Sum(r=>r.Count-1);
        string manual=Flag("AllFaces") ? "" : Val("Lines");
        var plans = new List<List<Cut>>();
        foreach (Region r in result.zones)
        {
            StopIfRequested();
            if (hasPlanes && r.Count==1 && String.IsNullOrWhiteSpace(manual)) continue;
            if (r.Skip(1).Any(loop=>loop.walls!=null && loop.walls.Count>0)) continue;
            bool alreadyMapped = r.Count == 1 && Cut.LogicalSides(r[0]) == 4 && ConvexCorners(r[0]);
            if ((alreadyMapped || Flag("OpeningsOnly") && r.Count == 1) && String.IsNullOrWhiteSpace(manual))
            {
                Log(r.id + " · 4개 논리 경계 유지");
                continue;
            }
            var local = Cut.Alternatives(r, Num("Size"), Num("MinSize"), Num("QuadAR"),
                true, Flag("CutOutline") && !hasPlanes, manual, Log);
            // Combine ranked alternatives without a Cartesian product.
            // A zone with one valid plan retains it on every retry.
            while (plans.Count < local.Count)
                plans.Add(plans.Count == 0 ? new List<Cut>() : new List<Cut>(plans[0]));
            for (int i = 0; i < plans.Count; ++i)
                foreach (Cut tool in local[i < local.Count ? i : 0])
                {
                    int same = tool.path != null ? -1 : plans[i].FindIndex(old => old.path == null &&
                        Math.Abs(old.d.Det(tool.d)) < 1e-8 && Math.Abs(old.Side(tool.p)) < .00001);
                    if (same < 0) plans[i].Add(tool);
                    // A gap or frame from another region can coincide
                    // with a wall. Keep the wall for the post-save audit.
                    else if (WallTool(tool) && !WallTool(plans[i][same])) plans[i][same] = tool;
                }
        }
        if (plans.Count > 0)
            bs = Partition(bs.Select(b => b.Tag).ToArray(), f, openingCount, plans);
        return bs;
    }
    static void SkipPart(string reason)
    {
        Log("패널 분할 제외 · " + reason);
        File.WriteAllText(FileAt("ideal.status"), "skip");
    }
    static bool ConvexCorners(Ring ring)
    {
        var idx = Cut.Corners(ring);
        for (int i = 0; i < idx.Count; ++i)
        {
            P a = ring[idx[(i + idx.Count - 1) % idx.Count]], b = ring[idx[i]], c = ring[idx[(i + 1) % idx.Count]];
            if ((b - a).Det(c - b) <= 1e-7) return false;
        }
        return idx.Count >= 3;
    }
    static List<Body> Recover(Tag[] tags)
    {
        List<Body> bodies = new List<Body>();
        Body[] local = part.Bodies.ToArray();
        foreach (Tag tag in tags)
        {
            Body b = local.FirstOrDefault(x => x.Tag == tag && x.IsSolidBody);
            Need(b != null, "분할 전 Body 복원 실패 " + tag);
            bodies.Add(b);
        }
        return bodies;
    }
    static bool WallTool(Cut c)
    {
        return c.why.StartsWith("wall Face ") || c.why.StartsWith("corner Face ") || c.why == "opening";
    }
    static void SaveWallCuts(List<Cut> walls)
    {
        foreach (Cut c in walls)
            File.AppendAllText(FileAt(Val("Action") + ".walls"), c.p + " " + c.d + Environment.NewLine,Encoding.UTF8);
    }
    static List<Body> Partition(Tag[] tags, Frame f, int openings, List<List<Cut>> plans)
    {
        const string id = "패널 전체";
        Need(plans.Count > 0, id + " · 안전한 분할안 없음");
        double before = Volume(Recover(tags));
        Exception last = null;
        int fallback = -1, best = int.MaxValue;
        for (int i = 0; i <= plans.Count; ++i)
        {
            StopIfRequested();
            bool replay = i == plans.Count;
            if (replay && fallback < 0) break;
            int candidate = replay ? fallback : i;
            var cells = Recover(tags);
            string name = id + " Split " + (candidate + 1);
            Log(name + " · 도구 " + plans[candidate].Count);
            var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, name);
            try
            {
                Split(cells, f, plans[candidate]);
                double after = Volume(cells);
                Need(Math.Abs(after - before) < Math.Max(.001, before * 1e-5), "영역 체적 불일치");
                var local = new Frame { o = f.o, x = f.x, y = f.y, z = f.z, h = f.h };
                Design checkedCells = ReadShape(cells, local);
                if (Flag("CutHoles") && openings > 0)
                    Need(checkedCells.zones.Count > 1 && checkedCells.zones.All(r => r.Count == 1),
                         id + " · 미분할 관통 개구부가 남아 있습니다.");
                var walls = plans[candidate].Where(WallTool).ToList();
                foreach (Cut c in walls)
                    Need(c.path == null && c.SharedBoundary(checkedCells), "개구면 전체 분할 경계 누락 " + c);
                int unstructured = checkedCells.zones.Where(r => r.Count != 1 || Cut.LogicalSides(r[0]) != 4 ||
                                                                 !ConvexCorners(r[0])).ToList().Count;
                if (unstructured == 0)
                {
                    SaveWallCuts(walls);
                    return cells;
                }
                if (unstructured < best)
                {
                    best = unstructured;
                    fallback = candidate;
                }
                if (replay || (i + 1 == plans.Count && unstructured == best))
                {
                    string warning = id + " · " + unstructured + "개 영역은 Conforming QUAD 필요 · Sweep 형상 확인";
                    Log(warning);
                    SaveWallCuts(walls);
                    File.AppendAllText(FileAt(Val("Action") + ".warnings.txt"), warning + Environment.NewLine, Encoding.UTF8);
                    return cells;
                }
                Log(name + " · 비정형 영역 " + unstructured + "개 · 다음 분할안 비교");
            }
            catch (OperationCanceledException)
            {
                session.UndoToMark(mark, name);
                throw;
            }
            catch (Exception ex)
            {
                Log(name + " · 분할 취소 · " + ex.Message);
                last = ex;
            }
            session.UndoToMark(mark, name);
            Need(Math.Abs(Volume(Recover(tags)) - before) <= Math.Max(.001, before * 1e-5),
                 "재분할 전 원본 체적 복원 실패");
        }
        throw new InvalidOperationException(id + " 분할안 검증 실패 · " + (last == null ? "안전한 후보 없음" : last.Message));
    }
    static int[] Integers(string l)
    {
        return l.Split(new[] { ',' }).Select(t => int.Parse(t)).ToArray();
    }
#if PANEL_FEM
    static string femStage = "";
    // Only the progress snapshot is best effort. The next Stage updates
    // it again. Do not retry a committed mesh or skip its quality checks.
    static void PublishStage()
    {
        try { File.WriteAllText(FileAt(Val("Action")+".stage"),femStage,Encoding.UTF8); }
        catch (System.IO.IOException) { }
        catch (System.UnauthorizedAccessException) { }
    }
    static void Stage(string text)
    {
        femStage = text;
        Log(text);
        PublishStage();
        StopIfRequested();
    }
    // Keep the last call in memory inside tight loops. A caught NX failure
    // flushes it to disk before returning control to the run_journal host.
    static void RecordFemFailure()
    {
        try
        {
            Log("실패 단계 · " + femStage);
            PublishStage();
        }
        catch (Exception) { } // Keep the original NX error and its number.
    }
    static void ReleaseBuilder(System.Action destroy, bool committed, string context)
    {
        if (committed)
        {
            femStage = context + " · Destroy";
            destroy();
            return;
        }
        // Report the original creation or CommitMesh error if cleanup fails.
        try { destroy(); }
        catch (Exception e)
        {
            try { Log("실패 후 Destroy · " + e.Message); } catch (Exception) { }
        }
    }
    static bool LinearName(string value, bool solid)
    {
        if (String.IsNullOrWhiteSpace(value)) return false;
        string n = value.ToUpperInvariant().Replace("(","").Replace(")","").Replace(" ","").Replace("-","");
        return solid ? n=="CHEXA8" || n=="HEXA8" || n=="HEX8" : n=="CQUAD4" || n=="QUAD4";
    }
    static string Norm(string s)
    {
        return new string(s.ToUpperInvariant().Where(k => Char.IsLetterOrDigit(k)).ToArray())
            .Replace("³", "3")
            .Replace("²", "2");
    }
    static void MatingStatus(string state, int count, string detail)
    {
        string line = state + "|" + count + "|" + detail.Replace('|','/').Replace('\r',' ').Replace('\n',' ');
        File.WriteAllText(FileAt("nx-mating.txt"),line,Encoding.UTF8);
        Log("NX Mesh Mating · " + line);
    }
    static int CountMates(FemPart fem)
    {
        int count = 0;
        foreach (var control in fem.BaseFEModel.MeshControls.ToArray())
            if (control is MeshMate) count++;
        return count;
    }
    // NX 2007 introduced the noSkippedFacePairs out parameter. Never run a second
    // commit after an error, as the first call may already have edited the FEM.
    static MeshMate[] CommitMates(MMCCreateBuilder builder, out string detail)
    {
        var method = typeof(MMCCreateBuilder).GetMethod("CommitMmcsAndReturnStatus",
            new System.Type[] { typeof(bool).MakeByRefType() });
        if (method==null)
        {
            detail = "Glue Coincident · NX에서 생략된 면 쌍 정보 미제공";
            return builder.CommitMmcs();
        }
        object[] args = new object[] { false };
        MeshMate[] mates;
        try { mates = (MeshMate[])method.Invoke(builder,args); }
        catch (System.Reflection.TargetInvocationException e) { throw e.InnerException ?? e; }
        Need((bool)args[0], "NX가 접촉면 쌍 일부를 건너뜀");
        detail = "Glue Coincident · NX 검색 결과 생략된 면 쌍 없음";
        return mates;
    }
    static void CreateMating(FemPart fem, List<Body> geometry)
    {
        const string name = "NX Mesh Mating";
        Stage(name + " · CAE Body 확인");
        int solids=geometry.Count;
        string scope="전체 Solid · ";
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible,name);
        int count;
        string detail;
        try
        {
            fem.BaseFEModel.UpdateFemodel();
            var bodies=SweepBodies(fem,solids);
            int targets=bodies.Length;
            Stage(name + " · " + scope + "Glue Coincident · CAE Body " + targets);
            var builder = fem.BaseFEModel.MeshControls.CreateMmcCreateBuilder(null);
            bool committed = false;
            try
            {
                builder.Type = MMCCreateBuilder.Types.AutoCreate;
                builder.MeshMatingOption = MMCCreateBuilder.MeshMatingType.GlueCoincident;
                builder.FaceSearchOption = MMCCreateBuilder.FaceSearchType.AllPairs;
                // Keep the tolerance in mm consistent with node readback.
                builder.DistTolerance.RightHandSide = "0.0001";
                var selection = builder.AutoSelection;
                foreach (var body in bodies)
                {
                    Need(selection.Add(body), "CAE Body 선택 실패 " + body.Tag);
                }
                Need(selection.Size==targets, "CAE Body 선택 수 불일치");
                Stage(name + " · CommitMmcs");
                MeshMate[] mates = CommitMates(builder,out detail);
                committed = true;
                Need(mates!=null, "NX MeshMate 결과 누락");
                count = mates.Length;
                Need(count>0 || solids==1, "분할된 코어의 일치하는 접촉면 쌍 없음");
                foreach (var mate in mates) Need(mate!=null,"생성된 MeshMate 누락");
            }
            finally { ReleaseBuilder(builder.Destroy,committed,name); }
            Stage(name + " · MeshControls 확인");
            fem.BaseFEModel.UpdateFemodel();
            Need(CountMates(fem)==count, "생성된 MeshMate 수 불일치");
        }
        catch (Exception ex)
        {
            var native = ex as NXException;
            if (ex is OperationCanceledException || ex is IOException || (native!=null && native.ErrorCode==906)) throw;
            Log(femStage + " · " + ex);
            session.UndoToMark(mark,name);
            MatingStatus("FALLBACK",0,scope + (native==null ? "" : "NX " + native.ErrorCode + " · ") + ex.Message);
            return;
        }
        finally { session.DeleteUndoMark(mark,name); }
        if (count==0) MatingStatus("SINGLE",0,"코어 1개 · 일치하는 접촉면 쌍 없음");
        else MatingStatus("CREATED",count,scope+detail);
    }
    static void VerifyMating(FemPart fem)
    {
        Stage("NX Mesh Mating · 저장된 MeshMate 확인");
        string[] row = File.ReadAllText(FileAt("nx-mating.txt")).Split('|');
        Need(row.Length==3, "NX Mesh Mating 기록 오류");
        if (row[0]=="FALLBACK" || row[0]=="DISABLED" || row[0]=="SINGLE")
        {
            Need(row[1]=="0","NX Mesh Mating 개수 오류");
            return;
        }
        int count;
        Need((row[0]=="CREATED" || row[0]=="VERIFIED"), "NX Mesh Mating 상태 오류");
        Need(int.TryParse(row[1],out count) && count>0, "NX Mesh Mating 개수 오류");
        int actual = CountMates(fem);
        Need(count==actual, "저장 후 MeshMate 수 불일치 · 예상 " + count + " · 실제 " + actual);
        MatingStatus("VERIFIED",actual,row[2]);
    }
    static void Fem()
    {
        Need(Flag("NativeSweep") && Flag("MeshOnly") && Flag("Mating"),
             "전체 Solid 3D Swept Mesh 설정이 필요합니다.");
        Need(IsSpaceThermal(Val("Solver")) && Norm(Val("Analysis"))=="THERMAL",
             "Space Systems Thermal · Solver 설정 오류");
        string path=Val("Output");
        Need(!String.IsNullOrWhiteSpace(path) && path.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)
             && !File.Exists(path),"새 FEM 출력 경로를 확인하세요.");
        Need(!String.Equals(Path.GetFileNameWithoutExtension(path),Path.GetFileNameWithoutExtension(Val("WorkPart")),
                            StringComparison.OrdinalIgnoreCase),"FEM과 I_PRT가 같은 기본 이름을 사용합니다.");
        Stage("I_PRT 열기 · "+Val("WorkPart"));
        Part master = Open(Val("WorkPart"));
        part = master;
        CheckUnits();
        var geometry = new List<Body>();
        foreach (Body body in master.Bodies.ToArray())
            if (body.IsSolidBody && !body.IsOccurrence) geometry.Add(body);
        Need(geometry.Count>0,"I_PRT에 자체 Solid가 없습니다.");
        Stage("Space Systems Thermal · 전체 Solid "+geometry.Count+"개 · "+path);
        FemPart fem=ThermalTemplate(path);
        Stage("FEM 생성 옵션 · "+geometry.Count+" Body");
        using (FemSynchronizeOptions sync = fem.NewFemSynchronizeOptions())
        using (FemCreationOptions opt = fem.NewFemCreationOptions())
        {
            opt.SetAutoGenIdeal(false);
            opt.SetCadData(master,"");
            sync.SetAllSynchronizeFlags(false);
            opt.SetGeometryOptions(FemCreationOptions.UseBodiesOption.SelectedBodies,geometry.ToArray(),sync);
            opt.SetSolverOptions(Val("Solver"),Val("Analysis"),BaseFemPart.AxisymAbstractionType.None);
            opt.SetDescription(new string[0]);
            Stage("FinalizeCreation");
            fem.FinalizeCreation(opt);
        }
        Need(SamePath(fem.FullPath,path),"FEM 생성 경로 불일치");
        Stage("FEM 작업 파트 지정");
        fem.SetFemAsWork();
        ThermalReadback(fem,false);
        ConfigureSweepPolygon(fem,geometry.Count);
        if(geometry.Count==1) MatingStatus("SINGLE",0,"단일 Solid");
        else
        {
            CreateMating(fem,geometry);
            Need(CountMates(fem)>0,"Mesh Mating 실패 · nx-mating.txt 확인");
        }
        CheckSweepEmpty(fem);
        SearchSweep(fem,geometry);
        Stage("Space Systems Thermal · 3D Swept Mesh FEM 저장과 닫기 · "+path);
        Save(fem);
    }

    static void Verify()
    {
        Stage("FEM 재열기 · "+Val("Source"));
        FemPart fem = OpenDocument(Val("Source"), true) as FemPart;
        Need(fem != null, "FEM 다시 열기 실패");
        string expected = Val("WorkPart");
        Need(File.Exists(expected), "FEM 참조 PRT가 없습니다. " + expected);
        Stage("FEM 연결 PRT 검증");
        var linked = fem.AssociatedCadPart;
        string actualPath = linked == null ? fem.FullPathForAssociatedCadPart : linked.FullPath;
        Need(SamePath(actualPath, expected), "FEM 참조 PRT 불일치 · 예상 " + expected + " · 실제 " + actualPath);
        Log("FEM 참조 확인 · " + actualPath);
        VerifyMating(fem);
        VerifySweep(fem);
    }
    // The 3D Swept command consumes polygon bodies in the new FEM, not CAD
    // faces, precomputed QUADs or a layer part. Read the actual HEX8 topology
    // twice, once before Save and once in a fresh run_journal process.
    static string R(double value) { return value.ToString("R", CultureInfo.InvariantCulture); }
    static bool IsSpaceThermal(string name)
    {
        string key=Norm(name ?? "");
        return key=="NXSPACESYSTEMSTHERMAL" || key=="SIMCENTERSPACESYSTEMSTHERMAL" ||
               key=="SIMCENTER3DSPACESYSTEMSTHERMAL" || key=="SPACESYSTEMSTHERMAL";
    }
    static void ThermalReadback(FemPart fem, bool verify)
    {
        Need(fem.PartUnits==BasePart.Units.Millimeters,"Space Systems Thermal · FEM 길이 단위가 mm가 아닙니다.");
        string solver,analysis;
        fem.GetSolverAndAnalysisType(out solver,out analysis);
        Need(IsSpaceThermal(solver) && Norm(analysis ?? "")=="THERMAL",
             "Space Systems Thermal 설정 불일치 · "+solver+" / "+analysis);
        string line=solver+"|"+analysis;
        string file=FileAt("sweep-template.txt");
        if (verify) Need(File.ReadAllText(file).Trim()==line,"재열기 후 Solver 불일치");
        else File.WriteAllText(file,line,Encoding.UTF8);
        Log("FEM Solver · "+solver+" / "+analysis);
    }
    const string MetricSpaceFile="femspacesysthermalmetric.fem";
    static void TemplateTrace(string message)
    {
        File.AppendAllText(FileAt("template-search.txt"),message+Environment.NewLine,Encoding.UTF8);
    }
    // Read only actual displayed names for metric non-blank FEM templates.
    static string CatalogName(){
        var b=session.Parts.FileNew();
        string found=null;
        try{
            b.ApplicationName="FemTemplate";
            b.UseBlankTemplate=false;
            b.Units=NXOpen.Part.Units.Millimeters;
            var method=b.GetType().GetMethod("GetTemplates",System.Type.EmptyTypes);
            if(method==null)return null;
            var entries=method.Invoke(b,null) as System.Collections.IEnumerable;
            if(entries==null)return null;
            bool conflict=false;
            foreach(object item in entries){
                if(item==null)continue;
                try{
                    var kind=item.GetType();
                    var units=kind.GetMethod("GetUnits",System.Type.EmptyTypes);
                    var blank=kind.GetMethod("IsBlank",System.Type.EmptyTypes);
                    var label=kind.GetMethod("GetName",System.Type.EmptyTypes);
                    if(units==null||blank==null||label==null)continue;
                    if(!Object.Equals(units.Invoke(item,null),NXOpen.Part.Units.Millimeters) ||
                       !Object.Equals(blank.Invoke(item,null),false))continue;
                    string value=Convert.ToString(label.Invoke(item,null)).Trim();
                    if(!IsSpaceThermal(value.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)?value.Substring(0,value.Length-4):value))continue;
                    if(found!=null&&found!=value)conflict=true;
                    found=value;
                }catch(Exception ex){TemplateTrace("Catalog item "+ex.Message);}
                finally{var d=item as IDisposable;if(d!=null)d.Dispose();}
            }
            return conflict?null:found;
        }catch(Exception e){TemplateTrace("Catalog "+e.Message);return null;}
        finally{ReleaseBuilder(b.Destroy,false,"Template list");}
    }
    static string InstalledSpaceTemplate()
    {
        var folders=new List<string>();
        if(!String.IsNullOrWhiteSpace(Val("NxInstallRoot"))) folders.Add(Path.Combine(Val("NxInstallRoot"),"SIMULATION","templates"));
        if(Path.DirectorySeparatorChar=='\\')
            folders.Add(@"C:\Program Files\Siemens\NX2007\SIMULATION\templates");
        foreach(string key in new[]{"UGII_BASE_DIR","UGII_ROOT_DIR","UGII_TEMPLATE_DIR"})
        {
            foreach(string raw in (Environment.GetEnvironmentVariable(key)??"").Split(';'))
            {
                string root=raw.Trim().Trim('"');
                if(String.IsNullOrWhiteSpace(root)) continue;
                if(key=="UGII_ROOT_DIR") root=Path.Combine(root,"..");
                folders.Add(key=="UGII_TEMPLATE_DIR" ? root : Path.Combine(root,"SIMULATION","templates"));
            }
        }
        TemplateTrace("NX SPACE SYSTEMS THERMAL | Thermal | mm");
        var seen=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
        foreach(string folder in folders)
        {
            try
            {
                if(!Path.IsPathRooted(folder) || folder.StartsWith(@"\\") || folder.StartsWith("//")) continue;
                string home=Path.GetFullPath(folder);
                if(seen.ContainsKey(home)) continue;
                seen.Add(home,true);
                string file=Path.Combine(home,MetricSpaceFile);
                TemplateTrace("검색 · "+file);
                if(Path.DirectorySeparatorChar=='\\' && new DriveInfo(Path.GetPathRoot(home)).DriveType==DriveType.Network) continue;
                if(!File.Exists(file) || new FileInfo(file).Length==0 ||
                    (File.GetAttributes(home)&FileAttributes.ReparsePoint)!=0 ||
                    (File.GetAttributes(file)&FileAttributes.ReparsePoint)!=0) continue;
                return file;
            }
            catch(Exception ex) { TemplateTrace("검색 오류 · "+ex.Message); }
        }
        throw new FileNotFoundException("Space Systems Thermal · "+MetricSpaceFile+" 파일 확인 필요 · "+FileAt("template-search.txt"));
    }

    // FileNew may resolve a native template by its catalog key rather than
    // a full filesystem path. Never guess a display label or use a blank part.
    static string MetricPaletteLabel(string selected)
    {
        string folder=Path.GetDirectoryName(selected);
        string found=null;
        var flags=System.Text.RegularExpressions.RegexOptions.IgnoreCase |
                  System.Text.RegularExpressions.RegexOptions.Singleline;
        var timeout=TimeSpan.FromSeconds(1);
        string[] palettes;
        try {palettes=Directory.GetFiles(folder,"*.pax");} catch(IOException){return null;} catch(UnauthorizedAccessException){return null;}
        foreach(string pax in palettes)
        {
            try
            {
                if((File.GetAttributes(pax)&FileAttributes.ReparsePoint)!=0 || new FileInfo(pax).Length>8388608) continue;
                string xml=File.ReadAllText(pax);
                if(xml.IndexOf("<!ENTITY",StringComparison.OrdinalIgnoreCase)>=0) continue;
                xml=System.Text.RegularExpressions.Regex.Replace(xml,@"<!--.*?-->","",flags,timeout);
                foreach(System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(
                    xml,@"<PaletteEntry\b[^>]*>.*?</PaletteEntry\s*>",flags,timeout))
                {
                    string entry=m.Value;
                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,
                        @"<Filename\b[^>]*>\s*femspacesysthermalmetric\.fem\s*</Filename\s*>",flags,timeout)) continue;
                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,
                        @"<Units\b[^>]*>\s*(?:metric|mm|millimeters?)\s*</Units\s*>",flags,timeout)) continue;
                    string name=System.Text.RegularExpressions.Regex.Match(entry,
                        @"<Presentation\b[^>]*?\sname\s*=\s*[""']([^""']+)[""']",flags,timeout).Groups[1].Value.Trim();
                    if(!IsSpaceThermal(name)) continue;
                    if(found!=null && found!=name) return null;
                    found=name;
                }
            }
            catch(Exception ex) { TemplateTrace("PAX · "+ex.Message); }
        }
        return found;
    }
    static FemPart ThermalTemplate(string path)
    {
        Stage("Space Systems Thermal · mm CAE FEM 템플릿 검색");
        string selected=InstalledSpaceTemplate();
        Need(!SamePath(selected,path),"FEM 출력 경로가 CAE 템플릿과 같습니다.");
        string[] modes={"filename","absolute","native-filename","native-absolute","presentation","catalog"};
        string last="";
        foreach(string mode in modes)
        {
            string key=mode=="catalog"?CatalogName():mode=="presentation" ? MetricPaletteLabel(selected) :
                       mode.EndsWith("filename",StringComparison.Ordinal) ? MetricSpaceFile : selected;
            if(String.IsNullOrEmpty(key)) continue;
            bool accepted=false;
            Stage("Space Systems Thermal · FileNew · "+mode+" · "+key);
            try { return CreateThermalDocument(path,selected,key,mode,ref accepted); }
            catch(Exception error)
            {
                var e=error.GetBaseException();
                var nx=e as NXException;
                last=(nx==null?"":"NX "+nx.ErrorCode+" · ")+e.Message;
                TemplateTrace(mode+" · "+femStage+" · "+last);
                string msg=e.Message.ToLowerInvariant();
                if(accepted || File.Exists(path) || nx==null || nx.ErrorCode==906 ||
                   !(nx.ErrorCode==3815003 || msg.Contains("template") || msg.Contains("템플릿") || msg.Contains("템플레이트"))) throw;
            }
        }
        throw new InvalidOperationException("NX FileNew · "+MetricSpaceFile+" · "+last+" · "+FileAt("template-search.txt"));
    }
    static FemPart CreateThermalDocument(string path,string selected,string key,string mode,ref bool accepted)
    {
        var creator=session.Parts.FileNew();
        bool committed=false;
        try
        {
            bool native=mode.StartsWith("native-",StringComparison.Ordinal);
            string app=native ? "NX default" : "FemTemplate";
            TemplateTrace("시도 · "+mode+" · "+app+" · "+key);
            if(!native) creator.ApplicationName=app;
            creator.UseBlankTemplate=false;
            creator.Units=NXOpen.Part.Units.Millimeters;
            if(mode=="presentation"||mode=="catalog") creator.TemplatePresentationName=key;
            else creator.TemplateFileName=key;
            creator.MakeDisplayedPart=true;
            creator.NewFileName=path;
            // No interactive post-creation dialogs in run_journal.
            var post=creator.GetType().GetMethod("AllowTemplatePostPartCreationAction",new System.Type[]{typeof(bool)});
            if(post!=null) post.Invoke(creator,new object[]{false});
            Need(!creator.UseBlankTemplate && creator.Units==NXOpen.Part.Units.Millimeters,
                 "FileNew · CAE 템플릿 mm 단위 또는 빈 템플릿 설정 오류");
            Stage("CAE FEM FileNew · "+app+" · "+selected);
            FemPart result=creator.Commit() as FemPart;
            accepted=true;
            committed=true;
            Need(result!=null && SamePath(result.FullPath,path) && result.PartUnits==BasePart.Units.Millimeters,
                 "Space Systems Thermal 템플릿 FEM 형식, 경로 또는 단위 불일치");
            TemplateTrace("선택 완료 · "+mode+" · "+app+" · "+key);
            File.WriteAllText(FileAt("sweep-cae-template.txt"),app+"|Millimeters|"+selected,Encoding.UTF8);
            return result;
        }
        catch (System.Reflection.TargetInvocationException error)
        {
            if (error.InnerException!=null) throw error.InnerException;
            throw;
        }
        finally { ReleaseBuilder(creator.Destroy,committed,"CAE FEM FileNew"); }
    }

    sealed class HexGrid
    {
        public readonly List<P> points=new List<P>();
        public readonly List<int> nodeLabels=new List<int>(), elementLabels=new List<int>();
        public readonly List<int[]> elements=new List<int[]>();
        public double jac=1, aspect=1;
        public void Check(int[] cell, int eid, double minJac, double maxRatio)
        {
            double shortest=Double.PositiveInfinity,longest=0,local=1;
            // NX HEX8 ordering 1234,5678. At each corner the forward,
            // backward and vertical incident edges form a right-handed
            // triad when the vertical edge is reversed on the top face.
            for (int k=0;k<8;k++)
            {
                int layer=k&4;
                P corner=points[cell[k]-1];
                P a=points[cell[layer+((k+1)&3)]-1]-corner;
                P b=points[cell[layer+((k+3)&3)]-1]-corner;
                P c=(points[cell[k^4]-1]-corner)*(layer==0?1:-1);
                double u=a.Len,v=b.Len,w=c.Len;
                shortest=Math.Min(shortest,Math.Min(u,w));
                longest=Math.Max(longest,Math.Max(u,w));
                double j=a.Cross(b).Dot(c)/(u*v*w);
                Need(j>0 && !Double.IsInfinity(j),"HEXA8 뒤집힘 또는 축퇴 · EID="+eid);
                local=Math.Min(local,j);
            }
            double ratio=longest/shortest;
            Need(local+1e-7>=minJac && ratio<=maxRatio+1e-7,
                 "HEXA8 품질 · EID="+eid+" · scaled J="+R(local)+" · AR="+R(ratio));
            jac=Math.Min(jac,local);
            aspect=Math.Max(aspect,ratio);
        }
        public void Export(double size,int solids)
        {
            using (var nodes=new StreamWriter(FileAt("nodes.csv"),false,Encoding.UTF8))
            using (var cells=new StreamWriter(FileAt("core.csv"),false,Encoding.UTF8))
            using (var labels=new StreamWriter(FileAt("sweep-labels.csv"),false,Encoding.UTF8))
            {
                for (int i=0;i<points.Count;i++)
                {
                    if ((i&4095)==0) StopIfRequested();
                    P x=points[i];
                    nodes.WriteLine((i+1)+","+R(x.x)+","+R(x.y)+","+R(x.z));
                    labels.WriteLine("N,"+(i+1)+","+nodeLabels[i]);
                }
                for (int i=0;i<elements.Count;i++)
                {
                    if ((i&4095)==0) StopIfRequested();
                    cells.WriteLine((i+1)+","+String.Join(",",elements[i]));
                    labels.WriteLine("E,"+(i+1)+","+elementLabels[i]);
                }
            }
            File.WriteAllText(FileAt("lower.csv"),"");
            File.WriteAllText(FileAt("upper.csv"),"");
            File.WriteAllText(FileAt("sweep-result.txt"),R(size)+"|"+solids+"|"+points.Count+"|"+elements.Count,Encoding.UTF8);
            File.WriteAllText(FileAt("sweep-quality.txt"),"MinScaledJacobian="+R(jac)+"\r\nMaxEdgeRatio="+R(aspect)+"\r\n",Encoding.UTF8);
        }
        public void Compare()
        {
            using (var nodes=new StreamReader(FileAt("nodes.csv")))
            using (var cells=new StreamReader(FileAt("core.csv")))
            using (var labels=new StreamReader(FileAt("sweep-labels.csv")))
            {
                for(int i=0;i<points.Count;i++)
                {
                    if ((i&4095)==0) StopIfRequested();
                    string line=nodes.ReadLine();
                    Need(line!=null && line.StartsWith((i+1)+",",StringComparison.Ordinal) &&
                         labels.ReadLine()=="N,"+(i+1)+","+nodeLabels[i] &&
                         (points[i]-P.Parse(line.Substring(line.IndexOf(',')+1))).Len<.0001,
                         "FEM 재열기 · 절점 불일치 · NID="+nodeLabels[i]);
                }
                for(int i=0;i<elements.Count;i++)
                {
                    if ((i&4095)==0) StopIfRequested();
                    Need(cells.ReadLine()==(i+1)+","+String.Join(",",elements[i]) &&
                         labels.ReadLine()=="E,"+(i+1)+","+elementLabels[i],
                         "FEM 재열기 · 요소 연결 불일치 · EID="+elementLabels[i]);
                }
                Need(nodes.EndOfStream && cells.EndOfStream && labels.EndOfStream,"재열기 후 절점 또는 요소 누락");
            }
        }
    }

    static void CheckSweepPolygon(FemPart fem)
    {
        Need(fem.PolygonGeometryMgr.GetPolygonBodyResolutionOnFemBodies()==
             NXOpen.CAE.PolygonGeometryManager.PolygonBodyResolutionType.High,
             "FEM 폴리곤 해상도 High 적용 확인 실패");
    }

    static void CheckSweepEmpty(FemPart fem)
    {
        var active=fem.BaseFEModel.MeshManager.GetMeshes();
        Need(active!=null && active.Length==0,"FEM에 기존 메시가 남아 있습니다.");
        using (var nodes=fem.BaseFEModel.FenodeLabelMap)
        using (var elements=fem.BaseFEModel.FeelementLabelMap)
            Need(nodes.NumNodes==0 && elements.NumElements==0,
                 "기존 메시 삭제 후 잔여 절점 "+nodes.NumNodes+"개 · 요소 "+elements.NumElements+"개");
    }

    static void PurgeSweepMeshes(FemPart fem)
    {
        // This journal creates a separate output FEM. Never delete from the
        // linked CAD, the original template or a FEM opened for verification.
        Need(Val("Action")=="fem" && Val("Output")!="" && SamePath(fem.FullPath,Val("Output")),
             "새로 생성한 FEM에서만 메시를 삭제할 수 있습니다.");
        const string title="기존 FEM 메시 정리";
        Stage(title+" · MeshManager.GetMeshes");
        var meshes=fem.BaseFEModel.MeshManager.GetMeshes();
        Need(meshes!=null,"기존 FEM 메시 목록을 읽지 못했습니다.");
        if (meshes.Length>0)
        {
            // NX's delete queue is session-wide. Only process our own meshes.
            var updates=session.UpdateManager;
            var pending=updates.GetObjectsOnDeleteList();
            Need(pending!=null && pending.Length==0,"NX에 다른 삭제 대기 대상이 있습니다.");
            Stage(title+" · 메시 "+meshes.Length+"개");
            var mark=session.SetUndoMark(Session.MarkVisibility.Invisible,title);
            try
            {
                updates.ClearErrorList();
                int errors=updates.AddObjectsToDeleteList(meshes);
                Need(errors==0,"FEM 메시 삭제 대상 지정 오류 "+errors+"건");
                errors=updates.DoUpdate(mark);
                Need(errors==0,"FEM 메시 삭제 오류 "+errors+"건");
            }
            catch
            {
                // DoUpdate rolls back to its mark on update errors. No save
                // follows a failure. Remove any unfinished queue entries.
                updates.ClearDeleteList();
                throw;
            }
            finally { session.DeleteUndoMark(mark,title); }
        }
        fem.BaseFEModel.UpdateFemodel();
        CheckSweepEmpty(fem);
        Log(title+" · 기존 메시 "+meshes.Length+"개 · 잔여 메시·절점·요소 0개");
    }

    static void ConfigureSweepPolygon(FemPart fem,int count)
    {
        StopIfRequested();
        Stage("FEM 폴리곤 해상도 High 설정");
        var manager=fem.PolygonGeometryMgr;
        Need(manager!=null,"NX PolygonGeometryManager를 사용할 수 없습니다.");
        const NXOpen.CAE.PolygonGeometryManager.PolygonBodyResolutionType high=
            NXOpen.CAE.PolygonGeometryManager.PolygonBodyResolutionType.High;
        manager.SetPolygonBodyResolutionOnFemBodies(high);
        CheckSweepPolygon(fem);
        PurgeSweepMeshes(fem);
        StopIfRequested();
        // FinalizeCreation may already have tessellated the selected solids
        // at template resolution. Recreate at High before making any mates.
        Stage("FEM 폴리곤 전체 재생성 · High · Solid "+count+"개");
        var refreshed=manager.SetPolygonBodyResolutionWithRecreate(high,SweepBodies(fem,count));
        Need(refreshed!=null && refreshed.Length==count,"FEM 폴리곤 재생성 수 불일치");
        fem.BaseFEModel.UpdateFemodel();
        SweepBodies(fem,count); // Recreate can invalidate the original CAE tags.
        CheckSweepPolygon(fem);
        CheckSweepEmpty(fem);
        Log("폴리곤 해상도 High · 전체 Solid "+count+"개 · 메시 생성 준비 완료");
    }

    static CAEBody[] SweepBodies(FemPart fem, int expected)
    {
        CAEBody[] bodies=fem.Bodies.ToArray();
        Need(expected>0 && bodies.Length==expected,"I_PRT Solid와 FEM Body 개수 불일치");
        var tags=new Dictionary<Tag,bool>();
        foreach(var b in bodies)
        {
            Need(b!=null && !b.IsSheetBody && !tags.ContainsKey(b.Tag),"FEM Solid 누락 또는 중복");
            tags.Add(b.Tag,true);
        }
        return bodies;
    }
    static HexGrid ReadSweep(FemPart fem,int expected)
    {
        var bodies=SweepBodies(fem,expected);
        var grid=new HexGrid();
        var ids=new Dictionary<int,int>();
        var owners=new Dictionary<int,Tag>();
        double minJac=Val("Jac")==""?.15:Num("Jac");
        double maxRatio=Val("HexAR")==""?18:Num("HexAR");
        // Verify per-body FE association. Counting output meshes is insufficient
        // because NX may put multiple swept regions in a single mesh object.
        foreach(var body in bodies)
        {
            StopIfRequested();
            sweepCall="SmartSelectionMgr.CreateRelatedElemMethod";
            using(var rel=fem.SmartSelectionMgr.CreateRelatedElemMethod(new CAEBody[]{body},false))
            {
                sweepCall="RelatedElemMethod.GetElements";
                var related=rel.GetElements();
                Need(related!=null && related.Length!=0,"메시 없는 Solid · Tag="+body.Tag);
                foreach(var e in related)
                {
                    Need(e!=null && !owners.ContainsKey(e.Label),"Solid 간 요소 누락 또는 중복");
                    owners.Add(e.Label,body.Tag);
                }
            }
        }
        sweepCall="FenodeLabelMap / FeelementLabelMap";
        using (var map=fem.BaseFEModel.FenodeLabelMap)
        using (var cells=fem.BaseFEModel.FeelementLabelMap)
        {
            int nn=map.NumNodes, ne=cells.NumElements;
            Need(nn>=8 && ne>=expected && ne==owners.Count,"3D Swept Mesh · 바디별 HEXA8 요소 합계 불일치");
            int label=0;
            for(int i=0;i<nn;i++)
            {
                if ((i&1023)==0) StopIfRequested();
                int next=map.AskNextNodeLabel(label);
                Need(next>label,"절점 번호 탐색 실패");
                label=next;
                var node=map.GetNode(label);
                Need(node!=null && node.Label==label,"절점 번호 불일치 · "+label);
                P p=V(node.Coordinates);
                Need(!Double.IsNaN(p.Len) && !Double.IsInfinity(p.Len),"절점 좌표 오류 · "+label);
                grid.points.Add(p);
                grid.nodeLabels.Add(label);
                ids.Add(label,i+1);
            }
            label=0;
            var used=new bool[nn];
            for(int i=0;i<ne;i++)
            {
                if ((i&511)==0) StopIfRequested();
                int next=cells.AskNextElementLabel(label);
                Need(next>label,"요소 번호 탐색 실패");
                label=next;
                var e=cells.GetElement(label);
                Need(e!=null && e.Label==label && owners.ContainsKey(label),"Solid 연결 확인 실패 · EID="+label);
                var nodes=e.GetNodes();
                Need(e.Shape.ToString()=="Hex" && nodes!=null && nodes.Length==8,
                     "HEXA8 외의 요소 감지 · EID="+label);
                var cell=new int[8];
                for (int j=0;j<8;j++)
                {
                    Need(nodes[j]!=null && ids.TryGetValue(nodes[j].Label,out cell[j]),"요소 절점 누락 · EID="+label);
                    for (int a=0;a<j;a++) Need(cell[j]!=cell[a],"요소 절점 중복 · EID="+label);
                    used[cell[j]-1]=true;
                }
                grid.Check(cell,label,minJac,maxRatio);
                grid.elements.Add(cell);
                grid.elementLabels.Add(label);
            }
            Need(Array.IndexOf(used,false)<0,"연결되지 않은 절점 감지");
        }
        return grid;
    }

    sealed class SweepSetting
    {
        public string Name,Key,Kind,Text;
        public int Number,Order;
        public bool FlagValue;
        public double Value;
        public Unit Units;
        public string Description()
        {
            switch(Kind)
            {
                case "Boolean": return FlagValue.ToString();
                case "Integer": return Number.ToString(CultureInfo.InvariantCulture);
                case "String": return Text;
                case "Double": return R(Value)+(Units==null ? "" : " "+Units.TypeName);
                case "Result": return "NX output";
                default: return "CAE template";
            }
        }
    }

    static bool IsSweepSize(string key)
    {
        switch(key)
        {
            case "SOURCEELEMENTSIZE": case "SOURCEFACEELEMENTSIZE":
            case "SOURCEMESHSIZE": case "SOURCEFACEMESHSIZE":
            case "ELEMENTSIZE": case "MESHSIZE": case "GLOBALELEMENTSIZE":
            case "QUADMESHOVERALLEDGESIZE": case "HEXMESHOVERALLEDGESIZE":
            case "SWEPTMESHOVERALLEDGESIZE": case "OVERALLEDGESIZE":
            case "SOURCEELEMENTEDGELENGTH": case "SOURCEMESHOVERALLEDGESIZE":
            case "SOURCEFACEOVERALLEDGESIZE": return true;
            default: return false;
        }
    }
    static bool OffForSweep(string key)
    {
        switch(key)
        {
            case "AUTOMATICSIZEOPTIONBOOL": case "AUTOMATICELEMENTSIZEBOOL":
            case "AUTOMATICSIZINGBOOL": case "AUTOMATICSIZEBOOL":
            case "USEAUTOMATICELEMENTSIZE": case "AUTOMATICELEMENTSIZEOPTIONBOOL":
            case "SPLITPOORQUADSBOOL": case "CREATEPYRAMIDSBOOL":
            case "SUPPRESSHOLEOPTIONBOOL": case "MOVENODESOFFGEOMETRYBOOL":
            case "MESHINDIVIDUALFACESOPTIONBOOL": return true;
            default: return false;
        }
    }
    static string SweepCsv(string value)
    {
        return "\"" + (value??"").Replace("\"","\"\"").Replace('\r',' ').Replace('\n',' ') + "\"";
    }
    static bool SameScalar(double a,double b)
    {
        return Math.Abs(a-b)<=Math.Max(1.0e-9,Math.Abs(a)*1.0e-8);
    }
    static void ConfigureSweepTable(FemPart fem,NXOpen.CAE.MeshManager manager,Mesh3dHexBuilder builder,double size)
    {
        // A headless journal never shows the Swept Mesh dialog. Capture the
        // actual descriptor AFTER choosing the solver card and all bodies.
        // Freeze every input, even one unknown to an earlier NX release.
        var table=builder.PropertyTable;
        var mm=fem.UnitCollection.GetBase("Length");
        if (mm==null || mm.TypeName!=len.TypeName)
            throw new NotSupportedException("FEM과 I_PRT의 길이 단위 불일치");
        string audit=FileAt("sweep-properties.csv");
        Stage("3D Swept Mesh · PropertyTable 전체 설정 · "+R(size)+" mm");
        var items=new List<SweepSetting>();
        var names=new Dictionary<string,bool>(StringComparer.Ordinal);
        Mesh3dHexBuilder defaults=null;
        var trace=new StringBuilder();
        string active="";
        try
        {
            sweepCall="PropertyTable.GetPropertyCount";
            int count=table.GetPropertyCount(),sizes=0;
            for(int i=0;i<count;i++)
            {
                sweepCall="PropertyTable.GetPropertyNameByIndex";
                active=table.GetPropertyNameByIndex(i);
                sweepCall="PropertyTable.Read "+active;
                if (String.IsNullOrWhiteSpace(active) || names.ContainsKey(active))
                    throw new NotSupportedException("비어 있거나 중복된 PropertyTable 항목");
                names.Add(active,true);
                var p=new SweepSetting {Name=active,Key=Norm(active),Order=1};
                items.Add(p);
                if(p.Key=="SUCCESSFULELEMENTSIZE") { p.Kind="Result"; continue; }
                if(IsSweepSize(p.Key))
                {
                    p.Kind="Double"; p.Value=size; p.Units=mm; p.Order=3; sizes++;
                    continue;
                }
                p.Kind=table.GetBasePropertyType(active).ToString();
                switch(p.Kind)
                {
                    case "Boolean":
                        p.FlagValue=!OffForSweep(p.Key) && table.GetBooleanPropertyValue(active);
                        p.Order=0;
                        break;
                    case "Integer":
                        p.Number=(p.Key=="MIDNODES" || OffForSweep(p.Key)) ? 0 : table.GetIntegerPropertyValue(active);
                        break;
                    case "String":
                        p.Text=table.GetStringPropertyValue(active) ?? "";
                        break;
                    case "Double":
                        p.Order=2;
                        if(p.Key=="AUTOMATICELEMENTSIZEFACTOR") p.Value=1.0;
                        else
                        {
                            try { table.GetBaseScalarWithDataPropertyValue(active,out p.Value,out p.Units); }
                            catch(ArgumentException) { p.Value=table.GetDoublePropertyValue(active); p.Units=null; }
                        }
                        if(Double.IsNaN(p.Value) || Double.IsInfinity(p.Value))
                            throw new NotSupportedException("잘못된 실수 속성");
                        break;
                    default:
                        // Array, reference and field-valued properties must
                        // not be flattened to text or passed a fabricated 0.
                        if(defaults==null)
                        {
                            defaults=manager.CreateMesh3dHexBuilder(null);
                            defaults.CreationType=builder.CreationType;
                            defaults.ElementType.ElementDimension=ElementTypeBuilder.ElementType.SweepSolid;
                            defaults.ElementType.ElementOrder=ElementTypeBuilder.ElementOrderType.Linear;
                            defaults.ElementType.ElementTypeName=builder.ElementType.ElementTypeName;
                            defaults.ElementType.DestinationCollector.AutomaticMode=true;
                        }
                        break;
                }
            }
            if(sizes==0) throw new NotSupportedException("NX 3D Swept Mesh 크기 속성 없음 · "+String.Join(",",names.Keys.ToArray()));
            // Set option switches first, trial size last. A setter can alter
            // dependent defaults, so verify in a separate pass after writes.
            for(int order=0;order<=3;order++)
                foreach(var p in items)
                {
                    if(p.Order!=order) continue;
                    active=p.Name;
                    sweepCall="PropertyTable.Set "+active;
                    switch(p.Kind)
                    {
                        case "Boolean": table.SetBooleanPropertyValue(active,p.FlagValue); break;
                        case "Integer": table.SetIntegerPropertyValue(active,p.Number); break;
                        case "String": table.SetStringPropertyValue(active,p.Text); break;
                        case "Double":
                            if(p.Units==null) table.SetDoublePropertyValue(active,p.Value);
                            else table.SetBaseScalarWithDataPropertyValue(active,p.Value,p.Units);
                            break;
                        case "Result": break;
                        default: table.CopyProperty(active,defaults.PropertyTable); break;
                    }
                }
            if(table.GetPropertyCount()!=count)
                throw new NotSupportedException("설정 중 NX 메시 항목 수가 변경되었습니다.");
            foreach(var p in items)
            {
                active=p.Name;
                sweepCall="PropertyTable.Verify "+active;
                bool valid;
                string state="VERIFIED";
                switch(p.Kind)
                {
                    case "Boolean": valid=table.GetBooleanPropertyValue(active)==p.FlagValue; break;
                    case "Integer": valid=table.GetIntegerPropertyValue(active)==p.Number; break;
                    case "String": valid=(table.GetStringPropertyValue(active)??"")==p.Text; break;
                    case "Double":
                        if(p.Units==null) valid=SameScalar(p.Value,table.GetDoublePropertyValue(active));
                        else
                        {
                            double read;
                            Unit unit;
                            table.GetBaseScalarWithDataPropertyValue(active,out read,out unit);
                            valid=unit!=null && unit.TypeName==p.Units.TypeName && SameScalar(p.Value,read);
                        }
                        break;
                    case "Result": valid=true; state="OUTPUT"; break;
                    default: valid=table.GetBasePropertyType(active).ToString()==p.Kind; state="COPIED"; break;
                }
                trace.AppendLine(R(size)+","+SweepCsv(active)+","+SweepCsv(p.Kind)+","+SweepCsv(p.Description())+","+
                                 (valid ? state : "FAIL"));
                if(!valid) throw new NotSupportedException(IsSweepSize(p.Key) ?
                    "NX가 3D Swept Mesh 크기를 반영하지 않았습니다." : "NX 메시 속성 재확인 실패");
            }
        }
        catch(Exception ex)
        {
            trace.AppendLine(R(size)+","+SweepCsv(active)+",,"+SweepCsv(ex.Message)+",ERROR");
            if(ex is NXException || ex is OperationCanceledException || ex is IOException) throw;
            throw new NotSupportedException("3D Swept Mesh PropertyTable · "+active+" · "+ex.Message,ex);
        }
        finally
        {
            if(defaults!=null) ReleaseBuilder(defaults.Destroy,false,"3D Swept Mesh 기본 속성");
            File.AppendAllText(audit,trace.ToString(),Encoding.UTF8);
        }
    }

    static bool separateSweeps;
    static string sweepCall="";
    static void SweepCompatibility(string api)
    {
        Log("NX 3520035 · "+api+" 미지원 · CommitMesh 결과와 전체 Solid 요소를 직접 확인합니다.");
    }
    static void NativeHex(FemPart fem, int count, double size)
    {
        sweepCall="SweepBodies";
        var all=SweepBodies(fem,count);
        if(!separateSweeps) BuildHex(fem,all,size,false);
        else for(int i=0;i<count;i++)
        {
            Stage("바디별 3D Swept Mesh · "+(i+1)+"/"+count+" · "+R(size)+" mm");
            BuildHex(fem,new CAEBody[]{all[i]},size,true);
        }
        sweepCall="BaseFEModel.UpdateFemodel";
        fem.BaseFEModel.UpdateFemodel();
    }
    static void BuildHex(FemPart fem,CAEBody[] bodies,double size,bool single)
    {
        int count=bodies.Length;
        sweepCall="MeshManager";
        var manager=fem.BaseFEModel.MeshManager as NXOpen.CAE.MeshManager;
        Need(manager!=null,"NX MeshManager를 사용할 수 없습니다.");
        sweepCall="MeshManager.CreateMesh3dHexBuilder";
        var builder=manager.CreateMesh3dHexBuilder(null);
        bool committed=false;
        try
        {
            sweepCall=single?"CreationType.Automatic":"CreationType.AutomaticMultipleBody";
            builder.CreationType=single ? Mesh3dHexBuilder.Type.Automatic : Mesh3dHexBuilder.Type.AutomaticMultipleBody;
            sweepCall="SelectionList.Add";
            var selection=builder.SelectionList;
            foreach(var b in bodies) Need(selection.Add(b),"3D Swept Mesh · Solid 선택 실패 · "+b.Tag);
            Need(selection.Size==count,"3D Swept Mesh · 전체 Solid 선택 수 불일치");
            sweepCall="ElementType.ElementDimension";
            var type=builder.ElementType;
            type.ElementDimension=ElementTypeBuilder.ElementType.SweepSolid;
            sweepCall="ElementType.ElementOrder";
            type.ElementOrder=ElementTypeBuilder.ElementOrderType.Linear;
            sweepCall="ElementType.GetElementTypeNames";
            string[] available;
            try { available=type.GetElementTypeNames() ?? new string[0]; }
            catch(NXException ex)
            {
                if(ex.ErrorCode!=3520035 || !LinearName(type.ElementTypeName,true)) throw;
                SweepCompatibility(sweepCall);
                available=new[]{type.ElementTypeName};
            }
            string name=available.FirstOrDefault(x=>LinearName(x,true)) ??
                        available.FirstOrDefault(x=>!String.IsNullOrEmpty(x) &&
                          (Norm(x)=="HEXA" || Norm(x)=="CHEXA" || Norm(x)=="HEX" || Norm(x)=="BRICK8" || Norm(x)=="BRICK"));
            // Some solvers provide a proprietary card. Retain its native
            // linear SweepSolid default only if it actually exists in the list.
            if (name==null && !String.IsNullOrEmpty(type.ElementTypeName) &&
                Array.IndexOf(available,type.ElementTypeName)>=0) name=type.ElementTypeName;
            if (name==null) throw new NotSupportedException("3D Swept HEXA8 종류 없음 · "+String.Join(",",available));
            sweepCall="ElementType.ElementTypeName";
            type.ElementTypeName=name;
            sweepCall="DestinationCollector.AutomaticMode";
            type.DestinationCollector.AutomaticMode=true;
            sweepCall="Mesh3dHexBuilder.PropertyTable";
            ConfigureSweepTable(fem,manager,builder,size);
            sweepCall="SelectionList / ElementType readback";
            Need(selection.Size==count && type.ElementOrder==ElementTypeBuilder.ElementOrderType.Linear &&
                 type.ElementTypeName==name, "3D Swept Mesh · Builder 설정 확인 실패");
            sweepCall="Mesh3dHexBuilder.Validate";
            try { Need(builder.Validate(),"3D Swept Mesh · Builder 검증 실패"); }
            catch(NXException ex)
            {
                if(ex.ErrorCode!=3520035) throw;
                SweepCompatibility(sweepCall);
            }
            sweepCall=single?"CommitMesh.Automatic":"CommitMesh.AutomaticMultipleBody";
            Stage("3D Swept Mesh · "+(single?"바디별 ":"전체 ")+count+" Solid · "+R(size)+" mm · "+name+" · CommitMesh");
            var meshes=builder.CommitMesh();
            committed=true;
            sweepCall="CommitMesh result";
            Need(meshes!=null && meshes.Length!=0,"NX 3D Swept Mesh 반환 없음");
            foreach (var mesh in meshes)
            {
                Need(mesh!=null,"NX 3D Swept Mesh 결과 누락");
                var method=mesh.GetType().GetMethod("IsValid",System.Type.EmptyTypes);
                var prop=mesh.GetType().GetProperty("IsValid");
                if (method!=null || prop!=null)
                {
                    sweepCall="Mesh.IsValid";
                    try
                    {
                        bool valid=(bool)(method!=null ? method.Invoke(mesh,null) : prop.GetValue(mesh,null));
                        Need(valid,"NX 3D Swept Mesh 유효성 검사 실패");
                    }
                    catch(System.Reflection.TargetInvocationException ex)
                    {
                        var nx=ex.InnerException as NXException;
                        if(nx==null || nx.ErrorCode!=3520035) throw;
                        SweepCompatibility(sweepCall);
                    }
                }
            }
        }
        finally
        {
            if(committed) sweepCall="Mesh3dHexBuilder.Destroy";
            ReleaseBuilder(builder.Destroy,committed,"3D Swept Mesh");
        }
    }

    static void SweepAttempt(double size,string status,string detail)
    {
        string row=R(size)+","+status+",\""+detail.Replace("\"","\"\"").Replace('\r',' ').Replace('\n',' ')+"\"";
        File.AppendAllText(FileAt("sweep-attempts.csv"),row+Environment.NewLine,Encoding.UTF8);
        Log("3D Swept Mesh · "+row);
    }
    static bool TrySweep(FemPart fem,int count,double size,bool keep,out string failure)
    {
        StopIfRequested();
        try { return SweepTrial(fem,count,size,keep,out failure); }
        catch(NXException e)
        {
            if(e.ErrorCode!=3520035 || separateSweeps ||
                (sweepCall!="CreationType.AutomaticMultipleBody" && sweepCall!="CommitMesh.AutomaticMultipleBody")) throw;
            separateSweeps=true;
            Log("NX 3520035 · "+sweepCall+" · 원복 확인 후 동일 크기로 바디별 Automatic 재시도");
            return SweepTrial(fem,count,size,keep,out failure);
        }
    }
    static bool SweepTrial(FemPart fem,int count,double size,bool keep,out string failure)
    {
        string context="3D Swept Mesh";
        int mates=CountMates(fem);
        var mark=session.SetUndoMark(Session.MarkVisibility.Invisible,context);
        bool saved=false;
        failure="";
        try
        {
            HexGrid grid;
            try
            {
                NativeHex(fem,count,size);
                Stage("3D Swept Mesh · 바디별 연결과 HEXA8 품질 확인");
                sweepCall="ReadSweep";
                grid=ReadSweep(fem,count);
                sweepCall="CountMates";
                Need(CountMates(fem)==mates,"Mesh Mating 유실");
            }
            catch(Exception error)
            {
                var e=error is System.Reflection.TargetInvocationException ? error.InnerException ?? error : error;
                var nx=e as NXException;
                failure=sweepCall+" · "+(nx==null?"":"NX "+nx.ErrorCode+" · ")+e.Message;
                if(nx!=null && nx.ErrorCode==3520035)
                {
                    femStage="3D Swept Mesh · "+sweepCall;
                    Log(failure+Environment.NewLine+nx.StackTrace);
                }
                SweepAttempt(size,"FAIL",failure);
                if(e is OperationCanceledException || e is IOException || e is NotSupportedException ||
                   e is OutOfMemoryException || e is MissingMemberException || (nx!=null && (nx.ErrorCode==906 || nx.ErrorCode==3520035))) throw e;
                return false;
            }
            SweepAttempt(size,keep?"COMMIT":"PASS",grid.elements.Count+" HEXA8 · scaled J="+R(grid.jac)+" · AR="+R(grid.aspect));
            if (keep)
            {
                grid.Export(size,count);
                saved=true;
            }
            return true;
        }
        finally
        {
            try
            {
                if (!saved)
                {
                    session.UndoToMark(mark,context);
                    CheckSweepEmpty(fem);
                    Need(CountMates(fem)==mates,"3D Swept Mesh 시도 후 접합 원복 실패");
                }
            }
            finally { session.DeleteUndoMark(mark,context); }
        }
    }
    static void SearchSweep(FemPart fem,List<Body> solids)
    {
        separateSweeps=false;
        int count=solids.Count;
        bool auto=Flag("SweepAuto");
        double size=Num("SweepSize"), minimum=Num("SweepMin");
        Need(size>=0 && !Double.IsInfinity(size) && minimum>=0 && !Double.IsInfinity(minimum),"잘못된 메시 크기");
        if(auto && size==0)
        {
            foreach(Body b in solids)
            {
                var box=new double[6];
                uf.Modl.AskBoundingBox(b.Tag,box);
                double diag=(new P(box[3],box[4],box[5])-new P(box[0],box[1],box[2])).Len;
                Need(diag>0 && !Double.IsInfinity(diag),"Solid 바운딩 박스 오류 · "+b.Tag);
                size=Math.Max(size,diag);
            }
        }
        Need(size>0 && (!auto || size>=minimum),"3D Swept Mesh 시작 크기 오류");
        if (minimum==0) minimum=size/1024;
        File.WriteAllText(FileAt("sweep-properties.csv"),"size_mm,property,type,value,status\r\n",Encoding.UTF8);
        File.WriteAllText(FileAt("sweep-attempts.csv"),"size_mm,result,detail\r\n",Encoding.UTF8);
        string failure;
        // Only a previous automatic result for this exact input is a hint.
        // A hit must still build, check all bodies and save a fresh FEM.
        double hint;
        if(auto && double.TryParse(Val("SweepHint"),NumberStyles.Float,CultureInfo.InvariantCulture,out hint)
           && hint>=minimum && hint<size)
        {
            if(TrySweep(fem,count,hint,true,out failure))return;
            Log("이전 크기 재검증 실패 · 전체 자동 탐색");
        }
        if(TrySweep(fem,count,size,true,out failure)) return;
        if(!auto) throw new Exception("지정한 크기 "+R(size)+" mm · "+failure);
        double high=size,low=0;
        while (size>minimum)
        {
            size=Math.Max(minimum,size*.5);
            if(TrySweep(fem,count,size,false,out failure)) { low=size; break; }
            high=size;
        }
        Need(low>0,"전체 Solid 3D Swept Mesh 실패 · "+failure);
        // A 3D sweep can be non-monotonic. Return only a size actually run
        // and accepted by NX; do not extrapolate beyond the last valid trial.
        for(int i=0;i<12 && high-low>Math.Max(.001,low*.0005);i++)
        {
            size=(high+low)*.5;
            // If success would terminate the original loop, keep this
            // already verified grid instead of undoing and rebuilding it.
            bool final=i==11 || high-size<=Math.Max(.001,size*.0005);
            if(TrySweep(fem,count,size,final,out failure))
            {
                if(final)return;
                low=size;
            }
            else high=size;
        }
        if(!TrySweep(fem,count,low,true,out failure))
            throw new Exception("채택한 크기 재생성 실패 · "+R(low)+" mm · "+failure);
    }
    static void VerifySweep(FemPart fem)
    {
        Stage("Space Systems Thermal · 연결된 전체 Solid와 HEXA8 재검증");
        ThermalReadback(fem,true);
        CheckSweepPolygon(fem);
        string[] row=File.ReadAllText(FileAt("sweep-result.txt")).Trim().Split('|');
        Need(row.Length==4 && Double.Parse(row[0],CultureInfo.InvariantCulture)>0,"저장된 3D Swept Mesh 요약 오류");
        int count=Int32.Parse(row[1],CultureInfo.InvariantCulture);
        if(count>1)
            Need(CountMates(fem)>0 && File.ReadAllText(FileAt("nx-mating.txt")).StartsWith("VERIFIED|",StringComparison.Ordinal),
                 "분할 Solid의 Mesh Mating 검증 누락");
        HexGrid grid=ReadSweep(fem,count);
        Need(grid.points.Count.ToString()==row[2] && grid.elements.Count.ToString()==row[3],
             "저장 후 3D Swept Mesh 절점 또는 요소 수 변경");
        grid.Compare();
        Need(File.Exists(FileAt("sweep-cae-template.txt")) && File.Exists(FileAt("sweep-properties.csv")),
             "CAE 템플릿 및 Builder 속성 기록이 누락되었습니다.");
        string[] evidence=File.ReadAllText(FileAt("sweep-cae-template.txt")).Trim().Split('|');
        Need(evidence.Length==3 && evidence[1]=="Millimeters" &&
             String.Equals(Path.GetFileName(evidence[2]),MetricSpaceFile,StringComparison.OrdinalIgnoreCase),
             "Space Systems Thermal 템플릿 기록 불일치");
        File.WriteAllText(FileAt("sweep-verified.txt"),"CAE|High|CommitMesh|"+String.Join("|",row),Encoding.UTF8);
        Log("Readback · Space Systems Thermal · "+count+" Solid · "+row[2]+" NODES · "+row[3]+" HEXA8");
    }
#endif
    // Each journal invocation uses the selected input first. Include generated
    // parts and the original assembly as fallbacks, then restore the NX session.
    static void SearchFolders(NXOpen.LoadOptions opts, bool nested, Stack<System.Action> undo)
    {
        string[] prior;
        bool[] deep;
        opts.GetSearchDirectories(out prior, out deep);
        prior = prior ?? new string[0];
        deep = deep ?? new bool[0];
        Need(prior.Length == deep.Length, "NX 검색 폴더와 하위 폴더 설정 수가 다릅니다.");
        var paths = new List<string>();
        var flags = new List<bool>();
        System.Action<string, bool> add = delegate(string value, bool recurse) {
            if (String.IsNullOrWhiteSpace(value)) return;
            int index = paths.FindIndex(p => String.Equals(p.TrimEnd('\\','/'), value.TrimEnd('\\','/'),
                                                          StringComparison.OrdinalIgnoreCase));
            if (index < 0)
            {
                paths.Add(value);
                flags.Add(recurse);
            }
            else if (recurse)
                flags[index] = true;
        };
        // Do not expand an entire drive or network share, or the user's other NX paths.
        System.Action<string> addInput = delegate(string value) {
            if (String.IsNullOrWhiteSpace(value)) return;
            string folder = Path.GetFullPath(value);
            bool root = String.Equals(folder.TrimEnd('\\','/'), Path.GetPathRoot(folder).TrimEnd('\\','/'),
                                      StringComparison.OrdinalIgnoreCase);
            add(value, nested && !root);
        };
        if (Val("WorkPart") != "") add(Path.GetDirectoryName(Val("WorkPart")), false);
        addInput(Val("ReferenceDir"));
        if (Val("Source") != "") add(Path.GetDirectoryName(Val("Source")), false);
        addInput(Val("OriginalDir"));
        add(dir, false);
        for (int i = 0; i < prior.Length; i++) add(prior[i], deep[i]);
        for (int i = 0; i < paths.Count; i++)
            Log("검색 폴더 " + (i + 1) + " · " + paths[i] + (flags[i] ? " (하위 포함)" : ""));
        undo.Push(delegate { opts.SetSearchDirectories(prior, deep); });
        opts.SetSearchDirectories(paths.ToArray(), flags.ToArray());
        opts.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories;
    }
    // __PANEL_COAT_BODY__
    static void WithInputReferences(string action)
    {
        string mode = LoadStrategy();
        Need(mode == "Direct" || mode == "Nested" || mode == "AsSaved" || mode == "Previous",
             "알 수 없는 부품 검색 방식 · " + mode);
        Log("로드 방식 · " + mode);
        var opts = session.Parts.LoadOptions;
        var undo = new Stack<System.Action>();
        try
        {
            // Ask NX for all load diagnostics rather than aborting at the first part.
            // Loaded() must accept every status before any SaveAs or body modification.
            bool substitute = opts.AllowSubstitution, abort = opts.AbortOnFailure;
            var detail = opts.PartLoadOption;
            undo.Push(delegate { opts.AllowSubstitution = substitute; });
            opts.AllowSubstitution = false;
            undo.Push(delegate { opts.AbortOnFailure = abort; });
            opts.AbortOnFailure = false;
            undo.Push(delegate { opts.PartLoadOption = detail; });
            opts.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad;
            if (mode != "Previous")
            {
                try
                {
                    var method = opts.ComponentLoadMethod;
                    undo.Push(delegate { opts.ComponentLoadMethod = method; });
                    if (mode == "AsSaved")
                        opts.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.AsSaved;
                    else
                        SearchFolders(opts, mode == "Nested", undo);
                }
                catch (Exception ex)
                {
                    if (mode == "AsSaved") throw;
                    throw new LoadRetry("Previous", "NX 검색 폴더 설정 실패 · " + ex.Message);
                }
            }
            Need(!opts.AllowSubstitution, "NX 대체 부품 로드 차단 설정 실패");
#if PANEL_FEM
#if PANEL_LAYERS
            if(action=="coat" || action=="coatcheck") Coating(action=="coatcheck");
            else
#endif
            if (action == "fem") Fem();
            else if (action == "verify") Verify();
            else throw new InvalidOperationException("FEM 작업 오류");
#else
            CAD(action);
#endif
        }
        finally
        {
            var errors = new List<string>();
            foreach (var restore in undo)
            {
                try { restore(); }
                catch (Exception e) { errors.Add(e.Message); }
            }
            if (errors.Count > 0) throw new Exception("NX 로드 옵션 복원 실패 · " + String.Join(" / ", errors.ToArray()));
        }
    }
    public static void Main(string[] args)
    {
        CultureInfo c = CultureInfo.InvariantCulture;
        System.Threading.Thread.CurrentThread.CurrentCulture = c;
        dir = @"__PANEL_RUN_DIRECTORY__";
        try
        {
            foreach (string line in File.ReadAllLines(FileAt("__ACTION__.ini")))
            {
                int i = line.IndexOf('=');
                if (i > 0)
                    cfg[line.Substring(0, i)] = line.Substring(i + 1);
            }
            string action = Val("Action");
#if PANEL_FEM
            Stage("NX Open · " + action + " · Session.GetSession");
#endif
            session = Session.GetSession();
            uf = UFSession.GetUFSession();
            Log("Action " + action + " NXOpen " + typeof(Session).Assembly.FullName + " / " + Val("Source"));
            Need(action == "__ACTION__", "저널 작업명 불일치");
            if (action == "ideal")
                Need(Flag("FreshIdeal") && SamePath(Val("Source"), Val("Output")) &&
                     File.Exists(Val("Source")) && !String.IsNullOrWhiteSpace(Val("MasterPath")) &&
                     !SamePath(Val("Source"), Val("MasterPath")) &&
                     Val("Source").EndsWith("_i.prt", StringComparison.OrdinalIgnoreCase) &&
                     File.Exists(Val("Source") + ".panel-pending") &&
                     !File.Exists(Val("Source") + ".panel-ok"),
                     "이번 작업에서 생성한 I_PRT에만 분할을 적용할 수 있습니다.");
            else if (Val("Output").Length > 0)
                Need(!File.Exists(Val("Output")), "출력 파일 중복");
#if PANEL_FEM
            Stage("NX Open · " + action + " · 부품 로드 옵션");
#endif
            WithInputReferences(action);
            File.WriteAllText(FileAt(action + ".ok"), "OK");
        }
        catch (Exception e)
        {
            Log(e.ToString());
            string why = e.Message;
            var native = e as NXException;
            if (native != null) why = "NX " + native.ErrorCode + " · " + why;
#if PANEL_FEM
            if (femStage != "")
            {
                RecordFemFailure();
                why = femStage + " · " + why;
            }
#endif
            File.WriteAllText(FileAt("__ACTION__.error"), why, Encoding.UTF8);
            var retry = e as LoadRetry;
            if (retry != null && (Val("Action") == "ideal" || Val("Output") == "" || !File.Exists(Val("Output"))))
                File.WriteAllText(FileAt("__ACTION__.retry"), retry.Next, Encoding.UTF8);
        }
    }
}


// NX compiles this journal independently of the desktop EXE. Some journal
// hosts only reference mscorlib and System.dll. Keep the small set of
// sequence operations used by the shared geometry code local to this file.
namespace PanelCore
{
internal static class JournalSeq
{
    public static IEnumerable<int> Range(int start, int count)
    {
        if (count < 0) throw new ArgumentOutOfRangeException("count");
        for (int i = 0; i < count; ++i) yield return start + i;
    }
    public static List<T> ToList<T>(this IEnumerable<T> items)
    {
        return new List<T>(items);
    }
    public static T[] ToArray<T>(this IEnumerable<T> items)
    {
        return new List<T>(items).ToArray();
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,U> map)
    {
        foreach (T item in items) yield return map(item);
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,int,U> map)
    {
        int index = 0;
        foreach (T item in items) yield return map(item, index++);
    }
    public static IEnumerable<U> SelectMany<T,U>(this IEnumerable<T> items, Func<T,IEnumerable<U>> map)
    {
        foreach (T item in items)
            foreach (U value in map(item)) yield return value;
    }
    public static IEnumerable<T> Where<T>(this IEnumerable<T> items, Func<T,bool> accept)
    {
        foreach (T item in items) if (accept(item)) yield return item;
    }
    public static bool All<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (!test(item)) return false;
        return true;
    }
    public static bool Any<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return true;
        return false;
    }
    public static T FirstOrDefault<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return item;
        return default(T);
    }
    public static IEnumerable<T> Skip<T>(this IEnumerable<T> items, int n)
    {
        foreach (T item in items) if (n-- <= 0) yield return item;
    }
    public static IEnumerable<T> Take<T>(this IEnumerable<T> items, int n)
    {
        if (n <= 0) yield break;
        foreach (T item in items)
        {
            yield return item;
            if (--n == 0) yield break;
        }
    }
    public static IEnumerable<T> Concat<T>(this IEnumerable<T> first, IEnumerable<T> second)
    {
        foreach (T item in first) yield return item;
        foreach (T item in second) yield return item;
    }
    public static T First<T>(this IList<T> items) { return items[0]; }
    public static T Last<T>(this IList<T> items) { return items[items.Count-1]; }

    public static double Sum<T>(this IEnumerable<T> items, Func<T,double> project)
    {
        double sum = 0;
        foreach (T item in items) sum += project(item);
        return sum;
    }
    static double Extreme(IEnumerable<double> items, bool largest)
    {
        bool seen = false;
        double result = 0;
        foreach (double item in items)
        {
            if (!seen || (largest ? item > result : item < result)) result = item;
            seen = true;
        }
        if (!seen) throw new InvalidOperationException("빈 형상 목록");
        return result;
    }
    public static double Min(this IEnumerable<double> items) { return Extreme(items, false); }
    public static double Max(this IEnumerable<double> items) { return Extreme(items, true); }
    public static double Min<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Min(); }
    public static double Max<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Max(); }

    public static List<List<T>> GroupBy<T,K>(this IEnumerable<T> items, Func<T,K> keyOf)
    {
        var keys = new Dictionary<K,List<T>>();
        var groups = new List<List<T>>();
        foreach (T item in items)
        {
            K key = keyOf(item);
            List<T> group;
            if (!keys.TryGetValue(key, out group))
            {
                group = new List<T>();
                keys.Add(key, group);
                groups.Add(group);
            }
            group.Add(item);
        }
        return groups;
    }
    // Preserve source order for ties. Evaluate expensive NX measurements once.
    static List<T> SortBy<T>(IEnumerable<T> items, Func<T,double> keyOf, bool descending)
    {
        var values = new List<T>(items);
        var keys = values.ConvertAll(x => keyOf(x));
        var indices = Range(0, values.Count).ToList();
        indices.Sort(delegate(int i, int j) {
            int cmp = descending ? keys[j].CompareTo(keys[i]) : keys[i].CompareTo(keys[j]);
            return cmp == 0 ? i.CompareTo(j) : cmp;
        });
        return indices.ConvertAll(i => values[i]);
    }
    public static List<T> OrderBy<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, false);
    }
    public static List<T> OrderByDescending<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, true);
    }
}
}








namespace PanelCore
{
    using System.Text.RegularExpressions;
// This helper is compiled both into the UI and into the standalone NX journal.
// NX load diagnostics can use a leaf name, a path or a name without ".prt".
internal static class ComponentName
{
    // Processing exclusions can also mean "no local panel solid". Only a
    // fastener designation in the part name identifies a hidden tree item.
    // Use the leaf, never a parent folder, NX instance number or stage result.
    const RegexOptions NameOptions = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
    static readonly Regex Hardware = new Regex(
        @"(?<![\p{L}\d])(?:(?:WASHER|BOLT|INSERT|SCREW|NUT|SHCS|HSCS|HARDWARE|" +
        @"(?:평|스프링)?와[셔샤]|(?:육각)?볼트|인서트|나사|너트)(?:\d+|[A-Z])?|" +
        @"M[1-9]\d?(?:[.,]\d+)?(?:\s*[X×*]\s*\d+(?:[.,]\d+)?L?)*)(?![\p{L}\d]|[.,]\d)", NameOptions);
    // Structural components may describe a bolt hole or insert in their name.
    static readonly Regex Structure = new Regex(
        @"PANEL|PLATE|BRACK(?:ET|TE)|(?<![A-Z])BKT|FRAME|SUPPORT|LONGERON|STIFFENER|REINFORC|" +
        @"HOLDER|HOLE|HEAT[ _-]*PIPE|패널|판넬|브래킷|브라켓|보강|지지대|구멍|홀", NameOptions);
    internal static bool HardwareOnly(string name)
    {
        return Hardware.IsMatch(name) && !Structure.IsMatch(name);
    }
    internal static bool HardwareReference(string key)
    {
        return HardwareOnly(key) && !Regex.IsMatch(key,@"(?:^|[^A-Z])(WAVE|LINK|MASTER)(?![A-Z])",NameOptions);
    }
    internal static string Key(string name)
    {
        string s=(name ?? "").Trim().Replace('\\','/');
        s=s.Substring(s.LastIndexOf('/')+1);
        if (s.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)) s=s.Substring(0,s.Length-4);
        if (s.IndexOfAny(new[]{'|','\r','\n','\0'})>=0 || s=="." || s=="..") return "";
        return s.Trim();
    }
}

public struct P
{
    public double x, y, z;
    public P(double x, double y, double z = 0)
    {
        this.x = x;
        this.y = y;
        this.z = z;
    }
    public static P operator +(P a, P b)
    {
        return new P(a.x + b.x, a.y + b.y, a.z + b.z);
    }
    public static P operator -(P a, P b)
    {
        return new P(a.x - b.x, a.y - b.y, a.z - b.z);
    }
    public static P operator *(P a, double b)
    {
        return new P(a.x * b, a.y * b, a.z * b);
    }
    public static P operator /(P a, double b)
    {
        return a * (1 / b);
    }
    public double Dot(P b)
    {
        return x * b.x + y * b.y + z * b.z;
    }
    public P Cross(P b)
    {
        return new P(y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x);
    }
    public double Det(P b)
    {
        return x * b.y - y * b.x;
    }
    public double Len
    {
        get {
            return Math.Sqrt(Dot(this));
        }
    }
    public P Unit
    {
        get {
            if (Len < 1e-10)
                throw new Exception("방향 벡터의 길이가 0입니다.");
            return this / Len;
        }
    }
    public P Flat
    {
        get {
            return new P(x, y);
        }
    }
    public P Canon
    {
        get {
            double a = Math.Abs(x), b = Math.Abs(y), c = Math.Abs(z);
            return (c >= b && c >= a ? z : b >= a ? y : x) < 0 ? this * (-1) : this;
        }
    }
    public string Key
    {
        get {
            return Math.Round(x * 1e5) + "," + Math.Round(y * 1e5) + "," + Math.Round(z * 1e5);
        }
    }
    public static P Parse(string s)
    {
        double[] a = s.Split(new[] { ',' }).Select(t => double.Parse(t, CultureInfo.InvariantCulture)).ToArray();
        return new P(a[0], a[1], a.Length > 2 ? a[2] : 0);
    }
    public override string ToString()
    {
        return String.Format(CultureInfo.InvariantCulture, "{0:G16},{1:G16},{2:G16}", x, y, z);
    }
    public double Dist(P a, P b)
    {
        P d = b - a;
        double l = d.Dot(d);
        return (this - a - d * (l < 1e-20 ? 0 : Math.Min(1, Math.Max(0, (this - a).Dot(d) / l)))).Len;
    }
}
public class Frame
{
    public P o, x = new P(1, 0), y = new P(0, 1), z = new P(0, 0, 1);
    public double h;
    public P Local(P a)
    {
        a = a - o;
        return new P(x.Dot(a), y.Dot(a), z.Dot(a));
    }
    public P World(P a)
    {
        return o + x * a.x + y * a.y + z * a.z;
    }
    public P World(P a, double w)
    {
        return World(new P(a.x, a.y, w));
    }
    public void Validate()
    {
        if (h <= 0 || Math.Abs(x.Len - 1) > 1e-7 || Math.Abs(y.Len - 1) > 1e-7 || (x.Cross(y) - z).Len > 1e-7 ||
            Math.Abs(z.Len - 1) > 1e-7)
            throw new Exception("로컬 축 또는 두께 오류");
    }
}
// NX provenance for a straight portion of an internal cap loop. The normal
// comes from the adjacent wall, independently of edge order and global axes.
public class Wall
{
    public P a, b, along;
    public string face;
}
public class Ring : List<P>
{
    // A sampled arc and a regular polygon can otherwise have identical vertices.
    public bool linearOnly;
    public List<Wall> walls;
    public Ring() {}
    public Ring(IEnumerable<P> pts) : base(pts) {}
    public P At(int i)
    {
        return this[(i + Count) % Count];
    }
    public double Signed
    {
        get {
            double r = 0;
            for (int i = 0; i < Count; i++)
                r += this[i].Det(At(i + 1));
            return .5 * r;
        }
    }
    public double Area
    {
        get {
            return Math.Abs(Signed);
        }
    }
    public P Center
    {
        get {
            P sum = new P();
            foreach (P p in this)
                sum = sum + p;
            return sum / Count;
        }
    }
    public bool Inside(P p)
    {
        bool hit = false;
        for (int i = 0; i < Count; i++)
        {
            P a = this[i], b = At(i + 1);
            if ((a.y > p.y) != (b.y > p.y) && p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x)
                hit = !hit;
        }
        return hit;
    }
    public double Distance(P p)
    {
        double d = double.MaxValue;
        for (int i = 0; i < Count; i++)
            d = Math.Min(d, p.Dist(this[i], At(i + 1)));
        return d;
    }
    public Ring Clean(double tol = 1e-5)
    {
        Ring r = new Ring(this) { linearOnly = linearOnly, walls = walls };
        bool change = true;
        while (change && r.Count > 2)
        {
            change = false;
            for (int i = r.Count - 1; i >= 0 && r.Count > 2; i--)
                if (r[i].Dist(r.At(i - 1), r.At(i + 1)) < tol)
                {
                    r.RemoveAt(i);
                    change = true;
                }
        }
        if (r.Count < 3 || r.Area < 1e-7)
            throw new Exception("면적이 없거나 닫히지 않은 경계");
        return r;
    }
    public bool TryCircle(out P center, out double radius)
    {
        center = new P();
        radius = 0;
        if (linearOnly || Count < 8) return false;
        P p = this[0], u = new P(), v = new P();
        foreach (var point in this)
            if ((point-p).Len > u.Len) u = point-p;
        foreach (var point in this)
            if (Math.Abs(u.Det(point-p)) > Math.Abs(u.Det(v))) v = point-p;
        double den = 2*u.Det(v);
        if (Math.Abs(den) < 1e-10) return false;
        center = p + new P(u.Dot(u)*v.y-v.Dot(v)*u.y, v.Dot(v)*u.x-u.Dot(u)*v.x) / den;
        radius = (center-p).Len;
        if (!Inside(center)) return false;
        foreach (var point in this)
            if (Math.Abs((point-center).Len-radius) > Math.Max(.002,radius*.0005)) return false;
        return true;
    }
    public string Shape
    {
        get {
            P c;
            double r;
            if (TryCircle(out c, out r))
                return "Circle";
            if (Count == 4 && Enumerable.Range(0, 4).All(
                                  i => Math.Abs((At(i) - At(i - 1)).Unit.Dot((At(i + 1) - At(i)).Unit)) < .001))
                return "Rectangle";
            return Count < 12 ? "Polygon" : "Irregular";
        }
    }
    public static Ring Rect(double x, double y, double a, double b, double deg = 0)
    {
        double r = deg * Math.PI / 180;
        P u = new P(Math.Cos(r), Math.Sin(r)) * (a / 2), v = new P(-Math.Sin(r), Math.Cos(r)) * (b / 2),
          p = new P(x, y);
        var ring = new Ring { p - u - v, p + u - v, p + u + v, p - u + v };
        ring.linearOnly = true;
        return ring;
    }
    public static Ring Circle(double x, double y, double r, int n = 32)
    {
        return new Ring(Enumerable.Range(0, n).Select(
            i => new P(x + r * Math.Cos(i * 2 * Math.PI / n), y + r * Math.Sin(i * 2 * Math.PI / n))));
    }
    public override string ToString()
    {
        return String.Join(" ", this.Select(p => p.ToString()).ToArray());
    }
}
public class Region : List<Ring>
{
    public string id = "";
    public Region() {}
    public Region(string id, IEnumerable<Ring> loops)
    {
        this.id = id;
        AddRange(loops.OrderByDescending(r => r.Area));
        if (Count == 0)
            throw new Exception(id + " 경계 없음");
        for (int i = 0; i < Count; i++)
            if ((this[i].Signed > 0) != (i == 0))
                this[i].Reverse();
    }
    public double Area
    {
        get {
            return this.Sum(r => r.Signed);
        }
    }
    public bool ContainsPoint(P p)
    {
        return this[0].Inside(p) && this.Skip(1).All(h => !h.Inside(p));
    }
}
public class Design
{
    public Frame f = new Frame();
    public double upper, lower;
    public List<Region> zones = new List<Region>();
    public double Area
    {
        get {
            return zones.Sum(r => r.Area);
        }
    }
    public void Write(string path)
    {
        using (StreamWriter w = new StreamWriter(path, false, Encoding.UTF8))
        {
            w.WriteLine("PANEL2 " + f.o + " " + f.x + " " + f.y + " " + f.z + " " + f.h.ToString("R") + " " +
                        upper.ToString("R") + " " + lower.ToString("R"));
            foreach (Region r in zones)
            {
                w.WriteLine("@" + r.id);
                foreach (Ring a in r)
                    w.WriteLine((a.linearOnly ? "L " : "") + a);
            }
        }
    }
    public static Design Read(string path)
    {
        string[] lines = File.ReadAllLines(path), v = lines[0].Split(new[] { ' ' });
        if (v[0] != "PANEL2")
            throw new Exception("경계 데이터 형식 오류");
        Design g = new Design();
        g.f.o = P.Parse(v[1]);
        g.f.x = P.Parse(v[2]);
        g.f.y = P.Parse(v[3]);
        g.f.z = P.Parse(v[4]);
        g.f.h = double.Parse(v[5]);
        g.upper = double.Parse(v[6]);
        g.lower = double.Parse(v[7]);
        g.f.Validate();
        foreach (string s in lines.Skip(1))
        {
            if (s.StartsWith("@"))
                g.zones.Add(new Region { id = s.Substring(1) });
            else
            {
                bool linear = s.StartsWith("L ", StringComparison.Ordinal);
                g.zones.Last().Add(new Ring((linear ? s.Substring(2) : s).Split(new[] { ' ' }).Select(P.Parse))
                                    { linearOnly = linear });
            }
        }
        if (g.Area <= 0)
            throw new Exception("패널 면적 오류");
        return g;
    }
}
public class Patch
{
    public P n, p;
    public double area;
    public string id;
    public List<P> vertices = new List<P>(), dirs = new List<P>();
    public List<string> side = new List<string>();
}
public class Axis
{
    // Face vertex lists from NX are unordered and can include repeated edge
    // endpoints. Form one projected hull per plane to measure support, including
    // triangular and rotated caps whose bounding rectangles overlap spuriously.
    static Ring Hull(List<P> points, P origin, P x, P y)
    {
        var xy = points.ConvertAll(t => new P((t-origin).Dot(x), (t-origin).Dot(y)));
        xy.Sort((a, b) => a.x == b.x ? a.y.CompareTo(b.y) : a.x.CompareTo(b.x));
        Ring boundary = new Ring();
        for (int side = 0; side < 2; ++side)
        {
            int start = boundary.Count;
            foreach (P q in xy)
            {
                while (boundary.Count >= start + 2)
                {
                    int last = boundary.Count - 1;
                    P prev = boundary[last-1], curr = boundary[last];
                    if ((curr - prev).Det(q - curr) > 1e-10) break;
                    boundary.RemoveAt(last);
                }
                boundary.Add(q);
            }
            if (boundary.Count > start) boundary.RemoveAt(boundary.Count-1);
            xy.Reverse();
        }
        return boundary;
    }
    static double Support(Ring a, Ring b)
    {
        if (a.Count < 3 || b.Count < 3 || a.Area < 1e-8 || b.Area < 1e-8) return 0;
        Ring clipped = a;
        for (int i = 0; i < b.Count && clipped.Count >= 3; ++i)
        {
            Ring next = new Ring();
            P p = b[i], d = b.At(i+1) - p;
            for (int j = 0; j < clipped.Count; ++j)
            {
                P q = clipped[j], r = clipped.At(j+1);
                double u = d.Det(q-p), v = d.Det(r-p);
                if (u >= 0) next.Add(q);
                if (u * v < 0) next.Add(q + (r-q)*(u/(u-v)));
            }
            clipped = next;
        }
        return Math.Min(1, clipped.Area / Math.Max(a.Area,b.Area));
    }
    static Dictionary<string, byte> SideIndex(IEnumerable<Patch> patches)
    {
        var index = new Dictionary<string, byte>();
        foreach (Patch patch in patches)
            foreach (string id in patch.side)
                index[id] = 0;
        return index;
    }
    public static Frame Detect(List<Patch> faces, bool reverse = false)
    {
        double best = 0;
        Frame f = null;
        var tested = new List<P>();
        foreach (Patch a in faces.OrderByDescending(t => t.area))
        {
            P n = a.n.Unit.Canon;
            if (tested.Any(axis => Math.Abs(axis.Dot(n)) > 1 - 1e-12)) continue;
            tested.Add(n);
            var pool = faces.Where(b => Math.Abs(n.Dot(b.n)) > .999999).ToList();
            var planes = pool.GroupBy(b => Math.Round(n.Dot(b.p), 4))
                             .Select(g => new { z = g.First().p.Dot(n), s = g.Sum(t => t.area),
                                                orientation = g.Sum(t => t.area * t.n.Dot(n)),
                                                pts = g.SelectMany(t => t.vertices).ToList(),
                                                dirs = g.SelectMany(t => t.dirs).ToList(),
                                                sides = SideIndex(g) })
                             .Where(g => g.pts.Count >= 3)
                             .OrderBy(g => g.z)
                             .ToList();
            foreach (var lo in planes)
                foreach (var hi in planes)
                {
                    double h = hi.z - lo.z;
                    if (h < .001 || Math.Min(lo.s, hi.s) < best * .20)
                        continue;
                    P u = new P();
                    double len = 0;
                    for (int i = 0; i < (lo.dirs.Count > 0 ? lo.dirs.Count : lo.pts.Count); i++)
                    {
                        P d = lo.dirs.Count > 0 ? lo.dirs[i] : lo.pts[(i + 1) % lo.pts.Count] - lo.pts[i];
                        d = d - n * n.Dot(d);
                        if (d.Len > len + .0001)
                        {
                            len = d.Len;
                            u = d.Unit.Canon;
                        }
                    }
                    if (len < .001)
                        continue;
                    P v = n.Cross(u);
                    double overlap = Support(Hull(lo.pts,lo.pts[0],u,v), Hull(hi.pts,lo.pts[0],u,v));
                    if (overlap < 1e-7) continue;
                    double m = Math.Min(lo.s, hi.s), adj = lo.sides.Keys.Any(id => hi.sides.ContainsKey(id)) ? 1.15 : 1;
                    // Shared interfaces contribute opposite normals and cancel.
                    // Prefer genuinely outward pairs over a large same-sided step.
                    double facing = Math.Max(0, -lo.orientation/lo.s) * Math.Max(0, hi.orientation/hi.s);
                    double score = m * overlap * adj * (.02 + .98 * facing) *
                                   Math.Sqrt(m / Math.Max(lo.s, hi.s)) / (1 + h / Math.Sqrt(m));
                    if (score > best)
                    {
                        best = score;
                        P z = reverse ? n * (-1) : n, y = z.Cross(u);
                        f = new Frame { x = u, y = y, z = z, h = h,
                                        o = n * (reverse ? hi.z : lo.z) + u * lo.pts.Min(t => t.Dot(u)) +
                                            y * lo.pts.Min(t => t.Dot(y)) };
                    }
                }
        }
        if (f == null)
            throw new Exception("겹치는 평행 기준면을 찾지 못했습니다.");
        f.Validate();
        return f;
    }
}
public class Cut
{
    public P p, d;
    public string why;
    // null = unbounded plane. Otherwise extrude the connected path as a single sheet.
    public List<P> path;
    public static int LogicalSides(Ring ring) { return Corners(ring).Count; }

    // Keep real corners, but treat runs of three or more co-circular chords as one side.
    // Testing four samples (rather than just the turning angle) preserves shallow kinks.
    public static List<int> Corners(Ring ring)
    {
        int n = ring.Count;
        var curved = new bool[n];
        if (!ring.linearOnly && n >= 4)
            for (int i = 0; i < n; ++i)
            {
                P a = ring.At(i - 1), b = ring[i], c = ring.At(i + 1), e = ring.At(i + 2);
                P u = b - a, v = c - a, w = c - b, z = e - c;
                double den = 2 * u.Det(v);
                if (Math.Abs(den) < 1e-10 || u.Dot(w) < .85 * u.Len * w.Len ||
                    w.Dot(z) < .85 * w.Len * z.Len || den * w.Det(z) <= 0) continue;
                P off = new P(u.Dot(u) * v.y - v.Dot(v) * u.y, v.Dot(v) * u.x - u.Dot(u) * v.x) / den;
                if (Math.Abs((e - a - off).Len - off.Len) < Math.Max(1e-6, off.Len * 1e-8))
                    curved[i] = curved[(i + 1) % n] = true;
            }
        // A simulated plane can end inside the first or last chord of an arc.
        // The truncated chord is shorter, but its turn is still the same as
        // the adjoining arc samples. Do not count it as a new, very short edge.
        bool[] original = (bool[])curved.Clone();
        if (!ring.linearOnly && n >= 5)
            for (int i = 0; i < n; ++i)
            {
                if (original[i]) continue;
                for (int step = -1; step <= 1; step += 2)
                {
                    if (!original[(i + step + n) % n]) continue;
                    P a = ring[i] - ring.At(i - step), b = ring.At(i + step) - ring[i],
                      c = ring.At(i + step*2) - ring.At(i + step);
                    if (a.Len <= b.Len && a.Dot(b) > 0 && Math.Abs(a.Unit.Det(b.Unit)-b.Unit.Det(c.Unit)) < 1e-6)
                        curved[i] = true;
                }
            }
        var indices = new List<int>();
        for (int i = 0; i < n; ++i)
            if (!curved[i] && ring[i].Dist(ring.At(i - 1), ring.At(i + 1)) >= 1e-5)
                indices.Add(i);
        return indices;
    }
    public double Side(P q)
    {
        return d.Det(q - p);
    }
    public bool Straddles(Ring outer)
    {
        return outer.Any(q => Side(q) < -.001) && outer.Any(q => Side(q) > .001);
    }
    public bool SharedBoundary(Design shape)
    {
        const double tol = .0001;
        // A single shared segment cannot certify a panel-wide plane. This
        // check runs both in the CAD transaction and again after reopening.
        if (path == null && shape.zones.Any(r => Straddles(r[0]))) return false;
        var forward = new List<double[]>();
        var reverse = new List<double[]>();
        double lo = double.NegativeInfinity, hi = double.PositiveInfinity;
        if (path != null)
        {
            lo = path.Min(q => d.Dot(q-p));
            hi = path.Max(q => d.Dot(q-p));
        }
        foreach (Region region in shape.zones)
        {
            Ring loop = region[0];
            for (int i=0; i<loop.Count; ++i)
            {
                P a = loop[i], b = loop.At(i+1);
                if (Math.Abs(Side(a)) > tol || Math.Abs(Side(b)) > tol) continue;
                double x = d.Dot(a-p), y = d.Dot(b-p);
                double left = Math.Max(lo, Math.Min(x,y)), right = Math.Min(hi, Math.Max(x,y));
                if (right - left <= tol) continue;
                if ((x<y ? reverse : forward).Any(span =>
                    Math.Min(span[1],right)-Math.Max(span[0],left) > tol)) return true;
                (x<y ? forward : reverse).Add(new[]{left,right});
            }
        }
        return false;
    }
    public override string ToString()
    {
        return (path == null ? p + " " + d : "sheet " + new Ring(path)) + " " + why;
    }
    static Cut Plane(P start, P direction, string kind)
    {
        return new Cut { p = start, d = direction.Unit.Canon, why = kind };
    }
    static Cut Sheet(string kind, params P[] points)
    {
        var c = Plane(points[0], points[1] - points[0], kind);
        c.path = new List<P>(points);
        return c;
    }
    public static List<Cut> Plan(Region r, double size, bool holes, bool outside, string manual, Action<string> log)
    {
        return Alternatives(r, size, .2, 8, holes, outside, manual, log)[0];
    }

    // Nothing is committed to CAD here. Each trial starts from the original cap.
    // Alternate layouts are independent plans: never append one to a failed split.
    public static List<List<Cut>> Alternatives(Region r, double size, double minSize, double maxAR,
                                               bool holes, bool outside, string manual, Action<string> log)
    {
        var result = new List<List<Cut>>();
        foreach (var trial in Trials(r, size, minSize, maxAR, holes, outside, manual, log))
            result.Add(trial.cuts);
        return result;
    }
    internal static List<Region> Predict(Region r, double size, double minSize, double maxAR,
                                          bool holes, bool outside, string manual, Action<string> log)
    {
        return Trials(r, size, minSize, maxAR, holes, outside, manual, log)[0].cells;
    }
    static List<Trial> Trials(Region r, double size, double minSize, double maxAR, bool holes,
                               bool outside, string manual, Action<string> log)
    {
        if (r == null || r.Count == 0 || r.Area <= 0 || !(size >= minSize && minSize > 0 && maxAR >= 1))
            throw new ArgumentException("분할 경계 또는 메시 크기 오류");
        if (log == null) log = delegate {};
        var plans = new List<Trial>();
        var unique = new Dictionary<string, bool>();
        for (int mode = 0; mode < 3; ++mode)
        {
            var trial = new Trial(r, size, minSize, maxAR, mode);
            string error = trial.Run(holes, outside, manual);
            if (error != null)
            {
                log("SKIP plan " + (mode + 1) + " / " + error);
                continue;
            }
            string key = String.Join(";", trial.cuts.Select(c => c.ToString()).ToArray());
            if (unique.ContainsKey(key)) continue;
            unique.Add(key, true);
            log("Split plan " + (mode + 1) + " / cuts=" + trial.cuts.Count + " / regions=" +
                trial.cells.Count + " / non-mapped=" + trial.unmapped + " / score=" + trial.score);
            plans.Add(trial);
        }
        if (plans.Count == 0)
            throw new InvalidOperationException(r.id + " 안전한 분할 경로 없음. nx.log의 SKIP과 수동 분할선을 확인하세요.");
        return plans.OrderBy(t => t.score).ToList();
    }

    const double Eps = 1e-5;
    // Oriented edge graph for a half-plane. The material is on the left of each edge.
    // Unlike clipping a single polygon, this handles holes and disconnected pieces.
    class Graph
    {
        Dictionary<string, P> next = new Dictionary<string, P>();
        List<P> starts = new List<P>();
        public bool Link(P a, P b)
        {
            if ((a - b).Len < Eps || next.ContainsKey(a.Key)) return false;
            starts.Add(a);
            next.Add(a.Key, b);
            return true;
        }
        public bool Regions(List<Region> into, Region original)
        {
            var outer = new List<Region>();
            var holes = new List<Ring>();
            foreach (P start in starts)
            {
                if (!next.ContainsKey(start.Key)) continue;
                P current = start;
                Ring ring = new Ring { linearOnly = original.All(loop => loop.linearOnly) };
                do
                {
                    P end;
                    if (!next.TryGetValue(current.Key, out end)) return false;
                    next.Remove(current.Key);
                    ring.Add(current);
                    current = end;
                }
                while (current.Key != start.Key);
                if (ring.Count < 3 || ring.Area < Eps) return false;
                ring = ring.Clean();
                if (ring.Signed > 0) outer.Add(new Region { ring });
                else
                {
                    // Untouched openings keep their NX edge provenance even in a
                    // mixed panel with both planar polygons and sampled curves.
                    Ring source = original.Skip(1).FirstOrDefault(h => h[0].Key == start.Key && h.Count == ring.Count);
                    if (source != null)
                    {
                        ring.linearOnly = source.linearOnly;
                        ring.walls = source.walls;
                    }
                    holes.Add(ring);
                }
            }
            foreach (Ring hole in holes)
            {
                Region parent = outer.FirstOrDefault(z => z[0].Inside(hole[0]));
                if (parent == null) return false;
                parent.Add(hole);
            }
            into.AddRange(outer);
            return outer.Count > 0;
        }
    }
    static int Sign(double s) { return s > Eps ? 1 : s < -Eps ? -1 : 0; }
    // 0 = unchanged, -1 = ambiguous tangent or invalid topology, +1 = solid split.
    static int Slice(Region cell, Cut c, List<Region> parts, out int bridges)
    {
        bridges = 0;
        Ring outer = cell[0];
        if (outer.Max(q => c.Side(q)) <= Eps || outer.Min(q => c.Side(q)) >= -Eps) return 0;
        var hits = new List<P>();
        Graph pos = new Graph(), neg = new Graph();
        foreach (var loop in cell)
            for (int i = 0; i < loop.Count; ++i)
            {
                P a = loop[i], b = loop.At(i + 1);
                double sa = c.Side(a), sb = c.Side(b);
                int x = Sign(sa), y = Sign(sb);
                if (x == 0) hits.Add(a);
                if (x * y < 0)
                {
                    P meet = a + (b - a) * (sa / (sa - sb));
                    hits.Add(meet);
                    if (!(x > 0 ? pos : neg).Link(a, meet) || !(y > 0 ? pos : neg).Link(meet, b))
                        return -1;
                }
                else
                {
                    int side = x + y;
                    if (side == 0) side = Sign((b - a).Dot(c.d));
                    if (!(side > 0 ? pos : neg).Link(a, b)) return -1;
                }
            }
        hits.Sort((a, b) => a.Dot(c.d).CompareTo(b.Dot(c.d)));
        for (int i = 1; i < hits.Count; ++i)
        {
            P a = hits[i-1], b = hits[i], mid = (a + b) / 2;
            if (!cell.ContainsPoint(mid) || cell.Any(loop => loop.Distance(mid) < Eps)) continue;
            if (!pos.Link(a, b) || !neg.Link(b, a)) return -1;
            ++bridges;
        }
        if (bridges == 0 || !pos.Regions(parts, cell) || !neg.Regions(parts, cell)) return -1;
        return 1;
    }
    static bool Crossing(P a, P b, P c, P d)
    {
        P u = b - a, v = d - c;
        double den = u.Det(v);
        if (Math.Abs(den) < 1e-10) return false;
        double s = (c - a).Det(v) / den, t = (c - a).Det(u) / den;
        return s > Eps && s < 1 - Eps && t >= -Eps && t <= 1 + Eps;
    }

    class Trial
    {
        public List<Cut> cuts = new List<Cut>();
        public List<Region> cells;
        readonly List<Ring> openings;
        readonly double size, gap, ar, minimum, originalArea;
        readonly int mode;
        public double score;
        public int unmapped;
        public Trial(Region r, double size, double minSize, double maxAR, int mode)
        {
            this.size = size;
            this.mode = mode;
            ar = maxAR;
            minimum = minSize;
            gap = Math.Max(minimum, size * .12);
            var copy = new Region(r.id, r.Select(h => h.Clean()));
            openings = copy.Skip(1).ToList();
            originalArea = copy.Area;
            cells = new List<Region> { copy };
        }
        // Estimate in-plane seed lengths, conditioning and clearance, not the aspect
        // ratio of the entire region. Long rectangular panels need not be rejected.
        double Quality(Region cell)
        {
            Ring ring = cell[0];
            double perimeter = 0, penalty = 0;
            for (int i = 0; i < ring.Count; ++i)
                perimeter += (ring[i] - ring.At(i+1)).Len;
            if (cell.Area < gap * gap || 2 * cell.Area < perimeter * gap * .45)
                return double.PositiveInfinity;
            var corners = Corners(ring);
            for (int i = 0; i < corners.Count; ++i)
            {
                int k = corners[i], n = corners[(i+1)%corners.Count];
                P a = ring[k] - ring.At(k-1), b = ring.At(k+1) - ring[k];
                double sine = Math.Abs(a.Unit.Det(b.Unit));
                if (a.Dot(b) < 0 && sine < 1 / ar) return double.PositiveInfinity;
                double length = 0;
                for (int j = k; j != n; j = (j+1)%ring.Count)
                    length += (ring[j] - ring.At(j+1)).Len;
                if (length < gap) return double.PositiveInfinity;
                double seed = length / Math.Max(1, Math.Ceiling(length / size - 1e-8));
                double ratio = Math.Min(size, Math.Sqrt(cell.Area)) / Math.Max(Eps, seed);
                if (seed < minimum || ratio > ar + 1e-6) return double.PositiveInfinity;
                penalty += .01 * ratio + .04 * (1 - sine);
            }
            return penalty;
        }
        static bool Mappable(Region cell)
        {
            if (cell.Count != 1) return false;
            var k = Corners(cell[0]);
            if (k.Count != 4) return false;
            Ring ring = cell[0];
            foreach (int j in k)
                if ((ring[j] - ring.At(j-1)).Det(ring.At(j+1) - ring[j]) <= Eps) return false;
            return true;
        }
        bool Good(Region old, List<Region> next)
        {
            return next.Count > 1 && Math.Abs(next.Sum(z => z.Area) - old.Area) <= Math.Max(Eps, old.Area * 1e-7)
                   && next.All(z => !double.IsInfinity(Quality(z)));
        }
        // Limit a plane to the current host when it is isolated by an earlier cut.
        // No unrelated body is allowed inside the finite sheet's span.
        static Cut Bounded(Cut c, Ring host)
        {
            var contacts = new List<P>();
            for (int i = 0; i < host.Count; ++i)
            {
                P a = host[i], b = host.At(i+1);
                double sa = c.Side(a), sb = c.Side(b);
                if (Sign(sa) == 0) contacts.Add(a);
                if (Sign(sa) * Sign(sb) < 0) contacts.Add(a + (b-a) * (sa / (sa-sb)));
            }
            if (contacts.Count < 2) return null;
            contacts.Sort((a, b) => a.Dot(c.d).CompareTo(b.Dot(c.d)));
            return Sheet(c.why, contacts[0], contacts[contacts.Count-1]);
        }
        static bool Covers(Cut c, Ring outer)
        {
            if (c.path == null) return true;
            Cut span = Bounded(c, outer);
            if (span == null) return false;
            P a = c.path[0], b = c.path[1], u = (b - a).Unit;
            double s = (span.path[0] - a).Dot(u), t = (span.path[1] - a).Dot(u);
            return Math.Min(s,t) >= -Eps && Math.Max(s,t) <= (b - a).Len + Eps;
        }
        bool Apply(Cut c, bool crossHoles)
        {
            if (c == null) return false;
            var next = new List<Region>();
            int count = 0;
            foreach (Region cell in cells)
            {
                if (c.path != null && !Covers(c, cell[0]))
                {
                    P a = c.path[0], b = c.path[1];
                    if (cell.ContainsPoint((a+b)/2) &&
                        cell[0].Distance((a+b)/2) > Eps) return false;
                    for (int j = 0; j < cell[0].Count; ++j)
                        if (Crossing(a,b,cell[0][j],cell[0].At(j+1))) return false;
                    next.Add(cell);
                    continue;
                }
                if (!crossHoles && cell.Skip(1).Any(r => r.Min(q => c.Side(q)) < -Eps && r.Max(q => c.Side(q)) > Eps))
                    return false;
                var parts = new List<Region>();
                int bridges;
                int state = Slice(cell, c, parts, out bridges);
                if (state < 0 || state > 0 && !Good(cell, parts)) return false;
                if (state == 0) next.Add(cell);
                else
                {
                    next.AddRange(parts);
                    count += bridges;
                }
            }
            if (count == 0) return false;
            score += .04 * count;
            cuts.Add(c);
            cells = next;
            return true;
        }
        static P Major(Ring a)
        {
            P v = new P();
            for (int i = 0; i < a.Count; ++i)
                if ((a[i]-a.At(i+1)).Len > v.Len) v = a[i]-a.At(i+1);
            return v.Unit.Canon;
        }
        static P Left(P x) { return new P(-x.y, x.x); }
        // A gap must clear the projected EXTENTS of the openings, not just their
        // centroids. Prefer broad gaps that leave balanced groups on both sides.
        void Separate()
        {
            var todo = new Queue<Region>(cells);
            while (todo.Count > 0)
            {
                var host = todo.Dequeue();
                if (host.Count < 3) continue;
                P u = Major(host[0]);
                var axes = new List<P> {u, Left(u)};
                foreach (var h in host.Skip(1))
                {
                    P v = Major(h);
                    if (h.Shape == "Circle" || axes.Any(a => Math.Abs(a.Dot(v)) > .9999)) continue;
                    axes.Add(v);
                    axes.Add(Left(v));
                }
                var candidates = new List<Cut>();
                Action<P> search = axis =>
                {
                    var ordered = host.Skip(1).OrderBy(h => h.Min(p => p.Dot(axis))).ToList();
                    double hi = double.NegativeInfinity;
                    for (int i = 1; i < ordered.Count; ++i)
                    {
                        hi = Math.Max(hi, ordered[i-1].Max(p => p.Dot(axis)));
                        double lo = ordered[i].Min(p => p.Dot(axis));
                        if (lo-hi < 2 * gap) continue;
                        double t = mode == 1 ? .42 : .5;
                        Cut plane = Plane(axis * (lo*t + hi*(1-t)), Left(axis), "opening gap");
                        plane.rank = (lo - hi) * Math.Min(i, ordered.Count-i) / ordered.Count;
                        candidates.Add(plane);
                    }
                };
                foreach (P axis in axes) search(axis);
                // Diagonally adjacent holes may overlap in both principal
                // projections. Also test the directions between nearest centres.
                if (candidates.Count == 0)
                    foreach (var h in host.Skip(1))
                    {
                        P center = h.Center;
                        var adjacent = host.Skip(1).Where(k => k != h).OrderBy(k => (k.Center-center).Len);
                        foreach (var other in adjacent.Take(3))
                        {
                            P delta = other.Center - center;
                            if (delta.Len < Eps || axes.Any(v => Math.Abs(v.Dot(delta.Unit)) > .99999)) continue;
                            axes.Add(delta.Unit);
                            search(delta.Unit);
                        }
                    }
                foreach (var c in candidates.OrderByDescending(c => c.rank))
                {
                    int old = cells.Count;
                    if (!Apply(old == 1 ? c : Bounded(c,host[0]), false)) continue;
                    foreach (var child in cells)
                        if (child.Count > 2 && child.Count < host.Count &&
                            host.ContainsPoint(child[0][0] * .999 + child[0].Center * .001))
                            todo.Enqueue(child);
                    break;
                }
            }
        }
        Cut Tool(Cut c, Ring host, bool bounded) { return bounded ? Bounded(c, host) : c; }
        bool Grid(Ring h, Ring host, bool bounded)
        {
            P center;
            double radius;
            if (!h.TryCircle(out center,out radius)) return false;
            double width = radius + Math.Max(radius * (mode == 1 ? .25 : .55), size * (mode == 1 ? .60 : 1.1));
            double reach = host.Distance(center);
            P u = Major(host);
            if (reach < Math.Sqrt(2) * width + gap)
                for (int i = 0; i < host.Count; ++i)
                    if (center.Dist(host[i],host.At(i+1)) < reach + Eps)
                    {
                        u = (host.At(i+1)-host[i]).Unit.Canon;
                        break;
                    }
            if (mode == 2) u = (u + Left(u) * .25).Unit;
            P v = Left(u);
            // Keep the frame fitted to an off-centre hole; verify corners on
            // the actual panel contour instead of its bounding rectangle.
            for (int attempt = 0; attempt < 5; ++attempt)
            {
                double half = Math.Min(width, reach - gap);
                if (half - radius < gap) break;
                P a = center - (u+v)*half, b = center + (u-v)*half;
                P c = center + (u+v)*half, d = center + (v-u)*half;
                if (host.Inside(a) && host.Inside(b) && host.Inside(c) && host.Inside(d))
                {
                    var saved = cells;
                    int mark = cuts.Count;
                    double oldScore = score;
                    if (Apply(Tool(Plane(a,u,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(c,u,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(a,v,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(c,v,"O-grid frame"),host,bounded),false) &&
                        Apply(Sheet("O-grid sectors", a,c),true) &&
                        Apply(Sheet("O-grid sectors", b,d),true)) return true;
                    cells = saved;
                    score = oldScore;
                    cuts.RemoveRange(mark, cuts.Count-mark);
                }
                width = radius + (half-radius)*.7;
            }
            // Very tight opening: try four sectors across the original
            // quadrilateral without leaving a thin strip around the frame.
            if (host.Count != 4) return false;
            for (int i = 0; i < 2; ++i)
                if (center.Dist(host[i],host[i+2]) > radius * .4) return false;
            var prior = cells;
            int checkpoint = cuts.Count;
            double penalty = score;
            if (Apply(Sheet("O-grid direct", host[0],host[2]), true) &&
                Apply(Sheet("O-grid direct", host[1],host[3]), true)) return true;
            cells = prior;
            score = penalty;
            cuts.RemoveRange(checkpoint, cuts.Count - checkpoint);
            return false;
        }
        // Radius corners would leave four very small wedges if we extended
        // the tangent walls. Cut through the ends of the straight sections
        // instead. Opposite walls must agree on both stations.
        bool CornerPlanes(Ring h)
        {
            if (h.linearOnly || h.walls == null || h.walls.Count != 4) return false;
            var planes = new List<Cut>();
            foreach (Wall wall in h.walls)
            {
                if ((wall.b-wall.a).Len < gap) return false;
                foreach (P endpoint in new[] {wall.a,wall.b})
                {
                    Cut c = Plane(endpoint,Left(wall.along),"corner Face " + wall.face);
                    if (h.Min(q => c.Side(q)) > -gap || h.Max(q => c.Side(q)) < gap) return false;
                    if (!planes.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-6 && Math.Abs(t.Side(c.p)) < Eps))
                        planes.Add(c);
                }
            }
            if (planes.Count != 4) return false;
            var saved = cells;
            int mark = cuts.Count;
            double prior = score;
            foreach (Cut c in planes)
            {
                if (Interferes(c,h) || !Apply(c,true))
                {
                    cells = saved;
                    score = prior;
                    cuts.RemoveRange(mark,cuts.Count-mark);
                    return false;
                }
            }
            return true;
        }
        bool Interferes(Cut c, Ring h, bool allowWindows = false)
        {
            // Previously opened loops have left the current cells. Continue
            // protecting them when extending a different wall across the part.
            return openings.Any(o => o.Distance(h[0]) > Eps && !(allowWindows && o.Shape == "Rectangle") &&
                o.Min(q => c.Side(q)) < -Eps && o.Max(q => c.Side(q)) > Eps);
        }
        bool Opening(Ring h, Ring host, bool bounded, bool opened)
        {
            bool circle = h.Shape == "Circle";
            if (circle && Grid(h,host,bounded)) return true;
            if (!circle && CornerPlanes(h)) return true;
            int start = cuts.Count;
            var edges = new List<Cut>();
            Action<P,P,double,string> add = (point,axis,length,label) =>
            {
                if (length < gap || circle) return;
                var c = Plane(point,axis,label);
                if (edges.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-5 && Math.Abs(t.Side(c.p)) < gap)) return;
                c.rank = mode == 1 ? -length : mode == 2 ? Math.Abs(c.d.Dot(Major(host))) : length;
                edges.Add(c);
            };
            if (h.walls != null)
                foreach (Wall wall in h.walls)
                    add(wall.a,wall.along,(wall.b-wall.a).Len,"wall Face " + wall.face);
            // A sampled curved edge is not an NX planar wall. Use true straight
            // edges for imported polygons, and retain the geometric fixture path.
            if (h.walls == null || h.linearOnly)
                for (int i = 0; i < h.Count; ++i)
                {
                    P e = h.At(i+1) - h[i];
                    add(h[i],e,e.Len,"opening");
                }
            // A plane may cross a staggered rectangular window if the
            // simulated cells on both sides pass all quality checks. Preserve
            // other aperture layouts, especially circular O-grid sectors.
            bool windows = h.Shape == "Rectangle";
            foreach (var c in edges.OrderByDescending(c => c.rank))
            {
                if (h.Min(q => c.Side(q)) < -Eps && h.Max(q => c.Side(q)) > Eps) continue;
                // Wall extensions are planes across the entire panel, even if
                // a gap cutter previously separated the aperture from its peers.
                if (!Interferes(c,h,windows) && Apply(c,windows) && edges.Count > 4 && cuts.Count - start >= 2)
                    break;
            }
            if (opened || cuts.Count > start) return true;
            // No usable straight support. A chord through the void is permitted
            // only when the same host has no neighbouring uncut openings.
            if (cells.Any(z => z.Count > 2 && z[0].Inside(h[0]))) return false;
            P dir = Major(host);
            if (mode == 1) dir = Left(dir);
            if (mode == 2) dir = (dir + Left(dir)).Unit;
            return Apply(Tool(Plane(h.Center,dir,"opening chord"),host,bounded), true);
        }
        // For an isolated triangle, cut one bent connected sheet first. Its
        // junction is then on an existing wall for the second straight sheet.
        bool Triangle(Region z)
        {
            var r = z[0];
            P a = r[mode], b = r.At(mode+1), c = r.At(mode+2);
            P u = (a+b)/2, v = (b+c)/2, w = (c+a)/2;
            P m = r.Center;
            if (mode == 1)
            {
                double x = (b-c).Len, y = (a-c).Len, t = (a-b).Len;
                m = (a*x + b*y + c*t) / (x+y+t);
            }
            var pieces = new List<Region> {
                new Region { new Ring { a,u,m,w } },
                new Region { new Ring { b,v,m,u } },
                new Region { new Ring { c,w,m,v } }
            };
            if (!Good(z,pieces) || !pieces.All(t => Mappable(t))) return false;
            cuts.Add(Sheet("triangle junction",u,m,v));
            cuts.Add(Sheet("triangle spoke",w,m));
            cells.Remove(z);
            cells.AddRange(pieces);
            return true;
        }
        // Visible chords, including midpoint endpoints for odd polygons.
        // The two walks along the input ring retain its exact outer edges.
        bool Divide(Region z)
        {
            Ring r = z[0];
            int n = r.Count;
            if (z.Count != 1 || Mappable(z) || LogicalSides(r) != n) return false;
            if (n == 3) return Triangle(z);
            double best = double.PositiveInfinity;
            List<Region> chosen = null;
            Cut tool = null;
            for (int i = 0; i < n; ++i)
            {
                int start = (i + mode) % n;
                P a = r[start], prev = r.At(start-1), next = r.At(start+1);
                bool reflex = (a-prev).Det(next-a) < -Eps;
                Action<int, P, string> consider = (j, b, reason) =>
                {
                    if ((a-b).Len < gap || !r.Inside((a+b)/2)) return;
                    for (int k = 0; k < n; ++k)
                        if (Crossing(a,b,r[k],r.At(k+1))) return;
                    Ring left = new Ring { linearOnly = r.linearOnly }, right = new Ring { linearOnly = r.linearOnly };
                    for (int k = 0; k <= j; ++k) left.Add(r.At(start+k));
                    if ((left[left.Count-1]-b).Len > Eps) left.Add(b);
                    right.Add(b);
                    for (int k = j+1; k <= n; ++k) right.Add(r.At(start+k));
                    if (left.Count < 3 || right.Count < 3 || left.Signed < Eps || right.Signed < Eps) return;
                    var trial = new List<Region> { new Region { left.Clean() }, new Region { right.Clean() } };
                    if (trial.Any(t => t[0].Count >= n) || !Good(z,trial)) return;
                    double cost = trial.Sum(t => Quality(t) + (Mappable(t) ? 0 : t[0].Count == 3 ? 6 : 3)) +
                                  (a-b).Len / Math.Sqrt(z.Area) * .1;
                    if (reason == "notch") cost -= .35;
                    if (cost >= best) return;
                    best = cost;
                    chosen = trial;
                    tool = Sheet(reason,a,b);
                };
                if (reflex)
                {
                    foreach (P ray in new[] { a-prev, a-next })
                        for (int j = 1; j < n-1; ++j)
                        {
                            P q = r.At(start+j), edge = r.At(start+j+1)-q;
                            double det = ray.Det(edge);
                            if (Math.Abs(det) < 1e-10) continue;
                            double u = (q-a).Det(ray)/det;
                            if (u < -Eps || u >= 1 - Eps || (q-a).Det(edge)/det <= Eps) continue;
                            consider(j, q + edge*Math.Max(0,u), "notch");
                        }
                }
                if (n > 4) consider(3,r.At(start+3),"polygon diagonal");
                if (n % 2 == 1) consider(2,(r.At(start+2)+r.At(start+3))/2,"polygon midpoint");
                if (reflex || n == 4 || chosen == null) consider(2,r.At(start+2),"polygon ear");
            }
            if (chosen == null) return false;
            cells.Remove(z);
            cells.AddRange(chosen);
            cuts.Add(tool);
            return true;
        }
        public string Run(bool holes, bool outside, string manual)
        {
            foreach (string token in (manual ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var parts = token.Trim().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length != 2) throw new Exception("Split 예시: 0,100 1,0");
                var c = Plane(P.Parse(parts[0]).Flat,P.Parse(parts[1]).Flat,"manual");
                if (cuts.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-6 && Math.Abs(t.Side(c.p)) < Eps)) continue;
                if (!Apply(c,true)) return "수동선이 유효한 영역을 만들지 못함 " + c;
            }
            if (holes)
            {
                if (mode != 2) Separate();
                var sources = new List<Region>(cells);
                foreach (Region host in sources)
                    foreach (var h in host.Skip(1).OrderByDescending(a => a.Area))
                    {
                        bool opened = !cells.Any(z => z.Skip(1).Any(loop => loop.Distance(h[0]) < Eps));
                        // Aligned windows can share one wall plane. The second
                        // still has independent perpendicular walls to extend.
                        if (opened && !(h.linearOnly || h.Shape == "Rectangle")) continue;
                        if (!Opening(h,host[0],sources.Count > 1,opened))
                            return "개구부 간섭 또는 최소 크기 " + h.Shape + " @ " + h.Center;
                    }
                if (cells.Any(z => z.Count > 1)) return "분할되지 않은 내부 개구부";
            }
            if (outside || holes && cuts.Count > 0)
            {
                var todo = new Queue<Region>(cells);
                while (todo.Count > 0)
                {
                    Region current = todo.Dequeue();
                    int n = cells.Count;
                    if (!Divide(current)) continue;
                    for (int i = n-1; i < cells.Count; ++i) todo.Enqueue(cells[i]);
                }
            }
            if (outside && cuts.Count == 0 && cells[0].Count == 1 && !Mappable(cells[0]))
                return "외곽 분할 후보 없음";
            if (Math.Abs(cells.Sum(z => z.Area)-originalArea) > Math.Max(Eps,originalArea * 1e-7))
                return "예상 분할 면적 불일치";
            foreach (var zone in cells)
            {
                if (!Mappable(zone)) ++unmapped;
                if (cuts.Count > 0) score += Quality(zone);
            }
            score += cuts.Count + 100 * unmapped;
            return double.IsInfinity(score) ? "분할 품질 기준 미달" : null;
        }
    }
    double rank;
}
}
namespace PanelCore
{
public class Rules
{
    public static string Role(string a)
    {
        a = a.ToUpperInvariant();
        string[] list = { "INSERT",   "BOLT",   "WASHER", "BRACKET", "HARDWARE", "HEAT PIPE", "HEATPIPE",
                          "REINFORC", "인서트", "볼트",   "와셔",    "브래킷",   "보강" };
        // A panel test name can describe the bore it contains. Do not skip
        // that entire part during post-save validation. Retain hardware rules
        // for actual bolt names and all other accessory classifications.
        foreach (string k in list)
        {
            int pos = a.IndexOf(k, StringComparison.Ordinal);
            if (pos < 0) continue;
            if (k == "BOLT" || k == "볼트")
            {
                string prefix = a.Substring(0,pos);
                string suffix = a.Substring(pos + k.Length).TrimStart(' ', '_', '-');
                if (prefix.Contains("PANEL") || prefix.Contains("패널") ||
                    suffix.StartsWith("HOLE") || suffix.StartsWith("홀")) continue;
            }
            return k;
        }
        if (a.Contains("CORE"))
            return "Core";
        if (a.Contains("UPPER"))
            return "Upper";
        if (a.Contains("LOWER"))
            return "Lower";
        return "Panel";
    }
    public static bool PanelBody(string a)
    {
        return Array.IndexOf(new[] { "Panel", "Core", "Upper", "Lower" }, Role(a)) >= 0;
    }
    public static bool Layers(double[][] bands, out double up, out double down)
    {
        up = down = 0;
        var b = bands.OrderBy(t => t[0]).ToArray();
        if (b.Length != 3 || Math.Abs(b[0][1] - b[1][0]) > .001 || Math.Abs(b[1][1] - b[2][0]) > .001)
            return false;
        if (b.Any(t => t[1] <= t[0] || Math.Abs(t[2] / b[0][2] - 1) > .002))
            return false;
        up = b[2][1] - b[2][0];
        down = b[0][1] - b[0][0];
        return b[1][1] - b[1][0] > Math.Max(up, down);
    }
}
}
