using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Linq;
using System.Text;

namespace PanelCore
{
public partial class Flow
{
    // Keep the stock runner as a byte-for-byte resource. Build the standalone
    // NX Python journal in the fresh job directory; NX needs no import path.
    static string PanelJournalSource(string stock)
    {
        const string entry = "if __name__ == '__main__':";
        int p = stock.LastIndexOf(entry, StringComparison.Ordinal);
        if (p < 0) throw new InvalidDataException("NX 저널 시작점을 찾지 못했습니다.");
        // Pin all temporary FEM creation overloads in the deployed assembly journal.
        string baseText = stock.Substring(0, p)
            .Replace("'NX NASTRAN','Structural'", "'"+SweepSolver+"','Thermal'")
            .Replace("· 임시 FEM'","· 임시 FEM · Space Systems Thermal'")
            .Replace("    step_mm = 2.0", "    step_mm = 10.0")
            .Replace("넓은 평면 유지 · 높이 차이 ≤ %g mm · 면적·폭 제한 없음",
                     "Replace Face · 같은 바디 평행면 · 서로 다른 개구부 내벽 연장 평면 정렬 · 두 창 유지 · 수직거리 ≤ %g mm")
            .Replace("if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7:",
                     "if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7 and not getattr(c,'preserved',False):")
            .Replace(" or not max(d, r, depth,step_mm):", ":")
            .Replace("상한은 0 이상이어야 하며 한 항목 이상을 켜야 합니다.", "상한은 0 이상의 유한한 값이어야 합니다.")
            .Replace("홀 Ø%g mm / 블렌드 R%g mm / 음각 깊이", "홀 지름·폭 %g mm / 블렌드 반경 제한 없음 / 음각 깊이")
            .Replace("(self.d, self.r, self.depth, self.mode)", "(self.d, self.depth, self.mode)")
            .Replace("블렌드 최대 반경  %g mm", "블렌드 반경 제한 없음")
            .Replace("(os.path.basename(buf.value), d, r, depth)", "(os.path.basename(buf.value), d, depth)")
            .Replace("d, r = float(obj['hole_mm']), float(obj['blend_mm'])", "d = float(obj['hole_mm'])")
            // A clean, non-promoted PRT still needs a NEW target for the 3D split.
            .Replace("(batch is not None and status == 'unchanged')):", "status == 'unchanged'):");
        // A panel may have only steps enabled, even with the hole threshold at zero.
        // Keep the pinned journal intact. Its last cleanup hook now handles both.
        string hook = "if self.d>0:";
        int pos = baseText.IndexOf(hook,StringComparison.Ordinal);
        if (pos < 0 || baseText.LastIndexOf(hook, StringComparison.Ordinal) != pos ||
            !baseText.Substring(pos + hook.Length).TrimStart().StartsWith("self.final_holes()",StringComparison.Ordinal))
            throw new InvalidDataException("단차 처리 순서를 확인할 수 없습니다.");
        baseText = baseText.Replace(hook,"if self.d>0 or self.step_mm:");
        return baseText + "\n" + Journal("CommonPolicy.py") + "\n" + Journal("PanelPolicy.py") +
               "\n" + Journal("PanelInventory.py") + "\n" + stock.Substring(p);
    }

