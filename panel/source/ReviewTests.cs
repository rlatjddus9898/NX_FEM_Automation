using System;
using System.IO;
using System.Runtime.Serialization.Json;
using System.Text;

namespace PanelCore
{
public partial class Flow
{
    static void TestReview37(string root, Action<string> log)
    {
        foreach (string act in new[] { "ideal", "stock", "split", "read", "derive", "fem", "verify" })
        {
            string entry=InstallJournal(root,act), cs=File.ReadAllText(entry);
            Tests.Assert(entry.EndsWith(".cs") && !cs.Contains("CompileAssemblyFromSource") &&
                         !File.Exists(Path.Combine(root,"panel_"+act+"_nx.cs")),"단일 NX 저널 실행");
            bool femAction = act=="fem" || act=="verify";
            Tests.Assert(cs.StartsWith("#define PANEL_FEM") == femAction &&
                cs.StartsWith("#define PANEL_FEM\r\n#define PANEL_SWEEP\r\n") == femAction &&
                cs.Contains("#if PANEL_FEM") && cs.Contains("InnerWall Face") && !cs.Contains("__ACTION__"),
                "NX 형상 및 FEM 저널 분리");
        }
        var script = InstallJournal(root, "assy");
        string installed = File.ReadAllText(script);
        Tests.Assert(installed.Contains("class PanelPolicy(") && installed.Contains("class Runner(_stock_runner)") &&
            installed.Contains("def outer_step_groups(") && installed.Contains("class PartBatch(_assy_part_batch)") &&
            !installed.Contains("or not max(d, r, depth,step_mm)") &&
            installed.LastIndexOf("class Runner(_stock_runner)", StringComparison.Ordinal) <
            installed.LastIndexOf("if __name__ == '__main__':",StringComparison.Ordinal), "패널 저널 확인");
        var settings = Settings.Parse("ReferenceFolder=" + Path.Combine(root, "old") + "\r\n");
        settings.KeepFaces = "KEEP_PORT,F180FA";
        settings.RemoveFaces = "BOLT20";
        var parent = Path.Combine(root, "원본 폴더");
        var request = new Request37(settings, Path.Combine(parent, "panel.prt"), root, false, true);
        var json = new DataContractJsonSerializer(typeof(Request37));
        using (var buffer = new MemoryStream())
        {
            json.WriteObject(buffer, request);
            buffer.Position = 0;
            var r = (Request37)json.ReadObject(buffer);
            Tests.Assert(r.promote && r.preview && r.hole_mm == 25 && r.engraving_mm == .6 &&
                             r.hole_mode == "Closed" && r.step_mm == 10 && r.keep_faces == settings.KeepFaces && r.remove_faces == settings.RemoveFaces && r.output_dir == root && r.reference_dir == Path.GetFullPath(parent) &&
                             r.exclude_text.Contains("인서트"),
                         "원본 저널 작업 설정");
        }
        var legacySolver=Settings.Parse("Solver=NX NASTRAN\r\nAnalysis=Structural");
        Tests.Assert(!installed.Contains("NX NASTRAN") && !installed.Contains("'Structural'") &&
            installed.Split(new[]{"'NX SPACE SYSTEMS THERMAL','Thermal'"},StringSplitOptions.None).Length==4 &&
            legacySolver.Solver==Flow.SweepSolver && legacySolver.Analysis=="Thermal",
            "임시 FEM 3경로와 이전 설정은 Space Systems Thermal 고정");
        Tests.Assert(installed.Contains("if self.d>0 or self.step_mm:") &&
                     installed.Contains("def planar_step_faces(") && installed.Contains("단차 평면 검사") &&
                     installed.Contains("단차 교체 시도") && installed.Contains("홀·블렌드 정리 후 단차면 재검사"),"최종 홀·블렌드 처리 뒤 단차 교체 호출");
        Tests.Assert(installed.Contains("step_mm = 10.0") && !installed.Contains("step_mm = 2.0") &&
                     installed.Contains("개구부 평면 정렬 결과") && installed.Contains("연장 평면 수직거리") &&
                     !installed.Contains("_subtract_web(") && !installed.Contains("_check_web_join("),
                     "배포 저널 단차 10 mm · 내벽 정렬과 개구부 분리 유지 검증");
        var zero = Settings.Parse("AssyHole=0\r\nAssyBlend=0\r\nAssyStep=0\r\nAssyText=0\r\nCutHoles=False\r\nCutOutline=False\r\n");
        Tests.Assert(zero.AllFaces && zero.ForIdealization().ForMesh().Serialize().Contains("AllFaces=True") &&
                     !Settings.Parse("AllFaces=False").AllFaces, "기존 설정에서 전체 면 도구 기본값");
        var fine = new Settings { Size=.05, MinSize=1 };
        fine.CheckCad();
        Tests.Refuse(()=>fine.CheckGeometry(Fixtures.Make(1),true));
        log("PASS  모든 기존 면과 전체 Solid · 이전 옵션 호환 및 FEM 크기 검사 분리");
        var blendOnly = new Request37(zero,request.input,root,false,false);
        using (var buffer = new MemoryStream())
        {
            json.WriteObject(buffer,blendOnly);
            Tests.Assert(!zero.Serialize().Contains("AssyBlend") &&
                         !Encoding.UTF8.GetString(buffer.ToArray()).Contains("blend_mm") &&
                         !installed.Contains("블렌드 최대 반경") && installed.Contains("블렌드 반경 제한 없음"),
                         "이전 블렌드 상한 폐기 및 블렌드 단독 실행");
        }
        log("PASS  블렌드 반경 제한 없음 · 이전 0 설정 무시 / 상한 미전송 / 단독 실행");
        foreach (HoleSelection mode in Enum.GetValues(typeof(HoleSelection)))
        {
            var copy = settings.Copy();
            copy.HoleMode = mode;
            var roundTrip = Settings.Parse(copy.Serialize(true));
            foreach (bool preview in new[] { true, false })
            {
                var item = new Request37(roundTrip, request.input, root, false, preview);
                Tests.Assert(item.hole_mode == mode.ToString() && item.preview == preview &&
                             Settings.HoleScopeLabel(mode).Length > 0, "홀 범위 저장과 미리보기·실행 전달");
            }
        }
        log("PASS  홀 메우기 범위 · 이전 설정 기본값 / 네 모드 / 미리보기·실행 전달");
        var other = Path.Combine(root, "다른 폴더");
        var run = new Request37(settings, Path.Combine(other, "panel.prt"), root, false, false);
        var direct = new Request37(settings, Path.Combine(parent, "sub", "..", "panel_i.prt"), other, true, false);
        Tests.Assert(run.reference_dir == Path.GetFullPath(other) && direct.reference_dir == Path.GetFullPath(parent) &&
                     request.reference_dir == direct.reference_dir && !direct.promote && direct.output_dir == other,
                     "입력별 참조 폴더 자동 지정");
        log("PASS  참조 폴더 · 원본 미리보기 / 다른 폴더의 동명 PRT / 직접 선택한 I_PRT");
        string file = Index37.Example(root);
        var lines = File.ReadAllLines(file, Encoding.UTF8);
        string live = Path.Combine(Path.GetDirectoryName(file), "test.nxcmp");
        var utf = new UTF8Encoding(false);
        File.WriteAllText(live, lines[0] + "\n" + lines[1], utf);
        var index = new Index37(live);
        Tests.Assert(!index.Refresh() && index.Parts.Count == 0, "미완성 행 제외");
        File.AppendAllText(live, "\n", utf);
        Tests.Assert(index.Refresh() && index.Parts.Count == 1, "원본 행");
        var a = new Scene37(index.Parts[0], index.Preview, null);
        Tests.Assert(a.Before != null && a.After == null && a.Marks.Length == 0, "원본만 표시");
        File.AppendAllText(live, lines[2] + "\n", utf);
        index.Refresh();
        var b = new Scene37(index.Parts[0], index.Preview, a);
        Tests.Assert(ReferenceEquals(b.Before, a.Before) && b.After == null && b.Marks.Length == 20 &&
                         b.Marks[0].State == 2,
                     "후보 위치");
        File.AppendAllText(live, lines[3] + "\n" + lines[4] + "\n", utf);
        index.Refresh();
        var c = new Scene37(index.Parts[0], index.Preview, b);
        Tests.Assert(index.Ended && index.Parts.Count == 1 && c.After != null && c.After.Length < c.Before.Length &&
                         c.Marks.Length == 20 && c.Marks[0].State == 1 && c.Item.Holes == 12 && c.Item.Blends == 8,
                     "전후 비교");
        Tests.Assert(new Scene37(c.Item, true, c).After == null, "미리보기 결과 억제");
        var cleanPreview = new Scene37(b.Item, true, a, loadMarks: false);
        var cleanResult = new Scene37(c.Item, false, cleanPreview, loadMarks: false);
        Tests.Assert(ReferenceEquals(cleanPreview.Before, a.Before) && cleanPreview.After == null &&
                     cleanPreview.Marks.Length == 0 && cleanResult.Marks.Length == 0 &&
                     cleanResult.After.Length == c.After.Length && cleanResult.Problem == "",
                     "위치 표시 없는 미리보기·결과 형상");
        log("PASS  비교 화면 · 원본과 결과 유지 / 위치 파일 로드 생략");
        File.WriteAllText(live, String.Join("\r\n", lines) + "\r\n", new UTF8Encoding(true));
        var windows = new Index37(live);
        Tests.Assert(windows.Refresh() && windows.Ended && windows.Parts.Count == 1, "Windows BOM 및 CRLF 목록");
        var win = new Scene37(windows.Parts[0], windows.Preview, null);
        Tests.Assert(win.Before != null && win.After != null && win.Marks.Length == 20 && win.Problem == "",
                     "Windows 비교 형상");
        log("PASS  NXCM1 · UTF-8 LF 및 BOM + CRLF · 원본과 결과 및 변경 위치 20개");
        File.WriteAllText(live,
                          "NXCM1\t0\n1\tunchanged\t0\t0\t0\t5\t원본\t변경 없음\tpart.prt\n" +
                              "2\tok\t0\t0\t0\t2\t두번째\t누락 시험\tother.prt\nEND\tok\n",
                          utf);
        index = new Index37(live);
        index.Refresh();
        var first = new Scene37(index.Parts[0], false, null);
        var second = new Scene37(index.Parts[1], false, first);
        Tests.Assert(first.Before != null && first.After == first.Before && second.After == null &&
                         second.Problem != "",
                     "다중 부품 및 비교 자료 누락");
        log("PASS  비교 · 원본 저널 SHA-256 / JSON / 원본 / 후보 20개 / 결과 / 미리보기 / 다중 부품");
    }
}
}
