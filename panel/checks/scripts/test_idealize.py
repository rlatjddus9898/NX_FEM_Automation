"""Independent geometry and runner tests. Open CASCADE replaces the NX kernel.
Run with Python 3 and cadquery, from a checkout or an extracted test kit.
"""
from pathlib import Path
import math
import sys
import tempfile
import unittest
import zipfile
from types import SimpleNamespace as NS

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'source'))
import PanelIdealize as p

p.NXOpen = NS(BasePart=NS(Units=NS(Millimeters=1, Inches=2)),
              Session=NS(MarkVisibility=NS(Invisible=1)),
              Features=NS(Feature=NS(Null=None),
                          DeleteFaceBuilder=NS(SelectTypes=NS(Face='face',Hole='hole',Blend='blend'))))


class Report:
    def __init__(self):
        self.events=[]
    def log(self,*args):
        pass
    def row(self,*args):
        self.events.append(args)


class Edge:
    def __init__(self,edge):
        self.edge = edge
        self.Tag = edge.hashCode()
        self.SolidEdgeType = 'Circular' if edge.geomType()=='CIRCLE' else 'Linear'
        self.GetLength = edge.Length
    def GetVertices(self):
        return [NS(X=x,Y=y,Z=z) for x,y,z in
                [self.edge.startPoint().toTuple(),self.edge.endPoint().toTuple()]]


class Face:
    def __init__(self, f):
        self.f, self.Tag = f, f.hashCode()
        self.Name = ''
        self.GetBlendData = lambda: (0,False)
        self.GetEdges = lambda: [Edge(e) for e in f.Edges()]
        adaptor = BRepAdaptor_Surface(f.wrapped)
        b = f.BoundingBox()
        bounds = (b.xmin,b.ymin,b.zmin,b.xmax,b.ymax,b.zmax)
        kind = {'CYLINDER':16,'PLANE':22,'CONE':17}[f.geomType()]
        sign, radius = 1,0.
        if kind==22:
            point, axis = f.Center().toTuple(), f.normalAt().toTuple()
        else:
            obj = adaptor.Cylinder() if kind==16 else adaptor.Cone()
            point,axis = obj.Location().Coord(),obj.Axis().Direction().Coord()
            sign = -1 if 'REVERSED' in str(f.wrapped.Orientation()) else 1
            radius = obj.Radius() if kind==16 else obj.RefRadius()
        self.data = kind,point,axis,bounds,radius,0.,sign


class Kernel:
    """Run the shipped Snapshot, delete_faces and Runner against B-rep geometry."""
    Tag, PartUnits = 10,1
    ComponentAssembly = NS(RootComponent=None)
    def __init__(self,shape):
        self.body = NS(Tag=50,Name='panel',IsSolidBody=True,GetFaces=lambda:list(self.faces.values()))
        self.Bodies = [self.body]
        self.UnitCollection = NS(FindObject=lambda key:key)
        self.MeasureManager = NS(NewFaceProperties=lambda a,b,d,fs:NS(Area=fs[0].f.Area(),Dispose=lambda:None))
        self.ScRuleFactory = NS(CreateRuleFaceDumb=lambda fs:fs)
        self.Features = NS(CreateDeleteFaceBuilder=lambda _:Builder(self))
        self.undo, self.fail_group, self.force_bad, self.calls = 0,False,False,[]
        self.refresh(shape)

    def refresh(self,shape):
        assert shape.isValid()
        self.shape=shape
        self.faces={f.hashCode():Face(f) for f in shape.Faces()}

    def AskFaceData(self,tag): return self.faces[tag].data
    def AskFaceUvMinmax(self,tag): return self.faces[tag].f.uvBounds()
    def AskMassProps3d(self,*a): return [0,self.shape.Volume()/1.e9],None
    def SetUndoMark(self,*a): return self.shape
    def DeleteUndoMark(self,*a): pass
    def UndoToMark(self,mark,name):
        self.undo+=1
        self.refresh(mark)

    def runner(self, **settings):
        cfg=dict(Holes='True', Blends='True', Engrave='True', Steps='True', MaxHole='25',
                 MaxBlend='2', MaxStep='5', MaxEngrave='0.6', Action='assy', Direct='False')
        cfg.update(settings)
        job = p.options(cfg)
        report = Report()
        numbered=p.select_bodies(self,self,cfg,report)
        maps=p.face_map(self,NS(),self,numbered,report)
        job['policy']=p.PanelPolicy(cfg,numbered,maps,job['preview'])
        return p.Runner(self,self,self,job,report)

    def fid(self,cond):
        return next('B1F'+str(i) for i,f in enumerate(self.body.GetFaces(),1) if cond(f))


