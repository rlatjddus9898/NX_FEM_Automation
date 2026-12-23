using System;
using System.IO;
using System.Linq;
using System.Runtime.Serialization.Json;
using Pick = PanelCore.IdealScope37.Pick;

namespace PanelCore
{
static class IdealScopeTests
{
    internal static void Run(string folder, Action<string> log)
    {
        string home = Flow.Fresh(folder, "scope");
        Func<string,string> part = name =>
        {
            string f = Path.Combine(home, name + ".PRT");
            Directory.CreateDirectory(Path.GetDirectoryName(f));
            File.WriteAllText(f,"example");
            return f;
        };
        var first = Job.New(part("SCP_ASSY"),false);
        var second = Job.New(part("other"),false);
        var direct = Job.New(part("already_i"),true);
        var jobs = new[]{ first, direct, second };
        var panel = new PartRow37 { Source = part("SIDE_CLOSED PANEL_2"), Id = 2 };
        var other = new PartRow37 { Source = part(Path.Combine("sub","SIDE_CLOSED PANEL_2")), Id = 3 };
        var copy = new PartRow37 { Source = panel.Source, Original = panel, Id = 4 };
        var top = new Pick(first,null);
        var focus = new Pick(first,panel);
        var checks = new[]{new Pick(second,null),new Pick(first,copy),focus,new Pick(first,other)};
        var one = IdealScope37.Plan(jobs,false,new Pick[0],focus).Single();
        Tests.Assert(one.Owner == first && one.Parts.SequenceEqual(new[]{panel.Source}),"체크 없이 현재 하위 PRT만");
        var many = IdealScope37.Plan(jobs,false,checks,top);
        Tests.Assert(many.Count == 2 && many[0].Owner == first && many[1].Owner == second &&
                     many[1].Parts == null && many[0].Parts.Length == 2 &&
                     many[0].Parts.Contains(panel.Source) && many[0].Parts.Contains(other.Source),
                     "다중 체크 우선 · 중복 인스턴스 한 번 · 다른 경로의 동명 PRT 구분");
        var all = IdealScope37.Plan(jobs,true,new[]{focus},focus);
        Tests.Assert(all.Count == 2 && all.All(x=>x.Parts == null && !x.Owner.Direct) &&
                     all[0].Owner == first && all[1].Owner == second,"전체는 체크 무시 · I_PRT 제외");
        Tests.Assert(IdealScope37.Plan(jobs,false,new[]{top,focus},focus).Single().Parts == null,
                     "상위 입력을 직접 체크하면 하위 중복 없음");
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new Pick[0],null));
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new Pick[0],new Pick(direct,null)));
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new[]{new Pick(first,new PartRow37())},top));
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new[]{new Pick(first,new PartRow37 { Source = first.Source })},top));
        var lower=new PartRow37{Source=part("TCP_LOW"),Status="하위 부품만 처리",Id=8};
        var topSub=new PartRow37{Source=part("SUB"),Status="하위 부품만 처리",Id=7};
        var a=new PartRow37{Source=part("tcp_new"),Status="미리보기",Id=9};
        var b=new PartRow37{Source=part("tcp_6"),Status="미리보기",Id=10};
        var c=new PartRow37{Source=part("ob_new"),Status="미리보기",Id=11};
        topSub.Children.AddRange(new[]{lower,c,new PartRow37{Source=part("M3"),Status="제외",Id=12}});
        lower.Children.AddRange(new[]{a,b,new PartRow37{Original=a,Source=a.Source,Status="중복",Id=13}});
        var scoped=IdealScope37.Plan(jobs,false,new Pick[0],new Pick(first,topSub)).Single();
        Tests.Assert(scoped.Parts.Length==3 && new[]{a,b,c}.All(x=>scoped.Parts.Contains(x.Source)) &&
                     IdealScope37.Plan(jobs,false,new Pick[0],new Pick(first,lower)).Single().Parts.Length==2 &&
                     IdealScope37.Plan(jobs,false,new Pick[0],new Pick(first,b)).Single().Parts.SequenceEqual(new[]{b.Source}),
                     "빈 상위 가지 순회, 무관한 형제 및 M3 제외, 중복 제거");
        log("PASS  TCP OB selection · nested empty assemblies, repeat, M3 and single part");
        var cfg = new Settings();
        var json = new DataContractJsonSerializer(typeof(Flow.Request37));
        foreach (var item in new[]{one,many[0],many[1],all[0]})
        {
            var req = new Flow.Request37(cfg,item.Owner.Source,home,false,false,item.Parts);
            using (var wire = new MemoryStream())
            {
                json.WriteObject(wire,req);
                wire.Position=0;
                var read=(Flow.Request37)json.ReadObject(wire);
                Tests.Assert(read.input==item.Owner.Source && read.workers==1 &&
                    (item.Parts==null ? read.selected_parts==null : read.selected_parts.SequenceEqual(item.Parts)),
                    "NX 실행 요청 범위 전달");
            }
        }
        Tests.Refuse(()=>new Flow.Request37(cfg,first.Source,home,false,false,new string[0]));
        Tests.Refuse(()=>new Flow.Request37(cfg,first.Source,home,false,true,one.Parts));
        Tests.Refuse(()=>new Flow.Request37(cfg,first.Source,home,true,false,one.Parts));
        var absent = new Pick(first,new PartRow37 { File="sub_plate.PRT", Status="하위 파일 없음 · 건너뜀", Parent=2 });
        var mixed = IdealScope37.Plan(jobs,false,new[]{focus,absent},top).Single();
        Tests.Assert(mixed.Parts.SequenceEqual(new[]{panel.Source}) && mixed.Missing.SequenceEqual(new[]{"sub_plate.PRT"}),
                     "없는 하위 항목을 함께 체크해도 상위 패널만 처리");
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new[]{absent},top));
        File.Delete(panel.Source);
        var stale = IdealScope37.Plan(jobs,false,new[]{focus,new Pick(first,other)},top).Single();
        Tests.Assert(stale.Parts.SequenceEqual(new[]{other.Source}) && stale.Missing.Length==1,
                     "목록을 연 뒤 사라진 하위 파일만 건너뜀");
        Tests.Refuse(()=>new Flow.Request37(cfg,first.Source,home,false,false,one.Parts));
        Tests.Refuse(()=>IdealScope37.Plan(jobs,false,new[]{focus},top));
        log("PASS  선택 이상화 / 전체 이상화 · 포커스, 체크 우선, 2개 입력, 중복 PRT, 누락 혼합 선택 및 빈 선택 보호, NX 요청 JSON");
    }
}
}
