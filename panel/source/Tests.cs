using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
namespace PanelCore
{
public class Tests
{
    // Only synthetic inputs and a private test folder are used here.
    // The Windows shell is never invoked by the self-test.
    public static void Removal(string folder, Action<string> log)
    {
        var db = new DataStore();
        var errors = new List<string>();
        var files = new List<Job>();
        for (int i = 0; i < 4; i++)
        {
            string path = Path.Combine(folder, "remove_" + i + ".prt");
            File.WriteAllText(path, "TEST INPUT " + i);
            files.Add(Job.New(path, true));
        }
        db.Jobs.AddRange(files);
        files[2].Approve(db.Config);
        DataStore.PathName = Path.Combine(folder, "selection.xml");
        db.Save();
        var pair = files.Take(2).ToList();
        Assert(JobRemoval.Apply(db, pair, null, errors) == 2 && pair.All(j => File.Exists(j.Source)) &&
               DataStore.Load().Jobs.Count == 2 && DataStore.Load().Jobs[0].Approved, "목록 삭제 및 원본 유지");
        var refJob = Job.New(files[2].Source, false);
        db.Jobs.Add(refJob);
        var one = new List<Job> { files[2] };
        int calls = 0;
        Action<string> simulate = path => { calls++; File.Move(path, path + ".moved"); };
        Assert(JobRemoval.Apply(db, one, simulate, errors) == 0 && calls == 0 && errors.Count == 1,
               "숨겨진 참조 보호");
        db.Jobs.Remove(refJob);
        errors.Clear();
        Assert(JobRemoval.Apply(db, one, path => { throw new OperationCanceledException(); }, errors) == 0 &&
               db.Jobs[0].Approved && File.Exists(files[2].Source), "취소 복구");
        errors.Clear();
        int removed = JobRemoval.Apply(db, files.Skip(2).ToList(), path => {
            if (path == files[2].Source) throw new IOException("simulated lock");
            simulate(path);
        }, errors);
        var again = DataStore.Load();
        Assert(removed == 1 && calls == 1 && errors.Count == 1 && again.Jobs.Count == 1 &&
               again.Jobs[0].Approved && File.Exists(files[2].Source) && File.Exists(files[3].Source + ".moved"),
               "실패 대상 이력 보존");
        db.Jobs.Add(refJob);
        errors.Clear();
        Assert(JobRemoval.Apply(db, db.Jobs.ToList(), simulate, errors) == 2 && calls == 2 &&
               errors.Count == 0 && DataStore.Load().Jobs.Count == 0, "중복 등록 파일 1회 이동");
        File.Move(files[2].Source + ".moved", files[2].Source);
        File.Move(files[3].Source + ".moved", files[3].Source);
        foreach (Job job in files)
            File.Delete(job.Source);
        log("PASS  삭제 · 목록만 삭제 / 공유 참조 보호 / 취소 / 부분 실패 / 중복 처리 · 파일 이동 모의 시험");
    }
    public static void Assert(bool condition, string m)
    {
        if (!condition)
            throw new Exception("검증 실패 " + m);
    }
    public static void Refuse(Action a)
    {
        bool blocked = false;
        try
        {
            a();
        }
        catch
        {
            blocked = true;
        }
        Assert(blocked, "차단 필요");
    }
    public static void Run(string dir, Action<string> show)
    {
        Directory.CreateDirectory(dir);
        var rep = new StringBuilder("Panel Lab  /  독립 수치 시험  ·  Siemens NX 실행과 별도\r\n");
        Action<string> line = t =>
        {
            rep.AppendLine(t);
            show(t);
            File.WriteAllText(Path.Combine(dir, "test.txt"), rep.ToString(), Encoding.UTF8);
        };
        for (int i = 1; i <= 10; i++)
        {
            var d = Fixtures.Make(i);
            var s = Settings.Sample();
            string path = Path.Combine(dir, "TC" + i.ToString("00"));
            Directory.CreateDirectory(path);
            Frame f = Axis.Detect(Fixtures.Faces(d));
            Assert(Math.Abs(f.h - 30) < .0001 && f.z.Dot(d.f.z) > .99999, "기준면");
            double area = d.Area;
            var trace = new List<string>();
            List<Cut> cuts = Cut.Plan(d.zones[0], 20, true, true, "", trace.Add);
            if (i == 1)
            {
                Assert(Math.Abs(area - 480000) < 1e-7, "사각면적");
                var z = s.Copy();
                z.Up = 0;
                Refuse(() => z.Check(d));
                z = s.Copy();
                z.Angle = "";
                Refuse(() => z.Check(d));
            }
            if (i == 1)
            {
                var bad = s.Copy();
                bad.Core = 30;
                Refuse(() => bad.Check(d));
                bad = s.Copy();
                bad.Rc = .001;
                Refuse(() => bad.Check(d));
                var outer = s.Copy();
                outer.Surface = Reference.Outer;
                var different = Net.Build(d, outer, trace.Add);
                Assert(!different.Common && Math.Abs(different.Position(different.Skin(0, true)).z - 30) < .00001,
                       "외측 기준면");
                var broken = s.Copy();
                broken.HexAR = 1.01;
                Refuse(() => Net.Build(d, broken, trace.Add));
                var tri = Fixtures.Make(1);
                tri.zones[0][0] = new Ring { new P(0, 0), new P(600, 0), new P(300, 520) };
                var triangle = Net.Build(tri, s, trace.Add);
                Assert(Math.Abs(triangle.area - 156000) < .001, "삼각 패널");
            }
            if (i == 2)
                Assert(Math.Abs(area - 420000) < 1e-7, "사다리꼴");
            if (i == 3 || i == 4)
            {
                Assert(cuts.Count == 4, "4개 절단면");
                if (i == 4)
                    Assert(cuts.All(c => Math.Abs(c.d.x * c.d.y) > .1), "회전");
                Fixtures.Blocks(d, cuts);
                Assert(d.zones.Count == 8 && Math.Abs(d.Area - area) < .0001, "분할 면적");
            }
            if (i == 5)
                Assert(d.zones[0].Count == 4 && cuts.Count < 12 && trace.Count > 0, "다중 개구부 필터");
            if (i == 6)
                Assert(cuts.Count > 0 && area < 480000, "노치");
            if (i == 7)
            {
                Assert(Rules.Step("ASSEMBLY_STEP", false, false, 4, 5) && !Rules.Step("HEAT_PIPE", true, false, 3, 5) &&
                           !Rules.Step("", false, false, 4, 5) && !Rules.Step("ASSEMBLY_STEP", true, false, 6, 5),
                       "단차 분류");
                Assert(Rules.Bolt("BOLT", false, false, 12, 25, true) &&
                           !Rules.Bolt("MOUNT", true, false, 12, 25, true) &&
                           !Rules.Bolt("BOLT", false, false, 12, 25, false),
                       "홀 보호");
            }
            if (i == 8)
                s.Angle = "31";
            if (i == 9)
            {
                Assert(
                    !Rules.PanelBody("Insert 21") &&
                        Rules.Layers(new[] { new[] { 29d, 30, area }, new[] { 1d, 29, area }, new[] { 0d, 1, area } },
                                     out d.upper, out d.lower),
                    "Body 분류");
                s.Up = s.Down = 0;
            }
            if (i == 10)
            {
                s.Perfect = false;
                s.Glue = .12;
                s.Kg = .24;
                s.Rc = .0001;
                s.Hc = 2500;
                s.Layers = 4;
                s.Surface = Reference.Mid;
                Assert(Math.Abs(s.Resistance() - .001) < 1e-12, "열저항 직렬");
            }
            File.WriteAllLines(Path.Combine(path, "cuts.txt"), cuts.Select(c => c.ToString()).Concat(trace.Where(text => text.StartsWith("SKIP"))));
            d.Write(Path.Combine(path, "boundary.txt"));
            d = Design.Read(Path.Combine(path, "boundary.txt"));
            Net n = Net.Build(d, s, trace.Add);
            Thermal t = new Thermal(n);
            t.Run(path);
            t.Export(path);
            var example = n.s.Copy();
            example.Folder = "";
            File.WriteAllText(Path.Combine(path, "settings.txt"), example.Serialize(), Encoding.UTF8);
            Assert(n.Common == (i != 10) && Math.Abs(area - n.area) < .001 && Math.Abs(n.nodalArea.Sum() - area) < .001,
                   "면적과 계면");
            if (i == 1)
                Assert(n.N == 1271 && n.quads.Count == 1200 && Math.Abs(t.mass - 3.264) < 1e-8 &&
                           Math.Abs(n.s.Core - 28) < 1e-8,
                       "기본 모델");
            if (i == 3 || i == 4)
                Assert(n.shared > 0, "Mesh Mating");
            if (i == 8)
                Assert(Math.Abs(t.x.Dot(d.f.z)) < 1e-9 &&
                           Math.Abs(t.x.Dot(d.f.x) - Math.Cos(31 * Math.PI / 180)) < 1e-9,
                       "리본 회전");
            if (i == 10)
                Assert(File.ReadLines(Path.Combine(path, "interfaces.csv")).Count() == 2 * n.N + 1 &&
                           Math.Abs(n.s.Core - 27.76) < 1e-8,
                       "접착층");
            line(String.Format("PASS  {0:00}   {1}   Q4 {2}  H8 {3}  J ≥ {4:F3}  열 잔차 {5:E2}", i, Fixtures.Names[i],
                               2 * n.quads.Count, n.L * n.quads.Count, n.minJac, t.err));
        }
        line("07은 단차·홀 선택 규칙, 09는 적층 및 부품 분류 시험입니다. 실제 NX 형상 편집과 파일 입출력은 포함하지 " +
             "않습니다.");
    }
}
}
