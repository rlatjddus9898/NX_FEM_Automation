"""Run the actual optical-discovery host with isolated XML and FEM doubles.
No NX process or user data is needed. Only the NX journal call is simulated.
"""
from pathlib import Path
import os
import subprocess
import tempfile

source = Path(__file__).resolve().parents[2] / "source"
jobs = (source / "Jobs.cs").read_text(encoding="utf-8-sig")
helpers = jobs[jobs.index("    static string CatalogInstallRoot"):jobs.index("    public virtual void Run(")]
sequence = jobs[jobs.index('        if(act=="coat" && plus.Split'):jobs.index("        string script = InstallJournal(folder, act);")]
host = r'''
using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;
namespace PanelCore {
static class ResultPaths {
    public static bool Active=true;
    public static void WriteLog(string output,string text) {}
}
public partial class Flow {
    string mode;
    int calls;
    bool stopped;
    const string Data="opt_038\tmodel language\tSpace Systems Thermal\t3";
    static void Check(bool ok,string why){if(!ok)throw new Exception(why);}
    void Cancelled(){if(stopped)throw new OperationCanceledException();}
    void log(string text){}
    void Run(string dir,string act,string copy,string dst,bool direct,string args){
        ++calls;
        Check(act=="coat"&&direct&&dst=="","bad action");
        Check(args.Contains("LayerPhase=NativeOptics\r\n")&&!args.Contains("LayerPhase=Properties")&&
              args.Contains("NativeSweep=True")&&args.Contains("WorkPart=panel.prt"),"bad property dispatch");
        Check(Path.GetDirectoryName(copy)==dir&&Path.GetFileName(dir)=="optnative","not disposable");
        Check(File.ReadAllText(copy)=="baseline"&&File.ReadAllText(Path.Combine(dir,"panel.csv"))=="panel","bad copy");
        File.WriteAllText(copy,"changed");
        File.WriteAllText(Path.Combine(dir,"panel.csv"),"changed");
        var hints=File.ReadAllLines(Path.Combine(dir,"optical-descriptors.txt"));
        if(mode=="no_xml")Check(hints.Length==0,"unexpected descriptor");
        else {
            Check(hints.Length==4&&hints.Contains("opt_038")&&hints.Contains("Thermo-Optical Properties")&&
              hints.Contains("adv_014")&&hints.Contains("열광학"),"descriptor leak or missing hint "+String.Join(",",hints));
        }
        if(mode!="no_seed")File.WriteAllText(Path.Combine(dir,"optical-seed.xml"),"<tested/>");
        if(mode=="cancel")stopped=true;
        if(mode=="throw")throw new IOException("injected");
        File.WriteAllText(Path.Combine(dir,"optical-types.tsv"),mode=="bad"?"bad":mode=="empty"?"":mode=="mask"?Data+"\nwrong\tlang\tsolver\t1":Data);
    }
''' + jobs[jobs.index('    public static string FindNx('):jobs.index('    public void Cancelled()')] + helpers + r'''
    void Dispatch(string runner,string folder,string src,string act,string plus){
''' + sequence + r'''
    }
    void Case(string root,string name){
        mode=name;calls=0;stopped=false;
        var folder=Path.Combine(root,name);
        Directory.CreateDirectory(folder);
        string runner=Path.Combine(root,name=="no_xml"?"vanilla":"NX2007","NXBIN","run_journal.exe");
        string file=Path.Combine(folder,"input.fem");
        File.WriteAllText(file,"baseline");
        File.WriteAllText(Path.Combine(folder,"panel.csv"),"panel");
        File.WriteAllText(Path.Combine(folder,"optical.xml"),"<a descriptor='userfile' caption='Thermo-Optical'/>");
        bool cancelled=false;
        try{Dispatch(runner,folder,file,"coat","LayerPhase=Properties\r\nNativeSweep=True\r\nWorkPart=panel.prt\r\n");}
        catch(OperationCanceledException){cancelled=true;}
        Check(cancelled==(mode=="cancel")&&calls==1,"cancel or run count "+mode);
        Check(File.ReadAllText(file)=="baseline"&&File.ReadAllText(Path.Combine(folder,"panel.csv"))=="panel","source changed");
        Check(Directory.GetFiles(Path.Combine(folder,"optnative"),"*.fem").Length==0,"probe leaked");
        Check(File.ReadAllText(Path.Combine(folder,"optical-catalog-code.txt"))=="MISSING","wrong catalog status");
        bool valid=mode=="ok"||mode=="no_xml"||mode=="no_seed";
        string expected=valid?"READY":mode=="empty"?"EMPTY":"ERROR";
        Check(File.ReadAllText(Path.Combine(folder,"optical-native-code.txt"))==expected,"native status "+name);
        string t=Path.Combine(folder,"optical-types.tsv"),x=Path.Combine(folder,"optical-seed.xml");
        Check(File.Exists(t)==valid&&(!valid||File.ReadAllText(t)==Data),"metadata "+name);
        bool seed=valid&&mode!="no_seed";
        Check(File.Exists(x)==seed&&(!seed||File.ReadAllText(x)=="<tested/>"),"seed "+mode);
        if(valid){ProbeNativeOptics(runner,folder,file,"");Check(calls==1,"duplicate native probe");}
        Console.WriteLine("PASS no catalog native host "+name);
    }
    void Repeat(string root){
        string runner=Path.Combine(root,"NX2007","NXBIN","run_journal.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(runner));
        File.WriteAllText(runner,"NX2007");
        string template=Path.Combine(root,"femspacesysthermalmetric.fem");
        File.WriteAllText(template,"metric");
        mode="ok";stopped=false;
        foreach(string step in new[]{"cold","reuse","isolated","changed","reuse2","forget","reset","closed"}){
            calls=0;
            var folder=Path.Combine(root,step);
            Directory.CreateDirectory(folder);
            if(step=="changed")File.AppendAllText(template,"2");
            if(step=="forget")Performance99.Forget(discoveryKey);
            if(step=="reset")Performance99.Clear();
            if(step=="closed")ResultPaths.Active=false;
            File.WriteAllText(Path.Combine(folder,"sweep-cae-template.txt"),"FemTemplate|Millimeters|"+template);
            File.WriteAllText(Path.Combine(folder,"sweep-template.txt"),"Space Systems Thermal|Thermal");
            string file=Path.Combine(folder,"input.fem");
            File.WriteAllText(file,"baseline");
            File.WriteAllText(Path.Combine(folder,"panel.csv"),"panel");
            Dispatch(runner,folder,file,"coat","LayerPhase=Properties\r\nNativeSweep=True\r\nWorkPart=panel.prt\r\n"+
                (step=="isolated"?"CoatProfile=Isolated\r\n":""));
            bool reuse=step.StartsWith("reuse");
            Check(calls==(reuse?0:1) && (folder==reuseFolder)==reuse,"probe count "+step);
            Check(File.ReadAllText(Path.Combine(folder,"optical-types.tsv"))==Data &&
                File.ReadAllText(Path.Combine(folder,"optical-seed.xml"))=="<tested/>","descriptor "+step);
            Check(!File.Exists(Path.Combine(folder,"coat.ok")) && !File.Exists(Path.Combine(folder,"thermal-fields.txt")) &&
                File.ReadAllText(file)=="baseline","reused stale proof or material "+step);
            File.WriteAllText(Path.Combine(folder,"coat.ok"),"do not copy");
            File.WriteAllText(Path.Combine(folder,"thermal-fields.txt"),"do not copy");
            if(!reuse)Performance99.Remember(discoveryKey,folder);
            Console.WriteLine("PASS optical metadata "+step+" discovery calls="+calls);
        }
    }
    static void Main(string[] args){
        var flow=new Flow();
        foreach(string mode in new[]{"ok","no_xml","no_seed","cancel","throw","bad","mask","empty"})flow.Case(args[0],mode);
        flow.Repeat(args[0]);
    }
}
}
'''
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder).resolve()
    (root / "vanilla").mkdir()
    thermal = root / "NX2007" / "sImUlAtIoN" / "thermal"
    thermal.mkdir(parents=True)
    (thermal / "descriptors.XML").write_text(
        '<cards><card descriptorType="opt_038" name="Thermo-Optical Properties"/>'
        '<card typename="adv_014" caption="열광학"/>'
        '<card descriptor="opt_038" name="Thermo-Optical Properties"/>'
        '<card descriptor="irrelevant" name="structural"/></cards>', encoding="utf-8")
    (thermal / "bad.xml").write_text(
        '<!DOCTYPE a [<!ENTITY x "Thermo-Optical">]><a descriptor="dtd" title="&x;"/>')
    external = root / "user"
    external.mkdir()
    unwanted = external / "optical.xml"
    unwanted.write_text('<card descriptor="outside" title="Thermo-Optical"/>')
    (thermal / "optical.xml").symlink_to(unwanted)
    (thermal / "linked").symlink_to(external, target_is_directory=True)
    test = root / "NativeHost.cs"
    test.write_text(host, encoding="utf-8")
    binary = str(test.with_suffix(".exe"))
    subprocess.run(["mcs","-langversion:5","-out:"+binary,str(test),str(source/"OpticalDiscovery.cs"),str(source/"Performance99.cs")],check=True)
    subprocess.run(["mono",binary,str(root)],env=dict(os.environ,UGII_BASE_DIR=""),cwd=root,timeout=30,check=True)