class Builder:
    def __init__(self,k):
        self.k=k
        self.FaceCollector=self.BlendCollector=NS(ReplaceRules=self.choose)
        self.MaxBlendRadius=self.MaxHoleDiameter=NS()
    def choose(self,rules,unused): self.fs=rules[0]
    def Destroy(self): pass
    def CommitFeature(self):
        self.k.calls.append((self.Type,len(self.fs)))
        if self.k.fail_group and len(self.fs)>1:
            raise RuntimeError('injected group failure')
        tool=BRepAlgoAPI_Defeaturing()
        tool.SetShape(self.k.shape.wrapped)
        for f in self.fs: tool.AddFaceToRemove(f.f.wrapped)
        tool.Build()
        if not tool.IsDone(): raise RuntimeError('OCC heal failed')
        self.k.refresh(cq.Shape.cast(tool.Shape()))
        if self.k.force_bad:
            raise RuntimeError('injected failure after commit')
        return NS(GetFeatureErrorMessages=lambda:[],GetFeatureWarningMessages=lambda:[])


def plate():
    return cq.Solid.makeBox(160,100,10)


def drill(x=30,r=4,z=-1):
    return cq.Solid.makeCylinder(r,14,(x,40,z))


def active(runner):
    return [c for c in runner.now.candidates if c.eligible]


