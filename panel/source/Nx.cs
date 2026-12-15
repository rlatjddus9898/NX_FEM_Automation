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
using NXOpen.CAE;
using NXOpen.Utilities;
using PanelCore;
using Region = PanelCore.Region;
using Patch = PanelCore.Patch;
using Frame = PanelCore.Frame;
using Axis = PanelCore.Axis;
using Design = PanelCore.Design;
using Cut = PanelCore.Cut;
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
        using (PartSaveStatus status = p.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False))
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
    static void Loaded(PartLoadStatus st, string phase, bool opening)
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
            Loaded(st, phase, true);
            Need(doc != null && SamePath(doc.FullPath, path), phase + " · 요청한 파일과 NX가 연 파일이 다릅니다.");
            if (!doc.IsFullyLoaded)
                Loaded(doc.LoadFully(), phase + " · 전체 로드", true);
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
        Patch a = new Patch { n = V(axis), p = V(origin), id = f.Tag.ToString() };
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
            label[b.Tag] = b.Name;
        if (!direct || all.Count == 0)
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
        Need(targets.Count > 0, "패널 Body를 지정하십시오.");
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
    static Region Boundary(string id, Face[] faces, Frame f)
    {
        Need(faces.Length > 0, id + " 기준면 없음");
        var lines = new List<List<P>>();
        foreach (var group in faces.SelectMany(t => t.GetEdges()).GroupBy(e => e.Tag))
            if (group.Count == 1)
            {
                Edge e = group.First();
                try
                {
                    lines.Add(Sample(e, f));
                }
                catch (Exception ex)
                {
                    throw new Exception(id + " Edge " + e.Tag + " " + ex.Message);
                }
            }
        var loops = new List<Ring>();
        while (lines.Count > 0)
        {
            Ring a = new Ring(lines[0]);
            lines.RemoveAt(0);
            while ((a.Last() - a[0]).Len > .0001)
            {
                int i = lines.FindIndex(r => (r[0] - a.Last()).Len < .0001 || (r.Last() - a.Last()).Len < .0001);
                Need(i >= 0, id + " 열린 Edge chain @ " + a.Last());
                var next = lines[i];
                if ((next[0] - a.Last()).Len > .0001)
                    next.Reverse();
                a.AddRange(next.Skip(1));
                lines.RemoveAt(i);
            }
            a.RemoveAt(a.Count - 1);
            loops.Add(a.Clean());
        }
        Region r0 = new Region(id, loops);
        foreach (Ring a in r0.Skip(1))
        {
            Need(r0[0].Inside(a[0]), "분리된 패치 " + id);
            Log(id + " " + a.Shape + " @ " + a.Center + " area ≈ " + a.Area);
        }
        return r0;
    }
    static void Split(List<Body> bs, Frame f, List<Cut> cuts)
    {
        foreach (Cut c in cuts)
        {
            Need(!File.Exists(FileAt("split.stop")), "분할 중지");
            Log("Split " + c);
            P p = f.World(c.p), normal = f.z.Cross(f.x * c.d.x + f.y * c.d.y);
            var hit =
                bs.Where(
                      b =>
                      {
                          var v =
                              Planar(new[] { b }).SelectMany(t => t.vertices).Select(q => (q - p).Dot(normal)).ToList();
                          return v.Min() < -.001 && v.Max() > .001;
                      })
                    .ToList();
            if (hit.Count == 0)
                continue;
            double before = Volume(hit);
            int count;
            Tag[] made;
            var other = new Dictionary<Tag, byte>();
            foreach (Body body in part.Bodies.ToArray())
                if (body.IsSolidBody && !hit.Contains(body))
                    other[body.Tag] = 0;
            var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, "Split plane");
            try
            {
                Tag tool;
                uf.Modl.CreatePlane(A(p), A(normal), out tool);
                uf.Modl.SplitBody(hit.Count, hit.Select(b => b.Tag).ToArray(), tool, out count, out made);
            }
            catch (NXException e)
            {
                Log("Plane " + e.Message + " / sheet cutter");
                session.UndoToMark(mark, "Split plane");
                double length = Planar(hit).SelectMany(t => t.vertices).Max(v => (v - p).Len) * 2 + f.h + 1;
                P d = f.z.Cross(normal) * length;
                var edge = part.Curves.CreateLine(Pt(p - d - f.z * length), Pt(p + d - f.z * length));
                Tag[] ft;
                uf.Modl.CreateExtruded1(new[] { edge.Tag }, "0", new[] { "0", (2 * length).ToString("G12") }, A(p),
                                        A(f.z), FeatureSigns.Nullsign, Tag.Null, out ft);
                Body sheet = Result(ft[0]);
                Need(sheet.IsSheetBody, "Split cutter sheet 생성 실패");
                edge.Blank();
                uf.Modl.SplitBody(hit.Count, hit.Select(b => b.Tag).ToArray(), sheet.Tag, out count, out made);
            }
            foreach (var b in hit)
                bs.Remove(b);
            var result = part.Bodies.ToArray().Where(b => b.IsSolidBody && !other.ContainsKey(b.Tag)).ToList();
            count = result.Count;
            Need(count > hit.Count && Math.Abs(Volume(result) - before) < Math.Max(.001, before * 1e-5),
                 "Split 체적 또는 개수 불일치 " + c);
            foreach (Body b in result)
            {
                Valid(b);
                double min = b.GetEdges().Min(e => e.GetLength());
                Need(min >= Num("MinSize") - .0001, "짧은 Edge " + b.Tag + " " + min);
                bs.Add(b);
            }
        }
    }
    static double[] Band(Body b, Frame f)
    {
        var points = Planar(new[] { b }).SelectMany(a => a.vertices).Select(p => f.Local(p).z).ToList();
        double lo = points.Min(), hi = points.Max();
        return new[] { lo, hi, Caps(b, f, lo).Sum(t => Area(t)) };
    }
    static List<Body> slabs = new List<Body>();
    static Design ReadShape(List<Body> bs, Frame f, bool requireSweep)
    {
        var d = new Design { f = f };
        var bands = new Dictionary<Body, double[]>();
        foreach (Body body in bs)
            bands.Add(body, Band(body, f));
        var groups = bs.GroupBy(b => Math.Round(bands[b][0], 3) + "|" + Math.Round(bands[b][1], 3))
                         .OrderBy(group => bands[group.First()][0])
                         .ToList();
        var table = groups
                        .Select(group => new[] { bands[group.First()][0], bands[group.First()][1],
                                                 group.Sum(b => bands[b][2]) })
                        .ToArray();
        if (groups.Count == 3 && Rules.Layers(table, out d.upper, out d.lower))
        {
            double offset = table[0][0];
            f.o = f.o + f.z * offset;
            f.h = table[2][1] - offset;
            Log("Upper / Core / Lower " + d.upper + " / " + (f.h - d.upper - d.lower) + " / " + d.lower);
            slabs = groups[1].ToList();
            foreach (var group in groups)
            {
                if (group.Count != slabs.Count)
                    Need(!requireSweep, "세 적층의 분할 수 불일치");
            }
        }
        else
        {
            Need(groups.Count == 1, "적층 불일치 또는 복수 후보입니다. Body를 지정하십시오.");
            slabs = bs.ToList();
            f.o = f.o + f.z * table[0][0];
            f.h = table[0][1] - table[0][0];
        }
        f.Validate();
        Log("O " + f.o + " X " + f.x + " Y " + f.y + " Z " + f.z + " Thickness " + f.h);
        double low = d.lower, high = f.h - d.upper;
        foreach (Body b in slabs)
        {
            Valid(b);
            string id = "Body_" + b.Tag;
            Face[] bot = Caps(b, f, low), top = Caps(b, f, high);
            Region src = Boundary(id, bot, f), dst = Boundary(id, top, f);
            double volume = Volume(new[] { b });
            double prism = bot.Sum(t => Area(t)) * (high - low);
            bool sweep = src.Count == dst.Count && Math.Abs(src.Area - dst.Area) < src.Area * .0001 &&
                         Math.Abs(volume - prism) < Math.Max(.001, prism * .0001) &&
                         src.SelectMany(r => r).All(p => dst.Min(r => r.Distance(p)) < .02);
            Log(id + " A=" + src.Area + " V=" + volume + " min edge=" + b.GetEdges().Min(e => e.GetLength()) +
                " min face=" + b.GetFaces().Min(t => Area(t)) + " Sweep=" + sweep);
            if (requireSweep)
                Need(sweep, id + " 두께 변화, Blind Pocket 또는 면 불일치. 재작업 필요");
            d.zones.Add(src);
        }
        if (d.upper > 0 && requireSweep)
        {
            foreach (int k in new[] { 0, 2 })
                foreach (var b in groups[k])
                {
                    double level = k == 0 ? d.lower : f.h - d.upper;
                    Region r = Boundary("Skin_" + b.Tag, Caps(b, f, level), f);
                    Need(d.zones.Any(t => Math.Abs(t.Area - r.Area) < t.Area * .0001 &&
                                          r.SelectMany(p => p).All(q => t.Min(ring => ring.Distance(q)) < .02)),
                         "Facesheet / Core 접합 불일치 " + b.Tag);
                }
        }
        return d;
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
    static void Derived(Design d, List<Body> bodies)
    {
        Frame f = d.f;
        var coreBodies = new List<Body>(slabs);
        double down = Num("Down"), up = Num("Up"), glue = Num("Glue");
        double bot = down + glue, top = f.h - up - glue;
        if (d.upper > 0)
            foreach (Body b in bodies.Where(t => !slabs.Contains(t)))
                b.Blank();
        foreach (var b in coreBodies)
        {
            if (d.upper == 0)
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
                double gap = glue + (Val("Surface") == "Outer" ? h : Val("Surface") == "Mid" ? h * .5 : 0);
                foreach (Face t in cap)
                {
                    Tag sh;
                    uf.Modl.ExtractFace(t.Tag, 0, out sh);
                    Body body = BodyOf(sh);
                    Need(body.IsSheetBody, "Extract sheet 실패 " + t.Tag);
                    body.SetName(high ? "UPPER_SHEET" : "LOWER_SHEET");
                    if (gap > 0)
                        Shift(body.GetFaces(), gap);
                    Need(Caps(body, f, high ? top + gap : bot - gap).Length > 0, "Shell offset 위치 불일치 " + t.Tag);
                }
            }
        }
        double actual = Volume(coreBodies);
        Log("Derived Core Volume " + actual);
        Need(Math.Abs(actual - d.Area * Num("Core")) < .01 * actual, "Core 체적 불일치");
        Save(part);
    }
    static void CAD(string action)
    {
        bool edit = action == "split", derive = action == "derive";
        Need(edit || derive || action == "read", "지원하지 않는 FEM 작업");
        part = Open(Val("Source"));
        CheckUnits();
        if (edit || derive)
        {
            string file = Val("Output");
            Need(!File.Exists(file), "출력 파일이 존재합니다.");
            using (PartSaveStatus status = part.SaveAs(file))
                Need(status == null || status.NumberUnsavedParts == 0, "Save As 실패");
            Need(String.Equals(Path.GetFullPath(part.FullPath), Path.GetFullPath(file),
                               StringComparison.OrdinalIgnoreCase), "FEM 복사본 확인 실패");
        }
        var bs = Select(true);
        Frame f = Axis.Detect(Planar(bs), Flag("Flip"));
        double before = Volume(bs);
        Log("Input mm3 " + before);
        if (edit)
        {
            Design d = ReadShape(bs, f, false);
            if (d.zones.Count == 1)
            {
                var cuts = Cut.Plan(d.zones[0], Num("Size"), Flag("CutHoles"), Flag("CutOutline"), Val("Lines"), Log);
                foreach (var c in cuts)
                    Log("Plan " + c);
                if (cuts.Count > 0)
                    Split(bs, f, cuts);
            }
            else if (Val("Lines").Length > 0 && edit)
                Split(bs, f, Cut.Plan(d.zones[0], Num("Size"), false, false, Val("Lines"), Log));
        }
        Design result = ReadShape(bs, f, true);
        if (edit)
        {
            Need(Math.Abs(Volume(bs) - before) <= Math.Max(.001, before * .00001), "분할 전후 전체 체적 불일치");
            Save(part);
            var ids = new List<string>();
            int n = 0;
            foreach (Body body in part.Bodies.ToArray())
            {
                if (!body.IsSolidBody) continue;
                ++n;
                if (bs.Any(b => b.Tag == body.Tag)) ids.Add("B" + n);
            }
            Need(ids.Count == bs.Count, "분할 후 대상 Body 확인 실패");
            File.WriteAllText(FileAt("split.bodies"), String.Join(",", ids.ToArray()));
        }
        result.Write(FileAt(action + ".boundary"));
        if (derive)
            Derived(result, bs);
    }
    static int[] Integers(string l)
    {
        return l.Split(new[] { ',' }).Select(t => int.Parse(t)).ToArray();
    }
    static void Elements(NodeElementManager mgr, Dictionary<int, FENode> nodes, string file, bool solid, string name)
    {
        var rows = File.ReadAllLines(FileAt(file));
        Need(rows.Length > 0, "빈 메시");
        var b = mgr.CreateMultipleElementCreateBuilder(rows.Length);
        try
        {
            b.NewMeshOption = MultipleElementCreateBuilder.NewMeshType.Create;
            b.MeshName = name;
            b.ElementType.ElementDimension =
                solid ? ElementTypeBuilder.ElementType.SweepSolid : ElementTypeBuilder.ElementType.QuadShell;
            b.ElementType.ElementOrder = ElementTypeBuilder.ElementOrderType.Linear;
            var types = b.ElementType.GetElementTypeNames();
            string selected = types.FirstOrDefault(t => t.ToUpperInvariant().Contains(solid ? "HEXA" : "QUAD4") &&
                                                        !t.Contains("20") && !t.Contains("8Q"));
            Need(selected != null, "요소 선택 불가 " + String.Join(",", types));
            Log(name + " " + selected);
            b.ElementType.ElementTypeName = selected;
            b.ElementType.DestinationCollector.AutomaticMode = true;
            foreach (string row in rows)
            {
                int[] ids = Integers(row);
                b.AddElement(ids.Skip(1).Select(i => nodes[i]).ToArray(), ids[0]);
            }
            FEElement[] created = b.CommitElements();
            meshSets[name] = created;
            Need(created != null && created.Length == rows.Length, "요소 수 불일치");
            foreach (var e in created)
                Need(e.GetNodes().Length == (solid ? 8 : 4), "요소 차수 불일치 " + e.Label);
        }
        finally
        {
            b.Destroy();
        }
    }
    static Dictionary<string, FEElement[]> meshSets = new Dictionary<string, FEElement[]>();
    static string Norm(string s)
    {
        return new string(s.ToUpperInvariant().Where(k => Char.IsLetterOrDigit(k)).ToArray())
            .Replace("³", "3")
            .Replace("²", "2");
    }
    static string Key(BasePropertyTable t, params string[] keys)
    {
        var actual = Enumerable.Range(0, t.GetPropertyCount()).Select(i => t.GetPropertyNameByIndex(i)).ToList();
        foreach (string key in keys)
        {
            string k = actual.FirstOrDefault(p => Norm(p) == Norm(key));
            if (k != null)
                return k;
        }
        throw new Exception(t.DescriptorNeutralName + " 속성 없음 " + keys[0] + " / " + String.Join(",", actual));
    }
    static Unit SI(FemPart fem, params string[] symbols)
    {
        foreach (Unit u in fem.UnitCollection.ToArray())
            if (!String.IsNullOrEmpty(u.Measure) && symbols.Any(a => a == u.Symbol || a == u.TypeName))
                return u;
        throw new Exception("단위 확인 필요 " + symbols[0]);
    }
    static void Scalar(FemPart fem, BasePropertyTable table, double value, Unit unit, params string[] names)
    {
        string prop = Key(table, names);
        table.SetBaseScalarWithDataPropertyValue(prop, value, unit);
        double actual;
        Unit u;
        table.GetBaseScalarWithDataPropertyValue(prop, out actual, out u);
        Need(u != null && Math.Abs(fem.UnitCollection.Convert(u, unit, actual) - value) < 1e-6 * Math.Max(1, value),
             "열물성 읽기 불일치 " + prop);
    }
    static PhysicalMaterial NewMaterial(FemPart fem, int index)
    {
        bool core = index == 0;
        string side = index == 1 ? "U" : index == 2 ? "L" : "";
        PhysicalMaterialBuilder b = fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder(
            core ? PhysicalMaterial.Type.Orthotropic : PhysicalMaterial.Type.Isotropic);
        try
        {
            b.Name = core ? "PANEL_EQ_CORE" : side + "_" + Val(index == 1 ? "Upper" : "Lower");
            BasePropertyTable t = b.PropertyTable;
            Scalar(fem, t, Num("Rho" + side), SI(fem, "kg/m^3", "kg/m³", "KilogramPerCubicMeter"), "MassDensity",
                   "Density");
            Scalar(fem, t, Num("Cp" + side), SI(fem, "J/(kg*K)", "J/(kg·K)", "J/(kg K)", "JoulePerKilogramKelvin"),
                   "SpecificHeat", "SpecificHeatCapacity");
            Unit u = SI(fem, "W/(m*K)", "W/(m·K)", "W/(m K)", "WattPerMeterKelvin");
            if (core)
            {
                Scalar(fem, t, Num("Kx"), u, "ThermalConductivityX", "ThermalConductivity1", "ThermalConductivity11",
                       "ThermalConductivityXX");
                Scalar(fem, t, Num("Ky"), u, "ThermalConductivityY", "ThermalConductivity2", "ThermalConductivity22",
                       "ThermalConductivityYY");
                Scalar(fem, t, Num("Kz"), u, "ThermalConductivityZ", "ThermalConductivity3", "ThermalConductivity33",
                       "ThermalConductivityZZ");
            }
            else
                Scalar(fem, t, Num(index == 1 ? "Ku" : "Kl"), u, "ThermalConductivity");
            PhysicalMaterial m = b.Commit() as PhysicalMaterial;
            Need(m != null, "재료 생성 실패 " + side);
            return m;
        }
        finally
        {
            b.Destroy();
        }
    }
    static void Physics(FemPart fem, NodeElementManager mgr)
    {
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, "Panel materials");
        try
        {
            Design d = Design.Read(FileAt("read.boundary"));
            double a = Num("Angle") * Math.PI / 180;
            P x = d.f.x * Math.Cos(a) + d.f.y * Math.Sin(a), y = d.f.z.Cross(x), z = d.f.z;
            Matrix3x3 axes = new Matrix3x3();
            axes.Xx = x.x;
            axes.Xy = x.y;
            axes.Xz = x.z;
            axes.Yx = y.x;
            axes.Yy = y.y;
            axes.Yz = y.z;
            axes.Zx = z.x;
            axes.Zy = z.y;
            axes.Zz = z.z;
            var cs = fem.CoordinateSystems.CreateCoordinateSystem(Pt(d.f.o), axes, false);
            cs.SetName("PANEL_RIBBON");
            for (int i = 0; i < 3; i++)
            {
                bool core = i == 0;
                string name = core ? "PANEL_CORE" : i == 1 ? "PANEL_UPPER" : "PANEL_LOWER";
                PhysicalMaterial mat = NewMaterial(fem, i);
                PhysicalPropertyTable prop = fem.PhysicalPropertyTables.CreatePhysicalPropertyTable(
                    core ? "PSOLID" : "PSHELL", "STRUCTURAL", Val("Solver"), name, 7001 + i);
                var table = prop.PropertyTable;
                string key = Key(table, "material", "material name", "material 1", "mid1", "mid");
                table.SetMaterialPropertyValue(key, false, mat);
                bool inherited;
                PhysicalMaterial check;
                table.GetMaterialPropertyValue(key, out inherited, out check);
                Need(check != null && check.Tag == mat.Tag, "Material link " + name);
                TaggedObject[] cells = Array.ConvertAll(meshSets[name], e => (TaggedObject)e);
                if (core)
                {
                    string direction = Key(table, "Material Coordinate System", "Coordinate System", "CORDM");
                    table.SetCoordinateSystemPropertyValue(direction, cs);
                    Need(table.GetCoordinateSystemPropertyValue(direction).Tag == cs.Tag, "Core CSYS mismatch");
                    var b = mgr.CreateSolidEadBuilder();
                    try
                    {
                        Need(b.Elements.Selection.Add(cells), "Core 선택 실패");
                        b.PhysicalPropertyTableState = SolidEADBuilder.State.Apply;
                        b.PhysicalPropertyTable = prop;
                        b.Commit();
                    }
                    finally
                    {
                        b.Destroy();
                    }
                }
                else
                {
                    Scalar(fem, table, Num(i == 1 ? "Up" : "Down"), SI(fem, "mm", "MilliMeter"), "Thickness",
                           "Shell Thickness", "T");
                    var b = mgr.CreateShellEadBuilder();
                    try
                    {
                        Need(b.Elements.Selection.Add(cells), "Shell 선택 실패");
                        b.PhysicalPropertyTableState = ShellEADBuilder.State.Apply;
                        b.PhysicalPropertyTable = prop;
                        b.Commit();
                    }
                    finally
                    {
                        b.Destroy();
                    }
                }
            }
            fem.BaseFEModel.UpdateFemodel();
            Log("열물성 속성 설정 및 읽기 대조. 실제 Solver 확인 필요");
            File.WriteAllText(
                FileAt("material-status.txt"),
                "NX property assignment attempted and table values checked. Solver verification is pending.");
            File.WriteAllText(FileAt("materials.applied"), "OK");
        }
        catch (Exception ex)
        {
            session.UndoToMark(mark, "Panel materials");
            Log("열물성 설정 롤백 · " + ex);
            File.WriteAllText(FileAt("material-status.txt"),
                              "Mesh only. Property assignment rolled back. " + ex.Message, Encoding.UTF8);
        }
    }
    static void Fem()
    {
        Part master = Open(Val("WorkPart"));
        part = master;
        CheckUnits();
        FemPart fem = session.Parts.NewBaseDisplay(Val("Output"), BasePart.Units.Millimeters) as FemPart;
        Need(fem != null, "FEM Part 생성 실패");
        using (FemCreationOptions opt = fem.NewFemCreationOptions()) using (FemSynchronizeOptions sync =
                                                                                fem.NewFemSynchronizeOptions())
        {
            opt.SetAutoGenIdeal(false);
            opt.SetCadData(master, "");
            sync.SetAllSynchronizeFlags(false);
            opt.SetGeometryOptions(FemCreationOptions.UseBodiesOption.VisibleBodies, new Body[0], sync);
            opt.SetSolverOptions(Val("Solver"), Val("Analysis"), BaseFemPart.AxisymAbstractionType.None);
            opt.SetDescription(new[] { Flag("MeshOnly")
                ? "Panel Lab - mesh only. Assign thickness and materials before analysis."
                : "Panel Lab - check material-status.txt and interfaces.csv before analysis." });
            fem.FinalizeCreation(opt);
        }
        fem.SetFemAsWork();
        NodeElementManager mgr = fem.BaseFEModel.NodeElementMgr;
        var rows = File.ReadAllLines(FileAt("nodes.csv"));
        var b = mgr.CreateMultipleNodeCreateBuilder(rows.Length);
        var map = new Dictionary<int, FENode>();
        try
        {
            b.AddNodes(rows.Select(line => Pt(P.Parse(line.Substring(line.IndexOf(',') + 1)))).ToArray(),
                       Enumerable.Range(1, rows.Length).ToArray());
            foreach (FENode n in b.CommitNodes())
                map.Add(n.Label, n);
        }
        finally
        {
            b.Destroy();
        }
        Need(map.Count == rows.Length, "노드 수 불일치");
        Elements(mgr, map, "core.csv", true, "PANEL_CORE");
        Elements(mgr, map, "lower.csv", false, "PANEL_LOWER");
        Elements(mgr, map, "upper.csv", false, "PANEL_UPPER");
        fem.BaseFEModel.UpdateFemodel();
        if (Flag("MeshOnly"))
            File.WriteAllText(FileAt("material-status.txt"), "물성 미입력 · 메시 생성 완료", Encoding.UTF8);
        else
            Physics(fem, mgr);
        Save(fem);
        Log("Mesh saved. Solver physics verification pending.");
    }
    static void Verify()
    {
        FemPart fem = OpenDocument(Val("Source"), true) as FemPart;
        Need(fem != null, "FEM 다시 열기 실패");
        string expected = Val("WorkPart");
        Need(File.Exists(expected), "FEM 참조 PRT가 없습니다. " + expected);
        var linked = fem.AssociatedCadPart;
        string actualPath = linked == null ? fem.FullPathForAssociatedCadPart : linked.FullPath;
        Need(SamePath(actualPath, expected), "FEM 참조 PRT 불일치 · 예상 " + expected + " · 실제 " + actualPath);
        Log("FEM 참조 확인 · " + actualPath);
        using (FENodeLabelMap nodes = fem.BaseFEModel.FenodeLabelMap) using (FEElementLabelMap cells =
                                                                                 fem.BaseFEModel.FeelementLabelMap)
        {
            int n = 0, m = 0;
            foreach (string row in File.ReadLines(FileAt("nodes.csv")))
            {
                P pos = P.Parse(row.Substring(row.IndexOf(',') + 1));
                Need((V(nodes.GetNode(++n).Coordinates) - pos).Len < .0001, "노드 좌표 " + n);
            }
            foreach (string file in new[] { "core.csv", "lower.csv", "upper.csv" })
                foreach (string row in File.ReadLines(FileAt(file)))
                {
                    int[] id = Integers(row);
                    var e = cells.GetElement(id[0]);
                    var actual = e.GetNodes();
                    Need(actual.Length == id.Length - 1, "연결 절점 수 불일치 " + id[0]);
                    for (int k = 0; k < actual.Length; k++)
                        Need(actual[k].Label == id[k + 1], "연결 불일치 " + id[0]);
                    m++;
                }
            Need(nodes.NumNodes == n && cells.NumElements == m, "저장 후 개수 변경");
            Log("Readback nodes " + n + " elements " + m);
        }
    }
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
        addInput(Val("ReferenceDir"));
        if (Val("Source") != "") add(Path.GetDirectoryName(Val("Source")), false);
        if (Val("WorkPart") != "") add(Path.GetDirectoryName(Val("WorkPart")), false);
        addInput(Val("OriginalDir"));
        add(dir, false);
        for (int i = 0; i < prior.Length; i++) add(prior[i], deep[i]);
        for (int i = 0; i < paths.Count; i++)
            Log("검색 폴더 " + (i + 1) + " · " + paths[i] + (flags[i] ? " (하위 포함)" : ""));
        undo.Push(delegate { opts.SetSearchDirectories(prior, deep); });
        opts.SetSearchDirectories(paths.ToArray(), flags.ToArray());
        opts.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories;
    }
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
            if (action == "fem")
                Fem();
            else if (action == "verify")
                Verify();
            else
                CAD(action);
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
            session = Session.GetSession();
            uf = UFSession.GetUFSession();
            Log("Action " + action + " NXOpen " + typeof(Session).Assembly.FullName + " / " + Val("Source"));
            if (Val("Output").Length > 0)
                Need(!File.Exists(Val("Output")), "출력 파일 중복");
            WithInputReferences(action);
            File.WriteAllText(FileAt(action + ".ok"), "OK");
        }
        catch (Exception e)
        {
            Log(e.ToString());
            File.WriteAllText(FileAt("__ACTION__.error"), e.Message, Encoding.UTF8);
            var retry = e as LoadRetry;
            if (retry != null && (Val("Output") == "" || !File.Exists(Val("Output"))))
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
