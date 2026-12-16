"""Open CASCADE regression for the Longeron connected blend retry.

NX interfaces are test doubles. No failure is injected into Delete Face. To
model a neutral STEP import, GetBlendData supplies no feature history. Face
types, trims, curvature and connectivity come from the actual OCCT solid.
Run with CadQuery 2.7 and Python 3 from the distribution tree.
"""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import patch

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepLProp import BRepLProp_SLProps

from test_blend_recovery import j, recovery, module, api


def require(valid, message):
    if not valid:
        raise ValueError(message)


def reopen(shape, file):
    cq.exporters.export(shape, str(file))
    solid = cq.importers.importStep(str(file)).val()
    require(solid.isValid() and len(solid.Solids()) == 1, 'Invalid STEP solid')
    return solid


class CadAdapter:
    """Simulated NXOpen Session, Part, UF.Modeling and DeleteFaceBuilder."""
    def __init__(self, solid):
        self.calls, self.undo, self.marks = [], 0, 0
        self.generation = 0
        self.body = Obj(IsSolidBody=True, Tag=1, HasUserAttribute=lambda *a: False,
                        GetFaces=lambda: list(self.refs.values()))
        self.part = Obj(PartUnits=1, Bodies=[self.body], Features=Obj(CreateDeleteFaceBuilder=self.builder),
                        ScRuleFactory=Obj(CreateRuleFaceDumb=lambda refs: refs))
        self.load(solid)

    def load(self, solid):
        self.solid = solid
        self.generation += 1
        self.faces, self.refs = {}, {}
        for i, face in enumerate(solid.Faces(), 1):
            tag = 100*self.generation + i
            self.faces[tag] = face
            self.refs[tag] = Obj(Tag=tag, Name='', GetBody=lambda: self.body,
                                 GetBlendData=lambda: (0., False), HasUserAttribute=lambda *a: False,
                                 GetEdges=lambda f=face: [Obj(Tag=hash(e)) for e in f.Edges()])

    def AskMassProps3d(self, *args):
        return [0, self.solid.Volume() * 1.e-9], []

    def AskFaceData(self, tag):
        f = self.faces[tag]
        b = f.BoundingBox()
        bounds = (b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax)
        s = BRepAdaptor_Surface(f.wrapped)
        if f.geomType() == 'PLANE':
            return j.PLANE, f.Center().toTuple(), f.normalAt().toTuple(), bounds, 0., 0., 1
        if f.geomType() == 'SPHERE':
            return 18, s.Sphere().Location().Coord(), (0., 0., 1.), bounds, s.Sphere().Radius(), 0., 1
        require(f.geomType() == 'CYLINDER', 'unexpected surface')
        cyl = s.Cylinder()
        return j.CYL, cyl.Location().Coord(), cyl.Axis().Direction().Coord(), bounds, cyl.Radius(), 0., 1

    def AskFaceUvMinmax(self, tag):
        s = BRepAdaptor_Surface(self.faces[tag].wrapped)
        return s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()

    def AskFaceProps(self, tag, uv):
        s = BRepAdaptor_Surface(self.faces[tag].wrapped)
        p = BRepLProp_SLProps(s, uv[0], uv[1], 2, 1.e-8)
        r = [1/k if abs(k) > 1.e-12 else 0. for k in (p.MaxCurvature(), p.MinCurvature())]
        return [p.Value().Coord(), None, None, None, None, p.Normal().Coord(), r]

    def SetUndoMark(self, *args):
        self.marks += 1
        return self.solid

    def UndoToMark(self, mark, _):
        self.undo += 1
        self.load(mark)

    def DeleteUndoMark(self, *args):
        self.marks -= 1

    def builder(self, feature):
        b = Obj(MaxBlendRadius=Obj(), Heal=False, Destroy=lambda: None)
        b.BlendCollector = b.FaceCollector = Obj(ReplaceRules=lambda rules, _: setattr(b, 'refs', rules[0]))

        def commit():
            require(b.Heal, 'Heal is off')
            remove = [self.faces[ref.Tag] for ref in b.refs]
            op = BRepAlgoAPI_Defeaturing()
            op.SetShape(self.solid.wrapped)
            for face in remove:
                op.AddFaceToRemove(face.wrapped)
            op.Build()
            require(op.IsDone(), 'OCCT defeaturing failed')
            shape = cq.Shape.cast(op.Shape())
            require(shape.isValid() and len(shape.Solids()) == 1, 'invalid defeatured solid')
            self.calls.append((b.Type, sorted(f.geomType() for f in remove), len(shape.Faces())))
            self.load(shape)
            return Obj(GetFeatureErrorMessages=lambda: [], GetFeatureWarningMessages=lambda: [])
        b.CommitFeature = commit
        return b

    def run(self, runner):
        job = dict(hole_mm=0., blend_mm=2., step_mm=0., preview=False)
        report = Obj(row=lambda *a: None, item={'changes': []})
        with patch.object(j, 'NXOpen', api, create=True):
            engine = runner(self, self.part, self, job, report)
            require(len(engine.start.candidates) == 3 and all(
                c.kind == 'BLEND' and c.eligible for c in engine.start.candidates), 'three fillets expected')
            status, _ = engine.process(False)
        require(not self.marks, 'leaked undo mark')
        return status