class Geometry(unittest.TestCase):
    def test_kit_step_four_features(self):
        root=Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as folder:
            src=root/'CAD/TC07_input.step'
            if not src.is_file():
                with zipfile.ZipFile(root/'dist/PanelLab_TestKit.zip') as archive:
                    src=archive.extract('CAD/TC07_input.step',folder)
            k=Kernel(cq.importers.importStep(str(src)).val())
        step=k.fid(lambda f:f.data[0]==22 and abs(f.data[1][2]-26)<.001)
        glyph=k.fid(lambda f:f.data[0]==22 and abs(f.data[1][2]-29.7)<.001)
        bolt=k.fid(lambda f:f.data[0]==16 and abs(f.data[4]-6)<.001)
        r=k.runner(Remove=step+','+bolt,Marks=glyph)
        self.assertEqual(r.process(False)[0],'ok')
        self.assertEqual([r.count[key] for key in ('LEVEL','TEXT','HOLE','BLEND')],[1,1,1,1])
        self.assertAlmostEqual(k.shape.Volume(),14400000,3)
        self.assertTrue(k.shape.isValid())

    def test_lateral_bore_kept(self):
        side=cq.Solid.makeCylinder(2,110,(50,-5,5),(0,1,0))
        k=Kernel(plate().cut(side))
        self.assertFalse(active(k.runner(AutoRoundHoles='True')))

    def test_mass_query_failure_rolls_back(self):
        k=Kernel(plate().cut(drill()))
        before=k.shape.Volume()
        k.AskMassProps3d=lambda *args:None
        r=k.runner(AutoRoundHoles='True')
        self.assertEqual(r.process(False)[0],'error')
        self.assertAlmostEqual(k.shape.Volume(),before,6)
        self.assertGreaterEqual(k.undo,1)

    def test_preview_and_default_preserve(self):
        k=Kernel(plate().cut(drill()))
        r=k.runner(Action='assyscan')
        self.assertTrue(r.now.candidates)
        self.assertFalse(active(r))
        self.assertEqual(r.process(True)[0],'preview')
        self.assertFalse(k.calls)

    def test_round_heal_and_keep(self):
        k=Kernel(plate().cut(drill(),drill(80)))
        fid=k.fid(lambda f:f.data[0]==16 and f.data[1][0]==30)
        r=k.runner(AutoRoundHoles='True',Keep=fid,Remove=fid)
        self.assertEqual(len(active(r)),1)
        r.process(False)
        self.assertEqual(r.count['HOLE'],1)
        self.assertAlmostEqual(k.shape.Volume(),plate().Volume()-math.pi*4**2*10,4)
        self.assertEqual([f.data[1][0] for f in k.body.GetFaces() if f.data[0]==16],[30])

    def test_thermal_name_and_bad_id(self):
        k=Kernel(plate().cut(drill()))
        for f in k.body.GetFaces():
            if f.data[0]==16: f.Name='BOLT_THERMAL_MOUNT'
        self.assertFalse(active(k.runner(AutoRoundHoles='True')))
        with self.assertRaises(ValueError): k.runner(Keep='B1F999')
        with self.assertRaises(ValueError): k.runner(Keep='F1')

    def test_bolt_name_and_diameter(self):
        k=Kernel(plate().cut(drill(),drill(80,13)))
        for f in k.body.GetFaces():
            if f.data[0]==16: f.Name='BOLT'
        self.assertEqual([c.size for c in active(k.runner())],[8.])
        self.assertFalse(active(k.runner(Holes='False')))
        self.assertFalse(active(k.runner(MaxHole='7.9')))

    def test_counterbore_limit(self):
        k=Kernel(plate().cut(drill(),drill(30,8,6)).clean())
        r=k.runner(AutoRoundHoles='True')
        self.assertEqual([(c.profile,len(c.tags),c.size) for c in active(r)],[('CBORE',3,16)])
        self.assertFalse(active(k.runner(MaxHole='15',AutoRoundHoles='True')))
        r.process(False)
        self.assertEqual(r.count['HOLE'],1)
        self.assertAlmostEqual(k.shape.Volume(),160000,4)

    def test_countersink(self):
        k=Kernel(plate().cut(drill(),cq.Solid.makeCone(4,8,4,(30,40,6))).clean())
        self.assertEqual([c.profile for c in active(k.runner(AutoRoundHoles='True'))],['CSINK'])
        self.assertFalse(active(k.runner(AutoRoundHoles='True', MaxHole='12')))

    def test_notch_blind_and_rectangular(self):
        k=Kernel(plate().cut(drill(0),drill(60,4,6),cq.Solid.makeBox(10,12,14,(80,30,-1))))
        self.assertFalse(active(k.runner(AutoRoundHoles='True')))
        blind=k.fid(lambda f:f.data[0]==16 and f.data[1][0]==60)
        self.assertEqual(len(active(k.runner(Remove=blind))),1)

    def test_step_height_and_volume(self):
        k=Kernel(plate().cut(cq.Solid.makeBox(25,110,6,(140,-5,6))))
        fid=k.fid(lambda f:f.data[0]==22 and abs(f.data[1][2]-6)<.001)
        self.assertFalse(active(k.runner()))
        self.assertFalse(active(k.runner(Remove=fid,MaxStep='3.99')))
        r=k.runner(Remove=fid)
        self.assertEqual([a.kind for a in active(r)],['LEVEL'])
        r.process(False)
        self.assertEqual(r.count['LEVEL'],1)
        self.assertAlmostEqual(k.shape.Volume(),160000,4)

    def test_fillet_without_native_label(self):
        part=plate()
        edge=next(e for e in part.Edges() if e.Center().x==0 and e.Center().y==0)
        k=Kernel(part.fillet(1.5,[edge]))
        self.assertFalse(active(k.runner(MaxBlend='1.4')))
        r=k.runner()
        self.assertEqual([c.kind for c in active(r)],['BLEND'])
        r.process(False)
        self.assertEqual(r.count['BLEND'],1)

    def test_thin_mark_requires_confirmation(self):
        k=Kernel(plate().cut(cq.Solid.makeBox(.6,8,1,(50,50,9.7))))
        fid=k.fid(lambda f:f.data[0]==22 and abs(f.data[1][2]-9.7)<.001)
        self.assertFalse(active(k.runner()))
        self.assertFalse(active(k.runner(Marks=fid,MaxEngrave='.2')))
        r=k.runner(Marks=fid)
        self.assertEqual([a.kind for a in active(r)],['TEXT'])
        r.process(False)
        self.assertEqual(r.count['TEXT'],1)
        self.assertAlmostEqual(k.shape.Volume(),160000,4)

    def test_batch_retry_after_undo(self):
        k=Kernel(plate().cut(drill(),drill(80)))
        k.fail_group=True
        r=k.runner(AutoRoundHoles='True')
        r.process(False)
        self.assertEqual((k.undo,r.count['HOLE'],r.count['fail']),(1,2,0))
        self.assertAlmostEqual(k.shape.Volume(),160000,4)

    def test_undo_after_changed_geometry(self):
        k=Kernel(plate().cut(drill()))
        k.force_bad=True
        v=k.shape.Volume()
        r=k.runner(AutoRoundHoles='True')
        self.assertEqual(r.process(False)[0],'error')
        self.assertGreaterEqual(k.undo,2)
        self.assertIn(('hole',1), k.calls)
        self.assertAlmostEqual(k.shape.Volume(),v,6)

    def test_skew_panel_and_off_switches(self):
        k=Kernel(plate().cut(drill()).rotate((0,0,0),(1,2,0),31))
        self.assertEqual([c.kind for c in active(k.runner(AutoRoundHoles='True'))],['HOLE'])
        self.assertFalse(active(k.runner(Holes='False', Blends='False', Steps='False', Engrave='False')))

    def test_ownership_guard(self):
        k=Kernel(plate())
        k.Bodies.extend([NS(IsOccurrence=True),NS(OwningPart=NS(Tag=999))])
        self.assertEqual(list(p.local_bodies(k)),[k.body])
        with self.assertRaises(RuntimeError):
            p.ensure_copy(NS(Parts=NS(Work=NS(FullPath='source.prt'))),'target.prt')

    def test_stop_before_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            report=p.PanelReport(folder,'assy')
            try:
                Path(report.stop).touch()
                with self.assertRaises(p.StopRequested): p.pulse(report,'검사',force=True)
            finally:
                report.close()


