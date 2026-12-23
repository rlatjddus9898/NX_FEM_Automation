"""Exercise the journal catalog probe, the native descriptor handoff and host isolation in test doubles."""
from pathlib import Path as P
import os,subprocess,tempfile
src=P(__file__).resolve().parents[2]/"source"
jobs=(src/"Jobs.cs").read_text(encoding="utf-8-sig")

s=(src.parent/'checks/scripts/CoatShim.cs').read_text()
s=s[:s.index(' static void Main(')]
s=s.replace('public NamedPropertyTable CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}', '''public NamedPropertyTable CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){
    if(a!="card_830"||b!="thermal"||c!="solver")throw new Exception("invalid native metadata");
    Add(a,true);return cards[cards.Count-1];
 }''')
s=s.replace('class NamedPropertyTable:Obj{','''class NamedPropertyTable:Obj{
 public string DescriptorType{get;set;} public string LanguageName{get{return "thermal";}} public string SolverName{get{return "solver";}}
''').replace(' class FemPart{',''' class FemPart{
 public List<NamedPropertyTable> cards=new List<NamedPropertyTable>();
 public bool destroyed=false;
 public FemPart NewThermoOpticalPropMgr(){return this;}
 public NamedPropertyTable[] ToArray(){return cards.ToArray();}
 public void Add(string type,bool both){
    var table=new NamedPropertyTable{DescriptorType=type};
    var t=table.PropertyTable;
    t.keys.Add("IR Epsilon");
    if(both)t.keys.Add("Solar Alpha");
    cards.Add(table);
 }
 public void ImportFromXml(string path){
   if(Harness.mode=="fail")throw new ArgumentException("injected");
   Add("basic",false);Add("card_830",true);Add("card_830",true);
 }
 public void Destroy(){destroyed=true;}
''')
s+=''' static void Main(){
 File.WriteAllText("OpticalCatalog","mock");
 part.Add("Prior",true);
 var run=new LaminateRun{fem=part};run.ProbeCatalog();
 var lines=File.ReadAllLines("optical-types.tsv");
 Need(lines.Length==1&&lines[0]=="card_830\\tthermal\\tsolver\\t3","unexpected descriptor");
 Need(part.destroyed,"not destroyed");
 var real=new FemPart();
 var working=new LaminateRun{fem=real};
 working.TestDescriptor();
 Need(real.cards.Count==1 && real.cards[0].DescriptorType=="card_830","no native card created");
 Console.WriteLine("PASS isolated metadata applied in a fresh FEM");
 mode="fail";part.destroyed=false;bool fail=false;
 try{run.ProbeCatalog();}catch(ArgumentException){fail=true;}
 Need(fail && part.destroyed,"manager not cleaned up");
 Console.WriteLine("PASS prior and IR-only excluded, advanced deduped, manager cleanup on success and error");
 }
}
'''
body=(src/"PanelCoat.txt").read_text(encoding="utf-8-sig")
# Expose the journal's private factory method to this one test only.
body=body.replace('        internal void ProbeCatalog()', """
        internal void TestDescriptor(){
            BeginFields(false);activeLayer="UPPER";
            var item=NewOptical("unrelated","Top",null);
            Need(item!=null,"catalog not used");
        }
        internal void ProbeCatalog()""")
s=s.replace('// CHECK_BODY',body)
g=(src/'Geometry.cs').read_text();nx=(src/'Nx.cs').read_text()
s+='\nnamespace PanelCore {\n'+g[g.index('public struct P'):g.index('public class Frame')]+'\n}\n'+nx[nx.index('// NX compiles this journal'):]

