"""Open CASCADE checks of the Longeron 2.9 level policy through the 3.7 runner.

CadQuery 2.7 creates and reopens each STEP input before planning. The NXOpen
and UF calls are test doubles. OCCT supplies the face data, area measurements,
topology, actual Delete Face operation, mass properties and final comparisons.
"""
import csv
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import patch

import cadquery as cq

from test_blend_recovery import SOURCE
from validate_blend_cad import CadAdapter, api, j, module, reopen, require


class LevelAdapter(CadAdapter):
    def __init__(self, solid):
        super().__init__(solid)
        self.part.UnitCollection = Obj(FindObject=lambda name: name)
        self.part.MeasureManager = Obj(NewFaceProperties=self.measure_face)

    def measure_face(self, area, length, accuracy, faces):
        face, = faces
        return Obj(Area=self.faces[face.Tag].Area(), Dispose=lambda: None)

    def load(self, solid):
        super().load(solid)
        for tag, ref in self.refs.items():
            def edge(e):
                return Obj(Tag=hash(e), GetLength=e.Length,
                           GetVertices=lambda: [Obj(X=v.X, Y=v.Y, Z=v.Z) for v in e.Vertices()],
                           SolidEdgeType='Circular' if e.geomType() == 'CIRCLE' else 'Linear')
            ref.GetEdges = lambda face=self.faces[tag]: [edge(e) for e in face.Edges()]

    def AskFaceProps(self, tag, uv):
        data = super().AskFaceProps(tag, uv)
        data[5] = self.faces[tag].normalAt(*uv)[0].toTuple()
        return data

    def execute(self, source, path, policy, limit, curved=False):
        # Exercise Selection.main with its on-disk job and real journal code.
        # Substitute only the session startup and NX calls.
        job = dict(input=str(source), workers=1, hole_mm=25., blend_mm=25., engraving_mm=.6,
                   step_mm=limit, step_policy=policy, step_unlimited=limit == 1.e300,
                   curved_outer=curved, preview=False, promote=False)
        request = path.with_suffix('.json')
        raw = json.dumps(job).encode('utf-8-sig')
        request.write_bytes(raw)
        env = dict(NX_IDEALIZE_JOB=str(request), LONG_SELECTION_SHA256=hashlib.sha256(raw).hexdigest())
        original = j.step_candidates, j.Runner, j.Report, j.check_edit

        def start():
            work = j.load_job(json.loads(request.read_text(encoding='utf-8-sig')))
            report = j.Report(work)
            with report.file:
                self.engine = j.Runner(self, self.part, self, work, report)
                self.status, _ = self.engine.process(False)
            with open(report.path, encoding='utf-8-sig', newline='') as stream:
                self.log = list(csv.reader(stream))
            self.planes = Path(report.path+'.levels')

        with patch.dict(os.environ, env), patch.object(j, 'NXOpen', api, create=True), patch.object(j, 'main', start):
            module('Selection').main(j)
        require(original == (j.step_candidates, j.Runner, j.Report, j.check_edit), 'policy leaked across jobs')
        require('1e+300' not in str(self.log), 'height sentinel in CSV')
        require(not self.marks, 'leaked undo mark')
        return self.status, self.engine


def sample(depth, pieces, curved=False, x=70., rotate=False, channel=False):
    # An end recess is open to the outside of the stock. Split the riser at
    # 60% of its height, then divide the upper band across the width. Leave
    # the coincident walls as separate faces, just as on an imported part.
    stock = (cq.Solid.makeCylinder(50, 20, (50, 50, 0)) if curved
             else cq.Solid.makeBox(100, 40, 20))
    width = 100 if curved else 40
    if channel:
        # The two terraces at z=20 are disjoint. The recessed strip runs
        # across the whole width and has two stacked fragments at each end.
        model = stock
        for dz in (depth*.4, depth):
            model = model.cut(cq.Solid.makeBox(36, 42, dz+1, (32, -1, 20-dz)))
        return stock, model
    model = stock
    if pieces > 1:
        dz = .4*depth
        dy = width/(pieces-1)
        for i in range(pieces-1):
            y0 = i*dy if i else -1.
            y1 = (i+1)*dy if i < pieces-2 else width+1.
            model = model.cut(cq.Solid.makeBox(110-x, y1-y0, dz+1, (x, y0, 20-dz)))
    model = model.cut(cq.Solid.makeBox(110-x, width+2, depth+1, (x, -1, 20-depth)))
    if rotate:
        def move(s):
            return s.rotate((0, 0, 0), (1, 3, 2), 41).translate((200, -150, 13))
        stock, model = move(stock), move(model)
    return stock, model


