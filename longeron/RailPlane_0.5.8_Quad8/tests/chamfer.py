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
  refs[i]=N(GetEdges=lambda es=edges:es)
 return N(rows=rows,refs=refs,bodies={1},sheet_count=0,volume=shape.Volume())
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
for angle in (90,120):
 inspect(body(angle),0,str(angle)+' section')
 inspect(body(angle,rib=True),0,str(angle)+' rib')
 inspect(body(angle,1.7,1,True),2,str(angle)+' rib and two bevels')
 inspect(body(angle,1.7),1,str(angle)+' unequal chamfer')
inspect(cq.Workplane('XY').box(140,100,500).edges('|Z').chamfer(18).val(),4,'18 mm four corners')
inspect(cq.Workplane('XY').polyline([(0,0),(500,0),(500,5),(340,5),(330,3),(170,3),(160,5),(0,5)]).close().extrude(40).val(),0,'axial thickness ramps')

# Exercise the genuine selection, healing adapter, rescan and rollback branches.
j.NXOpen=N(Session=N(MarkVisibility=N(Invisible=0)),Features=N(Feature=N(Null=None),
           DeleteFaceBuilder=N(SelectTypes=N(Face=1))))
j._CHANGE_KINDS['CHAMFER']=8
class Base:
 def process(self,preview):
  return ('preview','preview') if preview else ('unchanged','none')
class Editor:
 def __init__(self,mode):
  self.mode=mode;self.history=[];self.actions=[];self.refs=[]
  self.shapes=[snap(body(120,x,y,True)) for x,y in [(1.7,1),(0,1),(0,0)]]
  self.i=0
 def delete(self):
  def go():
   assert builder.Type==1 and builder.Heal and len(self.refs)==1
   self.actions.append('heal')
   if self.mode=='reject':raise ValueError('simulated NX heal failure')
   if self.mode!='nothing':self.i+=1
   return N(GetFeatureErrorMessages=lambda:[],GetFeatureWarningMessages=lambda:[])
  builder=N(FaceCollector=N(ReplaceRules=lambda rules,append:setattr(self,'refs',rules[0])),CommitFeature=go,Destroy=lambda:None)
  return builder
 def run(self,preview=False):
  r=s._chamfer_runner(j,Base)()
  r.session=N(SetUndoMark=lambda *a:self.i,UndoToMark=lambda m,_:setattr(self,'i',m),DeleteUndoMark=lambda *a:None)
  r.part=N(Features=N(CreateDeleteFaceBuilder=lambda x:self.delete()),ScRuleFactory=N(CreateRuleFaceDumb=lambda faces:faces))
  r.model=None;r.factor=1;r.now=self.shapes[0];r.count=Counter();r.preview=preview
  r.report=N(row=lambda *a:self.history.append(a),item=dict(changes=[]))
  r.snapshot=lambda *a:self.shapes[self.i]
  status,msg=r.process(preview)
  j._review_changes(r.report.item['changes'])
  return status,r.count['CHAMFER']
for mode,expected in [('ok',('ok',2)),('reject',('partial',0)),('nothing',('partial',0)),('preview',('preview',0))]:
 editor=Editor(mode);actual=editor.run(mode=='preview')
 assert actual==expected and editor.i==expected[1],(actual,editor.history)
 assert len(editor.actions)==(0 if mode=='preview' else 2)
 print('PASS chamfer runner',mode,actual)

# Coaxial cone at a cylinder edge with a transverse land vs. free cone.
def face(t,k,es):
 return j.Surface(t,1,k,(0,0,0),(0,0,1),(0,0,0,10,10,10),3.,1,None,es,None)
rim=[face(1,j.CONE,[1,2]),face(2,j.CYL,[1]),face(3,j.PLANE,[2])]
assert len(s._bevels(j,N(rows=rim),{3:[]},{},None))==1
assert not s._bevels(j,N(rows=rim[:2]),{}, {},None)
print("PASS conical rim and free cone")
assert s._chamfer_label(N(AskFaceFeats=lambda tag:[81],AskFeatType=lambda tag:"CHAMFER"),7)
assert not s._chamfer_label(N(AskFaceFeats=lambda tag:[81],AskFeatType=lambda tag:"PROMOTION"),7)
print("PASS feature label distinguishes promotion")
cut=cq.Workplane('XY').polyline([(0,0),(30,0),(30,20),(0,20)]).close().extrude(60).val()
plane=cq.Plane(origin=(29,19,59),normal=(1,1,1))
corner=cq.Workplane(plane).rect(30,30).extrude(20).val()
inspect(cut.cut(corner),1,'corner cut')