    internal static bool IsVerifiedPanel(string path)
    {
        string ids;
        return ReadVerifiedPanel(path, out ids);
    }
    static bool ReadVerifiedPanel(string path, out string ids)
    {
        string children;
        return ReadVerifiedPanel(path,out ids,out children);
    }
    static bool ReadVerifiedPanel(string path, out string ids, out string children)
    {
        ids = children = "";
        if (String.IsNullOrEmpty(path) || !File.Exists(path) || !File.Exists(path + ".panel-ok") ||
            !File.Exists(path + ".panel-boundary") || File.Exists(path + ".panel-pending") ||
            File.Exists(path + ".panel-cad-only") || File.Exists(path + ".panel-nonpanel")) return false;
        string[] stamp = File.ReadAllLines(path + ".panel-ok", Encoding.UTF8);
        if (stamp.Length < 3 || stamp[0] != Job.Version(path) ||
            stamp[2] != Job.Version(path + ".panel-boundary") ||
            !System.Text.RegularExpressions.Regex.IsMatch(stamp[1], @"^B[1-9][0-9]*(,B[1-9][0-9]*)*$"))
            return false;
        ids = stamp[1];
        // Old three-line stamps remain valid. Only a matching I_PRT and
        // boundary can supply names for subsequent read/derive/FEM opens.
        if (stamp.Length==4 && stamp[3].StartsWith("ChildParts=",StringComparison.Ordinal))
            children = stamp[3]+"\r\n";
        return true;
    }
    static string StageCell(string value)
    {
        value = (value ?? "").Replace("\r", " ").Replace("\n"," ");
        if ("=+-@".IndexOf(value.TrimStart().FirstOrDefault()) >= 0) value = "'" + value;
        return "\"" + value.Replace("\"","\"\"") + "\"";
    }
    static void MarkStage(string where, params string[] columns)
    {
        File.AppendAllText(where, String.Join(",", columns.Select(StageCell).ToArray()) +
                           Environment.NewLine, Encoding.UTF8);
    }
    static string ChildParts(PartRow37 parent, string root)
    {
        // Use the full occurrence ledger, including hardware hidden from
        // the tree, but never names from parallel assembly branches.
        var aliases = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var seen = new HashSet<PartRow37>();
        var pending = new Queue<PartRow37>();
        pending.Enqueue(parent);
        while (pending.Count>0)
        {
            var current=pending.Dequeue();
            if (!seen.Add(current)) continue;
            foreach (var child in current.Children)
            {
                if (child.Status.Contains("순환") || child.Status.Contains("참조 미해결") ||
                    child.Status.Contains("실패")) continue;
                // A display/instance label is not evidence for an arbitrary
                // different filename. Prefer the original component file.
                aliases.Add(ComponentName.Key(child.File));
                aliases.Add(ComponentName.Key(child.Source));
                pending.Enqueue(child.Prototype);
            }
        }
        aliases.Remove("");
        foreach (string name in new[]{root,parent.Source,parent.Output})
            aliases.Remove(ComponentName.Key(name));
        return aliases.Count==0 ? "" : "ChildParts="+
            String.Join("|",aliases.OrderBy(x=>x,StringComparer.OrdinalIgnoreCase).ToArray())+"\r\n";
    }
    static Dictionary<string,string> OutputSources(string root, string summary, Dictionary<string,string> children)
    {
        var sources = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var q = new Queue<PartRow37>();
        q.Enqueue(PartTree37.Read(root, summary, ""));
        while (q.Count > 0)
        {
            var row = q.Dequeue();
            if (row.Output != "" && row.Source != "")
            {
                string file=Path.GetFullPath(row.Output);
                sources[file] = Path.GetFullPath(row.Source);
                children[file] = ChildParts(row,root);
            }
            foreach (var child in row.Children) q.Enqueue(child);
        }
        return sources;
    }
    static double[] Metrics(string directory, string name)
    {
        var values = File.ReadAllText(Path.Combine(directory,name+".validation")).Trim().Split(',')
            .Select(x => Double.Parse(x, NumberStyles.Float, CultureInfo.InvariantCulture)).ToArray();
        if (values.Length != 4 || values.Any(x => Double.IsNaN(x) || Double.IsInfinity(x) || x <= 0))
            throw new InvalidDataException("형상 검증값 누락 · " + name);
        return values;
    }
    // CAD-only parts do not necessarily have a matched pair of swept caps.
    // This check concerns all local solids and never certifies an FEM input.
    static int CheckStock(string work, string operation, string reopened, int minimum)
    {
        string[] saved = File.ReadAllText(Path.Combine(work,operation+".stock")).Trim().Split(',');
        string[] live = File.ReadAllText(Path.Combine(work,reopened+".stock")).Trim().Split(',');
        int count;
        if (saved.Length != 2 || live.Length != 2 || saved[0] != live[0] ||
            !Int32.TryParse(saved[0],NumberStyles.None,CultureInfo.InvariantCulture,out count) || count<minimum)
            throw new InvalidDataException("저장 후 전체 Solid 수 불일치");
        double v = Double.Parse(saved[1],NumberStyles.Float,CultureInfo.InvariantCulture);
        double vr = Double.Parse(live[1],NumberStyles.Float,CultureInfo.InvariantCulture);
        if (!(v > 0 && vr > 0) || Double.IsInfinity(v) || !(Math.Abs(v-vr)<=Math.Max(.001,v*.00001)))
            throw new InvalidDataException("저장 후 전체 Solid 체적 불일치");
        return count;
    }
    static string CheckReopen(string work, string operation, bool openingsOnly)
    {
        var a = Metrics(work, operation);
        var b = Metrics(work, "read");
        for (int i = 0; i < a.Length; ++i)
            if (Math.Abs(a[i] - b[i]) > (i == 0 ? 0 : Math.Max(.00001, a[i] * 1e-6)))
                throw new InvalidDataException("저장 후 Solid 수·체적·면적·두께 불일치");
        Design before = Design.Read(Path.Combine(work, operation+".boundary"));
        Design after = Design.Read(Path.Combine(work, "read.boundary"));
        if (before.zones.Count == 0 || before.zones.Count != after.zones.Count ||
            Math.Abs(before.Area - after.Area) > Math.Max(.001, before.Area * 1e-6) ||
            Math.Abs(after.f.h - b[3]) > .0001 || Math.Abs(before.f.h - after.f.h) > .0001 ||
            Math.Abs(after.Area - b[2]) > Math.Max(.001, b[2] * 1e-6) ||
            Math.Abs(after.f.z.Dot(before.f.z) - 1) > .00001)
            throw new InvalidDataException("I_PRT 재열기 후 경계 또는 기준면 불일치");
        var x = before.zones.OrderBy(t => t.Area).ToArray();
        var y = after.zones.OrderBy(t => t.Area).ToArray();
        for (int i = 0; i < x.Length; i++)
            if (Math.Abs(x[i].Area - y[i].Area) > Math.Max(.001,x[i].Area * 1e-6))
                throw new InvalidDataException("I_PRT 재열기 후 분할 영역 면적 불일치");
        var stats = File.ReadAllText(Path.Combine(work,operation+".openings")).Trim().Split(',')
            .Select(item=>Int32.Parse(item,CultureInfo.InvariantCulture)).ToArray();
        if (stats.Length != 4 || stats.Any(item=>item<0) || stats[2]==0 || stats[3]!=b[0] ||
            stats[1]!=after.zones.Sum(r=>r.Count-1) || stats[1]!=before.zones.Sum(r=>r.Count-1) ||
            openingsOnly && (stats[0]==0 || stats[1]!=0 || stats[3]<=stats[2]))
            throw new InvalidDataException("재열기 후 관통 개구부 또는 Solid 개수 불일치");
        string audit = Path.Combine(work,operation+".walls");
        int checkedWalls = 0;
        if (File.Exists(audit))
            foreach (string row in File.ReadAllLines(audit))
            {
                var q = row.Split(' ').Select(P.Parse).ToList();
                if (q.Count != 2 && q.Count != 4) throw new InvalidDataException("개구면 분할 위치 기록 오류");
                var cut = new Cut { p=q[0], d=q[1], path=q.Count==2 ? null : q.Skip(2).ToList() };
                if (!cut.SharedBoundary(after))
                    throw new InvalidDataException("저장 후 개구면 분할선 누락 · " + cut.p);
                ++checkedWalls;
            }
        string stock = Path.Combine(work,operation+".stock");
        string total = "";
        if (File.Exists(stock))
            total = " · PRT 전체 Solid "+CheckStock(work,operation,"read",stats[3])+"개";
        return "관통 개구부 " + stats[0] + "개 · 미분할 " + stats[1] + "개 · 패널 Solid " +
            stats[2] + " → " + stats[3] + total + (checkedWalls == 0 ? "" : " · 개구면 분할선 " + checkedWalls + "개 확인");
    }
    static string BodyList(string work, string operation)
    {
        string bodies = File.ReadAllText(Path.Combine(work,operation+".bodies")).Trim();
        if (!System.Text.RegularExpressions.Regex.IsMatch(bodies, @"^B[1-9][0-9]*(,B[1-9][0-9]*)*$"))
            throw new InvalidDataException("분할한 솔리드 목록 누락");
        return bodies;
    }
    static void RegisterPanel(string file,string version,string bodies,string work,string children)
    {
        File.Copy(Path.Combine(work,"read.boundary"),file+".panel-boundary",false);
        using (var writer = new StreamWriter(File.Open(file+".panel-ok",FileMode.CreateNew,FileAccess.Write),Encoding.UTF8))
        {
            writer.WriteLine(version);
            writer.WriteLine(bodies);
            writer.WriteLine(Job.Version(file+".panel-boundary"));
            if (children!="") writer.Write(children);
        }
    }
    // Reuse an existing idealization without running Delete Face a second time.
    // The NX split action must Save As, even when the input was verified earlier.
    public string SplitOnly(Job job)
    {
        Settings saved = s;
        string input = job.Ideal, version = job.Hash;
        job.CheckInput(version);
        if (File.Exists(input+".panel-pending"))
            throw new InvalidDataException("저장 검증이 끝나지 않은 I_PRT입니다.");
        string selected, children;
        bool verified = ReadVerifiedPanel(input,out selected,out children);
        string frame = verified ? input+".panel-boundary" : "";
        if (verified && !Design.Read(frame).zones.Any(r=>r.Count>1))
            throw new InvalidDataException("남은 관통 개구부가 없습니다. 이미 분할되었거나 메워진 형상입니다.");
        string parent = Path.GetDirectoryName(Path.GetFullPath(input));
        string origin = Directory.Exists(job.OriginalFolder) ? job.OriginalFolder : Path.GetDirectoryName(job.Source);
        string refs = "ReferenceDir=" + parent + "\r\nOriginalDir=" + origin + "\r\n" + children;
        string stem = Path.GetFileNameWithoutExtension(input);
        if (stem.EndsWith("_i",StringComparison.OrdinalIgnoreCase)) stem = stem.Substring(0,stem.Length-2);
        try
        {
            Cancelled();
            s = saved.ForMesh();
            s.CutHoles = true;
            s.CutOutline = false;
            s.Lines = "";
            s.Bodies = verified ? selected : job.Direct ? saved.Bodies : "";
            s.CheckCad();
            string work = Fresh(parent,stem+"_opening");
            string file = Path.Combine(work,stem+"_split_i.prt");
            log("개구면 분할 폴더 · " + work);
            using (File.Open(file+".panel-pending",FileMode.CreateNew,FileAccess.Write)) {}
            FemProgress(10,"관통 개구면 인식 및 새 I_PRT 분할 중");
            Run(work,"split",input,file,true,refs+"OpeningsOnly=True\r\nFrameFile="+frame);
            Cancelled();
            job.CheckInput(version);
            string fileVersion = Job.Version(file);
            s.Bodies = BodyList(work,"split");
            FemProgress(75,"저장된 I_PRT의 분할선과 Solid 검증 중");
            Run(work,"read",file,"",true,refs+"FrameFile="+Path.Combine(work,"split.boundary"));
            Cancelled();
            string detail = CheckReopen(work,"split",true);
            job.CheckInput(version);
            if (Job.Version(file)!=fileVersion || verified && !IsVerifiedPanel(input))
                throw new InvalidDataException("개구면 분할 검증 중 입력 또는 출력 변경");
            string warning = Path.Combine(work,"split.warnings.txt");
            bool review = File.Exists(warning);
            if (review) detail += " · "+File.ReadAllText(warning).Trim();
            RegisterPanel(file,fileVersion,s.Bodies,work,children);
            string report = Path.Combine(work,"panel-stage.csv");
            MarkStage(report,"원본 PRT","결과 I_PRT","상태","영역 수","검증 폴더","설명");
            MarkStage(report,input,file,review ? "검토 필요" : "검증 완료",
                      Design.Read(file+".panel-boundary").zones.Count.ToString(),work,detail);
            File.Delete(file+".panel-pending");
            FemProgress(100,detail);
            return file;
        }
        finally { s = saved; }
    }
    static bool PanelRulesForSource(string master)
    {
        string name = Path.GetFileNameWithoutExtension(master);
        // Retain basic cleanup for known accessories. All other names enter
        // NX's existing axis, boundary, split and solid validation stages.
        return !ComponentName.HardwareOnly(name) &&
            !System.Text.RegularExpressions.Regex.IsMatch(name.ToUpperInvariant(),
                @"BRACK(?:ET|TE)|(?<![A-Z])BKT|브래킷|브라켓");
    }