def check(temp, name, depth, pieces, *, curved=False, x=70., rotate=False, channel=False):
    stock, initial = sample(depth, pieces, curved, x, rotate, channel)
    input_path = temp/(name+'_in.step')
    source = reopen(initial, input_path)
    require(len(source.Faces()) == len(stock.Faces())+pieces+1+int(channel), name+' fragmented input')
    require(stock.Volume() > source.Volume(), name+' missing recess')

    def reject(policy, limit):
        log = temp/(name+'_'+policy+'.csv')
        test = LevelAdapter(source)
        status, engine = test.execute(input_path, log, policy, limit, False)
        require(status == 'unchanged' and not test.calls and not engine.count['LEVEL']
                and not test.planes.exists(), name+' unexpected edit '+policy)

    reject('strict', 5)
    unlimited = depth > 10 or pieces > 128
    if curved or unlimited:
        reject('relaxed', 10)
    if depth > 10:
        reject('unlimited', 10)
    policy, limit = ('unlimited', 1.e300) if unlimited else ('relaxed', 10)
    log = temp/(name+'.csv')
    test = LevelAdapter(source)
    status, engine = test.execute(input_path, log, policy, limit, curved)
    require(status == 'ok' and engine.count['LEVEL'] == 1, name+' failed '+engine.first_edit_error)
    require(test.calls == [('face', ['PLANE']*(pieces+1), len(stock.Faces()))],
            name+' did not heal cap and riser together')
    record, = [r for r in test.log if r[0] == '처리' and r[1] == '단차 메우기']
    require(abs(float(record[2])-depth) < 1.e-5, name+' incorrect reported height')
    planes = test.planes.read_text().splitlines()
    require(len(planes) == pieces+1, name+' missing split reference plane')
    result = reopen(test.solid, temp/(name+'_out.step'))
    missing, excess = stock.cut(result).Volume(), result.cut(stock).Volume()
    require(max(abs(missing), abs(excess), abs(stock.Volume()-result.Volume())) < 1.e-5,
            name+' healed result does not match stock')
    if curved:
        require(sum(f.geomType() == 'CYLINDER' for f in result.Faces()) == 1,
                name+' curved exterior not preserved')
    print('PASS %s | %s | %d riser faces + floor | %g mm | %.8f -> %.8f mm3 | gap %.8f, excess %.8f' %
          (name, policy, pieces, depth, source.Volume(), result.Volume(), missing, excess))


def validate(temp):
    for script in ('BlendRecovery.py', 'StepPolicy.py'):
        copyfile(SOURCE/script, temp/script)
    print('Longeron 2.9 | CadQuery %s | Open CASCADE STEP import, defeaturing and export' % cq.__version__)
    print('Simulated NXOpen and UF. Each case was unchanged in strict mode at 5 mm.')
    check(temp, 'fragmented', 4, 4)
    check(temp, 'rotated', 4, 4, rotate=True)
    check(temp, 'two_terraces', 4, 4, channel=True)
    check(temp, 'many_faces', 4, 41)
    check(temp, 'over_128', 4, 129)
    check(temp, 'larger_floor', 4, 1, x=40.)
    check(temp, 'equal_area', 4, 1, x=50.)
    check(temp, 'depth_8', 8, 1)
    check(temp, 'depth_14', 14, 1)
    check(temp, 'cylinder', 4, 1, curved=True)
    check(temp, 'cylinder_fragmented', 4, 4, curved=True)


if __name__ == '__main__':
    with TemporaryDirectory() as folder:
        validate(Path(folder))
