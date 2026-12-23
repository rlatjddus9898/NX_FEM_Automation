"""NX doubles for the VB thin-shell -> integer type=1 conversion.
The old 0.56 C# comparisons still have their own descriptor-based fixtures.
"""
def selection(source,strict):
    # NXOpen stores FEElemFace instances in a TaggedObject array. Add(array)
    # can return an integer count independent of the single-face overload.
    assert source.count('static void Save(FemPart f)')==1
    source=source.replace('static void Save(FemPart f)','internal static void Save(FemPart f)')
    source=source.replace('class FemPart{','''class FemPart{
        public PartSaveStatus Save(NXOpen.BasePart.SaveComponents components,NXOpen.BasePart.CloseAfterSave close){
            if(components!=NXOpen.BasePart.SaveComponents.False||close!=NXOpen.BasePart.CloseAfterSave.False)
                throw new Exception("invalid FEM-only save flags");
            Harness.Save(this);return new PartSaveStatus();
        }''')
    source+="""
namespace NXOpen {
    public class BasePart{
        public enum SaveComponents{False,True}
        public enum CloseAfterSave{False,True}
    }
    public sealed class PartSaveStatus:System.IDisposable{
        public int NumberUnsavedParts,NumberUnsavedObjects;
        public void Dispose(){}
    }
}
"""
    assert source.count('class Obj{')==1
    source=source.replace('class Obj{','namespace NXOpen {public class TaggedObject{}}\nclass Obj:NXOpen.TaggedObject{',1)
    assert source.count('public bool Add(FEElemFace f){')==1
    bulk='''
 public int Add(NXOpen.TaggedObject[] faces){
    if(faces==null||faces.Length==0)throw new Exception("empty bulk selection");
    BATCH
    foreach(var obj in faces)if(!Add((FEElemFace)obj))throw new Exception("selection failed");
    return faces.Length;
 }
 public bool Add(FEElemFace f){
    SINGLE
'''
    bulk=bulk.replace('BATCH', 'if(Harness.phase!="Properties"||++MonitorCoat.batches!=1)throw new Exception("unexpected batch");' if strict else '')
    bulk=bulk.replace('SINGLE', 'if(Harness.phase=="Properties" && MonitorCoat.batches!=1)throw new Exception("individual add");' if strict else '')
    return source.replace('public bool Add(FEElemFace f){',bulk,1)

