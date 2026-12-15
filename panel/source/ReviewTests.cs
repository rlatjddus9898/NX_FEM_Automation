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
        var script = InstallJournal(root, "assy");
        Tests.Assert(Job.Version(script).StartsWith(AssyHash, StringComparison.OrdinalIgnoreCase), "원본 저널 해시");
        var settings = Settings.Parse("ReferenceFolder=" + Path.Combine(root, "old") + "\r\n");
        var parent = Path.Combine(root, "원본 폴더");
        var request = new Request37(settings, Path.Combine(parent, "panel.prt"), root, false, true);
        var json = new DataContractJsonSerializer(typeof(Request37));
        using (var buffer = new MemoryStream())
        {
            json.WriteObject(buffer, request);
            buffer.Position = 0;
            var r = (Request37)json.ReadObject(buffer);
            Tests.Assert(r.promote && r.preview && r.hole_mm == 25 && r.blend_mm == 25 && r.engraving_mm == .6 &&
                             r.step_mm == 2 && r.output_dir == root && r.reference_dir == Path.GetFullPath(parent) &&
                             r.exclude_text.Contains("인서트"),
                         "원본 저널 작업 설정");
        }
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
