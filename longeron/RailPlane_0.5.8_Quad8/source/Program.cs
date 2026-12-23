using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Threading;
using System.Reflection;
[assembly:AssemblyTitle("RailPlane")]
[assembly:AssemblyProduct("RailPlane 0.5.8 Quad8")]
[assembly:AssemblyDescription("NX ASSY 3.7 cleanup and flange Replace Face")]
[assembly:AssemblyVersion("0.5.8.9")]
namespace Longeron {
static class Program {
 [STAThread] public static int Main(string[] args){
  AppDomain.CurrentDomain.ProcessExit+=(sender,e)=>ResultPaths.Clear();
  Thread.CurrentThread.CurrentCulture=G.CI;
  if(args.Length==0){
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   Application.Run(new MainWindow());return 0;
  }
  Job job=new Job();
  try{
   var stage=Job.RailStage.Combined;var settings=new Settings();bool thermalOnly=false,separate=false;double size=10;
   for(int i=0;i<args.Length;i++)switch(args[i]){
    case "--size":size=G.D(args[++i]);break;
    case "--separate":separate=true;break;
    case "--split-only":case "--fem-only":case "--thermal":
     G.Require(!thermalOnly,"한 번에 한 작업을 선택하세요.");
     stage=args[i]=="--split-only"?Job.RailStage.Split:args[i]=="--fem-only"?Job.RailStage.Fem:Job.RailStage.Combined;
     thermalOnly=true;break;
    case "--input":settings.Input=Path.GetFullPath(args[++i]);break;
    case "--runner":settings.Runner=args[++i];break;
    case "--out":settings.Output=Path.GetFullPath(args[++i]);break;
    case "--no-step":settings.FlangeReplace=false;break;
    case "--all-parallel":settings.AllParallel=true;break;
    case "--engraving":settings.Engraving=G.D(args[++i]);break;
    case "--hole":settings.Hole=G.D(args[++i]);break;
    case "--blend":settings.Blend=G.D(args[++i]);break;
    default:throw new Exception("지원하지 않는 옵션 "+args[i]);
   }
   if(thermalOnly){
    Job.SaveThermal(settings.Runner==""?Job.GuessRunner():Path.GetFullPath(settings.Runner),settings.Input,Console.WriteLine,size,separate,null,null,stage);
    return 0;
   }
   settings.Cleanup37();
   if(!settings.Cad)throw new Exception("PRT 또는 STEP 파일을 선택하세요.");
   if(settings.Output=="")settings.Output=ResultPaths.ForRun(settings.Input,Settings.Chain);
   if(settings.Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)){
    var scan=settings.Copy();scan.Promote=false;scan.CleanupMode=Settings.Preview;scan.Catalog=true;
    scan.Output=ResultPaths.SessionDir;
    var preview=new Job();preview.Execute(scan,Console.WriteLine);
    if(preview.Failed)throw new IOException("조립 트리를 읽을 수 없습니다.");
    if(preview.CatalogAssembly){
     settings.Targets=preview.Parts.Where(p=>p.Parent!=0&&!p.Suppressed&&p.OriginalStatus=="미리보기"&&ResultPaths.IsRail(p.Master)&&File.Exists(p.Master)).Select(p=>p.Master).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
     if(settings.Targets.Length==0)throw new IOException("LONGERON · RAIL 대상 없음");
    }else settings.Targets=new[]{settings.Input};
   }
   job.Execute(settings,Console.WriteLine);return job.Failed?2:0;
  }catch(Exception ex){Console.Error.WriteLine(ex.Message);return 1;}
 }
}
}