def thin(source):
    def put(a,b):
        nonlocal source
        assert source.count(a)==1,(a,source.count(a))
        source=source.replace(a,b)
    def block(a,b,replacement):
        nonlocal source
        i=source.index(a)
        j=source.index(b,i)
        source=source[:i]+replacement+source[j:]
    put('public static int built,destroyed,selected','''public static int batches,writes,commits,typeEdits,typeClosed,preCreate,unexpected;
 public static MeshCollector unused=new MeshCollector();
 public static int built,destroyed,selected''')
    put('return byCollector?"QUAD Thin Shell":"QUAD Null Shell";','return "QUAD Thin Shell";')
    put('return byCollector?nullType:solverType;','return nullType;')
    put('class PropertyTable:BasePropertyTable{','''class PropertyTable:BasePropertyTable{
    public bool editing;
    public int staged;
    public static string Switch{get{return Harness.mode=="upperKey"?"Type":"type";}}
    public new int GetIntegerPropertyValue(string k){
       if(!editing)return base.GetIntegerPropertyValue(k);
       if(k!=Switch || Harness.mode=="reloadNoRead" && Harness.readingType)throw new Exception("bad type read");
       return staged;
    }
    public new void SetIntegerPropertyValue(string k,int v){
       if(!editing){base.SetIntegerPropertyValue(k,v);return;}
       if(k!=Switch || v!=1 || Harness.readingType || ++MonitorCoat.writes!=1 ||
          MonitorCoat.destroyed!=1 || MonitorCoat.committed!=1 || MonitorCoat.saved!=0)
           {MonitorCoat.unexpected++;throw new Exception("type write order/key/value");}
       if(Harness.mode=="unsupported"||Harness.mode=="setError")throw new Exception("unsupported type");
       if(Harness.mode!="ignoreSet")staged=v;
    }
''')
    put('public string CollectorNeutralType="mock";','public int stored;public string CollectorNeutralType="mock";')
    block('    if(owner==null){','    owner.Name=CollectorName;', '''    if(PropertyTable!=null && PropertyTable.editing){
       if(Harness.readingType || ++MonitorCoat.commits!=1 || MonitorCoat.writes!=1)throw new Exception("unexpected commit");
       if(Harness.mode=="commitError")throw new Exception("commit rejected");
       if(Harness.mode!="ignoreCommit"&&Harness.mode!="collectorWrong")owner.stored=PropertyTable.staged;
       if(Harness.mode=="commitNull")return null;
    }
''')
    put('public bool Validate(){return true;}\n public void Destroy(){}\n }\n\n class Mesh:Obj{','''public bool Validate(){return true;}
 public void Destroy(){if(owner==MonitorCoat.created)MonitorCoat.typeClosed++;}
 }

 class Mesh:Obj{''')
    put('ElementType.DestinationCollector.AutomaticMode==MonitorCoat.byCollector','!ElementType.DestinationCollector.AutomaticMode')
    put('(SelectionMethodType!=SelectionMethod.ElementFreeFace && SelectionMethodType!=SelectionMethod.ElementFace)','SelectionMethodType!=SelectionMethod.ElementFreeFace')
    block('    if(MonitorCoat.byCollector){','    if(Harness.mode=="detached")', '''    if(MonitorCoat.built!=1 || MonitorCoat.batches!=1 || MonitorCoat.preCreate!=0)throw new Exception("builder/array order");
    if(Harness.mode=="sharedSkin")mesh.MeshCollector=MeshManager.items[2].Mesh.MeshCollector;
    else if(Harness.mode=="unused")mesh.MeshCollector=MonitorCoat.unused;
    else{
       MonitorCoat.created=mesh.MeshCollector;
       mesh.MeshCollector.CollectorNeutralType="ThinShell";
       if(Harness.mode=="wrongType")mesh.savedType="TRI Thin Shell";
    }
''')
    block(' public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){',' public static int next=', ''' public MeshCollector[] GetMeshCollectors(){
    var prior=new List<MeshCollector>();
    prior.Add(MonitorCoat.unused);
    foreach(var e in items)prior.Add(e.Mesh.MeshCollector);
    return prior.ToArray();
 }
 public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){
    if(c==null){MonitorCoat.preCreate++;throw new Exception("pre-created collector");}
    if(c==MonitorCoat.unused){MonitorCoat.unexpected++;throw new Exception("prior collector");}
    if(c==MonitorCoat.created){
       if(MonitorCoat.built!=1||MonitorCoat.committed!=1||MonitorCoat.destroyed!=1||
          MonitorCoat.typeEdits!=MonitorCoat.typeClosed||type!="ThinShell"){
          MonitorCoat.unexpected++;throw new Exception("wrong editor or live coat builder");}
       if(Harness.mode=="noEditor")return null;
       var t=new PropertyTable{editing=true,staged=c.stored};
       t.keys.Add("Radiation Type");t.keys.Add("Element Type");
       if(Harness.mode!="hiddenKey")t.keys.Add(PropertyTable.Switch);
       if(Harness.mode=="duplicateKey")t.keys.Add("Type");
       MonitorCoat.typeEdits++;
       return new MeshCollectorBuilder{owner=c,PropertyTable=t};
    }
    return new MeshCollectorBuilder{owner=c,CollectorName=c.Name,PropertyTable=c.settings};
 }
''')
    put('class Harness{','class Harness{public static bool readingType;')
    put('MonitorCoat.built==(MonitorCoat.byCollector?2:1)','MonitorCoat.built==1')
    put('if(MonitorCoat.byCollector)Need(shell.MeshCollector.CollectorNeutralType==MonitorCoat.nullType,"not a null collector");','''Need(MonitorCoat.writes==1 && MonitorCoat.commits==1 && MonitorCoat.typeEdits>=2 &&
      MonitorCoat.batches==1 && shell.MeshCollector.stored==1,"ThinShell missing actual integer switch");''')
    block(' if(mode=="lostCollector")fresh.MeshCollector.', ' if(mode=="reloadMissing")', ''' readingType=true;
 MonitorCoat.created=fresh.MeshCollector;
 fresh.MeshCollector.stored=mode=="lostCollector" || mode=="reloadType" ? 0 : mode=="reloadTwo" ? 2 : old.MeshCollector.stored;
 if(mode=="reloadBadShape")fresh.savedType="TRI";
''')
    put('mode!="fallback" && !onReopen','''mode!="fallback" && mode!="upperKey" && mode!="hiddenKey" &&
        mode!="commitNull" && mode!="nativeOffered" && mode!="unchanged" && !onReopen''')
    put('if(mode=="unsupported"||mode=="incomplete"','if(mode=="incomplete"')
    put(' Need(MonitorCoat.disposed==MonitorCoat.editors,"leaked readback editor");',''' Need(MonitorCoat.disposed==MonitorCoat.editors,"leaked readback editor");
 Need(MonitorCoat.typeEdits==MonitorCoat.typeClosed && MonitorCoat.unexpected==0 && MonitorCoat.preCreate==0,"collector lifecycle");
 if(mode=="unused"||mode=="sharedSkin")Need(MonitorCoat.writes==0 && MonitorCoat.typeEdits==0,"existing owner edited");
 if(mode=="unsupported"||mode=="setError"||mode=="ignoreSet")Need(MonitorCoat.writes==1,"switch not attempted");
 if(mode=="commitError"||mode=="ignoreCommit")Need(MonitorCoat.commits==1,"commit not attempted");
 if(mode=="duplicateKey")Need(MonitorCoat.writes==0,"ambiguous key write");''')
    put('return new[]{"QUAD Thin Shell","TRI Null Shell","QUAD4",MonitorCoat.solverType};','return new[]{"QUAD Thin Shell","TRI Null Shell","QUAD4","QUAD Null Shell"};')
    put('public string[] GetElementTypeNames(){', '''public string[] GetElementTypeNames(){
        if(Harness.phase=="Properties" && Harness.mode=="nativeOffered")return new[]{"QUAD Null Shell"};
    ''')
    put('if(Harness.mode=="sharedSkin")mesh.MeshCollector=', 'if(Harness.mode=="sharedCore")mesh.MeshCollector=MeshManager.items[0].Mesh.MeshCollector;else if(Harness.mode=="sharedSkin")mesh.MeshCollector=')
    put('if(mode=="unused"||mode=="sharedSkin")Need','if(mode=="unused"||mode=="sharedSkin"||mode=="sharedCore"||mode=="rebound")Need')
    put('public void UpdateFemodel(){}','''public void UpdateFemodel(){
       if(Harness.mode=="rebound"&&MonitorCoat.output!=null&&MonitorCoat.writes==0){
         MonitorCoat.output.MeshCollector=new MeshCollector();
       }
    }''')
    put('if(Harness.mode=="noEditor")return null;', 'if(Harness.mode=="noEditor" || (Harness.mode=="reloadNoEditor" && Harness.readingType))return null;')
    put('if(owner==MonitorCoat.created)MonitorCoat.typeClosed++;','if(owner==MonitorCoat.created){ MonitorCoat.typeClosed++; if(Harness.mode=="destroyError")throw new Exception("failed to close"); }')
    put('Harness.mode=="upperKey"?"Type":"type"','Harness.mode=="upperKey" || (Harness.mode=="caseChange" && Harness.readingType)?"Type":"type"')
    put('mode!="unchanged"', 'mode!="caseChange"')
    put('foreach(var obj in faces)if(!Add((FEElemFace)obj))', 'foreach(var obj in faces)if(!(Harness.mode=="partialArray" && obj==faces[0]) && !Add((FEElemFace)obj))')
    put('if(mode=="incomplete"||mode=="duplicate"', 'if(mode=="partialArray"||mode=="incomplete"||mode=="duplicate"')
    put('if(mode=="duplicateKey")Need', 'if(mode=="partialArray")Need(MonitorCoat.batches==1 && MonitorCoat.selected==9,"array rejection not exercised"); if(mode=="duplicateKey")Need')
    return source
