#!/usr/bin/env python3
"""Only for DropSmoke. A minimal NX session loads the actual extracted journal."""
import os,sys,runpy,json,time
from types import SimpleNamespace as N,ModuleType
from pathlib import Path
mode=os.environ["NXM_TEST_CASE"]
src=Path(json.loads(Path(os.environ["NX_IDEALIZE_JOB"]).read_text())['input'])
assert src.name=='시험 ASSY.PRT' and Path(sys.argv[1]).name=='NX_Module.py'
nx=sys.modules['NXOpen']=ModuleType('NXOpen')
for sub in 'UF Features Assemblies CAE Utilities'.split():
    m=sys.modules['NXOpen.'+sub]=ModuleType(sub)
    setattr(nx,sub,m)
uf=N(Modl=N(),Sf=N(IsIdealizedPart=lambda t:False))
nx.UF.UFSession=N(GetUFSession=lambda:uf)
nx.BasePart=N(CloseWholeTree=N(FalseValue=0),CloseModified=N(CloseModified=0))
nx.LoadOptions=N(LoadComponents=N(All=1,NoneValue=0),LoadMethod=N(FromDirectory=1,SearchDirectories=2))
dirs=[[],[]]
def setdirs(a,b):dirs[:]=[a,b]
opts=N(AllowSubstitution=False,ComponentsToLoad=1,ComponentLoadMethod=1,UsePartialLoading=True,GetSearchDirectories=lambda:dirs,SetSearchDirectories=setdirs)
if mode=='limited':opts.GetSearchDirectories=None;opts.SetSearchDirectories=None
parts=N(LoadOptions=opts,Work=None)
session=N(Parts=parts)
nx.Session=N(GetSession=lambda:session)
docs={}
def part(name,tag,children=[],solid=False):
    path=str(src.parent/name)
    docs[path]=p=N(FullPath=path,Tag=tag,Bodies=[N(Tag=900,IsSolidBody=True,Name='Housing')] if solid else [],
        IsFullyLoaded=True,IsModified=False,Close=lambda *args:None,ComponentAssembly=N(RootComponent=N(GetChildren=lambda:children,Tag=200+tag)))
    return p
def occ(doc,i,suppressed=False):
    return N(Tag=i,DisplayName=Path(doc.FullPath).stem,Prototype=doc,IsSuppressed=suppressed,GetChildren=doc.ComponentAssembly.RootComponent.GetChildren)
box=part('BOX.prt',11,solid=True)
kids=[occ(box,301)]
if mode=='hardware':
    names=['INSERT_01','HSCS','CHCS','WASHER','인서트','평와셔','shcs','bolt','nut','screw',
           'M1.6x5','M3×12','M8X1.25X25L']+['m%d'%i for i in range(1,13)]
    for i,stem in enumerate(names):
        filename=stem+'.prt'
        (src.parent/filename).write_bytes(b'hardware')
        kids.append(occ(part(filename,20+i,solid=True),400+i,suppressed=i==5))
    kids.append(N(Tag=510,DisplayName='M5_WASHER.prt',Prototype=None,IsSuppressed=False,GetChildren=lambda:[]))
if mode=='nested':
    kids=[occ(part('SUB.prt',12,[occ(box,301),occ(box,302)]),303),occ(part('EMPTY.prt',13),304),occ(part('SUPPRESS.prt',14),305,True)]
if mode=='partial-version':
    stale=part('EMPTY.prt',12)
    stale.IsFullyLoaded=False
    kids.append(occ(stale,302))
    kids[0].FindOccurrence=lambda body:N(Tag=910,IsOccurrence=True,Prototype=body,OwningComponent=kids[0])
master=part(src.name,10,kids)
notice='Part is not a valid version of component part'
def version_status():
    return N(NumberUnloadedParts=1,GetStatus=lambda i:777777,GetPartName=lambda i:'EMPTY.prt' if mode=='partial-version' else 'BOX.prt',
             GetStatusDescription=lambda i:notice,Dispose=lambda:None)
def ensure(batch,children):
    if mode=='version-exception':raise RuntimeError(notice)
    return None
parts.EnsurePartsLoadedFully=ensure
def display(path):
    assert path==str(src) and Path.cwd()==src.parent
    if mode=='version-retry' and not opts.AllowSubstitution:raise RuntimeError(notice)
    parts.Work=master
    if mode=='version-exception':raise RuntimeError(notice)
    if mode=='hardware':
        return master,N(NumberUnloadedParts=1,GetStatus=lambda i:641044,GetPartName=lambda i:'M5_WASHER.prt',
                        GetStatusDescription=lambda i:'File not found',Dispose=lambda:None)
    if mode in ('version-status','partial-version'):return master,version_status()
    return master,None
def load(path):
    if mode=='hardware' and not path.endswith('BOX.prt'):raise AssertionError('preloaded hardware '+path)
    if mode=='failure':
        time.sleep(.60)
        raise ValueError('simulated child load error')
    if mode=='partial-version' and path.endswith('EMPTY.prt'):raise RuntimeError(notice)
    return docs[path],None
parts.OpenDisplay=parts.OpenBaseDisplay=display
parts.OpenBase=load
if mode=='nooptions':parts.LoadOptions=None
if mode=='noenv':os.environ.pop('NX_IDEALIZE_JOB',None)
runpy.run_path(sys.argv[1],run_name='__main__')
assert not opts.AllowSubstitution
