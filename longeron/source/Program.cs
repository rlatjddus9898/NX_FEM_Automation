using System;
using System.IO;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Threading;
using System.Reflection;
[assembly:AssemblyTitle("Longeron")]
[assembly:AssemblyProduct("Longeron CAD & QUAD")]
[assembly:AssemblyDescription("Planar shell meshing and NX Open journal launcher")]
[assembly:AssemblyVersion("2.9.0.0")]
namespace Longeron {
static class Program {
 [STAThread] public static int Main(string[] args){
  Thread.CurrentThread.CurrentCulture=G.CI;
  if(args.Length==0){
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   Application.Run(new MainWindow());return 0;
  }
  Job job=new Job();
  try{
   var settings=new Settings();var targets=new List<string>();
   for(int i=0;i<args.Length;i++)switch(args[i]){
    case "--input":settings.Input=Path.GetFullPath(args[++i]);break;
    case "--demo":settings.Input="demo"+args[++i];break;
    case "--out":settings.Output=Path.GetFullPath(args[++i]);break;
    case "--size":settings.Size=G.D(args[++i]);break;
    case "--step-policy":settings.StepPolicy=Array.IndexOf(new[]{"strict","relaxed","unlimited"},args[++i].ToLowerInvariant());break;
    case "--curved-outer":settings.CurvedOuter=true;break;
    case "--limit":settings.StepLimit=G.D(args[++i]);break;
    case "--stage":settings.Stage=int.Parse(args[++i]);break;
    case "--inner":settings.Reference=0;break;
    case "--mid":settings.Reference=1;break;
    case "--auto":settings.Reference=2;break;
    case "--no-mating":settings.Mating=false;break;
    case "--no-split":settings.Split=false;break;
    case "--no-square":settings.Square=false;break;
    case "--preserve-lightening":settings.Flatten=false;if(Array.IndexOf(args,"--limit")<0)settings.StepLimit=5;break;
    case "--no-merge":settings.Replace=false;break;
    case "--nx":settings.Runner=Path.GetFullPath(args[++i]);break;
    case "--prt":settings.Prt=true;break;
    case "--fem":settings.Fem=true;break;
    case "--cleanup":settings.Cleaner=Path.GetFullPath(args[++i]);settings.CleanupMode=Settings.Legacy;break;
    case "--cleaned":settings.CleanupMode=Settings.Cleaned;break;
    case "--catalog":settings.Catalog=true;settings.CleanupMode=Settings.Preview;settings.Promote=false;break;
    case "--target":
     if(++i>=args.Length||string.IsNullOrWhiteSpace(args[i])||args[i].StartsWith("--",StringComparison.Ordinal))throw new Exception("이상화 대상을 지정하세요.");
     targets.Add(Path.GetFullPath(args[i]));break;
    case "--preview":settings.CleanupMode=Settings.Preview;break;
    case "--solid-only":
    case "--rectified-only":
     G.Require(!settings.SolidOnly,"솔리드 저장 단계를 하나만 선택하세요.");
     settings.SolidOnly=true;settings.RectifiedOnly=args[i]=="--rectified-only";break;
    case "--idealize":
    case "--idealize-only":settings.CleanupMode=Settings.Chain;break;
    case "--fem-only":settings.CleanupMode=Settings.FemOnly;break;
    case "--batch":settings.CleanupMode=Settings.Batch;break;
    case "--cleanup-only":settings.CleanupMode=Settings.Only;break;
    case "--hole":settings.Hole=G.D(args[++i]);break;
    case "--blend":settings.Blend=G.D(args[++i]);break;
    case "--engraving":settings.Engraving=G.D(args[++i]);break;
    case "--exclude":settings.Exclude=args[++i];break;
    case "--ref-dir":
     if(++i>=args.Length)throw new Exception("--ref-dir 인수가 없습니다.");
     Console.Error.WriteLine("--ref-dir 옵션은 더 이상 사용하지 않습니다. 입력 파일의 폴더를 자동으로 참조합니다.");break;
    case "--no-promote":settings.Promote=false;break;
    default:throw new Exception("지원하지 않는 옵션 "+args[i]);
   }
   if(targets.Count>0)settings.Targets=targets.ToArray();
   if(settings.Cad&&settings.CleanupMode==Settings.Chain&&settings.Fem)
    settings.CleanupMode=settings.Prt?Settings.Batch:Settings.FemOnly;
   job.Execute(settings,Console.WriteLine);return job.Failed?2:0;
  }catch(Exception ex){Console.Error.WriteLine(ex.Message);return 1;}
 }
}
}