h=r'''using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;
class TestHost{
    static string mode;
    static int calls;
    void Cancelled(){}
    void log(string txt){}
    void Run(string dir,string act,string copy,string dst,bool direct,string args){
        if(!args.Contains("LayerPhase=OpticalProbe")||args.Contains("LayerPhase=Properties"))throw new Exception("phase");
        if(File.ReadAllText(copy)!="source")throw new Exception("wrong input");
        File.WriteAllText(copy,"probe");
        string path=args.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)
            .Single(v=>v.StartsWith("OpticalCatalog=")).Substring("OpticalCatalog=".Length);
        string value=File.ReadAllText(path);
        ++calls;
        if(value=="legacy")throw new ArgumentException("unsupported");
        if(value=="fail"||value=="cancel"||value=="empty"||value=="bad"||value=="seed")
            File.WriteAllText(Path.Combine(dir,"optical-seed.xml"),value);
        if(value=="fail")throw new ArgumentException("injected");
        if(value=="cancel")throw new OperationCanceledException();
        File.WriteAllText(Path.Combine(dir,"optical-types.tsv"),value=="bad"?"bad":value=="empty"?"":"advanced\tthermal\tsolver\t3");
    }
'''+jobs[jobs.index('    static string CatalogInstallRoot'):jobs.index('    public virtual void Run(')]+r'''
 static void Place(string folder,string relative,string value){
   string path=Path.Combine(folder,relative);
   Directory.CreateDirectory(Path.GetDirectoryName(path));File.WriteAllText(path,value);
 }
 static void Main(){
   var root=Directory.GetCurrentDirectory();
   const string exact="NXCAE_extras/tmg/if/catalogs/optical_prop.xml";
   foreach(string s in new[]{"ok","fail","cancel","bad","missing","nested","env","fallback","fallbackEmpty","empty","priority","stale"}){
      mode=s;calls=0;
      string nx=Path.Combine(root,"NX"+s);
      Directory.CreateDirectory(nx);
      Environment.SetEnvironmentVariable("UGII_BASE_DIR","");
      string runner=Path.Combine(nx,"NxBin","run_journal.exe");
      if(s=="missing")Place(nx,"unrelated/user/optical_prop.xml","seed");
      else if(s=="nested")Place(nx,"nXcAe_eXtrAS/TMG/if/en_US/Catalogs/Optical_Prop.XML","seed");
      else if(s=="env"){
         var env=Path.Combine(root,"other_base");
         Environment.SetEnvironmentVariable("UGII_BASE_DIR",env);
         Place(env,"Simulation/TmG/test/Optical_Prop.xml","seed");
      }else{
          Place(nx,exact,s=="fallback"?"legacy":s=="fallbackEmpty"?"empty":s);
          if(s.StartsWith("fallback")||s=="priority"||s=="cancel")Place(nx,"TMG/etc/Optical_Prop.xml","seed");
      }
      var dir=Path.Combine(root,mode);Directory.CreateDirectory(dir);var input=Path.Combine(dir,"source.fem");
      File.WriteAllText(input,"source");bool cancelled=false,refused=false;
      if(s=="stale")File.WriteAllText(Path.Combine(dir,"optical-seed.xml"),"keep");
      try{new TestHost().ProbeOpticalCatalog(runner,dir,input,"LayerPhase=Properties\r\nNativeSweep=True");}
      catch(OperationCanceledException){cancelled=true;}
      catch(IOException){refused=true;}
      if((s=="stale")!=refused)throw new Exception("stale");
      if(s=="stale"){
         if(calls!=0 || File.ReadAllText(Path.Combine(dir,"optical-seed.xml"))!="keep")throw new Exception("stale altered");
         Console.WriteLine("PASS isolated host "+s);continue;
      }
      bool export=s=="nested"||s=="env"||s.StartsWith("fallback");
      string expected=s=="ok"||s=="priority"||export?"READY":s=="empty"?"EMPTY":s=="missing"?"MISSING":"ERROR";
      string receipt=File.ReadAllText(Path.Combine(dir,"optical-catalog-code.txt"));
      if(cancelled!=(mode=="cancel") || File.ReadAllText(input)!="source" || Directory.GetFiles(dir,"probe.fem",SearchOption.AllDirectories).Length!=0 ||
        File.Exists(Path.Combine(dir,"optical-types.tsv"))!=(expected=="READY") || expected!=receipt ||
        (s=="missing"?0:s.StartsWith("fallback")?2:1)!=calls)throw new Exception(mode+" "+receipt+" "+calls);
      var seed=Path.Combine(dir,"optical-seed.xml");
      if(File.Exists(seed)!=export || export&&File.ReadAllText(seed)!="seed")throw new Exception("wrong seed "+mode);
      Console.WriteLine("PASS isolated host "+s);
   }
 }
}
'''
with tempfile.TemporaryDirectory() as d:
    for name,code in [("CatalogProbe",s),("CatalogHost",h)]:
        p=P(d)/(name+".cs")
        p.write_text(code,encoding="utf-8")
        exe=str(p.with_suffix(".exe"))
        subprocess.run(["mcs","-langversion:5","-define:PANEL_LAYERS","-out:"+exe,str(p)],check=True)
        env=dict(os.environ,UGII_BASE_DIR="")
        subprocess.run(["mono",exe],env=env,cwd=d,check=True,timeout=30)
