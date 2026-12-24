// NX journal with three actions. Every line of <action>.list is one job.
// fem:      create one Space Systems Thermal FEM (mm, linear TET) for an *_i.prt.
// material: create an isotropic material in an existing FEM and assign it to all its meshes.
// view:     read where every FEM sits in a finished AFM and let the AFM show the FEM mesh colours.
// Template creation, polygon, Mesh Mating and load handling follow panel/source/Nx.cs (Panel 0.99.4).
// run_journal may reference only mscorlib and System, so no LINQ or HashSet here.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using NXOpen;
using NXOpen.CAE;
using NXOpen.UF;
using File = System.IO.File;
using Path = System.IO.Path;

public class PartFem
{
    const string Dir = @"__RUN_DIRECTORY__", Act = "__ACTION__";
    // Several NX may share one list. Each has files of its own and claims a job before it begins. Empty: this NX is alone.
    const string Worker = "__WORKER__", Me = Act + Worker;
    const string Template = "femspacesysthermalmetric.fem", Solver = "NX SPACE SYSTEMS THERMAL", Analysis = "Thermal";
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    static Session session;
    static UFSession uf;
    static string stage = "", position = "";

    sealed class Outcome
    {
        public double Size;
        public int Solids, Elements;
        public string Note = "";
    }

    // The user no longer wants the part in work.
    sealed class Skipped : OperationCanceledException { }
    static string source = "";

