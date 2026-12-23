"""Geometry tests use OCCT via CadQuery. Edit dispatch and undo use doubles."""
import cadquery as cq,math,sys
from pathlib import Path
from collections import Counter
from types import SimpleNamespace as N
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
import Selection as s
import NX_Assy_37 as j

def snap(shape):
 rows=[];refs={};tags={};faces=shape.Faces()
 for i,face in enumerate(faces,1):
  edges=[]
  for edge in face.Edges():
   key=edge.hashCode()
   tag=tags.setdefault(key,len(tags)+1)
   verts=[N(X=p.X,Y=p.Y,Z=p.Z) for p in edge.Vertices()]
   edges.append(N(Tag=tag,GetVertices=lambda vs=verts:vs))
  box=face.BoundingBox()
  rows.append(j.Surface(i,1,j.PLANE,face.Center().toTuple(),face.normalAt().toTuple(),
      (box.xmin,box.ymin,box.zmin,box.xmax,box.ymax,box.zmax),0.,1,None,[e.Tag for e in edges],None))
  refs[i]=N(Tag=i,GetBody=lambda:N(GetUserAttributes=lambda:[]),GetUserAttributes=lambda:[],GetEdges=lambda es=edges:es)
 return N(brief=lambda:'test',rows=rows,refs=refs,bodies={1},sheet_count=0,volume=shape.Volume())
def candidates(snap):
 return s._bevels(j,snap,*s.geometry(j,snap,1.),None)
def body(angle,cut=0,second=0,rib=False,rot=True):
 c=math.cos(math.radians(angle));u=math.sin(math.radians(angle));t=5;w=48
 p=[(0,0),(w-cut,0)]
 if cut:p.append((w,cut*.6))
 p.extend([(w,t),(t*(1+c)/u,t),(w*c+t*u,w*u-t*c)])
 if second:p.extend([(w*c+2*u,w*u-2*c),((w-2)*c,(w-2)*u)])
 else:p.append((w*c,w*u))
 solid=cq.Workplane('XY').polyline(p).close().extrude(500).val()
 if rib:
  rib=cq.Workplane('XY').polyline([(0,0),(42,0),(42+42*c,42*u),(42*c,42*u)]).close().extrude(3).val().translate((0,0,245))
  solid=solid.fuse(rib).clean()
 assert solid.isValid()
 return solid.rotate((0,0,0),(1,2,3),37) if rot else solid
def inspect(shape,num,label):
 v=snap(shape);cs=candidates(v)
 assert len(cs)==num,(label,[(x[2].tag,x[1],x[4],x[2].direction) for x in cs])
 print("PASS",label,len(cs))
 return v
def model(angle=90,bevel=0,rib=False,style='step',rot=False,clear=False):
 base=body(angle,bevel,0,rib,False)
 if not clear:
  for a,b in [(55,175),(300,455)]:
   r=0 if style=='step' else 3
   cutter=cq.Workplane('YZ').polyline([(-2,a-r),(2,a+r),(2,b-r),(-2,b+r)]).close().extrude(62).val().translate((-5,0,0))
   base=base.cut(cutter).clean()
 if rot:base=base.rotate((0,0,0),(1,2,3),37)
 obj=snap(base)
 for f in obj.refs.values():
  f.GetBody=lambda:N(GetUserAttributes=lambda:[]);f.GetUserAttributes=lambda:[]
 return obj
def proposals(m,obj):
 pts,edges=m.geometry(j,obj,1.)
 audit=[];logs=[]
 pro=list(m.proposals(j,obj,pts,edges,None,N(row=lambda *a:logs.append(a)),audit=audit))
 return [(x.tag,y.tag,round(z,3)) for x,y,z,g in pro],audit
def prepare(x):
 obj=snap(x)
 for f in obj.refs.values():
  f.GetBody=lambda:N(GetUserAttributes=lambda:[]);f.GetUserAttributes=lambda:[]
 return obj
def one(angle=90,bevel=0,land=1.,rib=False,atend=False):
 base=body(angle,bevel,0,rib,False)
 for a,b in ([(land,500-land)] if atend else [(0,100),(100+land,500)]):
  cut=cq.Workplane('YZ').polyline([(-1,a),(2,a),(2,b),(-1,b)]).close().extrude(70).val().translate((-5,0,0))
  base=base.cut(cut).clean()
 return prepare(base)
j.NXOpen=N(Session=N(MarkVisibility=N(Invisible=0)),Features=N(Feature=N(Null=None)))
class Base:
 def process(self,preview):return 'unchanged','no-op'
 def record(self,*args):pass
class Dispatch:
 def __init__(self,angle,bevel,rib,landing=False):
  self.marks=[];self.logs=[]
  self.original=one(angle,bevel,1,False,True) if landing else model(angle,bevel,rib,'step',True)
  self.filled=model(angle,bevel,rib,'step',not landing,True)
  self.final=model(angle,0,rib,'step',not landing,True)
  self.state=self.original
  self.tags=proposals(s,self.original)[0]
  assert len(self.tags)==(1 if landing else 2),self.tags
 def replace(self,targets,*args):
  self.marks.append(('replace',targets,args[3]))
  assert set(targets)=={a for a,b,c in self.tags}
  assert {args[3]}=={b for a,b,c in self.tags}
  self.state=self.filled
  return 456
 def go(self):
  saved=j.Runner;j.Runner=Base
  try:t=s._chamfer_runner(j,s._post_runner(j))
  finally:j.Runner=saved
  r=t();r.now=self.state;r.factor=1.;r.part=N();r.model=N(CreateReplaceFace=self.replace)
  r.session=N(SetUndoMark=lambda *a:self.state,UndoToMark=lambda m,_:setattr(self,'state',m),DeleteUndoMark=lambda *a:None)
  r.snapshot=lambda *a:self.state
  r.report=N(row=lambda *args:self.logs.append(args),item=dict(changes=[]))
  r.count=Counter();r.preview=False
  def heal(*args):
   self.marks.append(('chamfer',))
   assert self.state is self.filled
   self.state=self.final
   return ''
  old=j.delete_faces;j.delete_faces=heal
  try:status,msg=r.process(False)
  finally:j.delete_faces=old
  assert status=='ok' and self.marks[0][0]=='replace' and len(self.marks)==2 and self.state is self.final,(status,msg,self.logs[-18:],self.marks)
  assert sum(1 for line in self.logs if line[0]=='단차 순서')==2
  print('PASS Replace then chamfer then rescan',self.marks)
for a in (90,120):
 Dispatch(a,1.7,False,True).go()
 Dispatch(a,1.7,True).go()
 for end in (False,True):
  for b in (0,1.7):
   test=one(a,b,1,False,end)
   matches,notes=proposals(s,test)
   assert len(matches)==(1 if end else 2) and all(abs(g-2)<1.e-5 for _,_,g in matches),(matches,notes)
   print('PASS narrow outer datum',a,b,end,matches)
 no_step=snap(body(a,0,0,True))
 assert not proposals(s,no_step)[0]
 print('PASS real transverse rib unchanged',a)
