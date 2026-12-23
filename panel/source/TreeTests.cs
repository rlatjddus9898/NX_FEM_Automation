using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace PanelCore
{
static class TreeTests
{
    internal static void TestGestures(Action<string> log)
    {
        // Exercise proportional metrics without requiring a Windows GUI.
        Func<string,int> extent = text => text.Sum(c => c == ' ' ? 3 :
            Char.IsLowSurrogate(c) || c == '\u0301' ? 0 : c > 127 ? 12 : 7);
        const string title = "SIDE_CLOSURE PANEL_2.PRT";
        const string detail = "  [우측_보조판_03]  ·  검증 완료 · 8영역";
        var compact = TreeCaption37.Wrap(title,detail,500,extent);
        Tests.Assert(compact.Length == 1 && compact[0] == title + detail, "한 줄 항목 유지");
        var regular = TreeCaption37.Wrap(title,detail,246,extent);
        Tests.Assert(regular.Length >= 2 && regular[0] == title && String.Concat(regular) == title+detail,
                     "부품명과 인스턴스·상태 자동 줄바꿈");
        string longName = "A&B_" + new String('판',51) + "e\u0301\U0001F527.PRT";
        foreach (int width in new[] { 112, 174, 260 })
        {
            var lines = TreeCaption37.Wrap(longName,detail,width,extent);
            Tests.Assert(String.Concat(lines) == longName+detail && lines.All(line => line.Length > 0 &&
                         !Char.IsLowSurrogate(line[0]) && line[0] != '\u0301' && extent(line) <= width),
                         "긴 한글·조합 문자·기호·연속 문자열 보존");
            var fitted = TreeCaption37.Fit(longName,detail,width,extent);
            Tests.Assert(fitted.Length <= 4 && String.Concat(fitted) == longName+detail,
                         "과도한 높이 방지·가로 스크롤 시 전체 내용 보존");
        }
        log("PASS  트리 부품명 · 한글·긴 파일명 / 인스턴스·처리 상태 / 다단 들여쓰기 폭");
        var range = new TreeSelection37<string>();
        string[] visible = { "root", "a", "b", "c", "d", "e", "f", "root2" };
        var checks = new HashSet<string>();
        const int ctrl = 1, shift = 2, box = 4;
        Action<string,int,string> click = (target, flags, expected) =>
        {
            checks = range.Click(visible, checks, target,
                (flags & ctrl) != 0, (flags & shift) != 0, (flags & box) != 0);
            Tests.Assert(checks.SetEquals(expected.Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries)),
                "다중 선택 " + target + " / " + flags + " / " + expected);
        };
        click("b",ctrl,"b");              // no implicit root from an automatic preview
        click("b",ctrl,"");
        click("a",0,"");                 // focus-only fallback
        click("c",ctrl,"a c");
        click("f",ctrl|shift,"a c d e f");
        click("d",shift,"c d");           // shrink from the same anchor
        click("a",shift,"a b c");         // reversed range
        click("b",ctrl,"a c");
        click("d",box,"a c d");
        click("c",box,"a d");
        click("b",0,"");
        click("f",box,"f");              // checking a box does not add the previewed item
        visible = new[] { "root", "a", "c", "root2" };
        click("a",shift,"a");             // anchor disappeared after a collapse
        click("root2",shift,"a c root2"); // ignore collapsed b/d/e/f
        range.Reset();
        checks.Clear();
        click("root2",ctrl,"root2");
        click("c",ctrl,"c root2");
        click("a",0,"");
        range.Reset();
        range.BeginKeyRange(visible,"c");
        click("root",shift,"root a c");
        range.BeginKeyRange(visible,"root");
        click("a",shift,"a c");
        log("PASS  트리 다중 선택 · Ctrl 토글 / Shift 정방향·역방향·축소 / Ctrl+Shift 추가 / 체크·접힌 범위·초기화");
    }
    static void TestScpTree(string dir, Action<string> log)
    {
        string src = Path.Combine(dir,"SCP_ASSY.PRT");
        string summary = Path.Combine(dir,"summary.csv");
        string index = Path.Combine(dir,"review.nxcmp");
        string stage = Path.Combine(dir,"panel-stage.csv");
        var names = new[] { "SP2_CON_BRACKTE_B", "SCP1_CON BRACKET", "SP2_CON_BKTA",
                            "SIDE_CLOSED PANEL_2", "SIDE_CLOSUREPANEL" };
        var inventory = names.Concat(new[] { "WASHER", "Hex-BOLT", "M2", "INSERT_M6" }).ToArray();
        var rows = new List<string> { "1,,0,,,,,," + src + ",하위 부품만 처리,,,,,,," };
        var review = new List<string> { "NXCM1\t1" };
        var stages = new List<string>();
        var visible = new HashSet<string>();
        for (int i=0; i<inventory.Length; ++i)
        {
            string name = inventory[i], file = name + ".PRT";
            string input = Path.Combine(dir,file), output = Path.Combine(dir,name+"_i.prt");
            bool excluded = i==0 || i==2 || i==5;
            rows.Add((i+2)+",1,1,SCP_ASSY,"+name+",occ_"+i+","+file+",일반,"+input+","+
                     (excluded ? "제외" : "완료")+",,0,0,0,"+(excluded ? "" : output)+",,");
            review.Add((i+1)+"\t"+(excluded ? "excluded" : "preview")+"\t0\t0\t0\t0\t"+file+"\t\t"+input);
            if (!excluded)
                stages.Add(input+","+output+","+(i==4 ? "검증 완료,8" : "제외,")+",dir,");
        }
        File.WriteAllLines(summary,rows,Encoding.UTF8);
        File.WriteAllLines(index,review,Encoding.UTF8);
        File.WriteAllLines(stage,stages,Encoding.UTF8);
        var cached = new Job { Source=src, Comparison=index, Review=summary };
        Tests.Assert(cached.NeedsScan37(),"0.18 조립품을 다시 입력하면 하위 목록 재조회");
        cached.InventoryRevision=Job.CurrentInventory;
        cached.LastPreview = Path.Combine(dir,"refreshed.nxcmp");
        File.Copy(index,cached.LastPreview);
        cached.PreviewReport=summary;
        Tests.Assert(!cached.NeedsScan37() && cached.PreferredReview37()==cached.LastPreview &&
            cached.Comparison==index && cached.Review==summary,"갱신한 트리 우선 및 기존 결과 보존");
        cached.Direct=true;
        Tests.Assert(!cached.NeedsScan37() && cached.PreferredReview37()==index,"직접 I_PRT 입력은 제외");
        var tree = PartTree37.Read(src,summary,index);
        var flat = PartTree37.Read(src,"",index);
        PartTree37.ReadStage(stage,tree.Children.ToDictionary(t=>t.Source));
        Tests.Assert(tree.Children[1].Label=="분할 제외" && tree.Children[3].Stage=="제외" &&
                     tree.Children[4].Stage=="검증 완료 · 8영역","실행 상태와 트리 표시 분리");
        foreach (var root in new[] { tree, flat })
            Tests.Assert(root.Children.Count==inventory.Length &&
                PartTree37.VisibleChildren(root,"",visible).Select(t=>t.Value.Name)
                    .SequenceEqual(names.Select(name=>name+".PRT")),
                "SCP_ASSY의 하위 PRT 5개 표시 · 조립품 처리 내역 및 이전 미리보기");
        var others = new PartRow37();
        var keep = new[] { "SYSTEM2", "M20A", "M2.5A", "INSERTION", "BOLT_HOLE", "PANEL_M2",
                           "BKT_M2", "인서트_브래킷", "HEAT_PIPE", "RIB", "washer_plate" };
        foreach (string name in keep.Concat(new[] { "M2X10", "M2.5x6", "M3×10", "CSK_SCREW",
                      "shcs", "HSCS", "평와셔", "와샤", "육각볼트", "너트", "인서트", "NUT", "insertA" }))
            others.Children.Add(new PartRow37 { Id=others.Children.Count+1, Status="제외",
                                                Source=@"D:\WASHER\INSERT\"+name+".prt", Instance="M2" });
        Tests.Assert(PartTree37.VisibleChildren(others,"",visible).Select(t=>t.Value.Name)
                     .SequenceEqual(keep.Select(name=>name+".prt")), "체결품 이름 경계·경로·구조물 구분");
        log("PASS  SCP_ASSY.PRT · 하위 5개 표시 / 분할 제외 상태 보존 / 체결품만 숨김 / 미리보기 및 결과");
    }
    static void TestCatalogLabels(string dir, Action<string> log)
    {
        var src = Path.Combine(dir,"input.prt");
        var panel = Path.Combine(dir,"SIDE_CLOSURE PANEL.PRT");
        var bracket = Path.Combine(dir,"SP2_CON_BRACKTE_B.PRT");
        var summary = Path.Combine(dir,"summary.csv");
        var index = Path.Combine(dir,"flat.nxcmp");
        File.WriteAllLines(summary, new[]{
            "1,,0,,,,,,"+src+",하위 부품만 처리,,,,,,,",
            "2,1,1,top,p,SIDE_CLOSURE PANEL,p.prt,일반,"+panel+",미리보기,,,,,,,미리보기 후보 3개",
            "3,2,2,p,INSERT,,INSERT.PRT,일반,,제외,,,,,,,",
            "4,2,2,p,,WASHER_8,,일반,,참조 안됨,,,,,,,",
            "5,2,2,p,M3,,M3.PRT,일반,,참조안됨,,,,,,,",
            "6,2,2,p,spare,,spare.PRT,일반,,하위 파일 없음 · 건너뜀,,,,,,,",
            "7,2,2,p,id,M3x12,id.PRT,일반,,제외,,,,,,,",
            "8,2,2,p,part,,code.PRT,일반,,제외,,,,,,,파일명 제외어 일치 · code",
            "9,2,2,p,b,B1,bracket.PRT,억제,"+bracket+",미리보기,,,,,,,",
            "10,2,2,p,part,,broken.PRT,일반,broken.PRT,실패,,,,,,,파일 손상"
        }, Encoding.UTF8);
        var tree = PartTree37.Read(src,summary,"");
        var side = tree.Children.Single();
        var visible = PartTree37.VisibleChildren(side,side.Key(""),new HashSet<string>()).ToArray();
        Tests.Assert(side.Label=="" && side.Detail=="" && side.DisplayNote=="" &&
                     side.Status=="미리보기" && side.Children.Count==8,
                     "정상 입력은 부품명만 표시하고 원본 상태와 누락 참조는 CSV에서 유지");
        Tests.Assert(visible.Length==2 && visible[0].Value.Name==Path.GetFileName(bracket) &&
            visible[0].Value.Detail=="  [B1]  ·  억제" && visible[1].Value.Label=="실패",
            "체결품·누락 항목 숨김 및 인스턴스·억제·실패 보존");
        File.WriteAllLines(index, new[]{ "NXCM1\t1",
            "1\tpreview\t0\t0\t0\t0\tpanel.prt\t\t"+panel,
            "2\tmissing\t0\t0\t0\t0\tdummy.PRT\t\tdummy.PRT",
            "3\tabsent\t0\t0\t0\t0\tspare.PRT\t\t",
            "4\texcluded\t0\t0\t0\t0\tINSERT.PRT\t\tINSERT.PRT",
            "END\tpreview" },Encoding.UTF8);
        var flat=PartTree37.Read(src,"",index);
        var row=PartTree37.VisibleChildren(flat,"",new HashSet<string>()).Single().Value;
        Tests.Assert(flat.Children.Count==4 && row.Source==panel && row.Detail=="",
                     "단독 비교 자료에서도 입력 상태·참조 누락·불필요한 구분 기호 숨김");
        log("PASS  입력 표시 · 상태 문구와 누락 항목 숨김 / 체결품 별칭 / 실제 실패 유지 / 이전 비교 자료");
    }
    internal static void Run(Action<string> log)
    {
        string dir = Flow.Fresh(Path.GetTempPath(), "PanelLabTreeTest");
        string old = DataStore.PathName;
        try
        {
            DataStore.PathName = Path.Combine(dir, "state.xml");
            foreach (var value in new[]{0.0,2.0,4.0,5.0,7.0,10.0,12.0})
            {
                var oldSettings=new DataStore { PanelRevision=24 };
                oldSettings.Config.AssyStep=value;
                oldSettings.Save();
                var updated=DataStore.Load();
                Tests.Assert(updated.Config.AssyStep==10,"이전 단차 설정 갱신");
                updated.Config.AssyStep=0;
                updated.Save();
                Tests.Assert(DataStore.Load().Config.AssyStep==0,"0.29에서 직접 끈 단차 한도 유지");
            }
            var previous=new DataStore { PanelRevision=28 };
            previous.Config.AssyStep=4;
            previous.Config.AutoFem=true;
            previous.Save();
            var restored=DataStore.Load();
            Tests.Assert(restored.PanelRevision==41 && restored.Config.AssyStep==10 && restored.Config.AutoFem,
                         "0.28 단차 한도 10 mm로 갱신 및 FEM 생성 설정 유지");
            log("PASS  단차 설정 · 0.29 최초 10 mm 갱신 및 이후 사용자 설정 유지");
            var summary = Path.Combine(dir, "summary.csv");
            var master = Path.Combine(dir, "top.prt");
            var part = Path.Combine(dir, "part.prt");
            var ideal = Path.Combine(dir, "part_i.prt");
            foreach (string f in new[] { master, part, ideal }) File.WriteAllText(f, "test");
            File.WriteAllText(summary,
                "번호,상위 번호,기타\r\n" +
                "3,1,1,top,sub,copy,sub.prt,일반,sub.prt,중복,2,,,,,,\r\n" +
                "4,2,2,sub,p,\"A, B\",part.prt,일반," + part + ",완료,,0,0,0," + ideal + ",log.csv,\"A, \"\"B\"\"\"\r\n" +
                "1,,0,,,,,," + master + ",하위 부품만 처리,,,,,,,\r\n" +
                "2,1,1,top,sub,first,sub.prt,일반,sub.prt,하위 부품만 처리,,,,,,,\r\n" +
                "5,1,1,top,washer,,washer.prt,억제,,제외,,,,,,,\r\n" +
                "6,2,2,sub,missing,,miss.prt,일반,,참조 미해결,,,,,,,\r\n" +
                "7,2,2,sub,cycle,,top.prt,일반," + master + ",순환 참조,1,,,,,,\r\n",
                new UTF8Encoding(true));
            var root = PartTree37.Read(master, summary, "");
            Tests.Assert(root.Children.Count == 3 && root.Children[0].Children.Count == 3, "트리 깊이");
            var sub = root.Children[0];
            var copy = root.Children[1];
            var item = sub.Children[0];
            Tests.Assert(copy.Prototype == sub && copy.Key("") != sub.Key("") &&
                         item.Key(copy.Key("")) != item.Key(sub.Key("")), "중복 인스턴스 구분");
            Tests.Assert(item.Output == ideal && item.Instance == "A, B" && item.Note == "A, \"B\"" &&
                         item.Report == "log.csv", "CSV 따옴표와 부품별 결과");
            Tests.Assert(sub.Children[1].Name == "miss.prt" && sub.Children[2].Original == root &&
                         root.Children[2].Status == "제외 · 억제", "미해결·순환·억제");
            var none = new HashSet<string>();
            var listed = PartTree37.VisibleChildren(root,"",none).ToArray();
            Tests.Assert(listed.Length == 2 && listed[0].Value == sub && listed[1].Value == copy &&
                         root.Children.Count == 3, "제외·억제 와셔는 입력 목록과 표시 개수에서만 제외");
            var insert = new PartRow37 { Id = 8, Parent = 2, File = "INSERT_M6.prt", Status = "제외" };
            sub.Children.Add(insert);
            insert.Children.Add(new PartRow37 { Id = 9, Parent = 8, File = "M2x8.prt", Status = "제외" });
            Tests.Assert(PartTree37.VisibleChildren(sub,listed[0].Key,none).Count() == 2 &&
                         PartTree37.VisibleChildren(copy,listed[1].Key,none).Count() == 2 &&
                         !PartTree37.VisibleChildren(sub,listed[0].Key,none).Any(v=>v.Value.Name=="miss.prt") &&
                         sub.Children.Any(i=>i.Name=="miss.prt"),
                         "중첩·중복 조립품에서 누락과 인서트 숨김 및 원래 정보 유지");
            var hardwareOnly = new PartRow37 { Id = 10, File = "sub2.prt" };
            hardwareOnly.Children.Add(insert);
            Tests.Assert(!PartTree37.VisibleChildren(hardwareOnly,"",none).Any(), "제외 부품만 있는 트리의 빈 확장 방지");
            var stage = Path.Combine(dir, "panel-stage.csv");
            File.WriteAllText(stage, "\"" + part + "\",\"" + ideal + "\",\"검토 필요\",\"8\",\"dir\",\"A, B\"\r\n" +
                "\"" + part + "\",\"other.prt\",\"제외\",\"\",\"dir\",\"\"\r\n", new UTF8Encoding(true));
            PartTree37.ReadStage(stage, new Dictionary<string,PartRow37>{ {part, item} });
            Tests.Assert(item.Stage == "검토 필요 · 8영역" && item.StageNote == "A, B", "분할 검증 상태 연결");
            var holder = new PartRow37 { Id = 11, File = "holder.prt", Stage = "제외" };
            var nested = new PartRow37 { Id = 12, File = "panel.prt", Stage = "검증 완료" };
            holder.Children.Add(nested);
            hardwareOnly.Children.Add(holder);
            hardwareOnly.Children.Add(new PartRow37 { Id = 13, Original = holder, Status = "중복" });
            var independent = PartTree37.VisibleChildren(hardwareOnly,"",none).ToArray();
            Tests.Assert(independent.Length == 2 && independent.All(t=>t.Value.Prototype==holder) &&
                         independent.All(t=>PartTree37.VisibleChildren(t.Value,t.Key,none).Single().Value==nested) &&
                         independent[0].Key != independent[1].Key &&
                         PartTree37.VisibleChildren(hardwareOnly,"",new HashSet<string>{independent[0].Key}).Count()==1,
                         "분할 제외된 상위 부품과 하위 패널의 계층 및 개별 숨김 유지");
            insert.Children.Add(new PartRow37 { Id=14, File="BKT.prt", Status="제외" });
            var promoted = PartTree37.VisibleChildren(hardwareOnly,"",none).First();
            Tests.Assert(promoted.Value.Name=="BKT.prt" && promoted.Key==promoted.Value.Key(insert.Key("")) &&
                         PartTree37.VisibleChildren(hardwareOnly,"",new HashSet<string>{promoted.Key}).Count()==2,
                         "체결품 하위의 비체결품 유지 및 원래 인스턴스 키로 숨김");
            var index = Path.Combine(dir, "review.nxcmp");
            File.WriteAllText(index, "NXCM1\t0\n1\tok\t0\t0\t0\t0\tpart.prt\t\tsub/part.prt\n" +
                              "2\tok\t0\t0\t0\t0\tpart.prt\t\t" + part + "\n" +
                              "3\texcluded\t0\t0\t0\t0\tINSERT.prt\t\tINSERT.prt\nEND\tok\n");
            var book = new Index37(index);
            book.Refresh();
            var flat = PartTree37.Read(master, "", index);
            Tests.Assert(item.Find(book.Parts) == 1 && flat.Children.Count == 3 &&
                         PartTree37.VisibleChildren(flat,"",none).Count() == 2 && book.Parts.Count == 3,
                         "동명 파일 구분 및 이전 비교 자료");
            log("PASS  제외 부품 숨김 · 와셔 / 인서트 / 중복 / 누락 숨김 / 하위 패널 / 이전 비교 자료 / 원본 목록 보존");
            var a = Job.New(master, false);
            var b = Job.New(part, false);
            a.Attach(ideal);
            Tests.Assert(root.ComparisonOutput(a) == "" && sub.ComparisonOutput(a) == "" &&
                         item.ComparisonOutput(a) == ideal && PartTree37.Read(master,"","").ComparisonOutput(a) == ideal,
                         "단일 성공 부품의 경계를 상위 조립품에 겹쳐 표시하지 않음");
            var data = new DataStore { Jobs = new List<Job>{ a, b } };
            var hiding = new Dictionary<Job, HashSet<string>> { { a, new HashSet<string>{ item.Key(sub.Key("")) } } };
            PartTree37.Apply(data, new HashSet<Job>{b}, hiding);
            var loaded = DataStore.Load();
            Tests.Assert(loaded.Jobs.Count == 1 && PartTree37.Hidden(loaded.Jobs[0]).Contains(item.Key(sub.Key(""))),
                         "선택 삭제와 숨김 저장");
            hiding[a].Clear();
            PartTree37.Apply(data, new HashSet<Job>(), hiding);
            Tests.Assert(PartTree37.Hidden(DataStore.Load().Jobs[0]).Count == 0, "숨김 복원");
            PartTree37.Apply(data, new HashSet<Job>(data.Jobs), hiding);
            Tests.Assert(DataStore.Load().Jobs.Count == 0 && File.Exists(master) && File.Exists(part) && File.Exists(ideal),
                         "전체 삭제 후 파일 보존");
            log("PASS  입력 트리 · 다단 조립품 / 중복 / 누락 / 제외 / 부품별 출력 / 선택·전체 목록 삭제 / 숨김 복원");
            TestScpTree(dir,log);
            TestCatalogLabels(dir,log);
            TestGestures(log);
        }
        finally
        {
            DataStore.PathName = old;
            Directory.Delete(dir, true);
        }
    }
}
}
