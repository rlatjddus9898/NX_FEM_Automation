using Tag=System.Int32;
using System;
using System.IO;
using System.Text;
using System.Globalization;
using System.Collections.Generic;
using NXOpen;
using NXOpen.CAE;
using NXOpen.Utilities;
using PanelCore;
using Enumerable = PanelCore.JournalSeq;
using File = System.IO.File;
using Path = System.IO.Path;
using Session = NXOpen.Session;
public class RailCoat
{
    static string dir;
    static Dictionary<string,string> cfg=new Dictionary<string,string>();
    static string Val(string k){return cfg.ContainsKey(k)?cfg[k]:"";}
    static string FileAt(string k){return Path.Combine(dir,k);}
    static void Need(bool b,string why){if(!b)throw new Exception(why);}
    static void Log(string text){File.AppendAllText(FileAt("nx.log"),text+Environment.NewLine,Encoding.UTF8);}
    static void Stage(string text){Log(text);}
    static string R(double v){return v.ToString("R",CultureInfo.InvariantCulture);}
    static string Norm(string s){return new string(s.ToUpperInvariant().Where(k=>Char.IsLetterOrDigit(k)).ToArray()).Replace("³","3").Replace("²","2");}
    static bool SamePath(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}
    public static void Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        dir=Environment.GetEnvironmentVariable("RP_FEM_WORK");
        cfg.Clear();
        string phase="start";
        try
        {
            foreach(var line in File.ReadAllLines(FileAt("job.ini"),Encoding.UTF8))
            {
                int i=line.IndexOf('=');
                if(i>0)cfg.Add(line.Substring(0,i),line.Substring(i+1));
            }
            phase=Val("Phase");
            string path=Val("Target");
            Need(Path.GetExtension(path).ToLowerInvariant()==".fem","대상 FEM 확장자");
            var s=Session.GetSession();
            PartLoadStatus load;
            var f=s.Parts.OpenBaseDisplay(path,out load) as FemPart;
            if(load!=null)load.Dispose();
            Need(f!=null && SamePath(f.FullPath,path),"대상 FEM 열기 실패");
            if(!f.IsFullyLoaded){var q=f.LoadFully();if(q!=null)q.Dispose();}
            Need(f.IsFullyLoaded,"FEM 일부 로드");
            Need(SamePath(f.AssociatedCadPart==null?f.FullPathForAssociatedCadPart:f.AssociatedCadPart.FullPath,Val("WorkPart")),"I_PRT 연결 오류");
            var r=new LaminateRun{fem=f};
            if(phase=="Catalog")r.ProbeCatalog();
            else if(phase=="Native")r.ProbeNative();
            else
            {
                bool read=phase=="Check";
                Need(read||phase=="Apply","지원하지 않는 단계");
                r.BeginFields(read);
                string applied="";
                if(!read)
                {
                    r.SeparateGroups();
                    r.Properties(r.Read(false),true);
                    applied=r.OpticalStatus();
                    f.BaseFEModel.UpdateFemodel();
                }
                r.Properties(r.Read(false),false);
                Need(r.OpticalStatus()=="0,0,0","광학값 누락 · "+r.OpticalStatus());
                if(!read)Need(applied==r.OpticalStatus(),"갱신 후 광학 필드 구성 변경");
                string proof=FileAt("optics-set.txt");
                if(read)Need(File.ReadAllText(proof,Encoding.UTF8)==r.OpticalStatus(),"NX 재열기 후 광학 카드 상태 변경");
                File.WriteAllText(read?FileAt("optics-read.txt"):proof,r.OpticalStatus(),Encoding.UTF8);
                if(!read)
                {
                    using(PartSaveStatus save=f.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.False))
                        Need(save==null||save.NumberUnsavedParts==0&&save.NumberUnsavedObjects==0,"FEM 저장 오류");
                }
            }
            File.WriteAllText(Environment.GetEnvironmentVariable("RP_RESULT"),"OK "+phase+" · Shell",Encoding.UTF8);
        }
        catch(Exception e){File.WriteAllText(Environment.GetEnvironmentVariable("RP_RESULT"),"실패 단계 · 물성 "+phase+" · "+e.Message+Environment.NewLine+e,Encoding.UTF8);}
    }
    sealed class LaminateRun
    {
        internal FemPart fem;
        readonly bool isolated=Val("CoatProfile")=="Isolated";
        void Load(){}
        internal Dictionary<Tag,Mesh>[] Read(bool allowShared)
        {
            var groups=new[]{new Dictionary<Tag,Mesh>(),new Dictionary<Tag,Mesh>(),new Dictionary<Tag,Mesh>()};
            meshLabels.Clear();
            var regions=new Dictionary<Tag,string>();
            foreach(string row in File.ReadAllLines(FileAt("shell-labels.tsv"),Encoding.UTF8))
            {
                var a=row.Split('\t');
                int label=int.Parse(a[0]);
                var mesh=CurrentMesh(label);
                int side=Array.IndexOf(layerNames,a[1]);
                Need(side>0,"FLANGE / RIB");
                if(meshLabels.ContainsKey(mesh.Tag)){
                    Need(groups[side].ContainsKey(mesh.Tag),"하나의 Mesh에 플랜지와 보강면이 혼합됨");
                    continue;
                }
                meshLabels.Add(mesh.Tag,label);groups[side].Add(mesh.Tag,mesh);
                var id=mesh.MeshCollector.Tag;
                if(!allowShared && regions.ContainsKey(id))Need(regions[id]==a[1],"Collector 영역 혼합");
                regions[id]=a[1];
            }
            Need(groups[1].Count>0,"FLANGE 메시 누락");
            return groups;
        }
        internal void SeparateGroups()
        {
            var groups=Read(true);
            var destinations=new Dictionary<Tag,Dictionary<string,List<int>>>();
            for(int side=1;side<=2;side++)foreach(var entry in groups[side])
            {
                var id=entry.Value.MeshCollector.Tag;
                int anchor=meshLabels[entry.Key];
                string key=layerNames[side];
                if(!destinations.ContainsKey(id))destinations.Add(id,new Dictionary<string,List<int>>());
                if(!destinations[id].ContainsKey(key))destinations[id].Add(key,new List<int>());
                destinations[id][key].Add(anchor);
            }
            bool changed=false;
            var mgr=fem.BaseFEModel.MeshManager;
            foreach(var section in destinations.Values)
            {
                bool first=true;
                foreach(var labels in section.Values)
                {
                    if(first){first=false;continue;}
                    for(int i=0;i<labels.Count;i++)
                    {
                        var m=CurrentMesh(labels[i]);
                        object dest=i==0?OptCall(mgr,"MeshCollectorClone",m.MeshCollector):CurrentMesh(labels[0]).MeshCollector;
                        Need(dest!=null,"Collector 복제 실패");
                        m=CurrentMesh(labels[i]);
                        OptCall(mgr,"MoveMeshToNewCollector",m,true,m.MeshCollector,dest);
                    }
                    changed=true;
                }
            }
            if(changed)fem.BaseFEModel.UpdateFemodel();
        }
        readonly Dictionary<Tag,int> meshLabels=new Dictionary<Tag,int>();
        Mesh CurrentMesh(int label)
        {
            using(var map=fem.BaseFEModel.FeelementLabelMap)
            {
                var element=map.GetElement(label);
                Need(element!=null && element.Label==label,"현재 요소 조회 실패 · "+label);
                var mesh=element.Mesh;
                Need(mesh!=null && mesh.MeshCollector!=null,"현재 메시 또는 Collector 누락 · "+label);
                return mesh;
            }
        }
        // Resolve only rows enumerated by the current NX table. No external mapping file.
        readonly Dictionary<string,string> bindings=new Dictionary<string,string>();
        readonly Dictionary<Tag,Dictionary<string,string>> snapshots=new Dictionary<Tag,Dictionary<string,string>>();
        readonly Dictionary<string,bool> dumped=new Dictionary<string,bool>();
        readonly Dictionary<Tag,string> roots=new Dictionary<Tag,string>();
        string inventoryFile,matchFile;
        internal void BeginFields(bool check)
        {
            inventoryFile=FileAt(check?"thermal-fields-read.txt":"thermal-fields.txt");
            matchFile=FileAt(check?"thermal-match-read.tsv":"thermal-match.tsv");
            decisionFile=FileAt("thermal-choice.tsv");
            if(!check)File.WriteAllText(FileAt("shell-optics-choices.tsv"),"layer\tkey\tchoice"+Environment.NewLine,Encoding.UTF8);
            if(!check)File.WriteAllText(decisionFile,"quantity\tdecision\tscore\tlayer\tpath\ttable\tkey\tbaseType\ttype\tlinkedDescriptor\tunit\n",Encoding.UTF8);
            File.WriteAllText(inventoryFile,"",Encoding.UTF8);
            File.WriteAllText(matchFile,"role\tlayer\tpath\ttable\tkey\tbaseType\ttype\tlinkedDescriptor\tunit\n",Encoding.UTF8);
        }
        static string Canon(string s)
        {
            return new string(s.ToUpperInvariant().Replace("³","3").Replace("²","2").Where(c=>Char.IsLetterOrDigit(c)).ToArray());
        }
        static bool HasWord(string s,params string[] stems)
        {
            foreach(string v in stems)if(s.Contains(v))return true;
            return false;
        }
        static int AxisRole(string n)
        {
            n=n.Replace("CONDUCTIVITY","").Replace("THERMAL","").Replace("열전도율","").Replace("열전도",""); 
            if(n.EndsWith("12")||n.EndsWith("21")||n.EndsWith("13")||n.EndsWith("31")||n.EndsWith("23")||n.EndsWith("32")||n.EndsWith("XY")||n.EndsWith("YZ")||n.EndsWith("ZX")||n.EndsWith("XZ")||n.EndsWith("YX")||n.EndsWith("ZY"))return -1;
            for(int i=0;i<3;i++)
            {
                string a="XYZ"[i].ToString(),d=(i+1).ToString();
                if(n.EndsWith(a)||n.StartsWith(a)||n.EndsWith(a+"DIRECTION")||n==d+d||n=="K"+d+d||n.EndsWith(d)&&
                    (n.Length==1||!Char.IsDigit(n[n.Length-2])))return 3+i;
            }
            return 8;
        }
        static int SemanticRole(string n,string u,bool material)
        {
            if(HasWord(n,"LATENT","ENTHALPY","PHASECHANGE","잠열","TEMPERATUREDEPEND","REFERENCE","DERIVATIVE","FACTOR","SCALE","OFFSET","EXPANSION","ELECTRIC","RESISTIVITY","LIMIT","STIFFNESS","DAMPING","GRADIENT","COEFFICIENTOFTHERMAL","TOLERANCE","VOLUMETRIC"))return -1;
            if(HasWord(n,"EMISSIV","EMITTANCE","방사율")&&!HasWord(n,"SOLAR","VISIBLE","SHORTWAVE"))return 7;
            if(HasWord(n,"ABSORPT","SOLARABSORB","흡수율")&&!HasWord(n,"INFRARED","LONGWAVE","VISIBLE","IRABSORPT"))return 6;
            if(!material)return HasWord(n,"THICKNESS","두께")?0:-1;
            if(HasWord(u,"MASSDENSITY","KILOGRAMPERCUBICMETER","KGM3","GCM3")||
                (HasWord(n,"DENSITY","밀도")&&!HasWord(n,"AREA","SURFACE","NUMBER","ENERGY","HEAT","RELATIVE"))||n=="RHO")return 1;
            if(HasWord(u,"SPECIFICHEAT","JKGK","JKGC")||u.Contains("JOULEPERKILOGRAM")&&HasWord(u,"CELSIUS","KELVIN")||
                HasWord(n,"SPECIFICHEAT","HEATCAPACITY","비열")||n=="CP")return 2;
            if(HasWord(u,"THERMALCONDUCT","WMK","WMC")||u.Contains("WATTPERMETER")&&HasWord(u,"CELSIUS","KELVIN")||HasWord(n,"CONDUCTIVITY","열전도")||
               n=="K"||n.Length>=2&&n.Length<=3&&n[0]=='K'&&"XYZ123".Contains(n[1].ToString()))return AxisRole(n);
            return -1;
        }
        static int BandQuantity(string n)
        {
            if(n=="SOLARABS"||n=="SOLARALPHA"||n=="ALPHASOLAR"||n=="SOLARΑ"||n=="ΑSOLAR")return 6;
            if(n=="IREMISS"||n=="IREPSILON"||n=="EPSILONIR"||n=="IRΕ"||n=="ΕIR")return 7;
            return -1;
        }
        static string Resolve(string row)
        {
            var a=Columns(row);
            bool material=a[1]=="Material";
            string n=Canon(a[3]),kind=a[5],unit=Canon(a[7]);
            string descriptor=Canon(a[6]);
            if(a[0]=="CORE")
            {
                if(!LinkKind(kind) && (CoreControlName(n) || CoreControlName(descriptor)))return "RAD_OFF";
                if(OpticalSlot(a) || HasWord(n+descriptor,"OPTIC","RADIATION","EMISSIV","ABSORPT","RADIATIVE","광학","방사율","흡수율","복사물성"))return "";
            }
            // The Space Systems Thermal shell enum is not a binary enable flag.
            // Bind to the neutral key from the dump, even when only its descriptor
            // contains the label. Never promote a mesh override or material field.
            if(RadiationType(n,descriptor) && !LinkKind(kind))
            {
                if((a[0]!="FLANGE" && a[0]!="RIB") || !CollectorTable(a[1]))return "";
                if(a[4]=="Integer" || kind=="Integer" || kind=="Enum" ||
                    ((a[4]=="" || a[4]=="Unknown") && (kind=="" || kind=="Unknown")))return "SHELL_RAD_TYPE";
                return "";
            }
            if(!material)
            {
                if(a[0]!="CORE" && (a[4]=="Boolean" || kind=="Boolean"))
                {
                    string toggle=SideToggle(n);
                    if(toggle=="")toggle=SideToggle(descriptor);
                    if(toggle!="")return toggle;
                }
                if(a[0]!="CORE" && Inward(n+descriptor) && (OpticalSlot(a)||OpticalName(n+descriptor)||HasWord(n+descriptor,"RADIATION","EMISSIV","ABSORPT","방사율","흡수율")))return "";
                if(OpticalSlot(a))return "12";
                if(Radiation(n) && a[4]=="Integer")return "";
                if(a[4]=="Boolean" && (Radiation(n)||Radiation(descriptor)||HasWord(n,"ENABLERADIATION","ACTIVATERADIATION","USERADIATION")||
                    (a[0]!="CORE" && HasWord(n,"TOPRADIATION","RADIATIONTOP"))))return "S=1";
            }
            if(Auxiliary(n)||HasWord(n,"INSULATIONTHICKNESS","COATINGTHICKNESS","PAINTTHICKNESS","ADHESIVETHICKNESS","FILMTHICKNESS","SURFACEDENSITY","AREALDENSITY","AREADENSITY","RELATIVEDENSITY","NUMBERDENSITY"))return "";
            if(kind=="PhysicalMaterial"||a[4]=="PhysicalMaterial"||kind=="Material")return "10";
            if(kind=="CoordinateSystem"&&HasWord(n+descriptor,"MATERIAL","THERMAL","재료"))return "9";
            if(kind=="NamedPropertyTable")
            {
                if(String.IsNullOrEmpty(a[6]))return "";
                string desc=Canon(a[6])+n;
                if(a[0]=="CORE"?desc.Contains("SHELL")&&!desc.Contains("SOLID"):desc.Contains("SOLID")&&!desc.Contains("SHELL"))return "";
                if(HasWord(desc,"PHYSICAL","SHELL","SOLID","SECTION"))return "11";
                return "";
            }
            if(a[4]=="Boolean"||a[4]=="Integer")
            {
                n+=descriptor;
                // Integer enumerations are not binary flags unless their own metadata says so.
                if(HasWord(n,"TEMPERATURE","DEPENDENT","TABLE","NONLINEAR","INTERPOLAT","INHERIT","VARIABLE","CURVE","FUNCTION","ANISOTROP","RADIATIONMODEL"))return "";
                bool binary=HasWord(n,"DISABLE","ENABLE","ACTIVATE","SWITCH","ONOFF","ACTIVE","활성","DEFINED","INCLUDE")||n.StartsWith("USE");
                bool group=HasWord(n,"THERMAL","OPTIC","HEATTRANSFER","열물성");
                if(!group&&SemanticRole(n,"",material)<0)return "";
                if(!binary && !HasWord(n,"CONTROL","PROPERTY","PROPERTIES","OVERRIDE","APPLY"))return "";
                if(a[4]=="Integer" && !HasWord(n,"ENABLE","SWITCH","ONOFF","ACTIVATE"))return "";
                if(HasWord(n,"ORTHOTROP","DIRECTIONAL")&&a[0]!="CORE")return "";
                return HasWord(n,"DISABLE","INACTIVE","NOTDEFINED")?"S=0":"S=1";
            }
            if(!material && (a[1].StartsWith("Catalog/")||OpticalName(Canon(a[1]+a[2]))) &&
               (a[4]=="Double"||a[4]=="Real"||a[4]=="ScalarFieldWrapper"||a[4]=="FieldWrapper"||a[4]=="FieldExpression"))
            {
                int shortRole=BandQuantity(n);
                if(shortRole<0 && SemanticRole(n,"",false)<0)shortRole=BandQuantity(descriptor);
                if(shortRole>0)return shortRole.ToString(CultureInfo.InvariantCulture);
            }
            if(a[4]=="FieldWrapper"||a[4]=="FieldExpression")
            {
                int optical=SemanticRole(n,"",false);
                if(optical<0)optical=SemanticRole(descriptor,"",false);
                return optical==6?"6":optical==7?"7":"";
            }
            if(HasWord(a[4],"Array","Vector","Matrix","Complex","Table")||
                !(a[4]=="Double"||a[4].StartsWith("Scalar")||a[4]=="Real"))return "";
            if(HasWord(n,"LATENT","ENTHALPY","PHASECHANGE","잠열"))return "";
            int role=SemanticRole(n,unit,material);
            int alt=SemanticRole(descriptor,"",material);
            if(role<0 && alt>=0 && !HasWord(n,"OFFSET","LIMIT","TEMPERATURE","REFERENCE","FACTOR","MULTIPLIER","SCALE"))role=alt;
            if(role==8 && alt>=3 && alt<=5)role=alt;
            int byName=SemanticRole(n,"",material),byUnit=SemanticRole("",unit,material);
            if(byName>=0 && byUnit>=0 && byName!=byUnit && !(byName>=3 && byName<=5 && byUnit==8))return "";
            return role<0?"":role.ToString(CultureInfo.InvariantCulture);
        }
        string UnitHint(BasePropertyTable t,string k,ref string b)
        {
            try
            {
                Unit u=null;
                if(b=="ScalarFieldWrapper" || b=="FieldWrapper")
                {
                    var expression=t.GetScalarFieldWrapperPropertyValue(k).GetExpression();
                    if(expression!=null){u=expression.Units;b="ScalarFieldWrapper";}
                }
                else if(b.StartsWith("Scalar")||b=="Double")
                {
                    double v;t.GetBaseScalarWithDataPropertyValue(k,out v,out u);
                }
                if(u!=null)return u.Measure+" "+u.TypeName+" "+u.Abbreviation;
            }
            catch(NXException e){if(StopNX(e))throw;}
            catch(Exception ex){if(StopNX(ex))throw; /* NX may expose the unit only after activation. */}
            return "";
        }
        void Inventory(BasePropertyTable t)
        {
            var live=new Dictionary<string,string>();
            var pt=t as NXOpen.CAE.PropertyTable;
            string origin;
            if(!roots.TryGetValue(t.Tag,out origin))origin="Material";
            var lines=new List<string>();
            for(int i=0;i<t.GetPropertyCount();i++)
            {
                string k=t.GetPropertyNameByIndex(i);
                if(String.IsNullOrWhiteSpace(k)||live.ContainsKey(k))continue;
                string b="",kind="",desc="";
                try{b=t.GetBasePropertyType(k).ToString();}
                catch(NXException e){if(StopNX(e) || pt==null)throw;}
                if(pt!=null)
                {
                    try{kind=pt.GetPropertyType(k).ToString();}
                    catch(NXException e){if(StopNX(e))throw;}
                    try{desc=pt.GetPropertyDescriptorName(k)??"";}
                    catch(NXException e){if(StopNX(e))throw;}
                }
                if(kind=="")kind=b;
                if(b==""||b=="Unknown")b=kind;
                // Do not fetch inactive optical scalar values merely to guess units.
                // Solar/IR are dimensionless. Their active setters/readback run after switches.
                var hint=origin=="Material" && !HasWord(Canon(k+desc),"RADIATION","OPTIC","ABSORPT","EMISSIV","광학","흡수율","방사율")
                    ?UnitHint(t,k,ref b):"";
                string row=String.Join("\t",new[]{activeLayer,origin,t.DescriptorNeutralName,k,b,kind,desc,hint}.Select(v=>Cell(v)).ToArray());
                live.Add(k,row);
                if(!dumped.ContainsKey(row)){dumped.Add(row,true);lines.Add(row);}
            }
            if(lines.Count!=0)
            {
                long start=new FileInfo(inventoryFile).Length;
                File.AppendAllLines(inventoryFile,lines.ToArray(),Encoding.UTF8);
                var matched=new List<string>();
                using(var stream=File.OpenRead(inventoryFile))
                {
                    stream.Position=start;
                    using(var reader=new StreamReader(stream,Encoding.UTF8))
                    foreach(string expected in lines)
                    {
                        string row=reader.ReadLine();
                        Need(row==expected,"P46-IO · NX 덤프 기록 불일치");
                        string role=Resolve(row);
                        bindings[row]=role;
                        if(role!="")matched.Add(role+"\t"+row);
                    }
                }
                if(matched.Count!=0)File.AppendAllLines(matchFile,matched.ToArray(),Encoding.UTF8);
            }
            snapshots[t.Tag]=live;
            choices[t.Tag]=new Dictionary<int,string>();
        }
        string Role(BasePropertyTable t,string k)
        {
            string id,role;
            if(!snapshots[t.Tag].TryGetValue(k,out id)||!bindings.TryGetValue(id,out role))return "";
            return role;
        }
        // A key can contain embedded line separators. Keep its original spelling for
        // all NX calls. Percent-encode delimiters and '%' for on-disk TSV only.
        static string Cell(string text)
        {
            if(String.IsNullOrEmpty(text))return "";
            var b=new StringBuilder();
            foreach(char c in text)
            {
                if(c=='%'||Char.IsControl(c)||c=='\u2028'||c=='\u2029'||c=='\ufeff'||Char.IsSurrogate(c))
                    b.Append(c<256?"%":"%u").Append(((int)c).ToString(c<256?"X2":"X4",CultureInfo.InvariantCulture));
                else b.Append(c);
            }
            return b.ToString();
        }
        static string Raw(string cell)
        {
            if(cell.IndexOf('%')<0)return cell;
            var b=new StringBuilder();
            for(int i=0;i<cell.Length;i++)
            {
                if(cell[i]!='%'){b.Append(cell[i]);continue;}
                int size=cell[i+1]=='u'?4:2;
                if(size==4)i++;
                b.Append((char)int.Parse(cell.Substring(i+1,size),NumberStyles.HexNumber,CultureInfo.InvariantCulture));
                i+=size;
            }
            return b.ToString();
        }
        static string[] Columns(string row)
        {
            var v=row.Split('\t');
            if(v.Length!=8)throw new InvalidDataException("NX 덤프 저장 결과가 손상되었습니다.");
            for(int i=0;i<v.Length;i++)v[i]=Raw(v[i]);
            return v;
        }
        static readonly string[] labels={"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","흡수율","방사율","열전도","재료 좌표계","재료","단면","광학"};
        static bool Auxiliary(string n)
        {
            return HasWord(n,"MINIMUM","MAXIMUM","LOWERBOUND","UPPERBOUND","LIMIT","REFERENCE","FACTOR","SCALING","SCALE","OFFSET","MULTIPLIER","RATIO","TOLERANCE","DERIVATIVE","GRADIENT","TEMPERATUREDEPEND","ELECTRIC","LATENT","ENTHALPY","PHASECHANGE","RESISTIVITY","EXPANSION","잠열","보정계수");
        }
        static int Specificity(string s,int role)
        {
            if(s=="")return 0;
            // These are semantic qualifiers, never keys passed to the NX API.
            if(HasWord(s,"ALTERNATE","ALTERNATIVE","SECONDARY","AUXILIARY","OPTIONAL","DEFAULT","ESTIMATE","AVERAGE","EFFECTIVE","INITIAL","BACKUP","OTHER","DEPRECATED","DUMMY","TESTONLY"))return 1;
            if(role==10)
            {
                if(s=="MATERIAL"||s=="PHYSICALMATERIAL"||s=="재료")return 6;
                if(HasWord(s,"MATERIAL")&&!HasWord(s,"COATING","ADHESIVE","PAINT","INSULATION","FIBER","MATRIX","FILLER"))return 4;
                return 0;
            }
            if(role==9)
            {
                if(HasWord(s,"MATERIAL","재료")&&HasWord(s,"COORD","CSYS","ORIENTATION","좌표"))return 6;
                if(HasWord(s,"THERMAL","재료","MATERIAL"))return 4;
                return 0;
            }
            if(role==11||role==12)
            {
                if(role==12&&HasWord(s,"THERMOOPTIC","RADIATIVE"))return 6;
                if(role==11&&HasWord(s,"PHYSICAL","SECTION"))return 6;
                return 3;
            }
            if(SemanticRole(s,"",role>=1 && role<=5||role==8)!=role)return 0;
            if(role==0)
            {
                if(HasWord(s,"SHELL","ELEMENT","MEMBRANE","표피"))return 6;
                if(s=="THICKNESS"||s=="두께")return 5;
                return 3;
            }
            if(role==1)
            {
                if(s=="MASSDENSITY"||s=="질량밀도")return 6;
                if(s=="DENSITY"||s=="RHO"||s=="밀도")return 5;
            }
            if(role==2)
            {
                if(s=="SPECIFICHEAT"||s=="SPECIFICHEATCAPACITY"||s=="비열")return 6;
                if(s=="CP"||s=="HEATCAPACITY")return 5;
            }
            if(role==3||role==4||role==5||role==8)
            {
                var tail=s.Replace("THERMAL","").Replace("CONDUCTIVITY","").Replace("열전도율","").Replace("열전도","").Replace("DIRECTION","").Replace("AXIS","");
                if((tail==""||tail.Length<=2)&&s.Contains("THERMAL"))return 6;
                if(tail.Length<=3)return 5;
            }
            if(role==6&&HasWord(s,"SOLAR","SHORTWAVE","태양"))return 6;
            if(role==7&&HasWord(s,"INFRARED","IREMISS","LONGWAVE","적외선"))return 6;
            return 3;
        }
        static int Score(string[] a,int role)
        {
            string n=Canon(a[3]),d=Canon(a[6]),u=Canon(a[7]);
            int primary=Specificity(n,role);
            if(BandQuantity(n)==role)primary=5;
            int desc=d==n?0:Specificity(d,role);
            int physical=SemanticRole("",u,true);
            bool compatible=physical==role||physical==8 && role>=3&&role<=5;
            int rank=Math.Max(primary,desc);
            // A physical quantity alone is weaker evidence than a named field.
            return ((role==6||role==7)&&a[0]!="CORE"&&Outward(n+d)?1000:0)+rank*100+(primary==rank&&rank>0?15:0)+(desc>=3&&primary>=3?10:0)
                +(compatible?8:0)+(a[4]=="ScalarFieldWrapper"?2:0);
        }
        readonly Dictionary<string,int> scores=new Dictionary<string,int>();
        readonly Dictionary<string,bool> logged=new Dictionary<string,bool>();
        readonly Dictionary<Tag,Dictionary<int,string>> choices=new Dictionary<Tag,Dictionary<int,string>>();
        string decisionFile;
        bool HasRole(BasePropertyTable t,string id)
        {
            return t!=null && snapshots[t.Tag].Keys.Any(k=>Role(t,k)==id);
        }
        string Match(BasePropertyTable t,int role)
        {
            if(t==null)return null;
            var cached=choices[t.Tag];
            string hit;
            if(cached.TryGetValue(role,out hit))return hit;
            string code=role.ToString(CultureInfo.InvariantCulture);
            int best=-1;
            var winners=new List<string>();
            var candidates=new List<string>();
            foreach(var field in snapshots[t.Tag])
            {
                if(Role(t,field.Key)!=code)continue;
                string id=field.Value;
                int rank;
                if(!scores.TryGetValue(id,out rank))scores[id]=rank=Score(Columns(id),role);
                candidates.Add(field.Key);
                if(rank<best)continue;
                if(rank>best){winners.Clear();best=rank;}
                winners.Add(field.Key);
            }
            string winner=winners.Count==1?winners[0]:null;
            if(candidates.Count>1)
            {
                var notes=new List<string>();
                foreach(string k in candidates)
                {
                    var id=snapshots[t.Tag][k];
                    string state=k==winner?"selected":winners.Contains(k)?"tie":"skipped";
                    string line=labels[role]+"\t"+state+"\t"+scores[id]+"\t"+id;
                    if(logged.ContainsKey(line))continue;
                    logged.Add(line,true);notes.Add(line);
                }
                if(notes.Count!=0)File.AppendAllLines(decisionFile,notes.ToArray(),Encoding.UTF8);
            }
            if(winners.Count>1 && role!=6 && role!=7)
                throw new Exception("P46-"+code+" "+activeLayer+" "+labels[role]+" 후보 동점 "+winners.Count+"개 · thermal-choice.tsv");
            cached[role]=winner;
            return winner;
        }
        void Switches(BasePropertyTable t,bool set)
        {
            Inventory(t);
            var done=new Dictionary<string,bool>();
            for(;;)
            {
                bool changed=false;
                foreach(string k in snapshots[t.Tag].Keys)
                {
                    var role=Role(t,k);
                    if(done.ContainsKey(k))continue;
                    if(role=="RAD_OFF")
                    {
                        DisableCoreRadiation(t,k,Columns(snapshots[t.Tag][k]),set);
                        done.Add(k,true);changed=true;break;
                    }
                    if(role=="TOP_ON" || role=="BOTTOM_OFF")
                    {
                        bool enabled=role=="TOP_ON";
                        if(set && t.GetBooleanPropertyValue(k)!=enabled)t.SetBooleanPropertyValue(k,enabled);
                        Need(t.GetBooleanPropertyValue(k)==enabled,"셸 단면 Radiation 설정 불일치 · "+k);
                        menuTables[t.Tag]=true;
                        if(enabled)NoteTop(t,k);
                        done.Add(k,true);changed=true;break;
                    }
                    if(!role.StartsWith("S="))continue;
                    int v=int.Parse(role.Substring(2),CultureInfo.InvariantCulture);
                    var kind=snapshots[t.Tag][k].Split('\t')[4];
                    if(kind=="Boolean")
                    {
                        Need(v==0||v==1,"Boolean 제어값 오류 · "+k);
                        if(set && t.GetBooleanPropertyValue(k)!=(v==1))t.SetBooleanPropertyValue(k,v==1);
                        Need(t.GetBooleanPropertyValue(k)==(v==1),"제어값 불일치 · "+k);
                        if(activeLayer!="CORE" && roots.ContainsKey(t.Tag) && CoreControlName(Canon(k)))menuTables[t.Tag]=true;
                    }
                    else
                    {
                        Need(kind=="Integer","지원하지 않는 제어 형식 · "+kind);
                        int before=t.GetIntegerPropertyValue(k);
                        Need(before==0||before==1,"비이진 정수 제어값 보존 · "+k);
                        if(set && before!=v)t.SetIntegerPropertyValue(k,v);
                        Need(t.GetIntegerPropertyValue(k)==v,"제어값 불일치 · "+k);
                    }
                    done.Add(k,true);
                    Log("CONTROL "+k+"="+v);
                    changed=true;break;
                }
                // Activate the collector before resolving its side. The numeric
                // Radiation Type selector has priority over a legacy Radiation menu.
                if(!changed && activeLayer!="CORE" && t is NXOpen.CAE.PropertyTable)
                {
                    string selector=TypeSelector(t);
                    if(selector!=null && !done.ContainsKey(selector))
                    {
                        SetShellTop(t,selector,set);
                        done.Add(selector,true);
                        Inventory(t);
                        continue;
                    }
                    foreach(var pair in snapshots[t.Tag])
                    {
                        string k=pair.Key;
                        if(done.ContainsKey(k)||Role(t,k)!="")continue;
                        if(!OpticalMenu(t,k,Columns(pair.Value),set))continue;
                        done.Add(k,true);changed=true;break;
                    }
                }
                if(!changed)break;
                Inventory(t);
            }
        }
        readonly Dictionary<int,Unit> siCache=new Dictionary<int,Unit>();
        Unit SI(int i)
        {
            if(i==6||i==7)return null;
            if(i>=3)i=3;
            if(!siCache.ContainsKey(i))siCache[i]=UnitFor(i);
            return siCache[i];
        }
        Unit UnitFor(int i)
        {
            if(i==6||i==7)return null;
            if(i==0)return fem.UnitCollection.GetBase("Length");
            string[] names=i==1?new[]{"KilogramPerCubicMeter","KilogramPerMeterCubed","kg/m3","kg/m³"}:
                i==2?new[]{"JoulePerKilogramCelsius","JoulePerKilogramKelvin","JoulePerKilogramDegreeCelsius","J/(kg·K)","J/(kg*K)","J/kg/K","J/(kg*C)"}:
                new[]{"WattPerMeterCelsius","WattPerMeterKelvin","WattPerMeterDegreeCelsius","W/(m·K)","W/(m*K)","W/m/K","W/(m*C)"};
            foreach(string name in names)
            {
                try{Unit u=fem.UnitCollection.FindObject(name);if(u!=null)return u;}catch(NXException e){if(StopNX(e))throw;}
                catch(ArgumentException){}
            }
            foreach(Unit u in fem.UnitCollection.ToArray())
                if(names.Any(a=>Norm(a)==Norm(u.TypeName??"")||Norm(a)==Norm(u.Abbreviation??"")))return u;
            throw new Exception("SI 단위를 찾지 못함 · "+names[0]);
        }
        double OpticalExpression(BasePropertyTable t,string key,string kind,double value,bool set)
        {
            bool wrap=kind=="FieldWrapper";
            string access=wrap?"FieldWrapper":t.GetType().GetMethod("GetScalarFieldPropertyValue")!=null?"ScalarField":"BaseScalarField";
            if(set)
            {
                // Create a dimensionless constant rather than editing a field
                // shared with a different side. Preserve all other properties.
                object expression=OptCall(fem.FieldManager,"CreateFieldExpression",R(value),null);
                object data=wrap?OptCall(fem.FieldManager,"CreateFieldWrapper",expression):expression;
                Need(data!=null,"광학 상수 필드 생성 실패 · "+key);
                OptCall(t,"Set"+access+"PropertyValue",key,data);
            }
            object saved=OptCall(t,"Get"+access+"PropertyValue",key);
            Need(saved!=null,"광학 상수 필드 누락 · "+key);
            if(wrap)saved=OptCall(saved,"GetField");
            Need(saved!=null,"광학 상수 누락 · "+key);
            string raw=OptCall(saved,"GetFieldExpressionString") as string;
            double result;
            Need(double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out result)&&
                result>=0 && result<=1,"광학 필드 수치 확인 실패 · "+key);
            return result;
        }
        double Scalar(BasePropertyTable t,int i,double value,bool set,bool builder=false)
        {
            string key=Match(t,i);
            if(key==null)throw new Exception("자동 매칭 실패 · "+new[]{"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","태양흡수율","IR 방사율","등방성 열전도"}[i]);
            Unit want=SI(i),actual=null;
            string kind=snapshots[t.Tag][key].Split('\t')[4];
            double result;
            // Some NX descriptors expose ScalarFieldWrapper as the generic FieldWrapper.
            // Resolve its expression only once the selected field is active.
            if(kind=="FieldWrapper")UnitHint(t,key,ref kind);
            if((i==6||i==7) && (kind=="FieldWrapper"||kind=="FieldExpression"))
                result=OpticalExpression(t,key,kind,value,set);
            else if(kind=="ScalarFieldWrapper")
            {
                if(set)
                {
                    // Keep NX's expression and its dependencies on a new material builder.
                    // Do not edit a shared expression on a pre-existing section.
                    Expression current=null;
                    if(builder)
                    {
                        try
                        {
                            var wrapper=t.GetScalarFieldWrapperPropertyValue(key);
                            if(wrapper!=null)current=wrapper.GetExpression();
                        }
                        catch(KeyNotFoundException){}
                        catch(NXException ex){if(StopNX(ex))throw;}
                    }
                    if(current!=null)
                    {
                        try{fem.Expressions.EditWithUnits(current,want,R(value));}
                        catch(NXException ex){if(StopNX(ex))throw;current=null;}
                    }
                    if(current==null)t.SetScalarFieldWrapperPropertyValue(key,fem.FieldManager.CreateScalarFieldWrapperWithExpression(
                        fem.Expressions.CreateSystemExpressionWithUnits(R(value),want)));
                }
                var expr=t.GetScalarFieldWrapperPropertyValue(key).GetExpression();
                actual=expr.Units;
                result=expr.GetValueUsingUnits(Expression.UnitsOption.Expression);
            }
            else if(want==null && kind=="Double")
            {
                if(set)t.SetDoublePropertyValue(key,value);
                result=t.GetDoublePropertyValue(key);
            }
            else
            {
                if(set)t.SetBaseScalarWithDataPropertyValue(key,value,want);
                t.GetBaseScalarWithDataPropertyValue(key,out result,out actual);
            }
            if(want!=null)
            {
                Need(actual!=null,"단위 확인 실패 · "+key);
                result=fem.UnitCollection.Convert(actual,want,result);
            }
            Need(Math.Abs(result-value)<=1e-7*Math.Max(1e-8,Math.Abs(value)),"물성 불일치 · "+key);
            Log(key+"="+R(result));
            return result;
        }
        double[] Thermal(BasePropertyTable t,double[] a,int side,bool set)
        {
            Switches(t,set);
            if(side==0 && Match(t,3)==null && Match(t,4)!=null && Match(t,5)!=null)
            {
                var common=Match(t,8);
                if(common!=null)
                {
                    string id=snapshots[t.Tag][common];
                    choices[t.Tag][3]=common;
                    File.AppendAllText(matchFile,"3 (X with Y,Z)\t"+id+Environment.NewLine,Encoding.UTF8);
                }
            }
            bool iso=side!=0 || (Match(t,3)==null && Match(t,8)!=null);
            if(side==0 && iso)Need(a[3]==a[4] && a[4]==a[5],"코어 Y/Z 필드가 필요합니다.");
            int[] ids=iso?new[]{1,2,8}:new[]{1,2,3,4,5};
            foreach(int i in ids)Need(Match(t,i)!=null,"필수 물성 자동 매칭 실패 · "+new[]{"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","","","등방성 열전도"}[i]+" · thermal-fields.txt");
            var measured=new double[6];
            foreach(int i in ids)
            {
                double actual=Scalar(t,i,a[i==8?3:i],set,set);
                if(i==8)measured[3]=measured[4]=measured[5]=actual;
                else measured[i]=actual;
            }
            return measured;
        }
        PhysicalMaterial CurrentMaterial(Tag id)
        {
            if(!isolated)return NXOpen.Utilities.NXObjectManager.Get(id) as PhysicalMaterial;
            // On a repeated name, pick only our already-committed material from this FEM.
            // No global OM lookup or stale builder item from another collector.
            var items=OptCall(fem.MaterialManager.PhysicalMaterials,"ToArray") as Array;
            if(items!=null)foreach(var obj in items)
            {
                var mat=obj as PhysicalMaterial;
                if(mat!=null && mat.Tag==id)return mat;
            }
            return null;
        }
        PhysicalMaterial CreateMaterial(int side,double[] a,string name)
        {
            var b=fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder(
                side==0?PhysicalMaterial.Type.Orthotropic:PhysicalMaterial.Type.Isotropic);
            try
            {
                b.ItemName=name;
                Thermal(b.ItemPropertyTable,a,side,true);
                var mat=b.Commit() as PhysicalMaterial;
                Need(mat!=null,"NX 재료 생성 실패 · "+name);
                return mat;
            }
            finally{b.Destroy();}
        }
        // Read(false) has already checked every QUAD's outward normal. On both
        // layers the irradiated side is the positive normal (Top), never Bottom.
        static bool Inward(string n)
        {
            return n.StartsWith("BACK")||HasWord(n,"BOTTOM","BACKSIDE","BACKFACE","NEGATIVEFACE","NEGATIVENORMAL","INNERSIDE","INNERFACE","REARSIDE","INSIDEFACE","뒷면","안쪽","하면");
        }
        static bool Outward(string n)
        {
            return HasWord(n.Replace("OPTIC",""),"TOP","FRONTSIDE","FRONTFACE","POSITIVEFACE","POSITIVENORMAL","OUTERSIDE","OUTERFACE","앞면","상면","외면")&&!Inward(n);
        }
        // Only classify keys obtained from this table's live NX inventory.
        // Radiation at a 3D volume is off. A shell's outward side remains active.
        static bool CoreControlName(string name)
        {
            switch(SideKey(name))
            {
                case "RADIATION": case "ENABLERADIATION": case "RADIATIONENABLED":
                case "RADIATIONENABLE": case "ACTIVATERADIATION": case "USERADIATION":
                case "INCLUDERADIATION": case "RADIATIONONOFF": case "RADIATIONACTIVE":
                case "RADIATIONSWITCH": case "RADIATIONOPTION": case "RADIATIONSELECTION":
                case "RADIATIONCHECKBOX": case "RADIATIONFLAG": case "RADIATIONON":
                case "복사": case "복사활성화": case "복사사용": case "복사포함":
                case "라디에이션": case "방사": case "방사사용":
                    return true;
                default:return false;
            }
        }
        static bool OffValue(string value)
        {
            switch(Canon(value??""))
            {
                case "OFF":case "NONE":case "NO":case "DISABLED":case "FALSE":
                case "NORADIATION":case "꺼짐":case "없음":case "아니오":
                case "미사용":case "사용안함":case "비활성":case "비활성화":return true;
                default:return false;
            }
        }
        readonly Dictionary<Tag,List<string>> coreControls=new Dictionary<Tag,List<string>>();
        readonly List<string> corePaths=new List<string>();
        string appliedCore;
        int controlledCore;
        void DisableCoreRadiation(BasePropertyTable t,string key,string[] row,bool set)
        {
            string type=row[5];
            string error="코어 Radiation 해제 확인 실패 · "+key;
            if(row[4]=="Boolean" || type=="Boolean")
            {
                if(set && t.GetBooleanPropertyValue(key))t.SetBooleanPropertyValue(key,false);
                Need(!t.GetBooleanPropertyValue(key),error);
            }
            else if(type=="Integer" || row[4]=="Integer")
            {
                var choices=OptionsFor(t,key);
                int index=-1;
                for(int i=0;i<choices.Length;i++)if(OffValue(choices[i]))
                {
                    Need(index<0,error+" · OFF 후보 중복");index=i;
                }
                int actual=t.GetIntegerPropertyValue(key);
                // Explicit binary enable switch only. Do not guess an enum index.
                if(choices.Length==0 && (actual==0||actual==1) &&
                    HasWord(Canon(key),"ENABLERADIATION","USERADIATION","RADIATIONENABLE","RADIATIONONOFF","복사사용"))index=0;
                Need(index>=0,error+" · OFF 선택 항목 없음");
                if(set && actual!=index)t.SetIntegerPropertyValue(key,index);
                Need(t.GetIntegerPropertyValue(key)==index,error);
            }
            else
            {
                string api=type=="StringArray" || row[4]=="StringArray"?"StringArray":
                    type=="String"?"String":type=="ExtMenu"?"ExtMenu":null;
                Need(api!=null,error+" · "+type);
                var current=MenuRead(t,key,api);
                if(set && !(current.Length==1 && OffValue(current[0])))
                {
                    var off=OptionsFor(t,key).Where(v=>OffValue(v)).ToArray();
                    Need(off.Length==1,error+" · OFF 선택 항목 확인 필요");
                    object value=api=="StringArray"?(object)off:off[0];
                    OptCall(t,"Set"+api+"PropertyValue",key,value);
                }
                var saved=MenuRead(t,key,api);
                Need(saved.Length==1 && OffValue(saved[0]),error);
            }
            menuTables[t.Tag]=true;
            List<string> paths;
            if(!coreControls.TryGetValue(t.Tag,out paths))coreControls.Add(t.Tag,paths=new List<string>());
            string path=Cell(row[1])+"/"+Cell(key);
            if(!paths.Contains(path))paths.Add(path);
        }
        void CoreStatus(List<NXOpen.CAE.PropertyTable> tables,BasePropertyTable material,Mesh mesh,bool set)
        {
            var keys=new List<string>();
            foreach(var t in tables)if(coreControls.ContainsKey(t.Tag))keys.AddRange(coreControls[t.Tag]);
            if(material!=null&&coreControls.ContainsKey(material.Tag))keys.AddRange(coreControls[material.Tag]);
            keys.Sort(StringComparer.Ordinal);
            string state=keys.Count==0?"NOT_EXPOSED":"OFF",detail=String.Join(" | ",keys.ToArray());
            if(keys.Count>0)controlledCore++;
            corePaths.Add(state+"\t"+detail);
            if(!set)File.AppendAllText(diagFile,"CORE\t"+mesh.MeshCollector.Tag+"\t"+mesh.Tag+"\t0\t"+state+
                "\t"+detail+Environment.NewLine,Encoding.UTF8);
        }
        void CheckCoreRadiation(bool set,bool reopen)
        {
            corePaths.Sort(StringComparer.Ordinal);
            string proof=String.Join("\n",corePaths.ToArray());
            if(set){appliedCore=proof;return;}
            string path=FileAt("core-radiation.tsv");
            if(reopen)appliedCore=File.ReadAllText(path,Encoding.UTF8);
            Need(appliedCore==proof,"코어 Radiation 항목 또는 해제 상태가 변경되었습니다.");
            if(!reopen)File.WriteAllText(path,proof,Encoding.UTF8);
        }
        static bool OpticalName(string n)
        {
            return HasWord(n,"OPTIC","RADIATIVE","광학","SOLARABSOR","IREMISS","INFRAREDEMISS","RADIATIONPROPERTY","RADIATIONPROPERTIES","복사물성");
        }
        static bool OpticalSlot(string[] a)
        {
            if(!LinkKind(a[5]))return false;
            string name=Canon(a[3]+a[6]);
            if(HasWord(name,"SENSOR","LENS","COORDINATESYSTEM","TRANSMISSIONMODEL","REFLECTIVITYTABLE"))return false;
            return OpticalName(name) || HasWord(name,"RADIATIONTOP","RADIATIONBOTTOM","TOPRADIATION","BOTTOMRADIATION") || (HasWord(name,"TOP","BOTTOM","상면","하면") && OpticalName(Canon(a[2])));
        }
        // Match the live menu, not a reference such as "Top Optical Property".
        // The solver may include its group in the neutral name or in the descriptor.
        static string SideKey(string n)
        {
            foreach(string prefix in new[]{"THERMOOPTICALPROPERTIES","THERMOOPTICALPROPERTY",
                "THERMALOPTICALPROPERTIES","THERMOOPTICAL","OPTICALPROPERTIES","2DSHELL","SHELL","복사광학물성"})
                if(n.StartsWith(prefix,StringComparison.Ordinal))n=n.Substring(prefix.Length);
            return n;
        }
        static bool CollectorTable(string origin)
        {
            return origin=="Collector" || origin=="Builder" ||
                origin.StartsWith("Collector/",StringComparison.Ordinal) ||
                origin.StartsWith("Builder/",StringComparison.Ordinal);
        }
        static bool RadiationType(string name,string descriptor)
        {
            return SideKey(name)=="RADIATIONTYPE" || SideKey(descriptor)=="RADIATIONTYPE";
        }
        string TypeSelector(BasePropertyTable t)
        {
            string origin;
            if((activeLayer!="FLANGE" && activeLayer!="RIB") ||
                !roots.TryGetValue(t.Tag,out origin) || !CollectorTable(origin) ||
                linkedOptics.ContainsKey(t.Tag))return null;
            string candidate=null;
            foreach(string key in snapshots[t.Tag].Keys)
            {
                if(Role(t,key)!="SHELL_RAD_TYPE")continue;
                if(SideKey(Canon(key))=="RADIATIONTYPE")return key;
                Need(candidate==null,"Radiation Type 후보 중복 · "+origin);
                candidate=key;
            }
            return candidate;
        }
        const int ShellTopType=1;
        void SetShellTop(BasePropertyTable t,string key,bool set)
        {
            activity=activeLayer+" · "+roots[t.Tag]+" · "+key;
            int before=t.GetIntegerPropertyValue(key),actual=before;
            if(set && before!=ShellTopType)
            {
                t.SetIntegerPropertyValue(key,ShellTopType);
                actual=t.GetIntegerPropertyValue(key);
                RecordOption(t,key,"Radiation Type "+before+" -> "+actual);
            }
            Need(actual==ShellTopType,activity+" · Radiation Type 확인 실패 · 기대 1 / 실제 "+actual);
            NoteTop(t,key+"="+actual.ToString(CultureInfo.InvariantCulture));
        }
        static bool Radiation(string n)
        {
            switch(SideKey(n))
            {
                case "RADIATIONTYPE":
                case "RADIATION":case "RADIATIONSIDE":case "RADIATIONFACES":case "RADIATIONSIDES":
                case "RADIATIONOPTION":case "RADIATIONSELECTION":case "RADIATIONFACE":case "RADIATIONSURFACE":
                case "RADIATIONSURFACES":case "RADIATIONSIDESELECTION":case "RADIATIONFACESELECTION":
                case "RADIATIONSIDEOPTION":case "RADIATIONDIRECTION":case "RADIATIONMENU":case "RADIATINGFACES":
                case "복사":case "복사면":case "복사방향":case "방사면":case "방사":case "라디에이션":return true;
                default:return false;
            }
        }
        // Optional APIs differ between NX table types. Only the key read by Inventory
        // and a choice actually returned by NX may be sent to a menu setter.
        static object OptCall(object target,string method,params object[] args)
        {
            try
            {
                return target.GetType().InvokeMember(method,System.Reflection.BindingFlags.InvokeMethod|
                    System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.Public,null,target,args);
            }
            catch(System.Reflection.TargetInvocationException e){throw e.InnerException??e;}
        }
        static string[] OptionsFor(BasePropertyTable t,string key)
        {
            try{return OptCall(t,"GetStringArrayPropertyValueChoices",key) as string[]??new string[0];}
            catch(MissingMethodException){}
            catch(ArgumentException){}
            catch(NXException e){if(StopNX(e))throw;}
            return new string[0];
        }
        readonly Dictionary<Tag,bool> menuTables=new Dictionary<Tag,bool>();
        readonly Dictionary<Tag,bool> unresolved=new Dictionary<Tag,bool>();
        readonly Dictionary<Tag,bool> linkedOptics=new Dictionary<Tag,bool>();
        readonly Dictionary<Tag,int> opticalOwners=new Dictionary<Tag,int>();
        readonly Dictionary<string,Tag> shellCards=new Dictionary<string,Tag>();
        // These references live for one collector editor only.
        readonly Dictionary<string,NamedPropertyTable> localCards=new Dictionary<string,NamedPropertyTable>();
        int independentCards;
        readonly Dictionary<Tag,Dictionary<string,double>> writtenOptics=new Dictionary<Tag,Dictionary<string,double>>();
        // Tags are valid only within this FEM session. Do not retain a builder-owned proxy.
        NamedPropertyTable LiveCard(Tag id)
        {
            if(isolated)
            {
                var items=OptCall(fem.ModelingObjectPropertyTables,"ToArray") as Array;
                if(items!=null)foreach(var value in items)
                {
                    var found=value as NamedPropertyTable;
                    if(found!=null && found.Tag==id)return found;
                }
                throw new Exception("현재 FEM의 광학 원본 카드 누락 · "+id);
            }
            var card=NXOpen.Utilities.NXObjectManager.Get(id) as NamedPropertyTable;
            Need(card!=null && card.Tag==id,"광학 카드 재조회 실패 · "+id);
            return card;
        }
        readonly List<string> opticalPaths=new List<string>();
        static bool LinkKind(string kind)
        {
            return kind=="NamedPropertyTable"||kind=="NamedPropertyTableArray"||kind=="Reference"||kind=="ReferenceArray";
        }
        bool LinkedSide(BasePropertyTable t,string[] row)
        {
            if(OpticalSlot(row))return true;
            if(!LinkKind(row[5]) || activeLayer=="CORE")return false;
            string name=Canon(row[3]);
            if(!(name=="TOP"||name=="BOTTOM"||name=="TOPFACE"||name=="BOTTOMFACE"||name=="상면"||name=="하면"))return false;
            return snapshots[t.Tag].Values.Any(x=>{
                var a=Columns(x);
                return Radiation(Canon(a[3]))||Radiation(Canon(a[6]))||HasWord(Canon(a[3]),"ENABLERADIATION","USERADIATION");
            });
        }
        int ActiveSides(BasePropertyTable t)
        {
            int sides=0;
            foreach(string line in snapshots[t.Tag].Values)
            {
                var a=Columns(line);
                if(!LinkedSide(t,a)||String.IsNullOrWhiteSpace(a[6]))continue;
                string key=Canon(a[3]);
                if(!Inward(key)&&!Outward(key))key=Canon(a[6]);
                if(Inward(key))sides|=2;
                else if(Outward(key))sides|=1;
            }
            return sides;
        }
        readonly Dictionary<Tag,string> optReason=new Dictionary<Tag,string>();
        readonly Dictionary<Tag,string> optKey=new Dictionary<Tag,string>();
        void MarkOptics(BasePropertyTable t,string code,string key)
        {
            unresolved[t.Tag]=true;
            optReason[t.Tag]=code;optKey[t.Tag]=key;
        }
        void RecordOption(BasePropertyTable t,string k,string value)
        {
            File.AppendAllText(FileAt("shell-optics-choices.tsv"),activeLayer+"\t"+Cell(k)+"\t"+Cell(value)+Environment.NewLine,Encoding.UTF8);
        }
        bool RadiationIndex(BasePropertyTable t,string k,bool set)
        {
            // Do not assume a numerical value for Top. A dormant selector may
            // expose no list at all. Only probe the staged document, and require
            // a unique mode with a live outward slot and no live inward slot.
            int before=t.GetIntegerPropertyValue(k);
            int initial=ActiveSides(t);
            var choices=OptionsFor(t,k);
            var tests=new List<int>();
            for(int j=0;j<choices.Length;j++)
            {
                RecordOption(t,k,choices[j]);
                if(IsTopChoice(Canon(choices[j]??"")))tests.Add(j);
            }
            if(choices.Length>0)
            {
                // A descriptor can stay visible after its face was disabled.
                // Use the named selector and re-read the exact selected value.
                if(tests.Count!=1){MarkOptics(t,tests.Count>1?"AMBIGUOUS":"CONTROL",k);return false;}
                if(set && before!=tests[0])t.SetIntegerPropertyValue(k,tests[0]);
                Need(t.GetIntegerPropertyValue(k)==tests[0],"Radiation TOP 선택 불일치 · "+k);
                NoteTop(t,k);return true;
            }
            if(initial==1)
            {
                NoteTop(t,k);
                RecordOption(t,k,before+" TOP active");
                return true;
            }
            // Only try alternate modes on a populated table in the disposable native
            // probe. Match its observations to this exact layer and starting state.
            string probeKey=activeLayer+"\t"+Cell(t.DescriptorNeutralName)+"\t"+Cell(k)+"\t"+before+"\t"+initial+"\t";
            bool trial=roots[t.Tag]=="NativeProbe";
            if(set && initial!=0 && !trial)
            {
                string evidence=FileAt(Path.Combine("optnative","radiation-top.tsv"));
                int observed=-1;
                if(File.Exists(evidence) && File.Exists(FileAt(Path.Combine("optnative","Native.ok"))))
                foreach(string line in File.ReadAllLines(evidence,Encoding.UTF8))
                {
                    if(!line.StartsWith(probeKey,StringComparison.Ordinal))continue;
                    int v;
                    Need(int.TryParse(line.Substring(probeKey.Length),out v) && v>=0 && v<=4 &&
                        (observed<0 || observed==v),"Radiation 탐색 결과 불일치 · "+k);
                    observed=v;
                }
                if(observed>=0)
                {
                    t.SetIntegerPropertyValue(k,observed);
                    Inventory(t);
                    Need(t.GetIntegerPropertyValue(k)==observed && ActiveSides(t)==1,"Radiation TOP 재현 실패 · "+k);
                    NoteTop(t,k);return true;
                }
            }
            if(!set || !trial && (initial!=0 || HasRole(t,"6") || HasRole(t,"7")))
            {MarkOptics(t,"CONTROL",k);return false;}
            for(int candidate=0;candidate<=4;candidate++)tests.Add(candidate);
            int selected=-1;bool tied=false;
            foreach(int candidate in tests)
            {
                if(candidate==before)continue;
                bool fatal=false;
                try
                {
                    t.SetIntegerPropertyValue(k,candidate);
                    if(t.GetIntegerPropertyValue(k)!=candidate)continue;
                    Inventory(t);
                    int sides=ActiveSides(t);
                    RecordOption(t,k,candidate+" activeSides="+sides);
                    if(sides==1)
                    {
                        if(selected>=0)tied=true;
                        selected=candidate;
                    }
                }
                catch(NXException e){if(StopNX(e)){fatal=true;throw;}}
                catch(ArgumentException){}
                finally
                {
                    if(!fatal)
                    {
                        if(t.GetIntegerPropertyValue(k)!=before)t.SetIntegerPropertyValue(k,before);
                        Inventory(t);
                        Need(t.GetIntegerPropertyValue(k)==before && ActiveSides(t)==initial,"복사 설정 복원 실패 · "+k);
                    }
                }
            }
            if(tied || selected<0){MarkOptics(t,tied?"AMBIGUOUS":"CONTROL",k);return false;}
            t.SetIntegerPropertyValue(k,selected);
            Inventory(t);
            Need(t.GetIntegerPropertyValue(k)==selected && ActiveSides(t)==1,"외면 선택 확인 실패 · "+k);
            if(trial)File.AppendAllText(FileAt("radiation-top.tsv"),probeKey+selected+Environment.NewLine,Encoding.UTF8);
            NoteTop(t,k);
            return true;
        }
        // A shell's TOP is defined by its own checked normal, including the lower shell.
        static string SideToggle(string key)
        {
            string n=SideKey(key).Replace("ENABLED","").Replace("ENABLE","").Replace("ACTIVATE","")
                .Replace("INCLUDE","").Replace("ONLY","").Replace("FACE","").Replace("SIDE","");
            switch(n)
            {
                case "RADIATIONTOP":case "TOPRADIATION":case "RADIATIONONTOP":case "RADIATETOP":
                case "상면복사":case "복사상면":case "상면방사":return "TOP_ON";
                case "RADIATIONBOTTOM":case "BOTTOMRADIATION":case "RADIATIONONBOTTOM":case "RADIATEBOTTOM":
                case "하면복사":case "복사하면":case "하면방사":return "BOTTOM_OFF";
                default:return "";
            }
        }
        readonly Dictionary<Tag,List<string>> topControls=new Dictionary<Tag,List<string>>();
        readonly List<string> shellRadiation=new List<string>();
        string appliedTops;
        void NoteTop(BasePropertyTable t,string key)
        {
            menuTables[t.Tag]=true;
            List<string> paths;
            if(!topControls.TryGetValue(t.Tag,out paths))topControls.Add(t.Tag,paths=new List<string>());
            string path=Cell(roots[t.Tag])+"/"+Cell(key);
            if(!paths.Contains(path))paths.Add(path);
        }
        void ShellStatus(List<NXOpen.CAE.PropertyTable> tables)
        {
            var paths=new List<string>();
            // A mesh override does not prove the collector's own selection.
            foreach(var t in tables)if(topControls.ContainsKey(t.Tag) &&
                (roots[t.Tag].StartsWith("Builder") || roots[t.Tag].StartsWith("Collector")))
                paths.AddRange(topControls[t.Tag]);
            paths.Sort(StringComparer.Ordinal);
            string status=tables.Any(t=>unresolved.ContainsKey(t.Tag))?"UNCONFIRMED":
                paths.Count==0?"NOT_EXPOSED":"TOP";
            shellRadiation.Add(activeLayer+"\t"+status+"\t"+String.Join(" | ",paths.ToArray()));
        }
        void CheckShellRadiation(bool set,bool reopen)
        {
            shellRadiation.Sort(StringComparer.Ordinal);
            string proof=String.Join("\n",shellRadiation.ToArray());
            if(set){appliedTops=proof;return;}
            string path=FileAt("shell-radiation.tsv");
            if(reopen)appliedTops=File.ReadAllText(path,Encoding.UTF8);
            Need(proof==appliedTops,"셸 Radiation TOP 선택 항목이 갱신 또는 재열기 후 변경되었습니다.");
            if(!reopen)File.WriteAllText(path,proof,Encoding.UTF8);
        }
        static bool IsTopChoice(string n)
        {
            return n=="TOP"||n=="TOPONLY"||n=="TOPSIDE"||n=="TOPSIDEONLY"||n=="TOPFACEONLY"||
                n=="TOPSURFACE"||n=="FRONT"||n=="상면"||n=="윗면"||n=="상면만"||n=="TOPFACE";
        }
        static string[] MenuRead(BasePropertyTable t,string k,string api)
        {
            object value=OptCall(t,"Get"+api+"PropertyValue",k);
            return api=="StringArray"?(value as string[]??new string[0]):new[]{value as string??""};
        }
        // Read the actual selection even on NX releases that do not publish choices.
        // Derive the exterior token only from an explicit Top/Bottom selection.
        static string TopToken(string[] current)
        {
            if(current==null || current.Length==0 || current.Length>2)return null;
            if(current.Length==2)
            {
                for(int i=0;i<2;i++)
                    if(IsTopChoice(Canon(current[i]??"")) && Canon(current[1-i]??"")=="BOTTOM")return current[i];
                return null;
            }
            string raw=(current[0]??"").Trim(),key=Canon(raw);
            if(IsTopChoice(key))return raw;
            if((key=="TOPANDBOTTOM"||key=="TOPBOTTOM") && raw.StartsWith("Top",StringComparison.OrdinalIgnoreCase))
                return raw.Substring(0,3);
            if((key=="BOTTOMANDTOP"||key=="BOTTOMTOP") && raw.EndsWith("Top",StringComparison.OrdinalIgnoreCase))
                return raw.Substring(raw.Length-3);
            if(key=="상면및하면"||key=="상면하면")return raw.Substring(0,2);
            return null;
        }
        static string[] TryMenu(BasePropertyTable t,string k,string api)
        {
            try{return MenuRead(t,k,api);}
            catch(MissingMethodException){}
            catch(ArgumentException){}
            catch(NotSupportedException){}
            catch(NXException ex){if(StopNX(ex))throw;}
            return null;
        }
        bool DirectTop(BasePropertyTable t,string k,string api,string[] current,bool set)
        {
            string token=TopToken(current);
            if(token==null)return false;
            if(current.Length!=1 || !IsTopChoice(Canon(current[0])))
            {
                Need(set,"저장한 Collector의 Radiation이 Top이 아닙니다 · "+k+" · "+String.Join(" / ",current));
                // A display string and the exact option token can differ in case
                // or wording. Prefer the unique token supplied by the live menu.
                string[] options=OptionsFor(t,k);
                if(options.Length!=0)
                {
                    var matches=options.Where(x=>!String.IsNullOrWhiteSpace(x)&&IsTopChoice(Canon(x))).ToArray();
                    if(matches.Length!=1)return false;
                    token=matches[0];
                }
                object value=api=="StringArray"?(object)new[]{token}:token;
                OptCall(t,"Set"+api+"PropertyValue",k,value);
                string[] check=MenuRead(t,k,api);
                Need(check.Length==1 && IsTopChoice(Canon(check[0]??"")),"Collector Radiation TOP 재확인 실패 · "+k);
                RecordOption(t,k,api+" · "+String.Join(" / ",current)+" -> "+check[0]);
            }
            NoteTop(t,k);return true;
        }
        bool OpticalMenu(BasePropertyTable t,string k,string[] row,bool set)
        {
            if(row[1]=="Material"||!(t is NXOpen.CAE.PropertyTable))return false;
            string key=Canon(k),desc=Canon(row[6]);
            bool rad=Radiation(key)||Radiation(desc);
            if(rad)
            {
                // Skip integer type fields handled above and identically named
                // controls on cards, native discovery copies or individual meshes.
                if(RadiationType(key,desc) && (!CollectorTable(row[1]) || linkedOptics.ContainsKey(t.Tag) ||
                    Role(t,k)=="SHELL_RAD_TYPE" || row[4]=="Integer" || row[5]=="Integer"))return false;
                if(TypeSelector(t)!=null)return false;
            }
            bool type=HasWord(key,"TYPE","MODEL","유형")&&OpticalName(key+desc+Canon(row[2]));
            if((!rad&&!type)||Inward(key+desc)||LinkKind(row[5]))return false;
            string api=row[5]=="ExtMenu"||row[4]=="ExtMenu"?"ExtMenu":
                row[5]=="StringArray"||row[4]=="StringArray"?"StringArray":
                row[5]=="String"||row[4]=="String"?"String":null;
            bool number=api==null && (row[5]=="Integer"||row[4]=="Integer");
            if(api==null&&!number&&(row[5]=="Unknown"||row[5]=="Menu"))api="ExtMenu";
            if(api==null && !number)return false;
            string[] current=api==null?null:TryMenu(t,k,api);
            if(rad)
            {
                activity="Thermo-Optical Properties · Radiation · "+k;
                if(current!=null && DirectTop(t,k,api,current,set))return true;
                // Some CAE tables advertise Integer/String but expose the selected
                // display text only via GetExtMenuPropertyValue.
                if(api!="ExtMenu" && api!="StringArray")
                {
                    string[] text=TryMenu(t,k,"ExtMenu");
                    if(text!=null && DirectTop(t,k,"ExtMenu",text,set))return true;
                    if(current==null && text!=null && !number){current=text;api="ExtMenu";}
                }
                if(api=="ExtMenu" && current==null)
                {
                    api="String";current=TryMenu(t,k,api);
                    if(current!=null && DirectTop(t,k,api,current,set))return true;
                }
                if(number)return RadiationIndex(t,k,set);
            }
            if(current==null){if(rad)MarkOptics(t,"CONTROL",k);return false;}
            var choices=OptionsFor(t,k);
            var eligible=new List<string>();
            foreach(string v in choices)
            {
                if(String.IsNullOrEmpty(v))continue;
                string n=Canon(v);
                RecordOption(t,k,v);
                if(rad?IsTopChoice(n):
                    (HasWord(n,"ADVANCED","고급")&&!HasWord(n,"NON","WAVELENGTH")||n=="GRAY"||n=="GREY"||n=="회색"))eligible.Add(v);
            }
            if(eligible.Count!=1)
            {
                if(rad)MarkOptics(t,eligible.Count>1?"AMBIGUOUS":"CONTROL",k);
                return false;
            }
            string selected=eligible[0];
            if(set && (rad || Array.IndexOf(current,selected)<0))
            {
                object value=api=="StringArray"?(object)new[]{selected}:selected;
                OptCall(t,"Set"+api+"PropertyValue",k,value);
            }
            var final=MenuRead(t,k,api);
            if(rad)
            {
                Need(final.Length==1 && final[0]==selected,"셸 Radiation TOP 단독 선택 실패 · "+k);
                NoteTop(t,k);
            }
            else
            {
                Need(Array.IndexOf(final,selected)>=0,"광학 제어값 불일치 · "+k);
                menuTables[t.Tag]=true;
            }
            return true;
        }
        // This runs in an independent journal on a disposable FEM. No commits or saves.
        void NativeSlots(NXOpen.CAE.PropertyTable t,List<string> types,int depth=0)
        {
            if(t==null || depth>3)return;
            roots[t.Tag]="NativeProbe";
            try{Switches(t,true);}
            catch(NXException ex){if(StopNX(ex))throw;Inventory(t);}
            foreach(var field in snapshots[t.Tag].Values)
            {
                var row=Columns(field);
                string type=row[6];
                if(row[5]=="NamedPropertyTable" && HasWord(Canon(row[3]+type),"THERMOOPTICALPROPERT","THERMALOPTICALPROPERT","광학물성"))
                {
                    var nested=t.GetNamedPropertyTablePropertyValue(row[3]);
                    if(nested!=null && OpticalControlTable(nested,row[3],type))
                    {
                        NativeSlots(nested.PropertyTable,types,depth+1);
                        continue;
                    }
                }
                if(LinkedSide(t,row)&&!Inward(Canon(row[3]))&&!String.IsNullOrWhiteSpace(type)&&!types.Contains(type))types.Add(type);
            }
        }
        internal void ProbeNative()
        {
            BeginFields(false);activeLayer="FLANGE";
            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);
            var pairs=new List<string>();
            var types=new List<string>();
            var used=new Dictionary<int,bool>();
            var prior=new Dictionary<Tag,bool>();
            foreach(object collection in new object[]{fem.ModelingObjectPropertyTables,fem.PhysicalPropertyTables})
            {
                Array items=null;
                try{items=OptCall(collection,"ToArray") as Array;}
                catch(MissingMethodException){}
                catch(NXException ex){if(StopNX(ex))throw;Log("Optical inventory "+ex.Message);}
                if(items==null)continue;
                foreach(object obj in items)
                {
                    var card=obj as NamedPropertyTable;
                    if(card==null)continue;
                    prior[card.Tag]=true;
                    string d=CatalogMetadata(card,"DescriptorType"),lang=CatalogMetadata(card,"LanguageName"),s=CatalogMetadata(card,"SolverName");
                    string pair=Cell(lang)+"\t"+Cell(s);
                    if(!String.IsNullOrWhiteSpace(lang)&&!String.IsNullOrWhiteSpace(s)&&!pairs.Contains(pair))pairs.Add(pair);
                    if(OpticalName(Canon(d??""))&&!types.Contains(d))types.Add(d);
                    var p=card.GetType().GetProperty("Label");
                    if(p!=null)used[Convert.ToInt32(p.GetValue(card,null),CultureInfo.InvariantCulture)]=true;
                }
            }
            string fallback=Cell(solver)+"\t"+Cell(solver);
            if(!pairs.Contains(fallback))pairs.Add(fallback);
            if(!String.IsNullOrWhiteSpace(analysis))
            {
                string combined=Cell(solver+" - "+analysis)+"\t"+Cell(solver);
                if(!pairs.Contains(combined))pairs.Add(combined);
            }
            if(File.Exists(FileAt("shell-labels.tsv")))try
            {
                Load();var groups=Read(true);
                for(int i=1;i<=2;i++)foreach(var tag in groups[i].Keys)
                {
                    activeLayer=layerNames[i];
                    var mesh=CurrentMesh(meshLabels[tag]);
                    var editor=Editor(mesh);
                    try
                    {
                        if(editor!=null)NativeSlots(editor.PropertyTable,types);
                        NativeSlots(mesh.MeshCollector.ElementPropertyTable,types);
                        NativeSlots(mesh.ElementPropertyTable,types);
                    }
                    finally{if(editor!=null)editor.Destroy();}
                    break;
                }
            }
            catch(OperationCanceledException){throw;}
            catch(Exception ex){if(StopNX(ex))throw;Log("Optical slots "+ex.Message);}
            activeLayer="FLANGE";
            // Public UI object types are candidates only. Field keys always come from Inventory.
            foreach(string name in new[]{"Thermo-Optical Properties - Advanced","Thermo-Optical Properties-Advanced"})
                if(!types.Contains(name))types.Insert(0,name);
            if(File.Exists(FileAt("optical-descriptors.txt")))foreach(string line in File.ReadAllLines(FileAt("optical-descriptors.txt"),Encoding.UTF8))
            {
                string name=Raw(line);
                if(!String.IsNullOrWhiteSpace(name)&&!types.Contains(name))types.Add(name);
            }
            int label=1;var rows=new List<string>();
            foreach(string d in types.Take(32))
            foreach(string pair in pairs.Take(8))
            {
                if(rows.Count!=0)break;
                string[] a=pair.Split('\t');
                while(used.ContainsKey(label))label++;
                foreach(int id in new[]{0,label})try
                {
                    var item=fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable(d,Raw(a[0]),Raw(a[1]),
                        "PLP_"+Guid.NewGuid().ToString("N").Substring(0,8),id);
                    if(item==null||prior.ContainsKey(item.Tag))continue;
                    prior[item.Tag]=true;used[label++]=true;
                    if(!ValidPrototype(item,true))break;
                    string type=CatalogMetadata(item,"DescriptorType"),lang=CatalogMetadata(item,"LanguageName"),s=CatalogMetadata(item,"SolverName");
                    if(String.IsNullOrWhiteSpace(type)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(s))break;
                    string row=Cell(type)+"\t"+Cell(lang)+"\t"+Cell(s)+"\t3";
                    if(rows.Contains(row))break;
                    rows.Add(row);
                    if(rows.Count==1)
                    {
                        // Some factories accept the original display type but not the returned neutral identifier.
                        File.WriteAllText(FileAt("optical-factory.tsv"),Cell(d)+"\t"+pair+"\t3"+Environment.NewLine,Encoding.UTF8);
                        ExportPrototype(item);
                    }
                    break;
                }
                catch(NXException ex){if(StopNX(ex))throw;Log("Optical probe "+d+" / "+id+" NX "+ex.ErrorCode+" "+ex.Message);}
                catch(ArgumentException ex){Log("Optical probe "+d+" "+ex.Message);}
            }
            File.WriteAllLines(FileAt("optical-types.tsv"),rows.ToArray(),Encoding.UTF8);
        }
        // Only executed by the isolated optprobe journal. Imported models are
        // never saved, and the assignment run receives descriptor metadata only.
        static string CatalogMetadata(NamedPropertyTable item,string name)
        {
            var prop=item.GetType().GetProperty(name);
            return prop==null?"":(prop.GetValue(item,null) as string??"");
        }
        internal void ProbeCatalog()
        {
            string catalog=Val("OpticalCatalog");
            Need(File.Exists(catalog),"NX 광학 카탈로그 없음");
            BeginFields(false);
            activeLayer="FLANGE";
            var ids=new Dictionary<Tag,bool>();
            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))
            {
                var prior=obj as NamedPropertyTable;
                if(prior!=null)ids[prior.Tag]=true;
            }
            var manager=OptCall(fem,"NewThermoOpticalPropMgr");
            Need(manager!=null,"NX 광학 관리자 없음");
            try{OptCall(manager,"ImportFromXml",catalog);}
            finally{OptCall(manager,"Destroy");}
            var types=new List<string>();
            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))
            {
                var item=obj as NamedPropertyTable;
                if(item==null||ids.ContainsKey(item.Tag))continue;
                try
                {
                    string d=CatalogMetadata(item,"DescriptorType"),lang=CatalogMetadata(item,"LanguageName"),
                        solver=CatalogMetadata(item,"SolverName");
                    if(String.IsNullOrWhiteSpace(d)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(solver))continue;
                    string row=Cell(d)+"\t"+Cell(lang)+"\t"+Cell(solver)+"\t3";
                    if(types.Contains(row))continue;
                    if(ValidPrototype(item,true))types.Add(row);
                }
                catch(NXException ex){if(StopNX(ex))throw;Log("광학 카탈로그 항목 조회 실패 · "+ex.Message);}
            }
            File.WriteAllLines(FileAt("optical-types.tsv"),types.ToArray(),Encoding.UTF8);
        }
        static string OpticalDescriptor(NamedPropertyTable card)
        {
            var prop=card.GetType().GetProperty("DescriptorType");
            return (prop==null?null:prop.GetValue(card,null) as string)??card.PropertyTable.DescriptorNeutralName??"";
        }
        NamedPropertyTable CloneOptical(NamedPropertyTable source)
        {
            if(source==null)return null;
            NamedPropertyTable copy;
            try{cardAttempts++;copy=OptCall(fem.ModelingObjectPropertyTables,"CopyModelingObjectPropertyTable",source) as NamedPropertyTable;}
            catch(MissingMethodException){return null;}
            catch(NXException e){if(StopNX(e))throw;RecordCard("COPY_FAIL",OpticalDescriptor(source),"","",0,e);return null;}
            if(copy==null)return null;
            Need(copy!=null && copy.Tag!=source.Tag && copy.PropertyTable.Tag!=source.PropertyTable.Tag,"광학 카드 분리 실패");
            return copy;
        }
        // Model-type descriptors and the keys on a property table are different
        // namespaces. Keep the native language and solver for every candidate.
        sealed class CardType
        {
            internal string type,language,solver;
            internal CardType(string d,string l,string s){type=d;language=l;solver=s;}
        }
        readonly List<CardType> opticalTypes=new List<CardType>();
        readonly List<Tag> prototypes=new List<Tag>();
        readonly Dictionary<int,bool> labelsUsed=new Dictionary<int,bool>();
        bool examinedCards,seedTried;
        int cardAttempts,cardError;
        string cardFailure;
        static void Candidate(List<CardType> list,string d,string lang,string solver)
        {
            if(String.IsNullOrWhiteSpace(d)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(solver))return;
            if(!list.Any(v=>v.type==d && v.language==lang && v.solver==solver))list.Add(new CardType(d,lang,solver));
        }
        static bool SafeTemplate(BasePropertyTable t)
        {
            // A different coating may carry independent wavelength, transmission
            // or specular data. Only borrow its descriptor, not those values.
            for(int i=0;i<t.GetPropertyCount();i++)
            {
                string k=Canon(t.GetPropertyNameByIndex(i)??"");
                if(HasWord(k,"TRANSMISS","TRANSMIT","SPECULAR","WAVELENGTH","BRDF","투과","정반사"))return false;
            }
            return true;
        }
        bool ValidPrototype(NamedPropertyTable item,bool activate)
        {
            if(item==null||item.PropertyTable==null)return false;
            var table=item.PropertyTable;
            if(!roots.ContainsKey(table.Tag))roots[table.Tag]="Catalog/"+OpticalDescriptor(item);
            try
            {
                if(activate)Switches(table,true);
                else if(!snapshots.ContainsKey(table.Tag))Inventory(table);
                return !unresolved.ContainsKey(table.Tag)&&Match(table,6)!=null&&Match(table,7)!=null;
            }
            catch(NXException e){if(StopNX(e))throw;return false;}
        }
        void ExportPrototype(NamedPropertyTable item)
        {
            // Export just one new, uniquely named optical object. Never transfer
            // the full factory catalog or user-defined objects between FEMs.
            string path=FileAt("optical-seed.xml");
            if(File.Exists(path)||item==null)return;
            object manager=null;
            try
            {
                string name=CatalogMetadata(item,"Name");
                if(!name.StartsWith("PLP_",StringComparison.Ordinal))return;
                manager=OptCall(fem,"NewThermoOpticalPropMgr");
                if(manager==null)return;
                OptCall(manager,"Export",path,new NamedPropertyTable[]{item});
            }
            catch(Exception e)
            {
                if(e is OperationCanceledException||StopNX(e))throw;
                if(File.Exists(path))File.Delete(path);
                Log("광학 XML 내보내기 생략 · "+e.Message);
            }
            finally{if(manager!=null)OptCall(manager,"Destroy");}
        }
        NamedPropertyTable ImportPrototype()
        {
            string path=FileAt("optical-seed.xml");
            if(seedTried||!File.Exists(path))return null;
            seedTried=true;
            var keys=new Dictionary<Tag,bool>();
            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))
            {
                var card=obj as NamedPropertyTable;
                if(card!=null)keys[card.Tag]=true;
            }
            var manager=OptCall(fem,"NewThermoOpticalPropMgr");
            try{OptCall(manager,"ImportFromXml",path);}
            finally{OptCall(manager,"Destroy");}
            var fresh=new List<NamedPropertyTable>();
            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))
            {
                var card=obj as NamedPropertyTable;
                if(card!=null && !keys.ContainsKey(card.Tag))fresh.Add(card);
            }
            Need(fresh.Count==1 && ValidPrototype(fresh[0],true),"검증된 광학 카드 한 개를 복원하지 못했습니다.");
            var restored=fresh[0];
            Need(opticalTypes.Any(x=>x.type==OpticalDescriptor(restored)&&x.language==CatalogMetadata(restored,"LanguageName")
                && x.solver==CatalogMetadata(restored,"SolverName")),"복원한 광학 카드 형식 불일치");
            prototypes.Insert(0,restored.Tag);
            return restored;
        }
        void RecordCard(string action,string d,string language,string solver,int id,NXException e)
        {
            if(e!=null)cardError=e.ErrorCode;
            File.AppendAllText(FileAt("optical-card-attempts.tsv"),
                activeLayer+"\t"+action+"\t"+Cell(d)+"\t"+Cell(language)+"\t"+Cell(solver)+"\t"+id+
                "\t"+(e==null?"-":e.ErrorCode.ToString(CultureInfo.InvariantCulture))+"\t"+Cell(e==null?"":e.Message)+Environment.NewLine,Encoding.UTF8);
        }
        int FreeLabel()
        {
            int i=1;
            while(labelsUsed.ContainsKey(i))i++;
            return i;
        }
        void RememberLabel(NamedPropertyTable card)
        {
            var info=card.GetType().GetProperty("Label");
            if(info!=null)labelsUsed[Convert.ToInt32(info.GetValue(card,null),CultureInfo.InvariantCulture)]=true;
        }
        void DiscoverCards()
        {
            if(examinedCards)return;
            examinedCards=true;
            foreach(string file in new[]{FileAt("optical-types.tsv"),FileAt("optical-factory.tsv")})
            if(File.Exists(file))foreach(string line in File.ReadAllLines(file,Encoding.UTF8))
            {
                string[] p=line.Split('\t');
                if(p.Length==4&&p[3]=="3")Candidate(opticalTypes,Raw(p[0]),Raw(p[1]),Raw(p[2]));
            }
            Array objects=null;
            try{objects=OptCall(fem.ModelingObjectPropertyTables,"ToArray") as Array;}
            catch(MissingMethodException){}
            catch(NXException ex){if(StopNX(ex))throw;}
            if(objects==null)return;
            foreach(object obj in objects)
            {
                var item=obj as NamedPropertyTable;
                if(item==null)continue;
                try
                {
                    RememberLabel(item);
                    string type=OpticalDescriptor(item);
                    if(!OpticalName(Canon(type+item.PropertyTable.DescriptorNeutralName+item.PropertyTable.DescriptorSpecificName)))continue;
                    if(!ValidPrototype(item,false))continue;
                    string lang=CatalogMetadata(item,"LanguageName"),solver=CatalogMetadata(item,"SolverName");
                    if(lang==""||solver==""){string a;fem.GetSolverAndAnalysisType(out solver,out a);lang=solver;}
                    Candidate(opticalTypes,type,lang,solver);
                    if(SafeTemplate(item.PropertyTable))prototypes.Add(item.Tag);
                }
                catch(NXException e){if(StopNX(e))throw;Log("광학 형식 조회 실패 · "+e.Message);}
            }
        }
        const string OpticalLabel="Aluminium";
        bool sameOptics;
        readonly List<string> opticalNames=new List<string>();
        NamedPropertyTable CreateOptical(CardType candidate)
        {
            string d=candidate.type,l=candidate.language,s=candidate.solver;
            foreach(int id in new[]{0,FreeLabel()})
            {
                cardAttempts++;
                try
                {
                    // Subsequent independent cards may need a temporary unique creation name.
                    string name=shellCards.Count==0?OpticalLabel:"TMP_"+Guid.NewGuid().ToString("N").Substring(0,10);
                    if(isolated)
                        name=independentCards==0?OpticalLabel:OpticalLabel+"_"+activeLayer+"_"+independentCards;
                    var card=fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable(d,l,s,name,id);
                    RecordCard(card==null?"EMPTY":"CREATE",d,l,s,id,null);
                    if(card==null)continue;
                    RememberLabel(card);
                    if(isolated)independentCards++;
                    return card;
                }
                catch(NXException ex)
                {
                    if(StopNX(ex))throw;
                    RecordCard("REJECT",d,l,s,id,ex);
                }
            }
            return null;
        }
        static Array ReferenceArray(NXOpen.CAE.PropertyTable t,string k)
        {
            object[] args={k,null};
            OptCall(t,"GetReferencePropertyValueArray",args);
            return args[1] as Array;
        }
        static void AssignReferenceArray(NXOpen.CAE.PropertyTable t,string k,NamedPropertyTable item)
        {
            var method=t.GetType().GetMethod("SetReferencePropertyValueArray");
            Need(method!=null,"광학 참조 배열 API 없음");
            var type=method.GetParameters()[1].ParameterType.GetElementType();
            Need(type!=null && type.IsInstanceOfType(item),"광학 참조 배열 형식 불일치");
            Array values=Array.CreateInstance(type,1);values.SetValue(item,0);
            OptCall(t,"SetReferencePropertyValueArray",k,values);
        }
        NamedPropertyTable NewOptical(string desc,string slot,NamedPropertyTable before)
        {
            string cache=(sameOptics?"SHELL":activeLayer)+"\t"+Cell(slot)+"\t"+Cell(desc)+"\t"+(before==null?"-":before.Tag.ToString());
            NamedPropertyTable result;
            Tag cached;
            if(isolated && localCards.TryGetValue(cache,out result))return result;
            if(!isolated && shellCards.TryGetValue(cache,out cached))
            {
                result=LiveCard(cached);
                Need(result.Name==OpticalLabel,"공유 광학 카드 재조회 불일치");
                return result;
            }
            DiscoverCards();
            string actual=before==null?"":OpticalDescriptor(before);
            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);
            bool split=HasWord(Canon(slot),"SOLAR","INFRARED","IROPTIC","SHORTWAVE","LONGWAVE","태양","적외선");
            bool complete=before!=null && ValidPrototype(before,false);
            bool preferAdvanced=!split && !complete && (opticalTypes.Count>0||HasWord(Canon(desc),"ADVANCED","고급"));
            result=preferAdvanced?null:CloneOptical(before);
            var candidates=new List<CardType>();
            if(!split)foreach(CardType type in opticalTypes)
                Candidate(candidates,type.type,type.language,type.solver);
            if(!split && HasWord(Canon(desc),"ADVANCED","고급"))Candidate(candidates,desc,solver,solver);
            if(before!=null)
            {
                Candidate(candidates,actual,CatalogMetadata(before,"LanguageName"),CatalogMetadata(before,"SolverName"));
                if(OpticalName(Canon(actual)))Candidate(candidates,actual,solver,solver);
            }
            // Legacy slot descriptors are considered only after native types.
            if(before==null || HasWord(Canon(desc),"ADVANCED","고급"))
                Candidate(candidates,desc,solver,solver);
            foreach(CardType candidate in candidates)
            {
                if(result!=null)break;
                result=CreateOptical(candidate);
            }
            if(!split && result==null)
            {
                foreach(var template in prototypes)
                {
                    if(before!=null&&before.Tag==template)continue;
                    result=CloneOptical(LiveCard(template));
                    if(result!=null)break;
                }
                if(result==null)result=ImportPrototype();
            }
            if(result==null&&preferAdvanced)result=CloneOptical(before);
            if(result==null)
                cardFailure=before!=null||prototypes.Count>0?"COPY":candidates.Count==0?"DISCOVERY":"CREATE";
            else if(isolated)localCards.Add(cache,result);
            else
            {
                Tag created=result.Tag;
                if(result.Name!=OpticalLabel)
                {
                    activity="광학 카드 이름 · "+OpticalLabel;
                    result.SetName(OpticalLabel);
                    result=LiveCard(created);
                }
                Need(result.Name==OpticalLabel,"광학 물성명 설정 실패 · "+OpticalLabel);
                shellCards[cache]=created;
            }
            return result;
        }
        NamedPropertyTable ShellLink(NXOpen.CAE.PropertyTable t,string k,string[] row,NamedPropertyTable old,int side)
        {

            activity="광학 카드 · "+k;
            string kind=row[5];
            if(writing)
            {
                int owner;
                if(old==null || !opticalOwners.TryGetValue(old.Tag,out owner) || owner!=side)
                {
                    var item=NewOptical(row[6],k,old);
                    if(item==null && old!=null && (OpticalName(Canon(OpticalDescriptor(old))) ||
                        Outward(Canon(k)) || old.GetType().GetProperty("DescriptorType")!=null))
                    {
                        // Do not modify an existing NX card in place. Its inward
                        // or third-party consumers may not be visible in this graph.
                        MarkOptics(t,"CARD",k);
                        return null;
                    }
                    if(item!=null)
                    {
                        activity="광학 카드 연결 · "+k;
                        Tag linkedId=item.Tag;
                        if(kind=="NamedPropertyTable")t.SetNamedPropertyTablePropertyValue(k,item);
                        else if(kind=="Reference")OptCall(t,"SetReferencePropertyValue",k,item);
                        else if(kind=="ReferenceArray")AssignReferenceArray(t,k,item);
                        else OptCall(t,"SetNamedPropertyTableArrayPropertyValue",k,new NamedPropertyTable[]{item});
                        old=kind=="NamedPropertyTable"?t.GetNamedPropertyTablePropertyValue(k):
                            kind=="Reference"?t.GetReferencePropertyValue(k) as NamedPropertyTable:
                            kind=="ReferenceArray"?ReferenceArray(t,k).GetValue(0) as NamedPropertyTable:
                            t.GetNamedPropertyTableArrayPropertyValue(k).FirstOrDefault(v=>v!=null);
                        Need(old!=null && old.Tag==linkedId,"셸 광학 카드 연결 실패 · "+k);
                    }
                }
            }
            if(old==null)
            {
                if(row[6]!="")MarkOptics(t,"CARD",k);
                return null;
            }
            int prior;
            Need(!opticalOwners.TryGetValue(old.Tag,out prior)||prior==side||sameOptics,"광학값이 다른 셸의 카드 공유 · "+k);
            // Anonymous split-band fields can be built into a section. Only a linked
            // NX optical model has a separate object name.
            if(isolated)
                opticalNames.Add(activeLayer+"\tNOT_CHECKED\t"+Cell(k));
            else if(old.GetType().Name=="ModelingObjectPropertyTable" || Outward(Canon(k)) || OpticalName(Canon(OpticalDescriptor(old))))
            {
                activity="광학 카드 이름 확인 · "+k;
                string actual=old.Name;
                Need(actual==OpticalLabel,"광학 물성명 재확인 실패 · "+k+" · "+actual);
                opticalNames.Add(activeLayer+"\t"+Cell(actual)+"\t"+Cell(k));
            }
            opticalOwners[old.Tag]=side;
            linkedOptics[old.PropertyTable.Tag]=true;
            return old;
        }
        bool OpticalControlTable(NamedPropertyTable item,string key,string descriptor)
        {
            string label=Canon(key+descriptor);
            if(Outward(label)||Inward(label)||!HasWord(label,"THERMOOPTICALPROPERT","THERMALOPTICALPROPERT","광학물성"))return false;
            var child=item.PropertyTable;
            if(child==null)return false;
            for(int i=0;i<child.GetPropertyCount();i++)
            {
                string k=child.GetPropertyNameByIndex(i);
                if(String.IsNullOrWhiteSpace(k))continue;
                if(Radiation(Canon(k))||SideToggle(Canon(k))!="")return true;
            }
            return false;
        }
        void Graph(List<NXOpen.CAE.PropertyTable> tables,NXOpen.CAE.PropertyTable t,string origin)
        {
            if(t==null||tables.Any(v=>v.Tag==t.Tag))return;
            tables.Add(t);roots[t.Tag]=origin;Switches(t,writing);
            int side=Array.IndexOf(layerNames,activeLayer);
            if(writing)Separate(t,side);
            foreach(var pair in snapshots[t.Tag])
            {
                string k=pair.Key;
                string[] row=Columns(pair.Value);
                string kind=row[5];
                if(!LinkKind(kind))continue;
                bool optical=LinkedSide(t,row);
                if(side==0 && (optical || HasWord(Canon(k+row[6]),"RADIATION","OPTIC","광학","복사물성")))continue;
                if(optical && (unresolved.ContainsKey(t.Tag)||Inward(Canon(k+row[6]))))continue;
                // Some collectors enumerate inactive alternative slots. Only
                // the active descriptor may receive a new optical reference.
                if(optical && row[6]=="" && snapshots[t.Tag].Values.Any(line=>{
                    var other=Columns(line);
                    return other[6]!="" && LinkedSide(t,other) && !Inward(Canon(other[3]+other[6]));
                }))continue;
                NamedPropertyTable entry=null;
                if(kind=="NamedPropertyTable")entry=t.GetNamedPropertyTablePropertyValue(k);
                else if(kind=="NamedPropertyTableArray")
                {
                    var entries=t.GetNamedPropertyTableArrayPropertyValue(k);
                    if(entries!=null&&entries.Length>1)
                    {
                        // No implied order of sides in an unlabelled array.
                        if(optical){MarkOptics(t,"AMBIGUOUS",k);continue;}
                        foreach(var item in entries)if(item!=null)Graph(tables,item.PropertyTable,origin+"/"+k);
                        continue;
                    }
                    if(entries!=null&&entries.Length==1)entry=entries[0];
                }
                else if(kind=="ReferenceArray")
                {
                    if(!optical)continue;
                    var entries=ReferenceArray(t,k);
                    if(entries!=null && entries.Length>1){MarkOptics(t,"AMBIGUOUS",k);continue;}
                    if(entries!=null && entries.Length==1)
                    {
                        entry=entries.GetValue(0) as NamedPropertyTable;
                        if(entry==null && entries.GetValue(0)!=null){MarkOptics(t,"UNSUPPORTED",k);continue;}
                    }
                }
                else
                {
                    var reference=t.GetReferencePropertyValue(k);
                    entry=reference as NamedPropertyTable;
                    if(reference!=null&&entry==null){if(optical)MarkOptics(t,"UNSUPPORTED",k);continue;}
                }
                // The active exterior link supersedes an empty generic
                // alternative. Never skip a populated or a split-band override.
                if(optical && entry==null && side!=0 && !Outward(Canon(k)) &&
                   !HasWord(Canon(k),"SOLAR","INFRARED","IROPTIC","SHORTWAVE","LONGWAVE","적외선","태양") &&
                   snapshots[t.Tag].Values.Any(line=>{
                       var other=Columns(line);
                       return other[6]!=""&&LinkedSide(t,other)&&Outward(Canon(other[3]));
                   }))continue;
                if(optical && (entry==null || !OpticalControlTable(entry,k,row[6])))
                    entry=ShellLink(t,k,row,entry,side);
                if(entry!=null)
                {
                    if(linkedOptics.ContainsKey(t.Tag))linkedOptics[entry.PropertyTable.Tag]=true;
                    Graph(tables,entry.PropertyTable,origin+"/"+k);
                }
            }
        }
        bool writing;
        void AddPhysical(List<NXOpen.CAE.PropertyTable> tables,int side)
        {
            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);
            foreach(var t in tables.ToArray())
            foreach(string k in snapshots[t.Tag].Keys)
            {
                if(Role(t,k)!="11" || k!=Match(t,11))continue;
                Need(t.GetPropertyType(k).ToString()=="NamedPropertyTable","카드 연결 형식 오류 · "+k);
                if(t.GetNamedPropertyTablePropertyValue(k)!=null)continue;
                string desc=t.GetPropertyDescriptorName(k);
                Need(!String.IsNullOrEmpty(desc),"NX 카드 디스크립터 누락 · "+k);
                string name="PL_"+side+"_"+Guid.NewGuid().ToString("N").Substring(0,8);
                NamedPropertyTable item=fem.PhysicalPropertyTables.CreatePhysicalPropertyTable(desc,solver,solver,name,0);
                Need(item!=null,"NX 카드 생성 실패 · "+desc);
                t.SetNamedPropertyTablePropertyValue(k,item);
                Graph(tables,item.PropertyTable,roots[t.Tag]+"/"+k);
            }
        }
        string MaterialKey(NXOpen.CAE.PropertyTable t)
        {
            string k=Match(t,10);

            return k;
        }
        readonly string[] layerNames={"CORE","FLANGE","RIB"};
        readonly int[] missing=new int[3];
        readonly List<string> failures=new List<string>();
        string activeLayer="";
        void Issue(string message)
        {
            string line=activeLayer+" | "+message;
            if(failures.Contains(line))return;
            failures.Add(line);
            File.AppendAllText(FileAt("panel-issues.txt"),line+Environment.NewLine,Encoding.UTF8);
        }
        string activity="";
        static bool InvalidOM(Exception ex)
        {
            for(var e=ex;e!=null;e=e.InnerException)
            {
                string msg=Canon(e.Message??"");
                if(msg.Contains("INVALIDOMDATASTRUCTURE") ||
                   msg.Contains("OM데이터구조") && HasWord(msg,"잘못","유효하지","올바르지"))return true;
            }
            return false;
        }
        static bool StopNX(Exception ex)
        {
            var nx=ex as NXException;
            return nx!=null&&nx.ErrorCode==906 || InvalidOM(ex);
        }
        sealed class CoatAbort:Exception
        {
            internal CoatAbort(string message,Exception inner):base(message,inner){}
        }
        internal Exception Abort(Exception error,string context)
        {
            if(error is CoatAbort || !InvalidOM(error))return error;
            Exception source=error;
            while(source.InnerException!=null && !(source is NXException))source=source.InnerException;
            var nx=source as NXException;
            string message=context+(activity==""?"":" · "+activity)+" · NX "+
                (nx==null?"OM":nx.ErrorCode.ToString(CultureInfo.InvariantCulture))+" · "+source.Message;
            string location=(activeLayer==""?"FEM":activeLayer)+" | "+message;
            try{Issue(message);}catch(IOException){}catch(UnauthorizedAccessException){}
            try{File.AppendAllText(FileAt("coat-om.txt"),location+Environment.NewLine+
                error.ToString()+Environment.NewLine,Encoding.UTF8);}catch(IOException){}catch(UnauthorizedAccessException){}
            return new CoatAbort(location+" · coat-om.txt",error);
        }
        void Probe(string step,System.Action operation)
        {
            string prior=activity;
            activity="";
            try{operation();}
            catch(OperationCanceledException){throw;}
            catch(CoatAbort){throw;}
            catch(Exception ex)
            {
                if(InvalidOM(ex))throw Abort(ex,step);
                var nx=ex as NXException;
                if(nx!=null&&nx.ErrorCode==906)throw;
                Issue(step+" · "+(nx==null?"":"NX "+nx.ErrorCode+" · ")+ex.Message);
            }
            finally{activity=prior;}
        }
        string diagFile;
        void DiagnoseOptics(List<NXOpen.CAE.PropertyTable> tables,int mask,Mesh mesh)
        {
            string code=mask==0?"OK":mask==3?"NO_SLOT":"PARTIAL",detail="";
            if(mask!=0)
            {
                foreach(var t in tables)
                {
                    if(optReason.ContainsKey(t.Tag)){code=optReason[t.Tag];detail=optKey[t.Tag];break;}
                    if(linkedOptics.ContainsKey(t.Tag)&&mask==3)code="FIELDS";
                    if((mask&1)!=0 && HasRole(t,"6") && Match(t,6)==null ||
                       (mask&2)!=0 && HasRole(t,"7") && Match(t,7)==null)
                    {code="AMBIGUOUS";detail=roots[t.Tag];break;}
                    foreach(string line in snapshots[t.Tag].Values)
                    {
                        string[] row=Columns(line);
                        string n=Canon(row[3]+row[6]);
                        if(Inward(n)||Auxiliary(n))continue;
                        int role=SemanticRole(n,"",false);
                        if((role==6&&(mask&1)!=0||role==7&&(mask&2)!=0)&&!LinkKind(row[5])&&Role(t,row[3])=="")
                        {code="UNSUPPORTED";detail=row[3]+" / "+row[4];}
                        else if(code=="NO_SLOT" && LinkedSide(t,row)){code="CARD";detail=row[3];}
                    }
                }
            }
            File.AppendAllText(diagFile,activeLayer+"\t"+mesh.MeshCollector.Tag+"\t"+mesh.Tag+"\t"+mask+
                "\t"+code+"\t"+Cell(detail)+Environment.NewLine,Encoding.UTF8);
        }
        string opticalFile;
        void Optics(List<NXOpen.CAE.PropertyTable> tables,int side,double[] a,bool set,Mesh mesh)
        {
            // Bulk material optics alone do not establish a radiating shell surface.
            string[] values={"-","-"};
            var paths=new List<string>();
            bool blocked=tables.Any(t=>unresolved.ContainsKey(t.Tag));
            int mask=0;
            bool linked=tables.Any(t=>linkedOptics.ContainsKey(t.Tag));
            bool hasLinkedQuantity=linked && tables.Any(t=>linkedOptics.ContainsKey(t.Tag) &&
                (Match(t,6)!=null||Match(t,7)!=null));
            for(int i=6;i<=7;i++)
            {
                int field=i;
                var found=new List<BasePropertyTable>();
                if(!blocked)foreach(var t in tables)
                {
                    if(Match(t,field)==null)continue;
                    // A linked card takes precedence. A separate, single-quantity
                    // scalar on the parent can complement a split IR/solar card.
                    if(linked && !linkedOptics.ContainsKey(t.Tag) &&
                       (!hasLinkedQuantity || Match(t,field==6?7:6)!=null || tables.Any(v=>linkedOptics.ContainsKey(v.Tag)&&Match(v,field)!=null)))continue;
                    found.Add(t);
                }
                if(found.Count==0){mask|=1<<(field-6);continue;}
                foreach(var candidate in found)
                {
                    var target=candidate;
                    Probe(field==6?"흡수율":"방사율",delegate{
                        var id=target.Tag;
                        string key=Match(target,field);
                        Dictionary<string,double> done;
                        if(!writtenOptics.TryGetValue(id,out done))writtenOptics.Add(id,done=new Dictionary<string,double>());
                        double earlier;
                        bool shared=done.TryGetValue(key,out earlier);
                        Need(!shared||earlier==a[field],"공유 광학 필드 값 충돌 · "+key);
                        values[field-6]=R(Scalar(target,field,a[field],set&&!shared));
                        if(set)done[key]=a[field];
                        paths.Add((field==6?"solar=":"IR=")+Cell(roots[target.Tag])+"/"+Cell(Match(target,field)));
                    });
                }
            }
            // Linking an optical property can change an editor's default side.
            // Material or optical linking can also make Radiation Type visible
            // for the first time. Re-inventory the two actual collector tables.
            if(set)foreach(var table in tables)
            {
                string origin=roots[table.Tag];
                if(!CollectorTable(origin) || linkedOptics.ContainsKey(table.Tag))continue;
                bool previous=topControls.ContainsKey(table.Tag);
                if(!previous && origin!="Collector" && origin!="Builder")continue;
                Inventory(table);
                string selector=TypeSelector(table);
                if(selector!=null){SetShellTop(table,selector,true);continue;}
                if(!previous || unresolved.ContainsKey(table.Tag))continue;
                foreach(var item in snapshots[table.Tag])
                {
                    var row=Columns(item.Value);
                    if(Radiation(Canon(item.Key)) || Radiation(Canon(row[6])))
                        OpticalMenu(table,item.Key,row,true);
                }
            }
            ShellStatus(tables);
            missing[side]|=mask;
            if(!set)DiagnoseOptics(tables,mask,mesh);
            paths.Sort(StringComparer.Ordinal);
            string links=String.Join(" | ",paths.ToArray());
            opticalPaths.Add(activeLayer+"\t"+mask+"\t"+links);
            if(!set)File.AppendAllText(opticalFile,activeLayer+"\t"+mesh.MeshCollector.Tag+"\t"+mesh.Tag+"\tTOP\t"+
                values[0]+"\t"+values[1]+"\t"+mask+"\t"+links+Environment.NewLine,Encoding.UTF8);
        }
        string priorPaths;
        void CheckShellPaths(bool set,bool reopen)
        {
            opticalPaths.Sort(StringComparer.Ordinal);
            string current=String.Join("\n",opticalPaths.ToArray());
            if(set){priorPaths=current;return;}
            string evidence=FileAt("shell-optics-links.tsv");
            if(reopen)priorPaths=File.ReadAllText(evidence,Encoding.UTF8);
            Need(current==priorPaths,"셸 광학 카드 연결 경로 변경 · 저장 전후 확인 필요");
            if(!reopen)File.WriteAllText(evidence,current,Encoding.UTF8);
        }
        internal string OpticalStatus(){return String.Join(",",missing);}
        // Resolve the solver-facing section before any element-local overrides.
        // NX may expose the section only through a collector editor.
        MeshCollectorBuilder Editor(Mesh mesh)
        {
            var c=mesh.MeshCollector as NXOpen.CAE.MeshCollector;
            if(c==null)return null;
            try
            {
                var mgr=(NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;
                return mgr.CreateCollectorBuilder(c,c.CollectorNeutralType);
            }
            catch(NXException ex)
            {
                if(StopNX(ex))throw;
                Log("Collector editor unavailable, checking element tables · "+ex.Message);
                return null;
            }
        }
        readonly Dictionary<Tag,int> sectionOwners=new Dictionary<Tag,int>();
        void Separate(NXOpen.CAE.PropertyTable t,int side)
        {
            foreach(var slot in snapshots[t.Tag].Keys)
                if(Role(t,slot)=="11")SeparateSlot(t,side,slot);
        }
        void SeparateSlot(NXOpen.CAE.PropertyTable t,int side,string k)
        {
            var existing=t.GetNamedPropertyTablePropertyValue(k);
            if(existing==null)return;
            int owner;
            if(sectionOwners.TryGetValue(existing.Tag,out owner) && owner!=side)
            {
                var physical=existing as NXOpen.CAE.PhysicalPropertyTable;
                Need(physical!=null,"층 간 공유 단면 카드 분리 불가 · "+k);
                var copy=fem.PhysicalPropertyTables.CopyPhysicalPropertyTable(physical);
                Need(copy!=null && copy.Tag!=existing.Tag,"층별 단면 카드 복제 실패 · "+k);
                t.SetNamedPropertyTablePropertyValue(k,copy);
                existing=t.GetNamedPropertyTablePropertyValue(k);
                Need(existing!=null && existing.Tag==copy.Tag,"층별 단면 카드 연결 실패 · "+k);
            }
            sectionOwners[existing.Tag]=side;
        }
        void Link(NXOpen.CAE.PropertyTable t,string k,PhysicalMaterial m)
        {
            if(t.GetPropertyType(k).ToString()=="PhysicalMaterial")
            {
                try
                {
                    using(var opt=fem.NewMaterialOptions())
                    {
                        opt.MaterialInherited=false;
                        opt.Material=m;
                        t.SetPhysicalMaterialPropertyValue(k,opt);
                    }
                    return;
                }
                catch(NXException e){if(StopNX(e))throw;Log("Base material setter · "+e.Message);}
            }
            t.SetMaterialPropertyValue(k,false,m);
        }
        PhysicalMaterial Linked(NXOpen.CAE.PropertyTable t,string k,out bool inherited)
        {
            if(t.GetPropertyType(k).ToString()=="PhysicalMaterial")
            {
                try
                {
                    using(var opt=t.GetPhysicalMaterialPropertyValue(k))
                    {
                        if(opt!=null){inherited=opt.MaterialInherited;return opt.Material;}
                    }
                }
                catch(NXException e){if(StopNX(e))throw;Log("Base material getter · "+e.Message);}
            }
            PhysicalMaterial material;
            t.GetMaterialPropertyValue(k,out inherited,out material);
            return material;
        }
        string reportFile;
        void ApplyGroup(List<Mesh> meshes,int side,string name,double[] a,PhysicalMaterial mat,bool set,int firstLabel)
        {
            var first=meshes[0];
            string collectorSelector=null;
            bool committed=false;
            activity="CreateCollectorBuilder";
            var editor=Editor(first);
            bool finished=false;
            int initial=failures.Count;
            try
            {
                bool rename=false;
                activity="Collector · 물성 필드";
                var group=new List<NXOpen.CAE.PropertyTable>();
                if(editor!=null)Graph(group,editor.PropertyTable,"Builder");
                Graph(group,first.MeshCollector.ElementPropertyTable,"Collector");
                if(set && (!group.Any(t=>MaterialKey(t)!=null) || side!=0&&!group.Any(t=>Match(t,0)!=null)))
                    AddPhysical(group,side);
                bool edit=editor!=null&&group.Any(t=>roots[t.Tag].StartsWith("Builder")&&
                    (MaterialKey(t)!=null||Match(t,0)!=null||Match(t,9)!=null||HasRole(t,"11")||HasRole(t,"12")||menuTables.ContainsKey(t.Tag)||snapshots[t.Tag].Values.Any(line=>LinkedSide(t,Columns(line)))||Match(t,6)!=null||Match(t,7)!=null));
                var seen=new Dictionary<Tag,double>();
                var assigned=new Dictionary<Tag,double[]>();
                foreach(var mesh in meshes)
                {
                    var tables=new List<NXOpen.CAE.PropertyTable>(group);
                    Graph(tables,mesh.ElementPropertyTable,"Mesh");
                    if(set && (!tables.Any(t=>MaterialKey(t)!=null) || side!=0&&!tables.Any(t=>Match(t,0)!=null)))
                        AddPhysical(tables,side);
                    BasePropertyTable material=null;
                    string paths="";
                    double[] measured=null;double thickness=0;
                    Probe("재료 연결",delegate{
                        if(set && mat==null)return;
                        foreach(var t in tables)
                        {
                            string k=MaterialKey(t);
                            if(k==null)continue;
                            bool local=roots[t.Tag].StartsWith("Mesh");
                            bool inherited=false;
                            PhysicalMaterial selected=null;
                            if(set&&!assigned.ContainsKey(t.Tag))
                            {
                                // Preserve genuine inheritance. Explicit per-mesh overrides must be updated too.
                                if(local&&material!=null)
                                {
                                    try{selected=Linked(t,k,out inherited);}
                                    catch(NXException e){if(StopNX(e))throw;inherited=false;}
                                    if(inherited)continue;
                                }
                                Link(t,k,mat);
                            }
                            selected=Linked(t,k,out inherited);
                            if(local&&inherited&&material!=null)continue;
                            Need(selected!=null&&!inherited&&selected.Name==name,"재료 연결 불일치 · "+roots[t.Tag]+" / "+k+" · "+name);
                            material=selected.GetPropTable();
                            Need(material!=null,"재료 테이블 누락 · "+name);
                            if(!assigned.ContainsKey(t.Tag))assigned[t.Tag]=Thermal(material,a,side,false);
                            measured=assigned[t.Tag];
                            paths+=roots[t.Tag]+"/"+k+" ";
                        }
                        Need(material!=null,"Collector 및 메시의 재료 지정 필드 없음 · "+name);
                    });
                    if(side!=0)
                        Probe("두께",delegate{
                            int n=0;
                            foreach(var t in tables)if(Match(t,0)!=null)
                            {
                                if(!seen.ContainsKey(t.Tag))seen[t.Tag]=Scalar(t,0,a[0],set);
                                thickness=seen[t.Tag];n++;
                            }
                            Need(n!=0,"표피 두께 필드 없음");
                        });
                    Need(side!=0,"Unexpected solid layer");
                    Probe("광학 카드",delegate{Optics(tables,side,a,set,mesh);});
                    if(!set && measured!=null && failures.Count==initial)
                        File.AppendAllText(reportFile,activeLayer+"\t"+mesh.MeshCollector.Tag+"\t"+mesh.Tag+"\t"+name+"\t"+
                            (side==0?"-":R(thickness))+"\t"+String.Join("\t",measured.Skip(1).Take(5).Select(v=>R(v)).ToArray())+
                            "\t"+missing[side]+"\t"+Cell(paths)+Environment.NewLine,Encoding.UTF8);
                }
                if(set && side!=0 && editor!=null && failures.Count==initial)
                {
                    // A late-appearing builder selector also requires a commit.
                    foreach(var t in group)
                    {
                        if(roots[t.Tag].StartsWith("Builder") && menuTables.ContainsKey(t.Tag))edit=true;
                        if(roots[t.Tag]=="Collector")collectorSelector=TypeSelector(t);
                    }
                }
                if(set && (edit||rename) && failures.Count==initial)
                {
                    activity="Collector.Validate";
                    Need(editor.Validate(),"Collector Validate 실패 · "+name);
                    activity="Collector.Commit";
                    editor.Commit();committed=true;
                }
                finished=true;
            }
            finally
            {
                if(editor!=null)
                {
                    if(finished){activity="Collector.Destroy";editor.Destroy();}
                    else try{editor.Destroy();}catch(Exception cleanup){Log("Collector 정리 · "+cleanup.Message);}
                }
            }
            if(committed && collectorSelector!=null)
            {
                // A builder commit can restore a cached side over the live element
                // table. Reacquire by element label after the editor is destroyed.
                var live=CurrentMesh(firstLabel).MeshCollector.ElementPropertyTable;
                Need(live!=null,"셸 Collector ElementPropertyTable 누락");
                roots[live.Tag]="Collector";
                Inventory(live);
                Need(TypeSelector(live)==collectorSelector,"Collector 커밋 후 Radiation Type 필드 변경");
                SetShellTop(live,collectorSelector,true);
            }
        }
        void CheckNames(bool set,bool reopen)
        {
            opticalNames.Sort(StringComparer.Ordinal);
            if(set)return;
            string path=FileAt(reopen?"optical-names-readback.tsv":"optical-names-updated.tsv");
            string data="layer\tname\tkey"+Environment.NewLine+String.Join(Environment.NewLine,opticalNames.ToArray());
            if(reopen)Need(File.ReadAllText(FileAt("optical-names-updated.tsv"),Encoding.UTF8)==data,
                "저장 후 광학 물성명 또는 연결 변경");
            File.WriteAllText(path,data,Encoding.UTF8);
        }
        internal void Properties(Dictionary<Tag,Mesh>[] layers,bool set)
        {
            writing=set;
            if(set)
            {
                File.WriteAllText(FileAt("optical-card-status.tsv"),"layer\tcode\tnxError\tattempts"+Environment.NewLine,Encoding.UTF8);
                File.WriteAllText(FileAt("optical-card-attempts.tsv"),"layer\taction\tdescriptor\tlanguage\tsolver\tlabel\tnxError\tmessage"+Environment.NewLine,Encoding.UTF8);
            }
            opticalNames.Clear();writtenOptics.Clear();localCards.Clear();independentCards=0;
            topControls.Clear();shellRadiation.Clear();
            coreControls.Clear();corePaths.Clear();controlledCore=0;
            sectionOwners.Clear();opticalOwners.Clear();shellCards.Clear();opticalPaths.Clear();
            menuTables.Clear();unresolved.Clear();linkedOptics.Clear();
            bool reopen=inventoryFile==FileAt("thermal-fields-read.txt");
            optReason.Clear();optKey.Clear();
            diagFile=FileAt(reopen?"optical-diagnostics.tsv":"optical-diagnostics-updated.tsv");
            if(!set)File.WriteAllText(diagFile,"layer\tcollectorTag\tmeshTag\tmask\tcode\tdetail"+Environment.NewLine,Encoding.UTF8);
            opticalFile=FileAt(reopen?"shell-optics-readback.tsv":"shell-optics-updated.tsv");
            if(!set)File.WriteAllText(opticalFile,"layer\tcollectorTag\tmeshTag\tface\tsolar\tIR\tmissingMask\tlinks"+Environment.NewLine,Encoding.UTF8);
            reportFile=FileAt(inventoryFile==FileAt("thermal-fields-read.txt")?"material-readback.tsv":"material-updated.tsv");
            if(!set)File.WriteAllText(reportFile,"layer\tcollectorTag\tmeshTag\tmaterial\tthickness_mm\trho\tcp\tkx\tky\tkz\topticsMissingMask\tcheckedLinks"+Environment.NewLine,Encoding.UTF8);
            failures.Clear();
            Array.Clear(missing,0,missing.Length);
            var values=new double[3][];
            for(int layer=0;layer<3;layer++)
                values[layer]=Val("Layer"+layer).Split(',').Select(r=>double.Parse(r,CultureInfo.InvariantCulture)).ToArray();
            sameOptics=!isolated && values[1][6]==values[2][6] && values[1][7]==values[2][7];
            var materials=new Dictionary<string,Tag>(StringComparer.OrdinalIgnoreCase);
            // Build the complete plan before the first NX mutation. Only labels and
            // scalar identities survive the material / collector commit boundaries.
            var plan=new Dictionary<Tag,List<int>>[3];
            for(int layer=0;layer<3;layer++)
            {
                plan[layer]=new Dictionary<Tag,List<int>>();
                foreach(var entry in layers[layer])
                {
                    Tag id=entry.Value.MeshCollector.Tag;
                    if(!plan[layer].ContainsKey(id))plan[layer].Add(id,new List<int>());
                    plan[layer][id].Add(meshLabels[entry.Key]);
                }
            }
            Need(!String.Equals(Val("Name0"),Val("Name1"),StringComparison.OrdinalIgnoreCase) &&
                 !String.Equals(Val("Name0"),Val("Name2"),StringComparison.OrdinalIgnoreCase),"코어와 셸의 재료명을 구분하세요.");
            if(String.Equals(Val("Name1"),Val("Name2"),StringComparison.OrdinalIgnoreCase))
                Need(Val("Name1")==Val("Name2") && values[1][1]==values[2][1] && values[1][2]==values[2][2] &&
                    values[1][3]==values[2][3],"열물성이 다른 플랜지와 보강 셸은 서로 다른 재료명이 필요합니다.");
            for(int side=1;side<3;side++)
            {
                if(plan[side].Count==0)continue;activeLayer=layerNames[side];activity="";
                cardFailure="";cardAttempts=0;cardError=0;
                string name=Val("Name"+side);
                var a=values[side];
                Stage("Space Systems Thermal · "+name+(set?" 물성 적용":" 물성 검사"));
                PhysicalMaterial fresh=null;
                if(set && !materials.ContainsKey(name))Probe("재료 생성",delegate{
                    var committed=CreateMaterial(side,a,name);
                    materials.Add(name,committed.Tag);
                    if(isolated)fresh=committed;
                });
                foreach(var pair in plan[side])
                {
                    var labels=pair.Value;
                    string group="Collector "+pair.Key+" · 요소 "+labels[0];
                    Stage("Coat · "+activeLayer+" · "+group+(isolated?" · 호환":"")+(set?" · 물성 적용":" · 물성 재확인"));
                    Probe(group,delegate{
                        var meshes=new List<Mesh>();
                        foreach(int label in labels)
                        {
                            Mesh current=CurrentMesh(label);
                            Need(meshes.Count==0 || meshes[0].MeshCollector.Tag==current.MeshCollector.Tag,
                                "물성 적용 중 Collector 소속 변경 · "+label);
                            meshes.Add(current);
                        }
                        PhysicalMaterial mat=null;
                        Tag id;
                        if(set && materials.TryGetValue(name,out id))
                        {
                            activity="재료 재조회 · "+name;
                            mat=fresh??CurrentMaterial(id);
                            Need(mat!=null && mat.Tag==id && mat.Name==name,"재료 재조회 실패 · "+name);
                        }
                        ApplyGroup(meshes,side,name,a,mat,set,labels[0]);
                    });
                    fresh=null;
                    localCards.Clear();
                }
                if(set)
                {
                    string state=side==0?(controlledCore==layers[0].Count?"OFF":"NOT_EXPOSED"):
                        missing[side]==0?"OK":cardFailure!=""?cardFailure:"SLOT";
                    File.AppendAllText(FileAt("optical-card-status.tsv"),activeLayer+"\t"+state+"\t"+
                        (state=="OK"||cardError==0?"-":cardError.ToString(CultureInfo.InvariantCulture))+"\t"+cardAttempts+Environment.NewLine,Encoding.UTF8);
                }
                File.AppendAllText(FileAt("panel-diagnostics.txt"),activeLayer+" | "+(set?"APPLY":"READ")+
                    " | "+layers[side].Count+" meshes | "+(side==0?"Radiation OFF="+controlledCore+" NOT_EXPOSED="+(layers[0].Count-controlledCore):
                    "solar="+((missing[side]&1)==0?"checked":"missing")+" | IR="+((missing[side]&2)==0?"checked":"missing"))+" | issues="+
                    failures.Where(v=>v.StartsWith(activeLayer+" | ")).ToList().Count+Environment.NewLine,Encoding.UTF8);
            }
            if(failures.Count!=0)throw new Exception("물성 오류 "+failures.Count+"건 · panel-issues.txt"+Environment.NewLine+
                String.Join(Environment.NewLine,failures.Take(6).ToArray()));
            CheckNames(set,reopen);

            CheckShellRadiation(set,reopen);
            CheckShellPaths(set,reopen);
        }
    }
}
// NX compiles this journal independently of the desktop EXE. Some journal
// hosts only reference mscorlib and System.dll. Keep the small set of
// sequence operations used by the shared geometry code local to this file.
namespace PanelCore
{
internal static class JournalSeq
{
    public static IEnumerable<int> Range(int start, int count)
    {
        if (count < 0) throw new ArgumentOutOfRangeException("count");
        for (int i = 0; i < count; ++i) yield return start + i;
    }
    public static List<T> ToList<T>(this IEnumerable<T> items)
    {
        return new List<T>(items);
    }
    public static T[] ToArray<T>(this IEnumerable<T> items)
    {
        return new List<T>(items).ToArray();
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,U> map)
    {
        foreach (T item in items) yield return map(item);
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,int,U> map)
    {
        int index = 0;
        foreach (T item in items) yield return map(item, index++);
    }
    public static IEnumerable<U> SelectMany<T,U>(this IEnumerable<T> items, Func<T,IEnumerable<U>> map)
    {
        foreach (T item in items)
            foreach (U value in map(item)) yield return value;
    }
    public static IEnumerable<T> Where<T>(this IEnumerable<T> items, Func<T,bool> accept)
    {
        foreach (T item in items) if (accept(item)) yield return item;
    }
    public static bool All<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (!test(item)) return false;
        return true;
    }
    public static bool Any<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return true;
        return false;
    }
    public static T FirstOrDefault<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return item;
        return default(T);
    }
    public static IEnumerable<T> Skip<T>(this IEnumerable<T> items, int n)
    {
        foreach (T item in items) if (n-- <= 0) yield return item;
    }
    public static IEnumerable<T> Take<T>(this IEnumerable<T> items, int n)
    {
        if (n <= 0) yield break;
        foreach (T item in items)
        {
            yield return item;
            if (--n == 0) yield break;
        }
    }
    public static IEnumerable<T> Concat<T>(this IEnumerable<T> first, IEnumerable<T> second)
    {
        foreach (T item in first) yield return item;
        foreach (T item in second) yield return item;
    }
    public static T First<T>(this IList<T> items) { return items[0]; }
    public static T Last<T>(this IList<T> items) { return items[items.Count-1]; }

    public static double Sum<T>(this IEnumerable<T> items, Func<T,double> project)
    {
        double sum = 0;
        foreach (T item in items) sum += project(item);
        return sum;
    }
    static double Extreme(IEnumerable<double> items, bool largest)
    {
        bool seen = false;
        double result = 0;
        foreach (double item in items)
        {
            if (!seen || (largest ? item > result : item < result)) result = item;
            seen = true;
        }
        if (!seen) throw new InvalidOperationException("빈 형상 목록");
        return result;
    }
    public static double Min(this IEnumerable<double> items) { return Extreme(items, false); }
    public static double Max(this IEnumerable<double> items) { return Extreme(items, true); }
    public static double Min<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Min(); }
    public static double Max<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Max(); }

    public static List<List<T>> GroupBy<T,K>(this IEnumerable<T> items, Func<T,K> keyOf)
    {
        var keys = new Dictionary<K,List<T>>();
        var groups = new List<List<T>>();
        foreach (T item in items)
        {
            K key = keyOf(item);
            List<T> group;
            if (!keys.TryGetValue(key, out group))
            {
                group = new List<T>();
                keys.Add(key, group);
                groups.Add(group);
            }
            group.Add(item);
        }
        return groups;
    }
    // Preserve source order for ties. Evaluate expensive NX measurements once.
    static List<T> SortBy<T>(IEnumerable<T> items, Func<T,double> keyOf, bool descending)
    {
        var values = new List<T>(items);
        var keys = values.ConvertAll(x => keyOf(x));
        var indices = Range(0, values.Count).ToList();
        indices.Sort(delegate(int i, int j) {
            int cmp = descending ? keys[j].CompareTo(keys[i]) : keys[i].CompareTo(keys[j]);
            return cmp == 0 ? i.CompareTo(j) : cmp;
        });
        return indices.ConvertAll(i => values[i]);
    }
    public static List<T> OrderBy<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, false);
    }
    public static List<T> OrderByDescending<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, true);
    }
}
}
