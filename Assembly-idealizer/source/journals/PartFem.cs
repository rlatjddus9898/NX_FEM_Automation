// NX journal. Creates one Space Systems Thermal FEM (mm, linear TET) for every *_i.prt in fem.list.
// Template creation, polygon, Mesh Mating and load handling follow panel/source/Nx.cs (Panel 0.99.4).
// run_journal may reference only mscorlib and System, so no LINQ or HashSet here.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using NXOpen;
using NXOpen.CAE;
using NXOpen.UF;
using File = System.IO.File;
using Path = System.IO.Path;

public class PartFem
{
    const string Dir = @"__RUN_DIRECTORY__";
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

    static string At(string name) { return Path.Combine(Dir, name); }
    static void Need(bool ok, string why) { if (!ok) throw new InvalidOperationException(why); }
    static string Line(string text) { return (text ?? "").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' '); }
    static void Log(string text)
    {
        File.AppendAllText(At("fem.log"), DateTime.Now.ToString("HH:mm:ss", Inv) + "  " + text + Environment.NewLine, Encoding.UTF8);
    }
    static void CheckStop()
    {
        if (File.Exists(At("fem.stop"))) throw new OperationCanceledException("작업 중지");
    }
    static void Stage(string text)
    {
        CheckStop();
        stage = text;
        Log(text);
        // The program reads this file while it is written. The next stage updates it again.
        try { File.WriteAllText(At("fem.stage"), position + "\t" + text, Encoding.UTF8); }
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
    static int CountTets(FemPart fem, int solids)
    {
        int total = 0;
        foreach (CAEBody body in Bodies(fem, solids))
        {
            CheckStop();
            using (RelatedElemMethod related = fem.SmartSelectionMgr.CreateRelatedElemMethod(new[] { body }, false))
            {
                FEElement[] elements = related.GetElements();
                Need(elements != null && elements.Length > 0, "메시가 없는 솔리드가 있습니다.");
                foreach (FEElement e in elements)
                    Need(e.Shape.ToString().StartsWith("Tet", StringComparison.OrdinalIgnoreCase) && e.GetNodes().Length == 4,
                         "TET4가 아닌 요소가 있습니다. EID " + e.Label);
                total += elements.Length;
            }
        }
        return total;
    }
    static void Mesh(FemPart fem, List<Body> solids, double requested, Outcome result)
    {
        double size = requested > 0 ? requested : AutoSize(fem, solids);
        for (int attempt = 1; ; attempt++)
        {
            Stage("TET 메시 · " + size.ToString("G4", Inv) + " mm");
            var mark = session.SetUndoMark(Session.MarkVisibility.Invisible, "TET");
            try
            {
                BuildTet(fem, solids.Count, size);
                result.Elements = CountTets(fem, solids.Count);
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

    static Outcome Create(string ideal, string output, string template, double requested)
    {
        var result = new Outcome();
        Need(!File.Exists(output), "FEM 출력 파일이 이미 있습니다.");
        Stage("PRT 열기");
        var cad = Open(ideal) as Part;
        Need(cad != null && cad.PartUnits == BasePart.Units.Millimeters, "mm PRT만 지원합니다.");
        var solids = new List<Body>();
        foreach (Body body in cad.Bodies.ToArray())
            if (body.IsSolidBody && !body.IsOccurrence) solids.Add(body);
        Need(solids.Count > 0, "자체 솔리드가 없습니다.");
        result.Solids = solids.Count;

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
        Mesh(fem, solids, requested, result);
        Stage("FEM 저장");
        using (PartSaveStatus saved = fem.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False))
            Need(saved == null || (saved.NumberUnsavedParts == 0 && saved.NumberUnsavedObjects == 0), "저장하지 못한 FEM 객체가 있습니다.");
        CloseAll();

        Stage("저장한 FEM 확인");
        fem = Open(output) as FemPart;
        Need(fem != null, "저장한 FEM을 다시 열지 못했습니다.");
        CheckThermal(fem);
        BasePart linked = fem.AssociatedCadPart;
        Need(SamePath(linked == null ? fem.FullPathForAssociatedCadPart : linked.FullPath, ideal), "FEM이 다른 PRT를 참조합니다.");
        Need(CountTets(fem, solids.Count) == result.Elements, "저장 후 요소 수가 다릅니다.");
        return result;
    }

    static void Run()
    {
        session = Session.GetSession();
        uf = UFSession.GetUFSession();
        string[] setup = File.ReadAllLines(At("fem.ini"), Encoding.UTF8); // element size, then search folders
        double requested = Double.Parse(setup[0], Inv);
        string template = FindTemplate();
        LoadOptions options = session.Parts.LoadOptions;
        options.AllowSubstitution = false;
        options.AbortOnFailure = false;
        options.PartLoadOption = LoadOptions.LoadOption.FullyLoad;
        var folders = new string[setup.Length - 1];
        Array.Copy(setup, 1, folders, 0, folders.Length);
        options.SetSearchDirectories(folders, new bool[folders.Length]);
        options.ComponentLoadMethod = LoadOptions.LoadMethod.SearchDirectories;

        // A new NX process continues after the parts that already have a result.
        var done = new Dictionary<string, bool>();
        if (File.Exists(At("fem.tsv")))
            foreach (string line in File.ReadAllLines(At("fem.tsv"), Encoding.UTF8)) done[line.Split('\t')[0]] = true;
        string[] jobs = File.ReadAllLines(At("fem.list"), Encoding.UTF8);
        for (int i = 0; i < jobs.Length; i++)
        {
            string id = i.ToString(Inv);
            if (done.ContainsKey(id)) continue;
            string[] job = jobs[i].Split('\t');
            position = id + "\t" + jobs.Length + "\t" + Path.GetFileName(job[0]);
            CheckStop();
            File.WriteAllText(At("fem.current"), id, Encoding.UTF8);
            string row;
            bool broken = false;
            try
            {
                Outcome r = Create(job[0], job[1], template, requested);
                row = "OK\t" + r.Size.ToString("R", Inv) + "\t" + r.Elements + "\t" + r.Solids + "\t" + Line(r.Note);
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex)
            {
                Log("실패 · " + job[0] + Environment.NewLine + ex);
                row = "FAIL\t0\t0\t0\t" + Line(stage + " · " + Reason(ex));
                broken = Broken(ex);
            }
            File.AppendAllText(At("fem.tsv"), id + "\t" + row + Environment.NewLine, Encoding.UTF8);
            // The program continues the remaining parts in a new NX process.
            if (broken) return;
            try { CloseAll(); }
            catch (NXException ex)
            {
                Log("CloseAll · " + Reason(ex));
                return;
            }
        }
    }

    public static void Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture = Inv;
        try { Run(); }
        catch (OperationCanceledException) { Log("중지"); }
        catch (Exception ex)
        {
            Log(ex.ToString());
            File.WriteAllText(At("fem.error"), Reason(ex), Encoding.UTF8);
        }
    }
}
