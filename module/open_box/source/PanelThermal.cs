// NX Module. Native FEM creation adapted from Panel 0.99.2 Nx.cs.
// Separate journal only for a failed template lookup. No drawing or mesh edits.
using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using NXOpen;
using NXOpen.CAE;
using File=System.IO.File;
using Path=System.IO.Path;
using Session=NXOpen.Session;
public class ModuleThermalJournal
{
    static Session session;
    static string dir=@"__JOB__";
    static string femStage="Panel 0.99.2";
    static Dictionary<string,string> cfg = new Dictionary<string,string>();
    static string FileAt(string name){return Path.Combine(dir,name);}
    static string Val(string key){return cfg.ContainsKey(key)?cfg[key]:"";}
    static void Log(string text){File.AppendAllText(FileAt("panel-fem.log"),text+Environment.NewLine,Encoding.UTF8);}
    static void Stage(string text){femStage=text;Log(text);}
    static void Need(bool pass,string message){if(!pass)throw new InvalidOperationException(message);}
    static string Norm(string value){
        StringBuilder b=new StringBuilder();
        foreach(char c in value.ToUpperInvariant())if(Char.IsLetterOrDigit(c))b.Append(c);
        return b.ToString();
    }
    static Part Open(string path){
        PartLoadStatus status;
        Part doc=session.Parts.OpenDisplay(path,out status);
        using(status){
            if(status!=null&&status.NumberUnloadedParts!=0)Log("PRT load notices "+status.NumberUnloadedParts);
        }
        Need(doc!=null && SamePath(doc.FullPath,path) && doc.IsFullyLoaded &&
             doc.PartUnits==BasePart.Units.Millimeters,"I_PRT 경로 또는 mm 단위 확인");
        return doc;
    }
    // Read only actual displayed names for metric non-blank FEM templates.
    static string CatalogName(){
        var b=session.Parts.FileNew();
        string found=null;
        try{
            b.ApplicationName="FemTemplate";
            b.UseBlankTemplate=false;
            b.Units=NXOpen.Part.Units.Millimeters;
            var method=b.GetType().GetMethod("GetTemplates",System.Type.EmptyTypes);
            if(method==null)return null;
            var entries=method.Invoke(b,null) as System.Collections.IEnumerable;
            if(entries==null)return null;
            bool conflict=false;
            foreach(object item in entries){
                if(item==null)continue;
                try{
                    var kind=item.GetType();
                    var units=kind.GetMethod("GetUnits",System.Type.EmptyTypes);
                    var blank=kind.GetMethod("IsBlank",System.Type.EmptyTypes);
                    var label=kind.GetMethod("GetName",System.Type.EmptyTypes);
                    if(units==null||blank==null||label==null)continue;
                    if(!Object.Equals(units.Invoke(item,null),NXOpen.Part.Units.Millimeters) ||
                       !Object.Equals(blank.Invoke(item,null),false))continue;
                    string value=Convert.ToString(label.Invoke(item,null)).Trim();
                    if(!IsSpaceThermal(value.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)?value.Substring(0,value.Length-4):value))continue;
                    if(found!=null&&found!=value)conflict=true;
                    found=value;
                }catch(Exception ex){TemplateTrace("Catalog item "+ex.Message);}
                finally{var d=item as IDisposable;if(d!=null)d.Dispose();}
            }
            return conflict?null:found;
        }catch(Exception e){TemplateTrace("Catalog "+e.Message);return null;}
        finally{ReleaseBuilder(b.Destroy,false,"Template list");}
    }
    static bool SamePath(string actual, string expected)
    {
        return !String.IsNullOrWhiteSpace(actual) && !String.IsNullOrWhiteSpace(expected) &&
               String.Equals(Path.GetFullPath(actual), Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase);
    }
    static void ReleaseBuilder(System.Action destroy, bool committed, string context)
    {
        if (committed)
        {
            femStage = context + " · Destroy";
            destroy();
            return;
        }
        // Report the original creation or CommitMesh error if cleanup fails.
        try { destroy(); }
        catch (Exception e)
        {
            try { Log("실패 후 Destroy · " + e.Message); } catch (Exception) { }
        }
    }
    static bool IsSpaceThermal(string name)
    {
        string key=Norm(name ?? "");
        return key=="NXSPACESYSTEMSTHERMAL" || key=="SIMCENTERSPACESYSTEMSTHERMAL" ||
               key=="SIMCENTER3DSPACESYSTEMSTHERMAL" || key=="SPACESYSTEMSTHERMAL";
    }
    static void ThermalReadback(FemPart fem, bool verify)
    {
        Need(fem.PartUnits==BasePart.Units.Millimeters,"Space Systems Thermal · FEM 길이 단위가 mm가 아닙니다.");
        string solver,analysis;
        fem.GetSolverAndAnalysisType(out solver,out analysis);
        Need(IsSpaceThermal(solver) && Norm(analysis ?? "")=="THERMAL",
             "Space Systems Thermal 설정 불일치 · "+solver+" / "+analysis);
        string line=solver+"|"+analysis;
        string file=FileAt("sweep-template.txt");
        if (verify) Need(File.ReadAllText(file).Trim()==line,"재열기 후 Solver 불일치");
        else File.WriteAllText(file,line,Encoding.UTF8);
        Log("FEM Solver · "+solver+" / "+analysis);
    }
    const string MetricSpaceFile="femspacesysthermalmetric.fem";
    static void TemplateTrace(string message)
    {
        File.AppendAllText(FileAt("template-search.txt"),message+Environment.NewLine,Encoding.UTF8);
    }
    static string InstalledSpaceTemplate()
    {
        var folders=new List<string>();
        if(!String.IsNullOrWhiteSpace(Val("NxInstallRoot"))) folders.Add(Path.Combine(Val("NxInstallRoot"),"SIMULATION","templates"));
        if(Path.DirectorySeparatorChar=='\\')
            folders.Add(@"C:\Program Files\Siemens\NX2007\SIMULATION\templates");
        foreach(string key in new[]{"UGII_BASE_DIR","UGII_ROOT_DIR","UGII_TEMPLATE_DIR"})
        {
            foreach(string raw in (Environment.GetEnvironmentVariable(key)??"").Split(';'))
            {
                string root=raw.Trim().Trim('"');
                if(String.IsNullOrWhiteSpace(root)) continue;
                if(key=="UGII_ROOT_DIR") root=Path.Combine(root,"..");
                folders.Add(key=="UGII_TEMPLATE_DIR" ? root : Path.Combine(root,"SIMULATION","templates"));
            }
        }
        TemplateTrace("NX SPACE SYSTEMS THERMAL | Thermal | mm");
        var seen=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
        foreach(string folder in folders)
        {
            try
            {
                if(!Path.IsPathRooted(folder) || folder.StartsWith(@"\\") || folder.StartsWith("//")) continue;
                string home=Path.GetFullPath(folder);
                if(seen.ContainsKey(home)) continue;
                seen.Add(home,true);
                string file=Path.Combine(home,MetricSpaceFile);
                TemplateTrace("검색 · "+file);
                if(Path.DirectorySeparatorChar=='\\' && new DriveInfo(Path.GetPathRoot(home)).DriveType==DriveType.Network) continue;
                if(!File.Exists(file) || new FileInfo(file).Length==0 ||
                    (File.GetAttributes(home)&FileAttributes.ReparsePoint)!=0 ||
                    (File.GetAttributes(file)&FileAttributes.ReparsePoint)!=0) continue;
                return file;
            }
            catch(Exception ex) { TemplateTrace("검색 오류 · "+ex.Message); }
        }
        throw new FileNotFoundException("Space Systems Thermal · "+MetricSpaceFile+" 파일 확인 필요 · "+FileAt("template-search.txt"));
    }

    // FileNew may resolve a native template by its catalog key rather than
    // a full filesystem path. Never guess a display label or use a blank part.
    static string MetricPaletteLabel(string selected)
    {
        string folder=Path.GetDirectoryName(selected);
        string found=null;
        var flags=System.Text.RegularExpressions.RegexOptions.IgnoreCase |
                  System.Text.RegularExpressions.RegexOptions.Singleline;
        var timeout=TimeSpan.FromSeconds(1);
        string[] palettes;
        try {palettes=Directory.GetFiles(folder,"*.pax");} catch(IOException){return null;} catch(UnauthorizedAccessException){return null;}
        foreach(string pax in palettes)
        {
            try
            {
                if((File.GetAttributes(pax)&FileAttributes.ReparsePoint)!=0 || new FileInfo(pax).Length>8388608) continue;
                string xml=File.ReadAllText(pax);
                if(xml.IndexOf("<!ENTITY",StringComparison.OrdinalIgnoreCase)>=0) continue;
                xml=System.Text.RegularExpressions.Regex.Replace(xml,@"<!--.*?-->","",flags,timeout);
                foreach(System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(
                    xml,@"<PaletteEntry\b[^>]*>.*?</PaletteEntry\s*>",flags,timeout))
                {
                    string entry=m.Value;
                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,
                        @"<Filename\b[^>]*>\s*femspacesysthermalmetric\.fem\s*</Filename\s*>",flags,timeout)) continue;
                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,
                        @"<Units\b[^>]*>\s*(?:metric|mm|millimeters?)\s*</Units\s*>",flags,timeout)) continue;
                    string name=System.Text.RegularExpressions.Regex.Match(entry,
                        @"<Presentation\b[^>]*?\sname\s*=\s*[""']([^""']+)[""']",flags,timeout).Groups[1].Value.Trim();
                    if(!IsSpaceThermal(name)) continue;
                    if(found!=null && found!=name) return null;
                    found=name;
                }
            }
            catch(Exception ex) { TemplateTrace("PAX · "+ex.Message); }
        }
        return found;
    }
    static FemPart ThermalTemplate(string path)
    {
        Stage("Space Systems Thermal · mm CAE FEM 템플릿 검색");
        string selected=InstalledSpaceTemplate();
        Need(!SamePath(selected,path),"FEM 출력 경로가 CAE 템플릿과 같습니다.");
        string[] modes={"filename","absolute","native-filename","native-absolute","presentation","catalog"};
        string last="";
        foreach(string mode in modes)
        {
            string key=mode=="catalog"?CatalogName():mode=="presentation" ? MetricPaletteLabel(selected) :
                       mode.EndsWith("filename",StringComparison.Ordinal) ? MetricSpaceFile : selected;
            if(String.IsNullOrEmpty(key)) continue;
            bool accepted=false;
            Stage("Space Systems Thermal · FileNew · "+mode+" · "+key);
            try { return CreateThermalDocument(path,selected,key,mode,ref accepted); }
            catch(Exception error)
            {
                var e=error.GetBaseException();
                var nx=e as NXException;
                last=(nx==null?"":"NX "+nx.ErrorCode+" · ")+e.Message;
                TemplateTrace(mode+" · "+femStage+" · "+last);
                string msg=e.Message.ToLowerInvariant();
                if(accepted || File.Exists(path) || nx==null || nx.ErrorCode==906 ||
                   !(nx.ErrorCode==3815003 || msg.Contains("template") || msg.Contains("템플릿") || msg.Contains("템플레이트"))) throw;
            }
        }
        throw new InvalidOperationException("NX FileNew · "+MetricSpaceFile+" · "+last+" · "+FileAt("template-search.txt"));
    }
    static FemPart CreateThermalDocument(string path,string selected,string key,string mode,ref bool accepted)
    {
        var creator=session.Parts.FileNew();
        bool committed=false;
        try
        {
            bool native=mode.StartsWith("native-",StringComparison.Ordinal);
            string app=native ? "NX default" : "FemTemplate";
            TemplateTrace("시도 · "+mode+" · "+app+" · "+key);
            if(!native) creator.ApplicationName=app;
            creator.UseBlankTemplate=false;
            creator.Units=NXOpen.Part.Units.Millimeters;
            if(mode=="presentation"||mode=="catalog") creator.TemplatePresentationName=key;
            else creator.TemplateFileName=key;
            creator.MakeDisplayedPart=true;
            creator.NewFileName=path;
            // No interactive post-creation dialogs in run_journal.
            var post=creator.GetType().GetMethod("AllowTemplatePostPartCreationAction",new System.Type[]{typeof(bool)});
            if(post!=null) post.Invoke(creator,new object[]{false});
            Need(!creator.UseBlankTemplate && creator.Units==NXOpen.Part.Units.Millimeters,
                 "FileNew · CAE 템플릿 mm 단위 또는 빈 템플릿 설정 오류");
            Stage("CAE FEM FileNew · "+app+" · "+selected);
            FemPart result=creator.Commit() as FemPart;
            accepted=true;
            committed=true;
            Need(result!=null && SamePath(result.FullPath,path) && result.PartUnits==BasePart.Units.Millimeters,
                 "Space Systems Thermal 템플릿 FEM 형식, 경로 또는 단위 불일치");
            TemplateTrace("선택 완료 · "+mode+" · "+app+" · "+key);
            File.WriteAllText(FileAt("sweep-cae-template.txt"),app+"|Millimeters|"+selected,Encoding.UTF8);
            return result;
        }
        catch (System.Reflection.TargetInvocationException error)
        {
            if (error.InnerException!=null) throw error.InnerException;
            throw;
        }
        finally { ReleaseBuilder(creator.Destroy,committed,"CAE FEM FileNew"); }
    }

    static void Create()
    {
        Need(IsSpaceThermal(Val("Solver")) && Norm(Val("Analysis"))=="THERMAL",
             "Space Systems Thermal · Solver 설정 오류");
        string path=Val("Output");
        Need(!String.IsNullOrWhiteSpace(path) && path.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)
             && !File.Exists(path),"새 FEM 출력 경로를 확인하세요.");
        Need(!String.Equals(Path.GetFileNameWithoutExtension(path),Path.GetFileNameWithoutExtension(Val("WorkPart")),
                            StringComparison.OrdinalIgnoreCase),"FEM과 I_PRT가 같은 기본 이름을 사용합니다.");
        Stage("I_PRT 열기 · "+Val("WorkPart"));
        Part master = Open(Val("WorkPart"));

        var geometry = new List<Body>();
        foreach (Body body in master.Bodies.ToArray())
            if (body.IsSolidBody && !body.IsOccurrence) geometry.Add(body);
        Need(geometry.Count>0,"I_PRT에 자체 Solid가 없습니다.");
        Stage("Space Systems Thermal · 전체 Solid "+geometry.Count+"개 · "+path);
        FemPart fem=ThermalTemplate(path);
        Stage("FEM 생성 옵션 · "+geometry.Count+" Body");
        using (FemSynchronizeOptions sync = fem.NewFemSynchronizeOptions())
        using (FemCreationOptions opt = fem.NewFemCreationOptions())
        {
            opt.SetAutoGenIdeal(false);
            opt.SetCadData(master,"");
            sync.SetAllSynchronizeFlags(false);
            opt.SetGeometryOptions(FemCreationOptions.UseBodiesOption.SelectedBodies,geometry.ToArray(),sync);
            opt.SetSolverOptions(Val("Solver"),Val("Analysis"),BaseFemPart.AxisymAbstractionType.None);
            opt.SetDescription(new string[0]);
            Stage("FinalizeCreation");
            fem.FinalizeCreation(opt);
        }
        Need(SamePath(fem.FullPath,path),"FEM 생성 경로 불일치");
        Stage("FEM 작업 파트 지정");
        fem.SetFemAsWork();
        ThermalReadback(fem,false);

        using(PartSaveStatus saved=fem.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.True)){
            Need(saved==null||(saved.NumberUnsavedParts==0&&saved.NumberUnsavedObjects==0),"FEM 저장 실패");
        }
        Need(File.Exists(path)&&new FileInfo(path).Length>0,"FEM 파일 확인 실패");
    }
    public static void Main(string[] args){
        try{
            foreach(string row in File.ReadAllLines(FileAt("job.ini"),Encoding.UTF8)){
                int p=row.IndexOf('=');
                if(p>0)cfg[row.Substring(0,p)]=row.Substring(p+1);
            }
            session=Session.GetSession();
            Create();
            File.WriteAllText(FileAt("complete.txt"),Val("Nonce"),Encoding.UTF8);
        }catch(Exception ex){
            Exception root=ex.GetBaseException();
            var nx=root as NXException;
            File.WriteAllText(FileAt("failure.txt"),femStage+" · "+(nx==null?"":"NX "+nx.ErrorCode+" · ")+root.Message,Encoding.UTF8);
        }
    }
}