class LinkSession:
    """Substitute document operations only. No Siemens API is loaded."""
    def __init__(self):
        self.docs=[]
        self.Parts=self
        self.Work=None
        self.master=Kernel(plate().cut(drill()))
        self.ip=Kernel(plate().cut(drill()))
        self.ip.Tag,self.ip.body.Tag=12,52
        self.ip.body.SetName=lambda name:setattr(self.ip.body,'Name',name)
        self.ip.body.GetFeatures=lambda:[NS(FeatureType='PROMOTION')]
        self.wrong_link=False
        self.corrupt_reopen=False
        self.src=self.target=None
        self.ip.ComponentAssembly=NS(RootComponent=NS(GetChildren=lambda:[self.ref]))
        self.ref=NS(Prototype=self.master,FindOccurrence=lambda b:NS(Prototype=b,Tag=100,IsOccurrence=True))
        self.sf=NS(CreateFem=self.create_fem,IsIdealizedPart=lambda tag:tag==12,
                   IdealizedPartAskMasterPart=lambda tag:77 if self.wrong_link else self.master.Tag)
        self.uf=NS(Sf=self.sf)
        self.ip.PromMapObjectDown=lambda tag:self.master.body.Tag
        self.ip.AskPromFeatOfSolid=lambda tag:101
        self.ip.CreatePromotion=self.promote
        self.promoted=False
        self.SetUndoMark=self.ip.SetUndoMark
        self.DeleteUndoMark=self.ip.DeleteUndoMark
        self.UndoToMark=self.ip.UndoToMark

    def __iter__(self): return iter(self.docs)
    def promote(self,tag):
        if tag!=100: raise AssertionError('wrong occurrence')
        self.ip.Bodies=[self.ip.body]
        self.promoted=True
        return 101

    def show(self,obj,path):
        obj.FullPath=str(path)
        obj.IsFullyLoaded=True
        obj.Close=lambda *a:self.close(obj)
        self.docs.append(obj)
        self.Work=obj
        return obj

    def close(self,obj):
        self.docs.remove(obj)
        if self.Work==obj:self.Work=None

    def OpenBaseDisplay(self,path):
        if path==self.src:
            # Modeling acts on the active body, faces are shared until a commit.
            self.master.faces=self.ip.faces
            return self.show(self.master,path),None
        if self.corrupt_reopen:self.ip.refresh(plate().cut(drill()))
        self.ip.Save=lambda *a:Path(path).write_bytes(b'TEST-ONLY') and None
        return self.show(self.ip,path),None

    def SetDisplay(self,obj,*a): self.Work=obj

    def create_fem(self,path,master,ip,auto,n,tags,*args):
        if master!=10 or n!=1 or tags!=[50]:raise AssertionError('source selection')
        self.ip.Bodies=[]
        self.ip.Save=lambda *a:Path(ip).write_bytes(b'TEST-ONLY') and None
        self.show(self.ip,ip)
        Path(path).touch()
        return self.show(NS(Tag=101),path).Tag

    def run(self,folder,action='assy',direct=False):
        self.src=str(Path(folder,'원본.prt'))
        self.master.FullPath=self.src
        Path(self.src).write_bytes(b'original')
        self.target=str(Path(folder,'result.prt')) if action=='assy' else ''
        cfg=dict(Source=self.src,Output=self.target,Action=action,Direct=str(direct),
                 Holes='True',MaxHole=25,AutoRoundHoles='True',Blends='True',MaxBlend=2,
                 Steps='True',MaxStep=5,Engrave='True',MaxEngrave=.6)
        report=p.PanelReport(folder,action)
        try:
            return p.execute_panel(self,self.uf,self.ip,cfg,folder,report)
        finally:
            report.close()


