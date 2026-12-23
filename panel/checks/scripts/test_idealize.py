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
import NX_Assy_37 as p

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
        self.SolidEdgeType = {'CIRCLE':'Circular','LINE':'Linear','BSPLINE':'Spline',
                              'BEZIER':'Spline','ELLIPSE':'Elliptical'}.get(edge.geomType(),'Other')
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
        kind = {'CYLINDER':16,'PLANE':22,'CONE':17,'TORUS':19,
                'EXTRUSION':20,'BSPLINE':43}[f.geomType()]
        sign, radius, extra = 1,0.,0.
        if kind==22:
            point, axis = f.Center().toTuple(), f.normalAt().toTuple()
        elif kind in (20,43):
            # A general B-surface has no single analytic axis.
            point = f.Center().toTuple()
            axis = adaptor.Direction().Coord() if kind==20 else (0.,0.,0.)
            sign = -1 if 'REVERSED' in str(f.wrapped.Orientation()) else 1
        elif kind == 19:
            obj = adaptor.Torus()
            point,axis = obj.Location().Coord(),obj.Axis().Direction().Coord()
            sign = -1 if 'REVERSED' in str(f.wrapped.Orientation()) else 1
            radius,extra = obj.MajorRadius(),obj.MinorRadius()
            # Tests can opt into NX's native blend metadata separately.
        else:
            obj = adaptor.Cylinder() if kind==16 else adaptor.Cone()
            point,axis = obj.Location().Coord(),obj.Axis().Direction().Coord()
            sign = -1 if 'REVERSED' in str(f.wrapped.Orientation()) else 1
            radius = obj.Radius() if kind==16 else obj.RefRadius()
        self.data = kind,point,axis,bounds,radius,extra,sign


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
        self.edges={e.hashCode():e for e in shape.Edges()}

    def AskFaceData(self,tag): return self.faces[tag].data
    def AskFaceUvMinmax(self,tag): return self.faces[tag].f.uvBounds()
    def AskFaceProps(self,tag,uv):
        # NX returns position at index 0 and outward unit normal at index 5.
        normal, point = self.faces[tag].f.normalAt(*uv)
        return point.toTuple(),None,None,None,None,normal.toTuple(),None
    def AskCurveProps(self,tag,param,*unused):
        return self.edges[tag].positionAt(param).toTuple(),None,None,None,None,None
    def AskMassProps3d(self,*a): return [0,self.shape.Volume()/1.e9],None
    def SetUndoMark(self,*a): return self.shape
    def DeleteUndoMark(self,*a): pass
    def UndoToMark(self,mark,name):
        self.undo+=1
        self.refresh(mark)

    def runner(self, **settings):
        job=dict(hole_mm=25.,blend_mm=25.,step_mm=2.,engraving_mm=.6,preview=False)
        job.update(settings)
        report=Report()
        report.item=p.review_item('DEMO_PANEL.prt')
        return p.Runner(self,self,self,job,report)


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


def demo():
    # Rounded outside corners, a large access cutout, two pairs of fixed openings,
    # and two rows of small mounting holes. No feature names on the faces.
    solid=cq.Workplane('XY').box(360,224,19).edges('|Z').fillet(18).val()
    window=cq.Workplane('XY').box(118,92,42).edges('|Z').fillet(18).val()
    solid=solid.cut(window)
    for side in (-1,1):
        for x in (-111,111):
            solid=solid.cut(cq.Solid.makeCylinder(20,26,(x,side*36,-12)))
        for x in (-153,-92,-31,31,92,153):
            solid=solid.cut(cq.Solid.makeCylinder(8,26,(x,side*87,-12)))
    return solid


def triangles(shape):
    import struct
    vertices, mesh=shape.tessellate(.025,.16)
    data=b''.join(struct.pack('<9f',*(num for i in face for num in vertices[i].toTuple())) for face in mesh)
    return dict(data=data,triangles=len(mesh))


def example(out):
    import base64
    k=Kernel(demo())
    run=k.runner()
    item=run.report.item
    item['before']=triangles(k.shape)
    with tempfile.TemporaryDirectory() as temp:
        book=p.ReviewBook(dict(output_dir=temp,preview=False),run.report)
        book.draft(item)
        book.draft(item,run.start.candidates)
        status,msg=run.process(False)
        print(status,msg,k.calls,run.count)
        if status!='ok': print(run.report.events[-10:])
        assert status=='ok' and run.count['HOLE']==12 and k.shape.isValid()
        item.update(status=status,message=msg,after=triangles(k.shape),holes=12,blends=run.count['BLEND'])
        book.add(item)
        book.finish(None,dict(status=status,message=msg))
        assert not book.problem
        root=Path(book.folder)
        names=['review.nxcmp','00000001.a','00000001.b','00000001.c','00000001.d']
        out.write_text(''.join(base64.b64encode((root/n).read_bytes()).decode()+'\n' for n in names),encoding='ascii')


class Assy37Test(unittest.TestCase):
    def test_source_and_defaults(self):
        import hashlib
        self.assertEqual(hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest(),
            '48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03')
        with tempfile.TemporaryDirectory() as temp:
            src=Path(temp)/'한글 패널.prt'
            src.write_text('request validation only')
            cfg=p.load_job(dict(input=str(src),step_mm=2.))
            self.assertEqual((cfg['promote'],cfg['hole_mm'],cfg['blend_mm'],cfg['engraving_mm'],cfg['step_mm']),
                             (True,25.,25.,.6,2.))

    def test_unnamed_hole_no_panel_filter(self):
        k=Kernel(plate().cut(drill()))
        r=k.runner()
        self.assertEqual(r.process(False)[0],'ok')
        self.assertEqual(r.count['HOLE'],1)
        self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),4)

    def test_preview_keeps_shape(self):
        k=Kernel(plate().cut(drill()))
        before=k.shape.Volume()
        r=k.runner(preview=True)
        self.assertEqual(r.process(True)[0],'preview')
        self.assertEqual(r.count['HOLE'],1)
        self.assertEqual(r.report.item['changes'][0]['result'],'preview')
        self.assertEqual(k.shape.Volume(),before)
        self.assertEqual(k.calls,[])

    def test_limit_keeps_large_hole(self):
        k=Kernel(plate().cut(drill(r=16)))
        r=k.runner()
        self.assertEqual(r.process(False)[0],'unchanged')
        self.assertEqual(k.calls,[])

    def test_failed_edit_rolls_back(self):
        k=Kernel(plate().cut(drill()))
        before=k.shape.Volume()
        k.force_bad=True
        r=k.runner()
        self.assertEqual(r.process(False)[0],'error')
        self.assertGreaterEqual(k.undo,1)
        self.assertAlmostEqual(k.shape.Volume(),before,4)

    def test_demo_live_review(self):
        import base64
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'example.txt'
            example(target)
            index,a,b,c,d=map(base64.b64decode,target.read_text().splitlines())
            self.assertEqual(index.decode().splitlines()[0],"NXCM1\t0")
            self.assertEqual([int(row.split('\t')[5]) for row in index.decode().splitlines()[1:4]],[1,9,11])
            self.assertTrue(index.endswith(b'END\tok\n'))
            self.assertTrue(len(a)>len(b)>0)
            self.assertEqual(len(c),20*48)
            self.assertEqual(len(d),20*48)


if __name__=='__main__':
    unittest.main(verbosity=2)