    static string At(string name) { return Path.Combine(Dir, name); }
    static void Need(bool ok, string why) { if (!ok) throw new InvalidOperationException(why); }
    static string Line(string text) { return (text ?? "").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' '); }
    static void Log(string text)
    {
        File.AppendAllText(At(Me + ".log"), DateTime.Now.ToString("HH:mm:ss", Inv) + "  " + text + Environment.NewLine, Encoding.UTF8);
    }
    static void CheckStop()
    {
        if (File.Exists(At(Act + ".stop"))) throw new OperationCanceledException("작업 중지");
        if (source == "" || !File.Exists(At("skip.txt"))) return;
        try
        {
            foreach (string name in File.ReadAllLines(At("skip.txt"), Encoding.UTF8))
                if (name.Equals(source, StringComparison.OrdinalIgnoreCase)) throw new Skipped();
        }
        catch (IOException) { } // The program is writing it. The next check reads it.
    }
    static void Stage(string text)
    {
        CheckStop();
        stage = text;
        Log(text);
        // The program reads this file while it is written. The next stage updates it again.
        try { File.WriteAllText(At(Me + ".stage"), position + "\t" + text, Encoding.UTF8); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
    static string Norm(string text)
    {
        var key = new StringBuilder();
        foreach (char c in (text ?? "").ToUpperInvariant())
            if (Char.IsLetterOrDigit(c)) key.Append(c);
        return key.ToString();
    }
    static bool SamePath(string a, string b)
    {
        return !String.IsNullOrEmpty(a) && !String.IsNullOrEmpty(b) &&
               String.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase);
    }
    static string Reason(Exception error)
    {
        var nx = error as NXException;
        return (nx == null ? "" : "NX " + nx.ErrorCode + " · ") + error.Message;
    }
    // After a storage error (906) this NX process can no longer be trusted.
    static bool Broken(Exception error)
    {
        var nx = error as NXException;
        return nx != null && nx.ErrorCode == 906;
    }
    static void Release(System.Action destroy, bool committed)
    {
        // Keep the original NX error if the cleanup after it fails as well.
        try { destroy(); }
        catch (Exception ex)
        {
            if (committed) throw;
            Log("Destroy · " + Reason(ex));
        }
    }

    // ---- Load ----
    static void Loaded(PartLoadStatus status, string path)
    {
        if (status == null) return;
        using (status)
            for (int i = 0; i < status.NumberUnloadedParts; i++)
            {
                int code = status.GetStatus(i);
                string name = status.GetPartName(i) ?? "", text = status.GetStatusDescription(i);
                Log("로드 상태 · NX " + code + " · " + name + " · " + text);
                // A child of an assembly may be missing. The part whose own solids are meshed may not.
                bool own = String.Equals(Path.GetFileNameWithoutExtension(name), Path.GetFileNameWithoutExtension(path),
                                         StringComparison.OrdinalIgnoreCase);
                Need(!own || code == 0 || code == 641058, "PRT 로드 실패 · NX " + code + " · " + text);
            }
    }
    static BasePart Open(string path)
    {
        PartLoadStatus status;
        BasePart part = session.Parts.OpenBaseDisplay(path, out status);
        Loaded(status, path);
        Need(part != null && SamePath(part.FullPath, path), "요청한 파일과 NX가 연 파일이 다릅니다. " + path);
        if (!part.IsFullyLoaded) Loaded(part is Part ? ((Part)part).LoadThisPartFully() : part.LoadFully(), path);
        Need(part.IsFullyLoaded, "부분 로드 상태입니다. " + path);
        return part;
    }
    static void Save(FemPart fem)
    {
        using (PartSaveStatus saved = fem.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False))
            Need(saved == null || (saved.NumberUnsavedParts == 0 && saved.NumberUnsavedObjects == 0), "저장하지 못한 FEM 객체가 있습니다.");
    }
    static void CloseAll()
    {
        session.Parts.CloseAll(BasePart.CloseModified.CloseModified, null);
    }

    // ---- New FEM from the installed Space Systems Thermal template ----
    static string FindTemplate()
    {
        var folders = new List<string>();
        foreach (string key in new[] { "UGII_BASE_DIR", "UGII_ROOT_DIR", "UGII_TEMPLATE_DIR" })
            foreach (string raw in (Environment.GetEnvironmentVariable(key) ?? "").Split(';'))
            {
                string root = raw.Trim().Trim(new[] { '"' });
                if (root == "") continue;
                if (key == "UGII_ROOT_DIR") root = Path.Combine(root, "..");
                folders.Add(key == "UGII_TEMPLATE_DIR" ? root : Path.Combine(Path.Combine(root, "SIMULATION"), "templates"));
            }
        folders.Add(@"C:\Program Files\Siemens\NX2007\SIMULATION\templates");
        foreach (string folder in folders)
        {
            string file = Path.Combine(folder, Template);
            if (File.Exists(file)) return Path.GetFullPath(file);
        }
        throw new FileNotFoundException("NX CAE 템플릿 " + Template + " 없음 · 검색 위치 " + String.Join(" ; ", folders.ToArray()));
    }
    static bool IsThermal(string solver)
    {
        string key = Norm(solver);
        return key == "NXSPACESYSTEMSTHERMAL" || key == "SIMCENTERSPACESYSTEMSTHERMAL" ||
               key == "SIMCENTER3DSPACESYSTEMSTHERMAL" || key == "SPACESYSTEMSTHERMAL";
    }
    // The label NX shows for the template, needed where it cannot be selected by file name.
    static string PaletteLabel(string template)
    {
        const RegexOptions flags = RegexOptions.IgnoreCase | RegexOptions.Singleline;
        string found = null;
        foreach (string pax in Directory.GetFiles(Path.GetDirectoryName(template), "*.pax"))
            foreach (Match m in Regex.Matches(File.ReadAllText(pax), @"<PaletteEntry\b[^>]*>.*?</PaletteEntry\s*>", flags))
            {
                if (!Regex.IsMatch(m.Value, @"<Filename\b[^>]*>\s*" + Regex.Escape(Template) + @"\s*</Filename\s*>", flags)) continue;
                string name = Regex.Match(m.Value, @"<Presentation\b[^>]*?\sname\s*=\s*[""']([^""']+)[""']", flags).Groups[1].Value.Trim();
                if (!IsThermal(name)) continue;
                if (found != null && found != name) return null;
                found = name;
            }
        return found;
    }
    static FemPart NewFem(string path, string template)
    {
        string last = "";
        foreach (string mode in new[] { "filename", "absolute", "native-filename", "native-absolute", "presentation" })
        {
            string key = mode == "presentation" ? PaletteLabel(template) : mode.EndsWith("filename", StringComparison.Ordinal) ? Template : template;
            if (String.IsNullOrEmpty(key)) continue;
            Stage("Space Systems Thermal FEM 생성 · " + mode);
            FileNew creator = session.Parts.FileNew();
            bool committed = false;
            try
            {
                if (!mode.StartsWith("native-", StringComparison.Ordinal)) creator.ApplicationName = "FemTemplate";
                creator.UseBlankTemplate = false;
                creator.Units = NXOpen.Part.Units.Millimeters;
                if (mode == "presentation") creator.TemplatePresentationName = key;
                else creator.TemplateFileName = key;
                creator.MakeDisplayedPart = true;
                creator.NewFileName = path;
                // No interactive dialogs in run_journal.
                var post = creator.GetType().GetMethod("AllowTemplatePostPartCreationAction", new System.Type[] { typeof(bool) });
                if (post != null) post.Invoke(creator, new object[] { false });
                object result = creator.Commit();
                committed = true;
                var fem = result as FemPart;
                Need(fem != null && SamePath(fem.FullPath, path), "템플릿으로 만든 파일이 FEM이 아닙니다.");
                return fem;
            }
            catch (NXException ex)
            {
                last = Reason(ex);
                Log(mode + " · " + last);
                string text = ex.Message.ToLowerInvariant();
                if (committed || Broken(ex) || !(text.Contains("template") || text.Contains("템플릿") || text.Contains("템플레이트"))) throw;
            }
            finally { Release(creator.Destroy, committed); }
        }
        throw new InvalidOperationException("Space Systems Thermal 템플릿을 열지 못했습니다. " + last);
    }
    static void CheckThermal(FemPart fem)
    {
        string solver, analysis;
        fem.GetSolverAndAnalysisType(out solver, out analysis);
        Need(fem.PartUnits == BasePart.Units.Millimeters, "FEM 단위가 mm가 아닙니다.");
        Need(IsThermal(solver) && Norm(analysis) == "THERMAL", "Space Systems Thermal 설정 불일치 · " + solver + " / " + analysis);
    }

    // ---- Polygon bodies and mating ----
    static CAEBody[] Bodies(FemPart fem, int expected)
    {
        CAEBody[] bodies = fem.Bodies.ToArray();
        Need(bodies.Length == expected, "PRT Solid " + expected + "개와 FEM Body " + bodies.Length + "개가 다릅니다.");
        return bodies;
    }
    static void RemoveTemplateMeshes(FemPart fem)
    {
        var meshes = fem.BaseFEModel.MeshManager.GetMeshes();
        if (meshes.Length == 0) return;
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, "Template mesh");
        Need(session.UpdateManager.AddObjectsToDeleteList(meshes) == 0 && session.UpdateManager.DoUpdate(mark) == 0,
             "템플릿 메시 삭제 오류");
        session.DeleteUndoMark(mark, "Template mesh");
    }
    static void HighPolygon(FemPart fem, int solids)
    {
        Stage("폴리곤 해상도 High");
        const PolygonGeometryManager.PolygonBodyResolutionType high = PolygonGeometryManager.PolygonBodyResolutionType.High;
        fem.PolygonGeometryMgr.SetPolygonBodyResolutionOnFemBodies(high);
        RemoveTemplateMeshes(fem);
        fem.PolygonGeometryMgr.SetPolygonBodyResolutionWithRecreate(high, Bodies(fem, solids));
        fem.BaseFEModel.UpdateFemodel();
    }
    static int CountMates(FemPart fem)
    {
        int count = 0;
        foreach (var control in fem.BaseFEModel.MeshControls.ToArray())
            if (control is MeshMate) count++;
        return count;
    }
    /// Glue Coincident between touching solids of one part. Separate solids are normal here, so
    /// neither "no mate" nor a mating error stops the FEM. The note tells the user.
    static string Mate(FemPart fem, int solids)
    {
        if (solids == 1) return "";
        const string name = "NX Mesh Mating";
        Stage(name + " · Solid " + solids + "개");
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, name);
        try
        {
            MMCCreateBuilder builder = fem.BaseFEModel.MeshControls.CreateMmcCreateBuilder(null);
            bool committed = false;
            try
            {
                builder.Type = MMCCreateBuilder.Types.AutoCreate;
                builder.MeshMatingOption = MMCCreateBuilder.MeshMatingType.GlueCoincident;
                builder.FaceSearchOption = MMCCreateBuilder.FaceSearchType.AllPairs;
                builder.DistTolerance.RightHandSide = "0.0001";
                foreach (CAEBody body in Bodies(fem, solids)) Need(builder.AutoSelection.Add(body), "Body 선택 실패");
                builder.CommitMmcs();
                committed = true;
            }
            finally { Release(builder.Destroy, committed); }
            fem.BaseFEModel.UpdateFemodel();
            int count = CountMates(fem);
            return count == 0 ? "맞닿은 솔리드 없음, 접합 없음" : "솔리드 접합 " + count + "쌍";
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException || Broken(ex)) throw;
            Log(name + " · " + ex);
            session.UndoToMark(mark, name);
            return "솔리드 접합 실패 (" + Reason(ex) + ")";
        }
        finally { session.DeleteUndoMark(mark, name); }
    }

    // ---- TET mesh ----
    static double AutoSize(FemPart fem, List<Body> solids)
    {
        // Not every NX release has this call, so it is looked up at run time.
        object manager = fem.BaseFEModel.MeshManager;
        var method = manager.GetType().GetMethod("GetAutoElementSize", new System.Type[] { typeof(CAEBody[]) });
        if (method != null && method.ReturnType == typeof(double))
            try
            {
                double size = (double)method.Invoke(manager, new object[] { Bodies(fem, solids.Count) });
                if (size > 0 && !Double.IsInfinity(size)) return size;
            }
            catch (System.Reflection.TargetInvocationException ex)
            {
                if (Broken(ex.InnerException)) throw ex.InnerException;
                Log("GetAutoElementSize · " + ex.InnerException.Message);
            }
        double longest = 0;
        foreach (Body body in solids)
        {
            var box = new double[6];
            uf.Modl.AskBoundingBox(body.Tag, box);
            double x = box[3] - box[0], y = box[4] - box[1], z = box[5] - box[2];
            longest = Math.Max(longest, Math.Sqrt(x * x + y * y + z * z));
        }
        Need(longest > 0 && !Double.IsInfinity(longest), "Solid 크기를 읽지 못했습니다.");
        return Double.Parse((longest / 20).ToString("G2", Inv), Inv);
    }
    static void SetProperties(FemPart fem, BasePropertyTable table, double size)
    {
        Unit mm = fem.UnitCollection.GetBase("Length");
        int sizes = 0;
        for (int i = 0; i < table.GetPropertyCount(); i++)
        {
            string name = table.GetPropertyNameByIndex(i);
            switch (Norm(name))
            {
                case "QUADMESHOVERALLEDGESIZE": case "TETMESHOVERALLEDGESIZE": case "OVERALLEDGESIZE":
                case "ELEMENTSIZE": case "OVERALLELEMENTSIZE": case "MESHSIZE":
                    table.SetBaseScalarWithDataPropertyValue(name, size, mm);
                    double read;
                    Unit unit;
                    table.GetBaseScalarWithDataPropertyValue(name, out read, out unit);
                    Need(Math.Abs(read - size) <= size * 1e-6, "NX가 요소 크기를 반영하지 않았습니다.");
                    sizes++;
                    break;
                case "MIDNODES":
                    table.SetIntegerPropertyValue(name, 0);
                    break;
            }
        }
        if (sizes == 0)
        {
            var names = new List<string>();
            for (int i = 0; i < table.GetPropertyCount(); i++) names.Add(table.GetPropertyNameByIndex(i));
            throw new NotSupportedException("TET 메시 크기 속성을 찾지 못했습니다. " + String.Join(", ", names.ToArray()));
        }
    }
    static void BuildTet(FemPart fem, int solids, double size)
    {
        var manager = (NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
        Mesh3dTetBuilder builder = manager.CreateMesh3dTetBuilder(null);
        bool committed = false;
        try
        {
            foreach (CAEBody body in Bodies(fem, solids)) Need(builder.SelectionList.Add(body), "Body 선택 실패");
            ElementTypeBuilder type = builder.ElementType;
            type.ElementDimension = ElementTypeBuilder.ElementType.FreeSolid;
            type.ElementOrder = ElementTypeBuilder.ElementOrderType.Linear;
            try
            {
                foreach (string name in type.GetElementTypeNames())
                {
                    string key = Norm(name);
                    if (!key.Contains("TET") || key.Contains("10")) continue;
                    type.ElementTypeName = name;
                    break;
                }
            }
            catch (NXException ex)
            {
                // "NOT YET IMPLEMENTED". Keep the default linear FreeSolid element of the solver.
                if (ex.ErrorCode != 3520035) throw;
            }
            type.DestinationCollector.AutomaticMode = true;
            SetProperties(fem, builder.PropertyTable, size);
            var meshes = builder.CommitMesh();
            committed = true;
            Need(meshes != null && meshes.Length > 0, "NX가 메시를 만들지 못했습니다.");
        }
        finally { Release(builder.Destroy, committed); }
        fem.BaseFEModel.UpdateFemodel();
    }
    /// Every solid must own elements, and every element must be a 4-node solid.
    /// Pass a list to also collect the outer surface of each solid's mesh.
    /// Surface coat triangles are skipped once the FEM has them. Pass a set to get their labels.
    /// The surface coat by label: the number of the mesh, then the coordinates of the three nodes.
    sealed class Shells : Dictionary<int, double[]>
    {
        readonly Dictionary<object, int> meshes = new Dictionary<object, int>();
        readonly Dictionary<int, Point3d> nodes = new Dictionary<int, Point3d>();
        public void Add(FEElement e, FENode[] corners)
        {
            var row = new double[10];
            object mesh = e.Mesh ?? (object)meshes;
            int number;
            if (!meshes.TryGetValue(mesh, out number)) meshes.Add(mesh, number = meshes.Count);
            row[0] = number;
            for (int i = 0; i < 3; i++)
            {
                Point3d p;
                int label = corners[i].Label;
                if (!nodes.TryGetValue(label, out p)) nodes.Add(label, p = corners[i].Coordinates);
                row[3 * i + 1] = p.X;
                row[3 * i + 2] = p.Y;
                row[3 * i + 3] = p.Z;
            }
            this[e.Label] = row;
        }
    }

    static int CountTets(FemPart fem, int solids, List<Skin> skins, Shells shells = null)
    {
        int total = 0;
        foreach (CAEBody body in Bodies(fem, solids))
        {
            CheckStop();
            using (RelatedElemMethod related = fem.SmartSelectionMgr.CreateRelatedElemMethod(new[] { body }, false))
            {
                FEElement[] elements = related.GetElements();
                Need(elements != null && elements.Length > 0, "메시가 없는 솔리드가 있습니다.");
                var outer = new Dictionary<Facet, FENode[]>();
                int tets = 0;
                foreach (FEElement e in elements)
                {
                    FENode[] n = e.GetNodes();
                    if (skins == null && n.Length == 3 && e.Shape.ToString().StartsWith("Tri", StringComparison.OrdinalIgnoreCase))
                    {
                        if (shells != null) shells.Add(e, n);
                        continue;
                    }
                    tets++;
                    Need(e.Shape.ToString().StartsWith("Tet", StringComparison.OrdinalIgnoreCase) && n.Length == 4,
                         "TET4가 아닌 요소가 있습니다. EID " + e.Label);
                    if (skins == null) continue;
                    int a = n[0].Label, b = n[1].Label, c = n[2].Label, d = n[3].Label;
                    Side(outer, new Facet(a, b, c), n[0], n[1], n[2]);
                    Side(outer, new Facet(a, b, d), n[0], n[1], n[3]);
                    Side(outer, new Facet(a, c, d), n[0], n[2], n[3]);
                    Side(outer, new Facet(b, c, d), n[1], n[2], n[3]);
                }
                Need(tets > 0, "메시가 없는 솔리드가 있습니다.");
                if (skins != null) skins.Add(new Skin(outer, elements[0].Mesh as Mesh, tets));
                total += tets;
            }
        }
        return total;
    }
    static void MeshSolids(FemPart fem, List<Body> solids, double requested, Outcome result, List<Skin> skins)
    {
        double size = requested > 0 ? requested : AutoSize(fem, solids);
        for (int attempt = 1; ; attempt++)
        {
            Stage("TET 메시 · " + size.ToString("G4", Inv) + " mm");
            var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, "TET");
            try
            {
                BuildTet(fem, solids.Count, size);
                skins.Clear();
                result.Elements = CountTets(fem, solids.Count, skins);
                result.Size = size;
                return;
            }
            catch (Exception ex)
            {
                // A size the user entered is never changed silently.
                if (ex is OperationCanceledException || ex is NotSupportedException || Broken(ex) || requested > 0 || attempt == 3) throw;
                Log("TET 재시도 · " + Reason(ex));
                session.UndoToMark(mark, "TET");
                size /= 2;
            }
            finally { session.DeleteUndoMark(mark, "TET"); }
        }
    }

    // ---- Outer surface of the mesh, for the 3D view of the program ----
    struct Facet : IEquatable<Facet>
    {
        readonly int a, b, c;
        public Facet(int x, int y, int z)
        {
            int low = Math.Min(x, Math.Min(y, z)), high = Math.Max(x, Math.Max(y, z));
            a = low;
            b = x ^ y ^ z ^ low ^ high;
            c = high;
        }
        public bool Equals(Facet o) { return a == o.a && b == o.b && c == o.c; }
        public override bool Equals(object o) { return o is Facet && Equals((Facet)o); }
        public override int GetHashCode() { return unchecked((a * 397 ^ b) * 397 ^ c); }
    }
    // A face shared by two elements is inside the solid.
    static void Side(Dictionary<Facet, FENode[]> outer, Facet key, FENode a, FENode b, FENode c)
    {
        if (!outer.Remove(key)) outer.Add(key, new[] { a, b, c });
    }
    sealed class Skin
    {
        public readonly List<float> Points = new List<float>();
        public readonly List<Facet> Keys = new List<Facet>(); // node labels of the same triangles
        public readonly double[] Box = { 1e30, 1e30, 1e30, -1e30, -1e30, -1e30 };
        public readonly Mesh Owner;
        public readonly int Elements;
        public Paint Paint;
        public Mesh Coat;
        public Skin(Dictionary<Facet, FENode[]> faces, Mesh owner, int elements)
        {
            Owner = owner;
            Elements = elements;
            var known = new Dictionary<int, Point3d>();
            foreach (KeyValuePair<Facet, FENode[]> face in faces)
            {
                Keys.Add(face.Key);
                foreach (FENode node in face.Value)
                {
                    Point3d p;
                    if (!known.TryGetValue(node.Label, out p)) known.Add(node.Label, p = node.Coordinates);
                    double[] v = { p.X, p.Y, p.Z };
                    for (int i = 0; i < 3; i++)
                    {
                        Points.Add((float)v[i]);
                        Box[i] = Math.Min(Box[i], v[i]);
                        Box[i + 3] = Math.Max(Box[i + 3], v[i]);
                    }
                }
            }
        }
    }
    static void WriteView(string path, List<Skin> skins)
    {
        using (var file = new BinaryWriter(File.Create(path)))
        {
            file.Write(0x31575641); // "AVW1"
            file.Write(skins.Count);
            foreach (Skin skin in skins)
            {
                file.Write(skin.Paint == null || skin.Paint.Rgb == null ? -1 : skin.Paint.Packed);
                file.Write(skin.Points.Count / 9);
                foreach (float v in skin.Points) file.Write(v);
            }
        }
    }

    // ---- CAD colour on the mesh ----
    sealed class Paint
    {
        public int Index;      // colour number in the PRT
        public double[] Rgb;   // 0 to 1, null if NX does not tell
        public double[] Box;   // of the solid
        public int Packed { get { return Byte(0) << 16 | Byte(1) << 8 | Byte(2); } }
        int Byte(int i) { return (int)Math.Round(Math.Max(0, Math.Min(1, Rgb[i])) * 255); }
    }
    static double[] Rgb(NXColor color)
    {
        // The members of the returned structure are looked up at run time, so that another NX release still compiles this file.
        if (color == null) return null;
        MethodInfo ask = color.GetType().GetMethod("GetRgb", System.Type.EmptyTypes);
        object value = ask == null ? null : ask.Invoke(color, null);
        if (value == null) return null;
        var rgb = new double[3];
        for (int i = 0; i < 3; i++)
        {
            string name = "RGB".Substring(i, 1);
            FieldInfo field = value.GetType().GetField(name);
            PropertyInfo property = value.GetType().GetProperty(name);
            if (field == null && property == null) return null;
            rgb[i] = Convert.ToDouble(field != null ? field.GetValue(value) : property.GetValue(value, null), Inv);
        }
        if (Math.Max(rgb[0], Math.Max(rgb[1], rgb[2])) > 1)
            for (int i = 0; i < 3; i++) rgb[i] /= 255;
        return rgb;
    }
    static double Distance(double[] a, double[] b)
    {
        double sum = 0;
        for (int i = 0; i < a.Length; i++) sum += Math.Abs(a[i] - b[i]);
        return sum;
    }
    /// The colour that covers most of the solid. NX shows the face colours, so the body colour alone is not enough.
    static int MainColor(Part cad, Body body)
    {
        var groups = new Dictionary<int, List<IParameterizedSurface>>();
        foreach (Face face in body.GetFaces())
        {
            if (!groups.ContainsKey(face.Color)) groups.Add(face.Color, new List<IParameterizedSurface>());
            groups[face.Color].Add(face);
        }
        int best = body.Color;
        double most = -1;
        foreach (KeyValuePair<int, List<IParameterizedSurface>> group in groups)
        {
            double area = 0;
            if (groups.Count > 1)
                using (MeasureFaces measured = cad.MeasureManager.NewFaceProperties((Unit)cad.UnitCollection.FindObject("SquareMilliMeter"),
                                                   (Unit)cad.UnitCollection.FindObject("MilliMeter"), .99, group.Value.ToArray()))
                    area = measured.Area;
            if (area <= most) continue;
            most = area;
            best = group.Key;
        }
        return best;
    }
    static List<Paint> ReadPaints(Part cad, List<Body> solids)
    {
        var paints = new List<Paint>();
        foreach (Body body in solids)
        {
            var paint = new Paint { Index = body.Color, Box = new double[6] };
            try { paint.Index = MainColor(cad, body); }
            catch (Exception ex)
            {
                if (Broken(ex)) throw;
                Log("면 색 · " + Reason(ex));
            }
            paint.Rgb = Rgb(cad.Colors.Find(paint.Index));
            uf.Modl.AskBoundingBox(body.Tag, paint.Box);
            paints.Add(paint);
        }
        return paints;
    }
    /// The FEM has its own colour table. Use the same number if it means the same colour, else the nearest one.
    static NXColor Nearest(FemPart fem, Paint paint)
    {
        NXColor same = fem.Colors.Find(paint.Index);
        double[] rgb = Rgb(same);
        if (paint.Rgb == null || (rgb != null && Distance(rgb, paint.Rgb) < .01)) return same;
        double nearest = 1e30;
        NXColor best = same;
        for (int i = 1; i <= 216; i++)
        {
            NXColor color = fem.Colors.Find(i);
            rgb = Rgb(color);
            if (rgb == null || Distance(rgb, paint.Rgb) >= nearest) continue;
            nearest = Distance(rgb, paint.Rgb);
            best = color;
        }
        return best;
    }
    static void SetColour(Mesh mesh, NXColor color)
    {
        using (MeshDisplaySettings display = mesh.GetMeshDisplaySettings()) display.Color = color;
        using (MeshDisplaySettings display = mesh.GetMeshDisplaySettings())
        {
            double[] wanted = Rgb(color), read = Rgb(display.Color);
            Need(wanted == null || (read != null && Distance(wanted, read) < .01), "NX가 메시 색을 반영하지 않았습니다.");
        }
    }
    /// Gives every mesh the colour of its solid. The FEM is good without it, so a problem becomes a note.
    static string Colour(FemPart fem, List<Paint> paints, List<Skin> skins)
    {
        try
        {
            // FEM bodies need not come in the order of the CAD solids. They are matched by their extent.
            foreach (Skin skin in skins)
            {
                double nearest = 1e300;
                foreach (Paint paint in paints)
                {
                    double distance = Distance(paint.Box, skin.Box);
                    if (distance >= nearest) continue;
                    nearest = distance;
                    skin.Paint = paint;
                }
            }
            var largest = new Dictionary<Tag, Skin>();
            bool mixed = false;
            foreach (Skin skin in skins)
            {
                Need(skin.Owner != null, "요소의 메시를 찾지 못했습니다.");
                Skin other;
                bool shared = largest.TryGetValue(skin.Owner.Tag, out other);
                mixed |= shared && other.Paint.Index != skin.Paint.Index;
                if (!shared || skin.Elements > other.Elements) largest[skin.Owner.Tag] = skin;
            }
            foreach (Skin skin in skins) skin.Paint = largest[skin.Owner.Tag].Paint;
            foreach (Skin skin in largest.Values)
            {
                NXColor color = Nearest(fem, skin.Paint);
                SetColour(skin.Owner, color);
                // The coat lies on the solid, so it is what one sees.
                if (skin.Coat != null) SetColour(skin.Coat, color);
            }
            return mixed ? "한 메시에 색이 다른 솔리드가 있어 큰 쪽 색 사용" : "";
        }
        catch (Exception ex)
        {
            if (Broken(ex)) throw;
            Log("메시 색 · " + ex);
            return "메시 색 지정 실패 (" + Reason(ex) + ")";
        }
    }

    // ---- Surface coat. Thermal couplings are applied to 2D elements, as in panel's PanelNullShell.vb. ----
    static string Spot(List<float> p, int i)
    {
        var corners = new string[3];
        for (int k = 0; k < 3; k++)
            corners[k] = Math.Round(p[i + 3 * k] * 1e3) + ":" + Math.Round(p[i + 3 * k + 1] * 1e3) + ":" + Math.Round(p[i + 3 * k + 2] * 1e3);
        Array.Sort(corners, StringComparer.Ordinal);
        return String.Join("/", corners);
    }
    static bool IsThinTri(string name)
    {
        string key = Norm(name);
        return key == "TRI3THINSHELL" || key == "TRITHINSHELL";
    }
    static Mesh CoatMesh(FemPart fem, Mesh source, Dictionary<Facet, bool> wanted, Session.UndoMarkId mark)
    {
        var manager = (NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
        SurfaceCoatBuilder builder = manager.CreateSurfaceCoatBuilder(null);
        bool committed = false;
        try
        {
            ElementTypeBuilder type = builder.ElementType;
            type.ElementDimension = ElementTypeBuilder.ElementType.Shell;
            try
            {
                type.ElementTypeName = "TRI3 Thin Shell";
                Need(IsThinTri(type.ElementTypeName), "TRI3 Thin Shell 선택 실패");
            }
            catch (Exception ex)
            {
                if (Broken(ex)) throw;
                string[] offered = type.GetElementTypeNames();
                string exact = null;
                foreach (string name in offered)
                    if (IsThinTri(name)) exact = name;
                Need(exact != null, "TRI3 Thin Shell이 없습니다. " + String.Join(" / ", offered));
                type.ElementTypeName = exact;
            }
            type.DestinationCollector.AutomaticMode = true;
            builder.SelectionMethodType = SurfaceCoatBuilder.SelectionMethod.ElementFreeFace;
            builder.ExportToSolver = true;
            using (RelatedElemMethod related = fem.SmartSelectionMgr.CreateRelatedElemMethod(new[] { source }, false))
            using (var free = fem.SmartSelectionMgr.CreateFreeElemFaceMethodFromElems(related.GetElements(), false))
            {
                FEElemFace[] faces = free.GetFeElemFaces();
                Need(faces != null && faces.Length >= wanted.Count, "NX에서 선택한 자유 요소면이 부족합니다.");
                var chosen = new List<TaggedObject>();
                foreach (FEElemFace face in faces)
                {
                    if (faces.Length > wanted.Count)
                    {
                        // Faces between two solids of one part stay without a coat.
                        int[] ids;
                        FEElement[] owner = face.GetElementsAndFaceIds(out ids);
                        FENode[] n = owner[0].GetCornerNodesOnFace(ids[0]);
                        if (!wanted.ContainsKey(new Facet(n[0].Label, n[1].Label, n[2].Label))) continue;
                    }
                    chosen.Add(face);
                }
                Need(chosen.Count == wanted.Count, "자유 요소면 " + wanted.Count + "개 중 " + chosen.Count + "개만 찾았습니다.");
                builder.ElementFace.Selection.Add(chosen.ToArray());
                Need(session.UpdateManager.DoUpdate(mark) == 0, "Surface Coat 업데이트 오류");
                Mesh coat = builder.CommitMesh();
                committed = true;
                Need(coat != null, "Surface Coat 생성 실패");
                return coat;
            }
        }
        finally { Release(builder.Destroy, committed); }
    }
    static NXOpen.CAE.MeshCollector NullShells(FemPart fem)
    {
        var manager = (NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
        MeshCollectorBuilder create = manager.CreateCollectorBuilder(null, "ThinShell");
        bool committed = false;
        try
        {
            var made = create.Commit() as NXOpen.CAE.MeshCollector;
            committed = true;
            Need(made != null, "2D 컬렉터 생성 실패");
            return made;
        }
        finally { Release(create.Destroy, committed); }
    }
    /// 2D null shells on the outside of every solid. Couplings need them, the FEM itself does not, so a problem becomes a note.
    static string Coat(FemPart fem, List<Skin> skins)
    {
        Stage("Surface Coat · Null Shell");
        const string title = "Surface Coat";
        var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, title);
        try
        {
            var places = new Dictionary<string, int>();
            if (skins.Count > 1)
                foreach (Skin skin in skins)
                    for (int i = 0; i < skin.Points.Count; i += 9)
                    {
                        string spot = Spot(skin.Points, i);
                        int count;
                        places.TryGetValue(spot, out count);
                        places[spot] = count + 1;
                    }
            var manager = (NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
            NXOpen.CAE.MeshCollector shells = null;
            var made = new Dictionary<Tag, Mesh>();
            foreach (Skin skin in skins)
            {
                Need(skin.Owner != null, "요소의 메시를 찾지 못했습니다.");
                if (!made.ContainsKey(skin.Owner.Tag))
                {
                    CheckStop();
                    var wanted = new Dictionary<Facet, bool>();
                    foreach (Skin part in skins)
                        if (part.Owner != null && part.Owner.Tag == skin.Owner.Tag)
                            for (int i = 0; i < part.Keys.Count; i++)
                                if (skins.Count == 1 || places[Spot(part.Points, 9 * i)] == 1) wanted[part.Keys[i]] = true;
                    Mesh coat = CoatMesh(fem, skin.Owner, wanted, mark);
                    if (shells == null) shells = NullShells(fem);
                    manager.MoveMeshToNewCollector(coat, true, (NXOpen.CAE.MeshCollector)coat.MeshCollector, shells);
                    // The coupling journal recognizes coats by this name.
                    coat.SetName("Surface_Coat_" + (made.Count + 1));
                    made.Add(skin.Owner.Tag, coat);
                }
                skin.Coat = made[skin.Owner.Tag];
            }
            manager.SetMeshCollectorName(shells, "Null_Shell");
            MeshCollectorBuilder edit = manager.CreateCollectorBuilder(shells, "ThinShell");
            bool committed = false;
            try
            {
                edit.PropertyTable.SetIntegerPropertyValue("type", 1);
                edit.Commit();
                committed = true;
            }
            finally { Release(edit.Destroy, committed); }
            MeshCollectorBuilder check = manager.CreateCollectorBuilder(shells, "ThinShell");
            try { Need(check.PropertyTable.GetIntegerPropertyValue("type") == 1, "Null Shell 설정이 반영되지 않았습니다."); }
            finally { check.Destroy(); }
            fem.BaseFEModel.UpdateFemodel();
            return "";
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException || Broken(ex)) throw;
            Log(title + " · " + ex);
            session.UndoToMark(mark, title);
            foreach (Skin skin in skins) skin.Coat = null;
            return "커플링용 2D 요소 생성 실패 (" + Reason(ex) + ")";
        }
        finally { session.DeleteUndoMark(mark, title); }
    }

    // ---- Links and pending updates ----
    /// NX updates a FEM only while its *_i.prt and the source PRT below that are fully loaded. "" or what is missing.
    static string LoadLinks(FemPart fem, string ideal)
    {
        Stage("_i.prt와 원본 로드 확인");
        try
        {
            Part cad = fem.AssociatedCadPart;
            if (cad == null)
            {
                PartLoadStatus status;
                BasePart opened = session.Parts.OpenBase(ideal, out status);
                Loaded(status, ideal);
                Log("연결된 PRT가 로드되지 않아 따로 엶 · " + (opened == null ? "" : opened.FullPath));
                cad = fem.AssociatedCadPart;
                if (cad == null) return "_i.prt가 FEM에 로드되지 않음";
            }
            if (!cad.IsFullyLoaded) Loaded(cad.LoadThisPartFully(), ideal);
            if (!cad.IsFullyLoaded) return "_i.prt가 부분 로드됨";
            NXOpen.Assemblies.Component root = cad.ComponentAssembly.RootComponent;
            foreach (NXOpen.Assemblies.Component child in root == null ? new NXOpen.Assemblies.Component[0] : root.GetChildren())
            {
                if (child.IsSuppressed) continue;
                Part source = null;
                try { source = child.Prototype as Part; }
                catch (NXException ex) { Log("원본 PRT · " + Reason(ex)); }
                if (source == null) return "_i.prt의 원본 " + child.DisplayName + " 로드 실패";
                if (!source.IsFullyLoaded) Loaded(source.LoadThisPartFully(), source.FullPath);
                if (!source.IsFullyLoaded) return "_i.prt의 원본 " + child.DisplayName + " 부분 로드";
            }
            return "";
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException || Broken(ex)) throw;
            Log("로드 확인 · " + ex);
            return "_i.prt 로드 실패 (" + Reason(ex) + ")";
        }
    }
    /// null if this NX release does not tell.
    static bool? Pending(FemPart fem)
    {
        object model = fem.BaseFEModel;
        MethodInfo ask = model.GetType().GetMethod("AskUpdatePending", System.Type.EmptyTypes);
        if (ask == null || ask.ReturnType != typeof(bool)) return null;
        try { return (bool)ask.Invoke(model, null); }
        catch (TargetInvocationException ex)
        {
            if (Broken(ex.InnerException)) throw ex.InnerException;
            Log("AskUpdatePending · " + ex.InnerException.Message);
            return null;
        }
    }
    /// A saved FEM that opens with a pending update would ask for "FE Update" in NX, and that makes new elements under
    /// finished couplings. So it is done here, and kept only if the mesh is the same afterwards.
    static string Settle(FemPart fem, string ideal, int solids, int elements)
    {
        string links = LoadLinks(fem, ideal);
        bool? pending = Pending(fem);
        Log("업데이트 대기 · " + (pending == null ? "확인할 수 없음" : pending.Value ? "있음" : "없음") + (links == "" ? "" : " · " + links));
        if (links != "" || pending == false) return links;
        Stage("FE 업데이트");
        try
        {
            int meshes = fem.BaseFEModel.MeshManager.GetMeshes().Length;
            fem.SetFemAsWork();
            fem.BaseFEModel.UpdateFemodel();
            Need(fem.BaseFEModel.MeshManager.GetMeshes().Length == meshes && CountTets(fem, solids, null) == elements, "업데이트하면 메시가 달라집니다.");
            Need(Pending(fem) != true, "업데이트한 뒤에도 대기 상태입니다.");
            if (pending == true) Save(fem);
            return "";
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException || Broken(ex)) throw;
            Log("FE 업데이트 · " + ex);
            return "FE 업데이트가 필요함 (" + Reason(ex) + ")";
        }
    }

    /// The labels of the surface coat as ranges, so that the coupling journal need not ask NX for every solid element.
    /// Without this file it reads them all, as before. A second file, .coat, has their coordinates in this FEM.
    static void WriteShells(FemPart fem, string path, int tets, Shells shells)
    {
        try
        {
            using (FEElementLabelMap map = fem.BaseFEModel.FeelementLabelMap)
                if (map.NumElements != tets + shells.Count)
                {
                    // The solids do not know all of their coat. Look at every element once.
                    shells.Clear();
                    int label = 0;
                    for (int i = map.NumElements; i > 0; i--)
                    {
                        label = map.AskNextElementLabel(label);
                        FEElement e = map.GetElement(label);
                        if (!e.Shape.ToString().StartsWith("Tet", StringComparison.OrdinalIgnoreCase)) shells.Add(e, e.GetNodes());
                    }
                    Need(map.NumElements == tets + shells.Count, "요소 " + map.NumElements + "개, TET " + tets + "개, 2D " + shells.Count + "개");
                }
            if (shells.Count == 0) return;
            var labels = new List<int>(shells.Keys);
            labels.Sort();
            var ranges = new List<string>();
            int first = 0, last = 0;
            foreach (int label in labels)
            {
                if (first != 0 && label == last + 1) { last = label; continue; }
                if (first != 0) ranges.Add(first + "-" + last);
                first = last = label;
            }
            ranges.Add(first + "-" + last);
            File.WriteAllLines(path, ranges.ToArray());
            using (var file = new BinaryWriter(File.Create(Path.ChangeExtension(path, ".coat"))))
                foreach (int label in labels)
                {
                    file.Write(label);
                    file.Write((int)shells[label][0]);
                    for (int i = 1; i < 10; i++) file.Write(shells[label][i]);
                }
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException || Broken(ex)) throw;
            Log("2D 요소 번호 · " + ex);
        }
    }

    static Outcome Create(string ideal, string output, string template, double requested, bool coat)
    {
        var result = new Outcome();
        Need(!File.Exists(output), "FEM 출력 파일이 이미 있습니다.");
        Stage("PRT 열기");
        var cad = Open(ideal) as Part;
        Need(cad != null && cad.PartUnits == BasePart.Units.Millimeters, "mm PRT만 지원합니다.");
        // Its promoted bodies follow the source PRT and may update while it opens. Unsaved, the FEM would be made from
        // another state than the one in the file, and NX would mark its polygon bodies out of date from the next session on.
        if (cad.IsModified)
        {
            Log("열면서 갱신된 _i.prt 저장");
            using (PartSaveStatus saved = cad.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False))
                Need(saved == null || (saved.NumberUnsavedParts == 0 && saved.NumberUnsavedObjects == 0), "갱신된 _i.prt를 저장하지 못했습니다.");
        }
        var solids = new List<Body>();
        foreach (Body body in cad.Bodies.ToArray())
            if (body.IsSolidBody && !body.IsOccurrence) solids.Add(body);
        Need(solids.Count > 0, "자체 솔리드가 없습니다.");
        result.Solids = solids.Count;
        var skins = new List<Skin>();
        List<Paint> paints = null;
        string colourNote = "";
        try { paints = ReadPaints(cad, solids); }
        catch (Exception ex)
        {
            if (Broken(ex)) throw;
            Log("CAD 색 · " + ex);
            colourNote = "CAD 색을 읽지 못함 (" + Reason(ex) + ")";
        }

        FemPart fem = NewFem(output, template);
        Stage("CAD 연결 · Solid " + solids.Count + "개");
        using (FemSynchronizeOptions sync = fem.NewFemSynchronizeOptions())
        using (FemCreationOptions options = fem.NewFemCreationOptions())
        {
            options.SetAutoGenIdeal(false);
            options.SetCadData(cad, "");
            sync.SetAllSynchronizeFlags(false);
            options.SetGeometryOptions(FemCreationOptions.UseBodiesOption.SelectedBodies, solids.ToArray(), sync);
            options.SetSolverOptions(Solver, Analysis, BaseFemPart.AxisymAbstractionType.None);
            options.SetDescription(new string[0]);
            fem.FinalizeCreation(options);
        }
        fem.SetFemAsWork();
        CheckThermal(fem);
        HighPolygon(fem, solids.Count);
        result.Note = Mate(fem, solids.Count);
        MeshSolids(fem, solids, requested, result, skins);
        if (coat)
        {
            string coatNote = Coat(fem, skins);
            if (coatNote != "") result.Note += (result.Note == "" ? "" : ", ") + coatNote;
        }
        Stage("메시 색");
        if (paints != null) colourNote = Colour(fem, paints, skins);
        if (colourNote != "") result.Note += (result.Note == "" ? "" : ", ") + colourNote;
        WriteView(output + ".view", skins);
        Stage("FEM 저장");
        Save(fem);
        if (cad.IsModified) Log("FEM을 만든 뒤 _i.prt에 저장하지 않은 변경이 있음");
        CloseAll();

        Stage("저장한 FEM 확인");
        fem = Open(output) as FemPart;
        Need(fem != null, "저장한 FEM을 다시 열지 못했습니다.");
        CheckThermal(fem);
        BasePart linked = fem.AssociatedCadPart;
        Need(SamePath(linked == null ? fem.FullPathForAssociatedCadPart : linked.FullPath, ideal), "FEM이 다른 PRT를 참조합니다.");
        var shells = new Shells();
        Need(CountTets(fem, solids.Count, null, shells) == result.Elements, "저장 후 요소 수가 다릅니다.");
        if (coat) WriteShells(fem, output + ".shells", result.Elements, shells);
        string open = Settle(fem, ideal, solids.Count, result.Elements);
        if (open != "") result.Note += (result.Note == "" ? "" : ", ") + open;
        return result;
    }

    // ---- Material ----
    static bool Has(string text, params string[] words)
    {
        foreach (string word in words) if (text.Contains(word)) return true;
        return false;
    }
    /// The one property with this meaning. NX releases differ in spelling, so report all names if it is not clear.
    static string Property(BasePropertyTable table, string title, string[] exact, string part)
    {
        var names = new List<string>();
        for (int i = 0; i < table.GetPropertyCount(); i++) names.Add(table.GetPropertyNameByIndex(i));
        foreach (string wanted in exact)
            foreach (string name in names)
                if (Norm(name) == wanted) return name;
        var near = new List<string>();
        foreach (string name in names)
        {
            string key = Norm(name);
            if (key.Contains(part) && !Has(key, "LATENT", "TEMPERATURE", "REFERENCE", "FACTOR", "VOLUM", "ELECTRIC", "AREA", "SURFACE")) near.Add(name);
        }
        if (near.Count == 1) return near[0];
        throw new NotSupportedException("재료의 " + title + " 속성을 정하지 못했습니다. " + String.Join(", ", names.ToArray()));
    }
    static Unit FindUnit(FemPart fem, params string[] names)
    {
        foreach (string name in names)
            foreach (Unit unit in fem.UnitCollection.ToArray())
                if (Norm(unit.TypeName) == Norm(name) || Norm(unit.Abbreviation) == Norm(name)) return unit;
        throw new NotSupportedException("NX 단위를 찾지 못했습니다. " + names[0]);
    }
    static double ReadValue(FemPart fem, BasePropertyTable table, string name, Unit unit)
    {
        double value;
        Unit actual;
        if (table.GetBasePropertyType(name).ToString().EndsWith("FieldWrapper", StringComparison.Ordinal))
        {
            Expression expression = table.GetScalarFieldWrapperPropertyValue(name).GetExpression();
            actual = expression.Units;
            value = expression.GetValueUsingUnits(Expression.UnitsOption.Expression);
        }
        else table.GetBaseScalarWithDataPropertyValue(name, out value, out actual);
        Need(actual != null, "단위가 없습니다. " + name);
        return fem.UnitCollection.Convert(actual, unit, value);
    }
    /// Density, specific heat and conductivity in SI units. Writes when set is true and always reads back.
    static void Values(FemPart fem, BasePropertyTable table, double[] values, bool set)
    {
        string[] names = {
            Property(table, "밀도", new[] { "MASSDENSITY", "DENSITY", "RHO" }, "DENSITY"),
            Property(table, "비열", new[] { "SPECIFICHEAT", "SPECIFICHEATCAPACITY", "CP" }, "SPECIFICHEAT"),
            Property(table, "열전도율", new[] { "THERMALCONDUCTIVITY", "CONDUCTIVITY", "K" }, "CONDUCTIVITY") };
        Unit[] units = {
            FindUnit(fem, "KilogramPerCubicMeter", "kg/m^3", "kg/m³"),
            FindUnit(fem, "JoulePerKilogramCelsius", "JoulePerKilogramKelvin", "J/(kg*C)", "J/(kg*K)"),
            FindUnit(fem, "WattPerMeterCelsius", "WattPerMeterKelvin", "W/(m*C)", "W/(m*K)") };
        for (int i = 0; i < 3; i++)
        {
            if (set && table.GetBasePropertyType(names[i]).ToString().EndsWith("FieldWrapper", StringComparison.Ordinal))
                table.SetScalarFieldWrapperPropertyValue(names[i], fem.FieldManager.CreateScalarFieldWrapperWithExpression(
                    fem.Expressions.CreateSystemExpressionWithUnits(values[i].ToString("R", Inv), units[i])));
            else if (set) table.SetBaseScalarWithDataPropertyValue(names[i], values[i], units[i]);
            double read = ReadValue(fem, table, names[i], units[i]);
            Need(Math.Abs(read - values[i]) <= 1e-6 * values[i], "NX에 저장된 값이 다릅니다. " + names[i] + " " + read.ToString("R", Inv));
        }
    }
    static PhysicalMaterial CreateMaterial(FemPart fem, string category, double[] values)
    {
        // A material left by an earlier run may still be in use, so it is not overwritten.
        var used = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
        foreach (PhysicalMaterial old in fem.MaterialManager.PhysicalMaterials) used[old.Name] = true;
        string name = category;
        for (int n = 2; used.ContainsKey(name); n++) name = category + "_" + n.ToString("00", Inv);
        PhysicalMaterialBuilder builder = fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder(PhysicalMaterial.Type.Isotropic);
        bool committed = false;
        try
        {
            builder.ItemName = name;
            Values(fem, builder.ItemPropertyTable, values, true);
            var material = builder.Commit() as PhysicalMaterial;
            committed = true;
            Need(material != null, "재료를 만들지 못했습니다. " + name);
            return material;
        }
        finally { Release(builder.Destroy, committed); }
    }
    /// Walks a collector and its solid property card. Assigns the material, or reads it if material is null.
    static void MaterialSlots(FemPart fem, NXOpen.CAE.PropertyTable table, PhysicalMaterial material, List<PhysicalMaterial> found, int depth)
    {
        for (int i = 0; i < table.GetPropertyCount(); i++)
        {
            string name = table.GetPropertyNameByIndex(i), kind = table.GetPropertyType(name).ToString();
            string key = Norm(name + table.GetPropertyDescriptorName(name));
            if (Has(key, "OPTIC", "RADIATION", "COATING", "INSULATION", "SHELL")) continue;
            if (kind == "PhysicalMaterial" || kind == "Material")
            {
                if (material != null) table.SetMaterialPropertyValue(name, false, material);
                bool inherited;
                PhysicalMaterial read;
                table.GetMaterialPropertyValue(name, out inherited, out read);
                Need(read != null && !inherited, "재료가 연결되지 않았습니다. " + name);
                found.Add(read);
            }
            else if (kind == "NamedPropertyTable" && depth < 3 && Has(key, "SOLID", "PHYSICAL", "SECTION"))
            {
                NamedPropertyTable card = table.GetNamedPropertyTablePropertyValue(name);
                if (card == null && material != null)
                {
                    string solver, analysis;
                    fem.GetSolverAndAnalysisType(out solver, out analysis);
                    card = fem.PhysicalPropertyTables.CreatePhysicalPropertyTable(table.GetPropertyDescriptorName(name), solver, solver, material.Name + "_Solid", 0);
                    table.SetNamedPropertyTablePropertyValue(name, card);
                }
                if (card != null) MaterialSlots(fem, card.PropertyTable, material, found, depth + 1);
            }
        }
    }
    static List<NXOpen.CAE.MeshCollector> Collectors(FemPart fem)
    {
        var list = new List<NXOpen.CAE.MeshCollector>();
        var seen = new Dictionary<Tag, bool>();
        foreach (Mesh mesh in fem.BaseFEModel.MeshManager.GetMeshes())
        {
            var collector = mesh.MeshCollector as NXOpen.CAE.MeshCollector;
            Need(collector != null, "Mesh Collector가 없는 메시가 있습니다.");
            // The null shells of the surface coat have no material.
            if (seen.ContainsKey(collector.Tag) || Norm(collector.CollectorNeutralType).Contains("SHELL")) continue;
            seen.Add(collector.Tag, true);
            list.Add(collector);
        }
        Need(list.Count > 0, "FEM에 메시가 없습니다.");
        return list;
    }
    static Outcome Assign(string path, string category, double[] values)
    {
        Stage("FEM 열기");
        var fem = Open(path) as FemPart;
        Need(fem != null, "FEM 파일이 아닙니다.");
        CheckThermal(fem);
        string links = LoadLinks(fem, fem.FullPathForAssociatedCadPart);
        if (links != "") Log(links);
        fem.SetFemAsWork();
        Stage("재료 생성 · " + category);
        PhysicalMaterial material = CreateMaterial(fem, category, values);
        string name = material.Name;
        Stage("재료 연결 · " + name);
        var manager = (NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
        foreach (NXOpen.CAE.MeshCollector collector in Collectors(fem))
        {
            MeshCollectorBuilder editor = manager.CreateCollectorBuilder(collector, collector.CollectorNeutralType);
            bool committed = false;
            try
            {
                var found = new List<PhysicalMaterial>();
                MaterialSlots(fem, editor.PropertyTable, material, found, 0);
                Need(found.Count > 0, "Mesh Collector에 재료를 넣을 자리가 없습니다.");
                editor.Commit();
                committed = true;
            }
            finally { Release(editor.Destroy, committed); }
        }
        fem.BaseFEModel.UpdateFemodel();
        Stage("FEM 저장");
        Save(fem);
        CloseAll();

        Stage("저장한 재료 확인");
        fem = Open(path) as FemPart;
        Need(fem != null, "저장한 FEM을 다시 열지 못했습니다.");
        var collectors = Collectors(fem);
        foreach (NXOpen.CAE.MeshCollector collector in collectors)
        {
            var found = new List<PhysicalMaterial>();
            MaterialSlots(fem, collector.ElementPropertyTable, null, found, 0);
            Need(found.Count > 0, "저장한 FEM에 재료가 없습니다.");
            foreach (PhysicalMaterial read in found)
            {
                Need(read.Name == name, "저장한 FEM의 재료가 다릅니다. " + read.Name);
                Values(fem, read.GetPropTable(), values, false);
            }
        }
        return new Outcome { Note = name };
    }

    // ---- Placement in the finished AFM ----
    /// Lets the AFM show the colours stored in the FEMs. The enumeration differs between releases.
    static string UseFemColours(AssyFemPart afm)
    {
        try
        {
            MethodInfo create = afm.GetType().GetMethod("CreateModelDisplayBuilder", System.Type.EmptyTypes);
            Need(create != null, "이 NX에는 ModelDisplayBuilder가 없습니다.");
            var builder = (Builder)create.Invoke(afm, null);
            bool committed = false;
            try
            {
                PropertyInfo basis = builder.GetType().GetProperty("ElementColorCycler");
                Need(basis != null, "색 기준 속성이 없습니다.");
                basis.SetValue(builder, Enum.Parse(basis.PropertyType, "ProtoElemColl"), null);
                builder.Commit();
                committed = true;
            }
            finally { Release(builder.Destroy, committed); }
            using (PartSaveStatus saved = afm.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False))
                Need(saved == null || (saved.NumberUnsavedParts == 0 && saved.NumberUnsavedObjects == 0), "저장하지 못한 AFM 객체가 있습니다.");
            return "";
        }
        catch (Exception ex)
        {
            Exception cause = ex is TargetInvocationException ? ex.InnerException : ex;
            if (Broken(cause)) throw cause;
            Log("AFM 색 기준 · " + cause);
            return "AFM 색 기준을 바꾸지 못함 (" + Reason(cause) + ")";
        }
    }
    static bool OwnSolid(Part part)
    {
        foreach (Body body in part.Bodies.ToArray())
            if (body.IsSolidBody && !body.IsOccurrence) return true;
        return false;
    }
    /// One line per component: id, parent id, name, PRT, FEM, state, then the 3x4 matrix from FEM to AFM coordinates.
    static void Places(AssyFEModel model, NXOpen.Assemblies.Component parent, int parentId, List<string> lines, int depth)
    {
        Need(depth < 512, "조립 계층 순환 확인 필요");
        foreach (NXOpen.Assemblies.Component child in parent.GetChildren())
        {
            CheckStop();
            int id = lines.Count + 1;
            Part part = null;
            try { part = child.Prototype as Part; }
            catch (NXException ex) { Log(child.DisplayName + " · " + Reason(ex)); }
            string fem = "", state = child.IsSuppressed ? "억제" : part == null ? "로드 안 됨" : "", matrix = "";
            if (state == "")
            {
                NXOpen.Assemblies.Component linked = null;
                try
                {
                    var mapped = model.GetMappedFemOccForAssemblyComponent(child);
                    if (mapped != null) linked = mapped.GetComponent();
                }
                catch (NXException ex)
                {
                    if (Broken(ex)) throw;
                }
                var document = linked == null ? null : linked.Prototype as FemPart;
                if (document != null)
                {
                    fem = Path.GetFileName(document.FullPath);
                    var m = new double[4, 4];
                    uf.Assem.AskTransformOfOcc(linked.Tag, m);
                    for (int row = 0; row < 3; row++)
                        for (int column = 0; column < 4; column++) matrix += "\t" + m[row, column].ToString("R", Inv);
                }
                else state = OwnSolid(part) ? "FEM 없음" : "하위 조립품";
            }
            lines.Add(id + "\t" + parentId + "\t" + Line(child.DisplayName) + "\t" + (part == null ? "" : Path.GetFileName(part.FullPath)) +
                      "\t" + fem + "\t" + state + matrix);
            if (!child.IsSuppressed) Places(model, child, id, lines, depth + 1);
        }
    }
    static Outcome View(string path, string master, string output)
    {
        Stage("AFM 열기");
        PartLoadStatus status;
        // As in PanelAssembly.vb, the assembly is opened before its AFM.
        BasePart cad = session.Parts.OpenBaseDisplay(master, out status);
        Loaded(status, master);
        Need(cad != null && SamePath(cad.FullPath, master), "조립품을 열지 못했습니다.");
        var afm = session.Parts.OpenBaseDisplay(path, out status) as AssyFemPart;
        Loaded(status, path);
        Need(afm != null && SamePath(afm.FullPath, path), "AFM을 열지 못했습니다.");
        Stage("AFM 배치 읽기");
        var lines = new List<string>();
        Places((AssyFEModel)afm.BaseFEModel, afm.MasterCadPart.ComponentAssembly.RootComponent, 0, lines, 0);
        File.WriteAllLines(output, lines.ToArray(), Encoding.UTF8);
        Stage("AFM 색 기준");
        return new Outcome { Note = UseFemColours(afm) };
    }

    static bool Claim(string id)
    {
        if (Worker.Length == 0) return true;
        try
        {
            using (File.Open(At(Act + "." + id + ".claim"), FileMode.CreateNew)) return true;
        }
        catch (IOException) { return false; } // Another NX has it.
    }

    static void Run()
    {
        session = Session.GetSession();
        uf = UFSession.GetUFSession();
        Log("시작"); // The program sees that this NX runs, even if no job is left for it.
        string[] setup = File.ReadAllLines(At(Act + ".ini"), Encoding.UTF8); // element size, then search folders
        double requested = Double.Parse(setup[0], Inv);
        string template = Act == "fem" ? FindTemplate() : "";
        LoadOptions options = session.Parts.LoadOptions;
        options.AllowSubstitution = false;
        options.AbortOnFailure = false;
        options.PartLoadOption = LoadOptions.LoadOption.FullyLoad;
        if (Act == "view") options.ComponentsToLoad = LoadOptions.LoadComponents.All;
        var folders = new string[setup.Length - 1];
        Array.Copy(setup, 1, folders, 0, folders.Length);
        options.SetSearchDirectories(folders, new bool[folders.Length]);
        options.ComponentLoadMethod = LoadOptions.LoadMethod.SearchDirectories;

        // A new NX process continues after the parts that already have a result.
        var done = new Dictionary<string, bool>();
        if (File.Exists(At(Act + ".tsv")))
            foreach (string line in File.ReadAllLines(At(Act + ".tsv"), Encoding.UTF8)) done[line.Split('\t')[0]] = true;
        string[] jobs = File.ReadAllLines(At(Act + ".list"), Encoding.UTF8);
        bool good = false;
        for (int i = 0; i < jobs.Length; i++)
        {
            string id = i.ToString(Inv);
            if (done.ContainsKey(id)) continue;
            string[] job = jobs[i].Split('\t');
            position = id + "\t" + jobs.Length + "\t" + Path.GetFileName(job[0]);
            source = "";
            CheckStop();
            if (!Claim(id)) continue;
            source = Act == "fem" ? job[3] : "";
            File.WriteAllText(At(Me + ".current"), id, Encoding.UTF8);
            string row;
            bool broken = false;
            try
            {
                CheckStop();
                Outcome r = Act == "fem" ? Create(job[0], job[1], template, requested, job[2] == "COAT")
                    : Act == "view" ? View(job[0], job[1], job[2])
                    : Assign(job[0], job[1], new[] { Double.Parse(job[2], Inv), Double.Parse(job[3], Inv), Double.Parse(job[4], Inv) });
                row = "OK\t" + r.Size.ToString("R", Inv) + "\t" + r.Elements + "\t" + r.Solids + "\t" + Line(r.Note);
            }
            catch (Skipped)
            {
                Log("건너뜀 · " + job[0]);
                row = "SKIP\t0\t0\t0\t";
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex)
            {
                Log("실패 · " + job[0] + Environment.NewLine + ex);
                row = "FAIL\t0\t0\t0\t" + Line(stage + " · " + Reason(ex));
                broken = Broken(ex);
            }
            File.AppendAllText(At(Me + ".tsv"), id + "\t" + row + Environment.NewLine, Encoding.UTF8);
            // The program continues the remaining parts in a new NX process.
            if (broken) return;
            // Without a license an additional NX would fail with every part. The program does this one again.
            good = good || !row.StartsWith("FAIL", StringComparison.Ordinal);
            if (Worker.Length > 0 && !good) return;
            try { CloseAll(); }
            catch (NXException ex)
            {
                Log("CloseAll · " + Reason(ex));
                return;
            }
        }
    }

    // The program starts this NX before its work is ready, see EarlyStart.py. False: nobody needs it any more.
    static bool Wait()
    {
        string alive = At("nx.alive");
        while (!File.Exists(At(Me + ".go")))
        {
            if (!File.Exists(alive) || (DateTime.UtcNow - File.GetLastWriteTimeUtc(alive)).TotalSeconds > 60) return false;
            System.Threading.Thread.Sleep(50);
        }
        File.WriteAllText(At(Me + ".took"), "");
        return true;
    }

    public static void Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture = Inv;
        if (!Wait()) return;
        try { Run(); }
        catch (OperationCanceledException) { Log("중지"); }
        catch (Exception ex)
        {
            Log(ex.ToString());
            File.WriteAllText(At(Me + ".error"), Reason(ex), Encoding.UTF8);
        }
    }
}