class Stage(unittest.TestCase):
    def setUp(self):
        p.NXOpen.BasePart.CloseWholeTree=NS(FalseValue=False)
        p.NXOpen.BasePart.CloseModified=NS(CloseModified=1)
        p.NXOpen.BasePart.SaveComponents=NS(FalseValue=False)
        p.NXOpen.BasePart.CloseAfterSave=NS(FalseValue=False)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=self.tmp.name
        self.session=LinkSession()

    def test_new_part_link_and_reopen(self):
        s=self.session
        bid,n,vol,msg=s.run(self.folder)
        self.assertTrue(s.promoted)
        self.assertEqual((bid,n),('B1',6))
        self.assertAlmostEqual(vol,160000,5)
        self.assertEqual(Path(s.src).read_bytes(),b'original')
        self.assertTrue(Path(s.target).is_file())
        self.assertFalse(list(Path(self.folder).glob('*.fem')))
        self.assertFalse(s.docs)

    def test_existing_ip_copy(self):
        s=self.session
        bid,n,vol,msg=s.run(self.folder,direct=True)
        self.assertFalse(s.promoted)
        self.assertAlmostEqual(vol,160000,5)
        self.assertEqual(Path(s.src).read_bytes(),b'original')
        self.assertNotEqual(Path(s.target).read_bytes(),b'original')

    def test_preview_no_output(self):
        s=self.session
        bid,n,vol,msg=s.run(self.folder,'assyscan')
        self.assertEqual(len(list(Path(self.folder).glob('*.prt'))),1)
        self.assertFalse(s.promoted)
        self.assertIsNone(vol)

    def test_wrong_master_stops_before_edit(self):
        s=self.session
        s.wrong_link=True
        with self.assertRaisesRegex(RuntimeError,'Master Part'):
            s.run(self.folder)
        self.assertFalse(s.promoted)
        self.assertFalse(s.ip.calls)
        self.assertFalse(list(Path(self.folder).glob('*.fem')))

    def test_detect_changed_reopened_part(self):
        self.session.corrupt_reopen=True
        with self.assertRaisesRegex(RuntimeError,'재열기'):
            self.session.run(self.folder)

    def test_never_overwrite(self):
        dest=Path(self.folder,'result.prt')
        dest.write_bytes(b'unchanged')
        with self.assertRaisesRegex(RuntimeError,'출력'):
            self.session.run(self.folder)
        self.assertEqual(dest.read_bytes(),b'unchanged')


if __name__=='__main__':
    unittest.main(verbosity=2)
