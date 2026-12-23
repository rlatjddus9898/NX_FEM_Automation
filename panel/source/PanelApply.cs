using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Linq;
using System.Text;
namespace PanelCore
{
public partial class Flow
{
    static string Dig(string path){return Job.Version(path).Split('-')[0];}
    internal string LastPanelFolder="",OpticalWarning="";
    internal string RadiationStatus="",CollectorWarning="";
    internal bool ShellOpticsVerified {get; private set;}
    internal bool IncludeNullShell=true;
    internal Action<string> LayerProgress=delegate {};
    internal int LayerPercent {get; private set;}
    void LayerAt(int pc,string message)
    {
        LayerPercent=pc;
        LayerProgress(message);
    }
    internal int NullShellFaces {get;private set;}
    internal bool RetriedOptics {get;private set;}
    internal string PanelSummary
    {
        get
        {
            return "열물성 3층 확인 · "+(ShellOpticsVerified?"양면 광학값 확인":"광학값 미확인")+
                (NullShellFaces>0?" · Null Shell "+NullShellFaces.ToString("N0",CultureInfo.InvariantCulture)+"개 · Top 광학 확인":"")+
                (CollectorWarning==""?"":" · "+CollectorWarning);
        }
    }

    // Shared by the FEM tab and the editable properties tab. A second pass
    // starts from the paired, uncoated QUAD snapshot, never on the coated mesh.
    internal string FinishPanel(Job j,LayerSpec spec)
    {
        Cancelled();
        RetriedOptics=false;
        string first=ApplyPanel(j,spec);
        if(ShellOpticsVerified || OpticalWarning=="" || UsedCoatRecovery)return first;
        Cancelled();j.CheckMesh();
        string warning=OpticalWarning,rad=RadiationStatus,names=CollectorWarning,version=j.FemHash;
        int nulls=NullShellFaces;
        RetriedOptics=true;
        LayerAt(93,"광학값 미확인 · 상하부 광학 카드를 분리해 다시 적용");
        try
        {
            // Isolated mode requires full optical readback before publishing.
            return LayerStep(j,spec,false,false,first,first);
        }
        catch(OperationCanceledException){throw;}
        catch(Exception ex)
        {
            if(version!=j.FemHash || stop)throw;
            j.CheckMesh();
            string second=LastPanelFolder;
            LastPanelFolder=first;OpticalWarning=warning;RadiationStatus=rad;
            CollectorWarning=names;NullShellFaces=nulls;ShellOpticsVerified=false;
            var detail="광학 카드 분리 재시도 실패 · 1차 검증 결과 유지 · "+ex.Message;
            log(detail);
            try{File.WriteAllText(Path.Combine(first,"optics-retry.txt"),detail+Environment.NewLine+second,Encoding.UTF8);}
            catch(IOException){}
            catch(UnauthorizedAccessException){}
            return first;
        }
    }
    static readonly Dictionary<string,string> opticalReasons=new Dictionary<string,string>{
        {"NO_SLOT","광학 연결 필드 없음"},{"CONTROL","복사 설정 확인 실패"},
        {"CARD","광학 카드 연결 실패"},{"FIELDS","광학 수치 필드 없음"},
        {"AMBIGUOUS","광학 필드 후보 중복"},{"UNSUPPORTED","지원되지 않는 필드 형식"},
        {"PARTIAL","일부 광학값 미확인"}
    };
    // Diagnosis is supplementary. A missing file cannot change the measured
    // mask, and raw field names, paths and exception text never enter the popup.
    static string[] OptionalOpticalLines(string run,string file)
    {
        var path=Path.Combine(run,file);
        try
        {
            if(File.Exists(path))return File.ReadAllLines(path);
        }
        catch(IOException){}
        catch(UnauthorizedAccessException){}
        return new string[0];
    }
    static string[][] OpticalDiagnostics(string run,string file,string header,int columns)
    {
        var lines=OptionalOpticalLines(run,file);
        if(lines.Length>0 && lines[0]==header)
            return lines.Skip(1).Select(s=>s.Split('\t')).Where(r=>r.Length==columns).ToArray();
        return new string[0][];
    }
    static string CardReason(string[][] cards,string layer)
    {
        var rows=cards.Where(r=>r[0]==layer).ToArray();
        if(rows.Length!=1)return "";
        var row=rows[0];
        string reason;
        switch(row[1])
        {
            case "DISCOVERY":reason="사용 가능한 광학 카드 형식 없음";break;
            case "CREATE":reason="광학 카드 생성 실패";break;
            case "COPY":reason="광학 카드 복제 실패";break;
            case "SLOT":reason="광학 카드 연결 미확인";break;
            default:return "";
        }
        int tries,error=0;
        if(!int.TryParse(row[3],NumberStyles.None,CultureInfo.InvariantCulture,out tries)||
            row[2]!="-" && !int.TryParse(row[2],NumberStyles.AllowLeadingSign,CultureInfo.InvariantCulture,out error))return "";
        return "["+row[1]+"] "+reason+(tries>0?" · "+tries+"회 시도":"")+(error==0?"":" · NX "+error);
    }
    static string CardSources(string run)
    {
        var result=new List<string>();
        switch(OptionalOpticalLines(run,"optical-catalog-code.txt").FirstOrDefault())
        {
            case "MISSING":result.Add("설치 카탈로그 없음");break;
            case "EMPTY":result.Add("카탈로그에 호환 카드 없음");break;
            case "ERROR":result.Add("카탈로그 조회 실패");break;
            case "READY":result.Add("카탈로그 카드 형식 확인");break;
        }
        switch(OptionalOpticalLines(run,"optical-native-code.txt").FirstOrDefault())
        {
            case "EMPTY":result.Add("NX에서 호환 형식을 찾지 못함");break;
            case "ERROR":result.Add("NX 카드 형식 조회 실패");break;
            case "READY":result.Add("NX에서 카드 형식 확인");break;
        }
        return String.Join(" · ",result);
    }
    static string[] CheckNames(string run,LayerSpec spec,string phase,bool isolated)
    {
        string[] layers={"CORE","UPPER","LOWER"};
        string[] names={spec.Core.Name,"facesheet_upper","facesheet_lower"};
        var materials=new[]{spec.Core,spec.Upper,spec.Lower};
        var rows=File.ReadAllLines(Path.Combine(run,"layer-names-"+phase+".tsv"));
        var connections=File.ReadLines(Path.Combine(run,"material-"+phase+".tsv")).Skip(1)
            .Select(line=>line.Split('\t')).ToArray();
        if(rows.Length<4 || rows[0]!="layer\tmaterial\tcollector")
            throw new InvalidDataException("컬렉터 이름 검사 기록 누락");
        var data=rows.Skip(1).OrderBy(line=>line,StringComparer.Ordinal).ToArray();
        foreach(string line in data)
        {
            var cells=line.Split('\t');
            int i=Array.IndexOf(layers,cells[0]);
            if(i<0 || cells.Length!=3 || cells[1]!=materials[i].Name ||
               (cells[2]!=names[i] && !(isolated && cells[2]=="NOT_CHECKED")))
                throw new InvalidDataException("저장된 컬렉터 이름 불일치 · "+cells[0]);
        }
        foreach(string layer in layers)
        {
            int actual=data.Count(row=>row.StartsWith(layer+"\t",StringComparison.Ordinal));
            int expected=connections.Where(c=>c[0]==layer).Select(c=>c[1]).Distinct().Count();
            if(actual==0 || actual!=expected)throw new InvalidDataException(layer+" 컬렉터 수 확인 실패");
        }
        return data;
    }
    static string NullShellTypeName(string value)
    {
        string name=new string(value.ToUpperInvariant().Where(Char.IsLetterOrDigit).ToArray());
        if(name.StartsWith("2D",StringComparison.Ordinal))name=name.Substring(2);
        name=name.Replace("QUAD4","QUAD");
        switch(name)
        {
            case "NULLSHELL":case "SHELLNULL":case "QUADNULLSHELL":case "NULLQUADSHELL":
            case "NULLSHELLQUAD":case "SHELLQUADNULL":case "SHELLNULLQUAD":case "QUADSHELLNULL":
            case "QUADNULL":case "NULLQUAD":return name;
            default:throw new InvalidDataException("Null Shell 요소 형식 불일치 · "+value);
        }
    }
    static string[] NullShellReceipt(string run,string phase,int expected)
    {
        string file=Path.Combine(run,"null-shell-"+phase+".tsv");
        if(!File.Exists(file))throw new InvalidDataException("Null Shell 검증 기록 누락 · "+phase);
        var lines=File.ReadAllLines(file);
        if(lines.Length!=2 || lines[0]!="type\tfaces\tmeshes\tcollectors")
            throw new InvalidDataException("Null Shell 검증 기록 형식 오류 · "+phase);
        var values=lines[1].Split('\t');
        int faces,meshes,collectors;
        if(values.Length!=4 ||
            !int.TryParse(values[1],NumberStyles.None,CultureInfo.InvariantCulture,out faces) || faces!=expected || faces<=0 ||
            !int.TryParse(values[2],NumberStyles.None,CultureInfo.InvariantCulture,out meshes) || meshes<=0 || meshes>faces ||
            !int.TryParse(values[3],NumberStyles.None,CultureInfo.InvariantCulture,out collectors) || collectors<=0 || collectors>meshes)
            throw new InvalidDataException("Null Shell 자유면 또는 메시·컬렉터 수 불일치 · "+phase+" · 예상 자유면 "+expected);
        values[0]=NullShellTypeName(values[0]);
        return values;
    }
    static string CheckNullShell(string run,int expected)
    {
        var updated=NullShellReceipt(run,"updated",expected);
        if(!updated.SequenceEqual(NullShellReceipt(run,"readback",expected)))
            throw new InvalidDataException("FEM 재열기 후 Null Shell 요소 형식 또는 개수 변경");
        return " · Null Shell 자유면 "+expected+"개 · 메시 "+updated[2]+"개 · 컬렉터 "+updated[3]+"개 확인";
    }
    string CheckRadiation(string run,int[] counts)
    {
        var core=File.ReadAllLines(Path.Combine(run,"core-radiation.tsv")).Select(line=>line.Split('\t')).ToArray();
        var shell=File.ReadAllLines(Path.Combine(run,"shell-radiation.tsv")).Select(line=>line.Split('\t')).ToArray();
        if(core.Length!=counts[0] || core.Any(a=>a.Length!=2 || (a[0]=="OFF"?a[1]=="":a[0]!="NOT_EXPOSED")) ||
           shell.Length!=counts[1]+counts[2] || shell.Any(a=>a.Length!=3 ||
            (a[1]=="TOP"?a[2]=="":a[1]!="UNCONFIRMED" && a[1]!="NOT_EXPOSED")) ||
           shell.Count(a=>a[0]=="UPPER")!=counts[1] || shell.Count(a=>a[0]=="LOWER")!=counts[2])
            throw new InvalidDataException("Radiation 검증 결과가 올바르지 않습니다.");
        int off=core.Count(a=>a[0]=="OFF"),top=shell.Count(a=>a[1]=="TOP");

        int typed=shell.Count(a=>a[1]=="TOP" && a[2].Split(new[]{" | "},StringSplitOptions.None)
            .Any(path=>path.EndsWith("=1",StringComparison.Ordinal)));
        var unknown=shell.Where(a=>a[1]!="TOP").Select(a=>a[0]).Distinct().ToArray();
        if(unknown.Length>0)CollectorWarning="Radiation Top 미확인 · "+String.Join(", ",unknown);
        return "Radiation · 코어 OFF "+off+"/"+core.Length+" · 상하 셸 TOP "+top+"/"+shell.Length+
            (typed==0?"":" · Radiation Type=1 확인 "+typed+"/"+shell.Length)+
            (off==core.Length && top==shell.Length?"":" · 선택 필드 미노출 또는 미확인 항목 있음");
    }
    static string OpticalSummary(string mask,string run,int[] counts,int[] coverage)
    {
        var fields=mask.Split(',');
        if(fields.Length!=3||fields[0]!="0")throw new InvalidDataException("광학 검사 결과 누락");
        var labels=new[]{"코어","상부","하부"};
        var keys=new[]{"CORE","UPPER","LOWER"};
        var reasons=OpticalDiagnostics(run,"optical-diagnostics.tsv","layer\tcollectorTag\tmeshTag\tmask\tcode\tdetail",6);
        var cards=OpticalDiagnostics(run,"optical-card-status.tsv","layer\tcode\tnxError\tattempts",4);
        bool cardIssue=false;
        var result=new List<string>();
        for(int i=1;i<3;i++)
        {
            int n;
            if(!int.TryParse(fields[i],out n)||n<0||n>3)throw new InvalidDataException("광학 검사 결과 오류");
            if(n==0)continue;
            var rows=reasons.Where(r=>r[0]==keys[i] && r[1]!="" && r[2]!="" &&
                (r[3]=="1"||r[3]=="2"||r[3]=="3") && opticalReasons.ContainsKey(r[4])).ToArray();
            int missing=counts[i]-coverage[4*(i-1)];
            string detail="[PARTIAL] 세부 진단 없음";
            if(rows.Length==missing && missing<=counts[i] && rows.Select(r=>r[2]).Distinct().Count()==missing &&
               rows.Aggregate(0,(bits,r)=>bits|(r[3][0]-'0'))==n)
            {
                var codes=rows.GroupBy(r=>r[4]).OrderByDescending(g=>g.Count()).ThenBy(g=>g.Key,StringComparer.Ordinal).ToArray();
                string code=codes[0].Key;
                cardIssue|=code=="CARD";
                detail=code=="CARD"?CardReason(cards,keys[i]):"";
                if(detail=="")detail="["+code+"] "+opticalReasons[code];
                if(codes.Length>1)detail+=" 외 "+(codes.Length-1)+"종";
            }
            result.Add(labels[i]+" "+(n==1?"흡수율":n==2?"방사율":"흡수율·방사율")+
                (missing<0?"":" · 메시 "+missing+"/"+counts[i]+"개")+" · "+detail);
        }
        if(cardIssue)
        {
            string sources=CardSources(run);
            if(sources!="")result.Add(sources);
        }
        return String.Join(Environment.NewLine,result);
    }
    static int[] CheckValues(string path,LayerSpec spec,string opticalPath,string mask,out int[] coverage)
    {
        var labels=new[]{"CORE","UPPER","LOWER"};
        var materials=new[]{spec.Core,spec.Upper,spec.Lower};
        var counts=new int[3];
        var pending=new Dictionary<string,string>();
        foreach(string line in File.ReadLines(path).Skip(1))
        {
            var row=line.Split('\t');
            int side=Array.IndexOf(labels,row[0]);
            if(side<0 || row.Length!=12 || row[1]=="" || row[2]=="" || row[11].Trim()=="")
                throw new InvalidDataException("메시 물성 검증 기록 형식 오류 · "+path);
            var m=materials[side];
            if(row[3]!=m.Name)
                throw new InvalidDataException("재료명 확인 실패 · "+labels[side]);
            var expected=new[]{m.Thickness,m.Rho,m.Cp,m.Kx,m.Ky,m.Kz};
            for(int i=side==0?1:0;i<expected.Length;i++)
            {
                double v;
                if(!Double.TryParse(row[4+i],NumberStyles.Float,CultureInfo.InvariantCulture,out v)
                   || !(Math.Abs(v-expected[i])<=1e-7*Math.Max(1e-8,Math.Abs(expected[i]))))
                    throw new InvalidDataException(labels[side]+" 물성 검증 기록 불일치 · "+row[4+i]);
            }
            if(side!=0)
            {
                if(pending.ContainsKey(row[2]))throw new InvalidDataException("셸 메시 중복 · "+row[2]);
                pending.Add(row[2],row[0]+"\t"+row[1]);
            }
            counts[side]++;
        }
        if(counts.Any(n=>n==0))throw new InvalidDataException("코어·상부·하부 중 물성 검증 기록 누락");
        // Tags may be reassigned on reopen. Join within each NX session and
        // compare the count of each missing-field combination across sessions.
        coverage=new int[8];
        var absent=new int[3];
        if(File.ReadLines(opticalPath).FirstOrDefault()!="layer\tcollectorTag\tmeshTag\tface\tsolar\tIR\tmissingMask\tlinks")
            throw new InvalidDataException("셸 광학 검증 기록 형식 오류 · "+opticalPath);
        foreach(string line in File.ReadLines(opticalPath).Skip(1))
        {
            var row=line.Split('\t');
            int side=Array.IndexOf(labels,row[0]),bits;
            string target;
            if(side<1 || row.Length!=8 || row[3]!="TOP" || !pending.TryGetValue(row[2],out target)
                || target!=row[0]+"\t"+row[1] || !int.TryParse(row[6],NumberStyles.None,CultureInfo.InvariantCulture,out bits)
                || bits>3 || (bits!=3 && String.IsNullOrWhiteSpace(row[7])))
                throw new InvalidDataException("셸 광학 연결 검증 실패 · "+opticalPath);
            pending.Remove(row[2]);
            var m=materials[side];
            for(int i=0;i<2;i++)
            {
                string cell=row[4+i];
                double expected=i==0?m.Alpha:m.Emissivity,v;
                if((bits&(1<<i))!=0 ? cell!="-" :
                    !Double.TryParse(cell,NumberStyles.Float,CultureInfo.InvariantCulture,out v)
                    || !(v>=0 && v<=1 && Math.Abs(v-expected)<=1e-7*Math.Max(1e-8,expected)))
                    throw new InvalidDataException(row[0]+(i==0?" 태양 흡수율":" 적외선 방사율")+" 불일치 · "+cell);
            }
            absent[side]|=bits;
            coverage[4*(side-1)+bits]++;
        }
        if(pending.Count!=0 || !mask.EndsWith(","+absent[1]+","+absent[2],StringComparison.Ordinal))
            throw new InvalidDataException("셸 광학 검증 누락 또는 적용 상태 불일치 · "+opticalPath);
        return counts;
    }
    internal string PrepareSheets(Job j,double offset)
    {
        var a=LayerSpec.Defaults();a.Offset=offset;
        return LayerStep(j,a,true);
    }
    // Only an actual failure from a property journal may request a new session.
    // Do not retry a failed Save publication, a cancellation or a mesh operation.
    sealed class CoatObjectError:Exception
    {
        internal CoatObjectError(string message,Exception cause):base(message,cause){}
    }
    static bool OpticalNameFailure(string text)
    {
        return text!=null && (text.Contains("광학 카드 이름 처리 실패") ||
               text.Contains("광학 물성명 설정 실패") || text.Contains("광학 물성명 재확인 실패") ||
               text.Contains("공유 광학 카드 재조회 불일치"));
    }
    void RunCoat(string folder,string act,string source,string options,bool sheets)
    {
        try{Run(folder,act,source,"",true,options);}
        catch(OperationCanceledException){throw;}
        catch(Exception e)
        {
            if(sheets || StorageTrailer(e.Message))throw;
            Cancelled();
            string detail=OptionalOpticalLines(folder,"coat-om.txt").FirstOrDefault()??"";
            bool om=InvalidCoatObject(detail);
            bool canRetryName=(act=="coat" || act=="coatcheck") &&
                options.Contains("LayerPhase=Properties") && !options.Contains("CoatProfile=Isolated");
            bool nameFailure=false;
            for(Exception cause=e;cause!=null;cause=cause.InnerException)
            {
                if(cause is OperationCanceledException || StorageTrailer(cause.Message))throw;
                om|=InvalidCoatObject(cause.Message);
                nameFailure|=OpticalNameFailure(cause.Message);
            }
            if(!om && canRetryName && (nameFailure ||
                OptionalOpticalLines(folder,"panel-issues.txt").Any(OpticalNameFailure)))
                throw new CoatObjectError(act+" · 광학 카드 표시 이름 · "+e.Message,e);
            if(!om && folder==reuseFolder && act=="coat" && canRetryName && !stop)
            {
                Performance99.Forget(discoveryKey);
                throw new CoatObjectError("광학 필드 재조회 · "+e.Message,e);
            }
            if(!om)
            {
                string shortNote=OptionalOpticalLines(folder,"null-shell-failure.txt").FirstOrDefault()??"";
                if(shortNote=="")throw;
                if(shortNote.Length>360)shortNote=shortNote.Substring(0,360)+"…";
                throw new InvalidDataException(shortNote+" · 기존 FEM 유지",e);
            }
            if(detail=="")detail=ReadStage(Path.Combine(folder,act+".stage"));
            throw new CoatObjectError(act+" · "+(detail==""?"":detail+" · ")+e.Message,e);
        }
    }
    internal bool UsedCoatRecovery {get;private set;}
    internal string ApplyPanel(Job j,LayerSpec spec)
    {
        UsedCoatRecovery=false;
        spec.Check();
        LayerAt(5,"상하 2D QUAD4 표피와 오프셋 확인");
        string prepared=LayerStep(j,spec,true,true);
        try{return LayerStep(j,spec,false,false,prepared);}
        catch(CoatObjectError first)
        {
            if(reuseFolder!="" && LastPanelFolder==reuseFolder)Performance99.Forget(discoveryKey);
            // Detach retries restart at core.bak. For a property failure the only
            // permissible input is the verified, unmodified two-shell snapshot.
            string previous=LastPanelFolder;
            Cancelled();j.CheckMesh();
            log("Coat · NX 객체 또는 광학 카드 이름 오류 · 검증된 양면 셸에서 호환 방식으로 재시도");
            try
            {
                string path=LayerStep(j,spec,false,false,prepared,previous);
                UsedCoatRecovery=true;
                return path;
            }
            catch(OperationCanceledException){throw;}
            catch(Exception retry)
            {
                throw new Exception("Coat 호환 재시도 실패 · "+retry.Message+
                    Environment.NewLine+"호환 기록 "+LastPanelFolder+Environment.NewLine+"최초 오류 · "+first.Message+Environment.NewLine+"최초 기록 "+previous,retry);
            }
        }
    }
    const string CoatRevision="SST-Shell-FreeFaces-1";
    string LayerStep(Job j,LayerSpec spec,bool sheets,bool forProperties=false,string prepared=null,string recoverFrom=null)
    {
        using(TimingTarget(j.Fem))
            return RunLayerStep(j,spec,sheets,forProperties,prepared,recoverFrom);
    }
    string RunLayerStep(Job j,LayerSpec spec,bool sheets,bool forProperties,string prepared,string recoverFrom)
    {
        bool isolated=recoverFrom!=null;
        LastPanelFolder=OpticalWarning=RadiationStatus=CollectorWarning="";
        ShellOpticsVerified=false;NullShellFaces=0;
        bool verified=false;
        j.CheckMesh();spec.Check();
        var ci=CultureInfo.InvariantCulture;
        bool nullShell=!sheets && IncludeNullShell;
        var fem=j.Fem;
        var root=ResultPaths.Layers(fem);
        var run=Fresh(root,"NX");
        LastPanelFolder=run;
        string staged=Path.Combine(run,ResultPaths.WorkingFem(j));
        string backup=Path.Combine(run,"previous.fem.bak");
        string baseFile=fem,mesh=null;
        string gap=spec.Offset.ToString("R",ci);
        // CheckMesh just verified this exact digest, including last write time.
        string current=j.FemHash.Split('-')[0],baseDigest=current,meshDigest=null;
        // Regeneration starts at the verified, uncoated snapshot only when the
        // last successfully published file is byte-for-byte unchanged.
        // An upgrade of existing sheets is staged privately until the property
        // check also succeeds. Only this invocation may consume its receipt.
        var receipts=sheets?Directory.GetFiles(root,"published.txt",SearchOption.AllDirectories):
            new[]{Path.Combine(prepared,File.Exists(Path.Combine(prepared,"staged-sheets.txt"))?
                "staged-sheets.txt":"published.txt")};
        foreach(var file in receipts)
        {
            string[] x=File.ReadAllLines(file);
            if(x.Length!=3 || x[0]!=current || x[2]!=j.Hash)continue;
            string original=Path.Combine(Path.GetDirectoryName(file),"core.bak");
            if(!File.Exists(original)||Dig(original)!=x[1])continue;
            baseFile=original;baseDigest=x[1];
            var prior=Path.GetDirectoryName(file);
            var receipt=Path.Combine(prior,"sheets.txt");
            if(!File.Exists(receipt))continue;
            var proofRow=File.ReadAllLines(receipt);
            if(proofRow.Length!=3||proofRow[0]!=gap||proofRow[2]!=CoatRevision)continue;
            string snapshot=Path.Combine(prior,"sheets.bak");
            if(!File.Exists(snapshot)||Dig(snapshot)!=proofRow[1])continue;
            if(sheets)
            {
                Directory.Delete(run);LastPanelFolder=prior;
                log("검증된 상하 표피 재사용 · 메시 중복 해석 생략");
                return prior;
            }
            mesh=snapshot;meshDigest=proofRow[1];break;
        }
        FaceLayers model=null;
        try
        {
            // Delay parsing the full HEXA8 connectivity until a cache miss.
            model=FaceLayers.Build(j.Folder,IsVerifiedPanel(j.Ideal)?Design.Read(j.Ideal+".panel-boundary").f:null,spec,nullShell);
            if(isolated)
                File.WriteAllText(Path.Combine(run,"coat-recovery.txt"),
                    (RetriedOptics?"광학값 미확인 기록 ":"최초 오류 기록 ")+recoverFrom+Environment.NewLine+
                    "호환 재시도 · 검증된 양면 셸 사본 · 상하 광학 카드 분리 · 빌더로 컬렉터명 지정 · 광학 카드 이름 편집 생략"+Environment.NewLine,Encoding.UTF8);
            File.Copy(baseFile,Path.Combine(run,"core.bak"));
            if(baseDigest!=Dig(Path.Combine(run,"core.bak")))throw new IOException("코어 백업 불일치");
            if(!sheets && mesh==null)throw new IOException("검증된 상하 2D 메시 사본 누락");
            File.Copy(mesh??baseFile,staged);
            string core=Dig(staged);
            if(core!=(meshDigest??baseDigest))throw new IOException("작업 사본 확인 실패");
            string plus=SweepReferences(j)+"WorkPart="+ResultPaths.Model(j.Ideal)+"\r\nNativeSweep=True\r\n";
            plus+="LayerX="+model.axes.x+"\r\nLayerY="+model.axes.y+"\r\nLayerZ="+model.axes.z+"\r\n";
            plus+="LayerGap="+spec.Offset.ToString("R",ci)+"\r\n";
            plus+="LayerPhase="+(sheets?"Sheets":"Properties")+"\r\n";
            if(nullShell)plus+="NullShell=True\r\n";
            if(isolated)plus+="CoatProfile=Isolated\r\n";
            int index=0;
            if(!sheets)
            foreach(var m in new[]{spec.Core,spec.Upper,spec.Lower})
            {
                plus+="Name"+index+"="+m.Name+"\r\nLayer"+index+"="+String.Join(",",
                    new[]{m.Thickness,m.Rho,m.Cp,m.Kx,m.Ky,m.Kz,m.Alpha,m.Emissivity}.Select(v=>v.ToString("R",ci)))+"\r\n";
                index++;
            }
            using(var f=new StreamWriter(Path.Combine(run,"panel.csv"),false,Encoding.UTF8))
            {
                for(int i=0;i<model.coreNodes;i++)f.WriteLine("N,"+model.labels[i]+","+model.points[i]);
                int[] link=new int[model.points.Count];
                foreach(var row in model.links)link[row[2]]=row[1];
                for(int i=0;i<model.cells.Count;i++)
                {
                    int side=model.layers[i];
                    f.WriteLine(side+","+model.elem[i]+","+String.Join(",",model.cells[i].Select(n=>model.labels[side==0?n:link[n]])));
                }
            }
            foreach(var key in new[]{"nx-mating.txt","sweep-template.txt"})
                File.Copy(Path.Combine(j.Folder,key),Path.Combine(run,key));
            var templateFile=Path.Combine(j.Folder,"sweep-cae-template.txt");
            if(!sheets && File.Exists(templateFile))File.Copy(templateFile,Path.Combine(run,"sweep-cae-template.txt"));
            var proof="PASS|"+model.firstSheet+"|"+model.layers.Count(k=>k==1)+"|"+model.layers.Count(k=>k==2)+"|3";
            string[] modes={"explicit","copy","new","auto"};
            for(int attempt=0;attempt<modes.Length;attempt++)
            {
                string mode=modes[attempt];
                string work=attempt==0?run:Path.Combine(run,"retry_"+mode);
                if(attempt!=0)
                {
                    Directory.CreateDirectory(work);
                    foreach(var file in new[]{"nx-mating.txt","sweep-template.txt","panel.csv"})
                        File.Copy(Path.Combine(run,file),Path.Combine(work,file));
                    staged=Path.Combine(work,ResultPaths.WorkingFem(j));
                    File.Copy(Path.Combine(run,"core.bak"),staged);
                    if(Dig(staged)!=core)throw new IOException("코어 복사본 불일치");
                }
                try
                {
                    LayerAt(sheets?(forProperties?12:25):40,sheets?"상하부 2D QUAD4 표피 생성":"3D 코어와 양면 표피의 열물성 · 표피 Optical Property 적용");
                    RunCoat(work,"coat",staged,plus+"DetachMode="+mode+"\r\n",sheets);
                    File.AppendAllText(Path.Combine(run,"attempts.txt"),mode+" OK\r\n");
                    break;
                }
                catch(OperationCanceledException){throw;}
                catch(Exception e)
                {
                    File.AppendAllText(Path.Combine(run,"attempts.txt"),mode+" FAIL "+e.Message+"\r\n");
                    if(!sheets || !File.Exists(Path.Combine(work,"detach.failed")) || attempt==modes.Length-1)throw;
                    j.CheckMesh();
                }
            }
            bool jointRead=false;
            string active=Path.GetDirectoryName(staged);
            string expectedOptics=sheets?"":File.ReadAllText(Path.Combine(active,"optics-set.txt")).Trim();
            if(nullShell)
            {
                // A fresh NX session only opens the private, newly saved property copy.
                string previous=Dig(staged);
                if(active!=run || previous==core)throw new InvalidDataException("물성 적용 사본 저장 실패");
                string plan=Path.Combine(run,"null-plan.tsv");
                if(!File.Exists(plan) || File.ReadLines(plan).Count()!=model.nullFaces || model.nullFaces<=0)
                    throw new InvalidDataException("코어 전체 자유면 수 불일치 · 기존 FEM 유지");
                File.WriteAllText(Path.Combine(run,"nullcoat.input"),Path.GetFullPath(staged),Encoding.UTF8);
                LayerAt(58,"3D 코어 자유면 "+model.nullFaces+"개 · Surface Coat → 2D Null Shell");
                RunCoat(run,"nullcoat",staged,plus,false);
                if(Dig(staged)==previous)throw new InvalidDataException("Null Shell 저장 실패 · 기존 FEM 유지");
                NullShellReceipt(run,"updated",model.nullFaces);
                jointRead=ApplyNullOptics(j,run,staged,model.nullFaces,spec.NullAlpha,spec.NullEmissivity,!isolated);
                if(jointRead)plus+="CheckNullOptics=True\r\n"+NullSettings(model.nullFaces,spec.NullAlpha,spec.NullEmissivity);
            }
            string after=Dig(staged);
            if(after==core)throw new InvalidDataException("NX가 변경 사항을 저장하지 않았습니다.");
            LayerAt(sheets?(forProperties?27:80):90,sheets?"표피 저장본 재열기":"FEM 재열기 · 열물성, 광학값, Radiation"+(nullShell?", Null Shell 확인":" 확인"));
            RunCoat(run,"coatcheck",staged,plus,sheets);
            if(jointRead)
                CheckNullOpticalReceipt(Path.Combine(run,"null-optics-readback.tsv"),model.nullFaces,spec.NullAlpha,spec.NullEmissivity);
            if(sheets)
            {
                if(File.ReadAllText(Path.Combine(run,"sheets.result")).Trim()!=proof || Dig(staged)!=after)
                    throw new InvalidDataException("상하 QUAD4 재열기 검증 실패");
                File.WriteAllText(Path.Combine(run,"panel-status.txt"),"상하 QUAD4 저장 · Coat 대기",Encoding.UTF8);
            }
            else
            {
            var readOptics=File.ReadAllText(Path.Combine(run,"optics-read.txt")).Trim();
            if(expectedOptics!=readOptics)throw new InvalidDataException("NX 재열기 후 광학 카드 상태 변경");
            int[] beforeCoverage,afterCoverage;
            var updated=CheckValues(Path.Combine(run,"material-updated.tsv"),spec,Path.Combine(run,"shell-optics-updated.tsv"),expectedOptics,out beforeCoverage);
            var reloaded=CheckValues(Path.Combine(run,"material-readback.tsv"),spec,Path.Combine(run,"shell-optics-readback.tsv"),readOptics,out afterCoverage);
            if(!updated.SequenceEqual(reloaded) || !beforeCoverage.SequenceEqual(afterCoverage))
                throw new InvalidDataException("NX 재열기 후 층별 메시 수 또는 광학 적용 범위 변경");
            var names=CheckNames(run,spec,"updated",isolated);
            if(!names.SequenceEqual(CheckNames(run,spec,"readback",isolated)))
                throw new InvalidDataException("저장 후 컬렉터 이름 변경 · 기존 FEM 유지");
            RadiationStatus=CheckRadiation(run,reloaded);
            if(nullShell)RadiationStatus+=CheckNullShell(run,model.nullFaces)+" · "+NullOpticalSummary(spec.NullAlpha,spec.NullEmissivity);
            int skipped=names.Count(row=>row.EndsWith("\tNOT_CHECKED",StringComparison.Ordinal));
            if(skipped>0)CollectorWarning+=(CollectorWarning==""?"":" · ")+"컬렉터명 미확인 "+skipped+"개";
            RadiationStatus+=" · 컬렉터명 확인 "+(names.Length-skipped)+"/"+names.Length;
            if(CollectorWarning!="")RadiationStatus+=" · "+CollectorWarning;
            verified=afterCoverage[0]==reloaded[1] && afterCoverage[4]==reloaded[2];
            OpticalWarning=OpticalSummary(readOptics,run,reloaded,afterCoverage);
            if(isolated)
            {
                if(!verified || OpticalWarning!="" || readOptics!="0,0,0")
                    throw new InvalidDataException("기존 FEM 유지 · 호환 적용 후 양면 광학값 미확인 · "+OpticalWarning);
                if(File.ReadLines(Path.Combine(run,"shell-radiation.tsv")).Any(line=>line.Split('\t')[1]=="UNCONFIRMED"))
                    throw new InvalidDataException("기존 FEM 유지 · 호환 적용 후 셸 Radiation TOP 확인 실패");
                RadiationStatus+=" · 호환 적용 · 광학 카드 이름 편집 생략";
            }
            if(reuseFolder==run && (!verified || OpticalWarning!="" || CollectorWarning!=""))
                throw new CoatObjectError("광학 정보 재탐색 필요",new InvalidDataException("광학값 또는 컬렉터 미확인"));
            if(OpticalWarning!="")proof=proof.Replace("PASS|","PARTIAL|")+"|OPTICS_PENDING";
            if(File.ReadAllText(Path.Combine(run,"coatcheck.result")).Trim()!=proof || Dig(staged)!=after)
                throw new InvalidDataException("NX 재열기 검증 기록 불일치");
            File.WriteAllText(Path.Combine(run,"panel-status.txt"),"코어·상부·하부 열물성 재열기 검증 완료 · "+String.Join("/",reloaded)+" meshes · "+
                RadiationStatus+Environment.NewLine+(verified?"상하 2D 셸 광학값 재조회 완료":"광학 미확인"+Environment.NewLine+OpticalWarning),Encoding.UTF8);
            if(OpticalWarning!="")
                File.WriteAllLines(Path.Combine(run,"optics-requested.csv"),new[]{"layer,solar_absorptivity,ir_emissivity,missing_mask"}.Concat(
                    new[]{spec.Upper,spec.Lower}.Select((m,i)=>new[]{"UPPER","LOWER"}[i]+","+m.Alpha.ToString("R",ci)+","+m.Emissivity.ToString("R",ci)+","+readOptics.Split(',')[i+1])),Encoding.UTF8);
            }
            File.Copy(mesh??staged,Path.Combine(run,"sheets.bak"));
            if((meshDigest??after)!=Dig(Path.Combine(run,"sheets.bak")))throw new IOException("표피 백업 불일치");
            File.WriteAllLines(Path.Combine(run,"sheets.txt"),new[]{gap,meshDigest??after,CoatRevision});
            if(stop)throw new OperationCanceledException();
            if(sheets && forProperties && baseFile!=fem)
            {
                j.CheckMesh();
                File.WriteAllLines(Path.Combine(run,"staged-sheets.txt"),new[]{current,baseDigest,j.Hash});
                return run;
            }
            using(var guard=new FileStream(fem,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete))
            {
                j.CheckMesh();
                ResultPaths.Replace(staged,fem,backup);
            }
            try
            {
                string hash=Job.Version(fem);
                if(Dig(backup)!=current || hash.Split('-')[0]!=after)throw new IOException("FEM 교체 전후 해시 불일치");
                if(!sheets){spec.FemHash=hash;
                spec.Write(Path.Combine(run,"properties.xml"));}
                File.WriteAllLines(Path.Combine(run,"published.txt"),new[]{after,baseDigest,j.Hash});
                j.FemHash=hash;
            }
            catch
            {
                if(Dig(fem)==after) ResultPaths.Replace(backup,fem,Path.Combine(run,"unpublished.bak"));
                throw;
            }
            j.Record(sheets?"상하 QUAD4 저장 · Coat 대기 · "+run:"메시·열물성 저장 · "+
                RadiationStatus+" · "+(OpticalWarning==""?"셸 광학값 확인":"광학 미확인 · "+OpticalWarning.Replace(Environment.NewLine," / "))+" · "+run);
            ResultPaths.WriteLog(fem,Path.GetFileName(fem)+(sheets?" · 상하부 2D 생성 완료":verified?" · 물성 적용 완료 · "+RadiationStatus:" · 광학값 확인 필요 · "+OpticalWarning));
            if(!sheets && !isolated && verified && OpticalWarning=="" && CollectorWarning=="" && reuseFolder!=run)
                Performance99.Remember(discoveryKey,run);
            ShellOpticsVerified=verified;
            NullShellFaces=nullShell?model.nullFaces:0;
            if(!sheets)
            {
                try{File.WriteAllText(Path.Combine(run,"applied.txt"),PanelSummary,Encoding.UTF8);}
                catch(IOException){}
                catch(UnauthorizedAccessException){}
            }
            return run;
        }
        catch(Exception e)
        {
            try
            {
                if(!sheets && model!=null)
                    model.Export(Path.Combine(run,"reference_only"));
            }
            catch(Exception aux){log("참고 메시 내보내기 실패 · "+aux.Message);}
            File.WriteAllText(Path.Combine(run,"failure.txt"),e.ToString(),Encoding.UTF8);
            ResultPaths.WriteLog(fem,"물성 처리 중단 · "+e.Message);
            if(e is OperationCanceledException || e is CoatObjectError)throw;
            throw new Exception(e.Message+"\r\n검사 기록 "+run,e);
        }
    }
}
}