def validate(temp):
    stock = cq.Workplane('XY').box(100, 40, 12, centered=(False, False, False))
    edges = [e for e in stock.val().Edges() if min(v.Center().Length for v in e.Vertices()) < 1.e-7]
    require(len(edges) == 3, 'three edges must meet at one corner')
    source = reopen(stock.newObject(edges).fillet(2).val(), temp/'fillets.step')
    require(len(source.Faces()) == 10, 'unexpected face count')
    control = CadAdapter(source)
    require(control.run(j.Runner) == 'error', 'control did not reproduce the failure')
    require(control.calls and all(n == 10 and set(kinds) == {'CYLINDER'}
                                  for _, kinds, n in control.calls), 'control geometry changed')
    adapter = CadAdapter(source)
    require(adapter.run(module('Selection').rail_runner(j, recovery)) == 'ok', 'recovery not successful')
    result = reopen(adapter.solid, temp/'healed.step')
    require(adapter.calls[-1][1] == ['CYLINDER']*3 + ['SPHERE'], 'wrong removal set')
    require(adapter.undo == len(adapter.calls)-1, 'no-op edits were not undone')
    require(len(result.Faces()) == 6 and all(f.geomType() == 'PLANE' for f in result.Faces()),
            'round surfaces remain')
    missing = stock.val().cut(result).Volume()
    excess = result.cut(stock.val()).Volume()
    require(max(abs(missing), abs(excess)) < 1.e-5 and math.isclose(result.Volume(), 48000.,
            rel_tol=1.e-9), 'healed result does not match stock')
    print('Longeron 2.9 | CadQuery %s | Open CASCADE STEP import, defeaturing and export' % cq.__version__)
    print('NXOpen and UF interfaces simulated. No licensed NX run. No artificial Delete Face failures.')
    print('GetBlendData intentionally supplied no labels, as for an unlabelled STEP import.')
    print('PASS 100 x 40 x 12 mm stock, three R2 fillets plus shared spherical junction.')
    print('PASS STEP input: 1 valid solid, 10 faces, %.8f mm3.' % source.Volume())
    print('PASS 3.7 control: %d cylinder-only operations, 10 faces retained, no change.' % len(control.calls))
    print('PASS 2.9: %d unchanged edits undone and geometry rescanned, then 3 cylinders + 1 sphere removed.' %
          adapter.undo)
    print('PASS STEP reopened: 1 valid solid, 6 planes, %.8f mm3.' % result.Volume())
    print('PASS Independent stock difference: %.8f mm3 missing, %.8f mm3 excess.' % (missing, excess))


if __name__ == '__main__':
    with TemporaryDirectory() as folder:
        validate(Path(folder))