    string FinishPanels(Job job, string source, string version, string fresh, Reply37 result, ref string note, string[] selectedParts = null)
    {
        string path = result.output ?? "";
        if (path == "" && result.status == "unchanged" && selectedParts == null) return "";
        bool assembly = Directory.Exists(path);
        if (path == "" || (!assembly && !File.Exists(path))) throw new IOException("이상화한 출력 PRT가 없습니다.");
        path = Path.GetFullPath(path);
        string parent = assembly ? path : Path.GetDirectoryName(path);
        string prefix = Path.GetFullPath(fresh).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        if (!(parent + Path.DirectorySeparatorChar).StartsWith(prefix,StringComparison.OrdinalIgnoreCase) ||
            (File.GetAttributes(parent) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("이번 작업의 결과 폴더가 아닙니다.");
        var descendants = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var owners = assembly ? OutputSources(source,result.report,descendants) :
            new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase) { {path,source} };
        // The NX journal already scopes Promote/Heal. Recheck the ledger
        // independently before dispatching the 3D split or touching a file.
        if (selectedParts != null)
        {
            var scope = new HashSet<string>(selectedParts,StringComparer.OrdinalIgnoreCase);
            if (!assembly || scope.Count == 0 || owners.Count == 0 ||
                owners.Values.Any(master=>!scope.Contains(Path.GetFullPath(master))))
                throw new InvalidDataException("선택한 PRT와 이상화 결과 목록이 일치하지 않습니다. 분할을 중지했습니다.");
            if (owners.Values.Distinct(StringComparer.OrdinalIgnoreCase).Count() != scope.Count)
                result.status = "partial";
        }
        var targets = owners.Keys.OrderBy(t => t, StringComparer.OrdinalIgnoreCase).ToArray();
        if (targets.Length == 0 && result.status == "unchanged") return "";
        if (targets.Length == 0) throw new IOException("조립품에 분할할 I_PRT가 없습니다. " + note);
        if(ResultPaths.Active && targets.GroupBy(
           t=>Path.GetFileNameWithoutExtension(owners[t]),StringComparer.OrdinalIgnoreCase).Any(g=>g.Count()>1))
            throw new IOException("동일한 부품 파일명이 두 경로에 있습니다. 결과를 덮어쓰지 않았습니다.");
        string report = Path.Combine(parent,"panel-stage.csv");
        using (File.Open(report, FileMode.CreateNew, FileAccess.Write)) {}
        MarkStage(report, "원본 PRT","결과 I_PRT","상태","영역 수","검증 폴더","설명");
        foreach (string file in targets)
        {
            if (!String.Equals(Path.GetDirectoryName(file),parent,StringComparison.OrdinalIgnoreCase) ||
                !file.EndsWith("_i.prt", StringComparison.OrdinalIgnoreCase) ||
                String.Equals(file,source,StringComparison.OrdinalIgnoreCase) ||
                String.Equals(file,owners[file],StringComparison.OrdinalIgnoreCase) ||
                !File.Exists(file) || (File.GetAttributes(file) & FileAttributes.ReparsePoint) != 0 ||
                File.Exists(file+".panel-ok") || File.Exists(file+".panel-boundary") ||
                File.Exists(file+".panel-cad-only") || File.Exists(file+".panel-nonpanel"))
                throw new InvalidDataException("이번 작업에서 생성한 I_PRT가 아닙니다. " + file);
            using (File.Open(file+".panel-pending",FileMode.CreateNew,FileAccess.Write)) {}
        }
        var good = new List<string>();
        int failures = 0, excluded = 0, warnings = 0, zones = 0, cadOnly = 0;
        string firstProblem = "", firstCadOnly = "";
        Settings saved = s;
        for (int i = 0; i < targets.Length; i++)
        {
            Cancelled();
            string file = targets[i], master = owners[file];
            string work = Fresh(fresh,"panel_" + (i+1).ToString("D4"));
            string label = (i+1) + "/" + targets.Length + "  " + Path.GetFileName(file);
            try
            {
                if (!PanelRulesForSource(master))
                {
                    ++excluded;
                    MarkStage(report,master,file,"제외","",work,"기본 이상화 완료 · 부속품 · 자동 분할 및 FEM 생략");
                    File.Move(file+".panel-pending",file+".panel-nonpanel");
                    if(selectedParts!=null || String.Equals(master,source,StringComparison.OrdinalIgnoreCase))
                        ResultPaths.Export(job,master,file);
                    log("기본 이상화 완료 · "+Path.GetFileName(master));
                    continue;
                }
                s = saved.ForIdealization().ForMesh();
                if (assembly || !job.Direct) s.Bodies = "";
                string masterVersion = Job.Version(master);
                string children = assembly ? descendants[file] : "";
                string refs = "ReferenceDir=" + Path.GetDirectoryName(master) + "\r\nOriginalDir=" +
                    Path.GetDirectoryName(source) + "\r\nMasterPath=" + master + "\r\n" + children;
                OnProgress37(55 + i*44/targets.Length, "패널 인식 및 Solid 분할 · " + label);
                using(TimingTarget(Path.Combine(ResultPaths.Root(job),Path.GetFileName(file))))
                    Run(work,"ideal",file,file,true,refs+"FreshIdeal=True\r\n");
                Cancelled();
                string state = File.ReadAllText(Path.Combine(work,"ideal.status")).Trim();
                if (state == "skip")
                {
                    ++excluded;
                    MarkStage(report,master,file,"제외","",work,"PRT 이상화 완료 · 패널이 아닌 부속품 또는 로컬 솔리드 없음");
                    File.Move(file + ".panel-pending",file + ".panel-nonpanel");
                    continue;
                }
                string fileVersion = Job.Version(file);
                string warning = Path.Combine(work,"ideal.warnings.txt");
                string detail = File.Exists(warning) ? File.ReadAllText(warning).Trim() : "";
                if (state == "cad_only")
                {
                    OnProgress37(55 + (i*44 + 25)/targets.Length,"저장된 I_PRT의 전체 Solid 확인 · "+label);
                    using(TimingTarget(Path.Combine(ResultPaths.Root(job),Path.GetFileName(file))))
                    Run(work,"stock",file,"",true,refs);
                    Cancelled();
                    int solids = CheckStock(work,"ideal","stock",1);
                    if (Job.Version(master)!=masterVersion || Job.Version(file)!=fileVersion || Job.Version(source)!=version)
                        throw new InvalidDataException("Solid 확인 도중 원본 또는 I_PRT가 변경되었습니다.");
                    if (detail=="") detail = "분할 결과 또는 FEM 적합성 확인 필요";
                    detail = "전체 Solid "+solids+"개 · "+detail;
                    File.WriteAllText(file+".panel-pending",detail,Encoding.UTF8);
                    File.Move(file+".panel-pending",file+".panel-cad-only");
                    ResultPaths.Export(job,master,file);
                    MarkStage(report,master,file,"CAD 저장 · FEM 제외","",work,detail);
                    log(label+" · CAD 저장 · FEM 제외 · "+detail);
                    if (firstCadOnly=="") firstCadOnly=file+" · "+detail;
                    ++cadOnly;
                    continue;
                }
                if (state != "ok") throw new InvalidDataException("분할 성공 상태 누락");
                string bodies = BodyList(work,"ideal");
                s.Bodies = bodies;
                OnProgress37(55 + (i*44 + 25)/targets.Length, "저장된 I_PRT 재열기 및 검증 · " + label);
                using(TimingTarget(Path.Combine(ResultPaths.Root(job),Path.GetFileName(file))))
                    Run(work,"read",file,"",true,refs+"FrameFile=" + Path.Combine(work,"ideal.boundary"));
                Cancelled();
                string splitSummary = CheckReopen(work,"ideal",false);
                if (Job.Version(master) != masterVersion || Job.Version(file) != fileVersion || Job.Version(source) != version)
                    throw new InvalidDataException("검증 도중 원본 또는 I_PRT가 변경되었습니다.");
                string boundary = Path.Combine(work,"read.boundary");
                var shape = Design.Read(boundary);
                int count = shape.zones.Count;
                if (detail != "") ++warnings;
                RegisterPanel(file,fileVersion,bodies,work,children);
                MarkStage(report,master,file,detail == "" ? "검증 완료" : "검토 필요",count.ToString(),work,splitSummary+" "+detail);
                File.Delete(file + ".panel-pending");
                zones += count;
                ResultPaths.Export(job,master,file);
                good.Add(file);
                log(label + " · I_PRT 재열기 확인 · " + splitSummary + " · 영역 " + count + " · 두께 " + shape.f.h.ToString("0.###") + " mm " + detail);
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception e)
            {
                ++failures;
                if (firstProblem == "") firstProblem = label + " · " + e.Message;
                MarkStage(report,master,file,"검증 실패","",work,e.Message);
                log("분할 검증 실패 · " + label + " · " + e.Message);
            }
            finally { s = saved; }
        }
        Cancelled();
        if (Job.Version(source) != version) throw new IOException("처리 중 입력 PRT 변경");
        string summary = "검증 완료 " + good.Count + "개 · 영역 " + zones + " · 부속품 제외 " + excluded +
            "개 · 실패 " + failures + "개 · 검토 " + warnings + "개";
        if (cadOnly > 0) summary += " · CAD 저장 후 FEM 제외 "+cadOnly+"개";
        if (failures + warnings + cadOnly > 0) result.status = "partial";
        if (firstProblem != "") summary += "\n" + firstProblem;
        if (firstCadOnly != "") summary += "\n" + firstCadOnly;
        note = summary + "\n" + note + "\n" + report;
        if (!assembly && failures==0 && targets.Length==1) job.SingleResult=targets[0];
        if (good.Count==0 && cadOnly>0)
        {
            result.status = "cad_partial";
            note = "CAD 저장 · 분할 검토 필요 · FEM 대상 없음 · "+parent+"\n"+note;
            return "";
        }
        if (good.Count == 0 && failures == 0 && excluded == targets.Length)
        {
            result.status = "cad_only";
            note = "PRT 이상화 완료 · 패널 분할 및 FEM 대상 없음 · " + parent + "\n" + note;
            return "";
        }
        if (good.Count == 0) throw new InvalidDataException("검증된 패널이 없습니다. " + note);
        if (assembly && good.Count == 1) job.OriginalFolder = Path.GetDirectoryName(owners[good[0]]);
        OnProgress37(100,summary);
        return good.Count == 1 ? good[0] : parent;
    }
}
}
