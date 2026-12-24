# -*- coding: utf-8 -*-
"""Saves a copy of the SIM or the AFM as the user does in NX, together with every changed part.

Used to find out what makes NX crash there. The program starts one NX for every attempt, each with fresh copies and with more left
out of the SIM. If NX crashes, the stage file still says that it was saving.
"""
import os
import sys

import NXOpen
import NXOpen.CAE

WORK = __WORK__
HERE = os.path.join(WORK, 'savetest')
sys.path.insert(0, HERE)
from SimCommon import Job, line, native, show  # noqa: E402

job = Job(WORK, 'savetest')


def delete(session, items):
    items = list(items)
    if not items:
        return
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, 'Save test')
    if session.UpdateManager.AddObjectsToDeleteList(items) or session.UpdateManager.DoUpdate(mark):
        raise RuntimeError('시험용 SIM에서 지우지 못한 항목이 있습니다.')
    session.DeleteUndoMark(mark, 'Save test')


def leave_out(session, sim, kinds):
    if 'couplings' in kinds:
        delete(session, sim.Simulation.SimulationObjects)
    if 'loads' in kinds:
        delete(session, sim.Simulation.Loads)
        for field in list(sim.FieldManager.Fields):
            sim.FieldManager.DeleteField(field)
    if 'groups' in kinds:
        delete(session, sim.CaeGroups)
    if 'solution' in kinds:
        delete(session, sim.Simulation.Solutions)


def unsaved(status):
    if status is None:
        return 0
    left = status.NumberUnsavedParts
    status.Dispose()
    return left


def main():
    wanted = job.read()
    session = NXOpen.Session.GetSession()
    folder = os.path.dirname(wanted['file'])
    options = session.Parts.LoadOptions
    options.AbortOnFailure = False
    options.AllowSubstitution = False
    options.SetSearchDirectories([folder], [False])
    options.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
    options.ComponentsToLoad = NXOpen.LoadOptions.LoadComponents.All
    options.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad
    job.stage('열기')
    part = show(session, wanted['file'])
    leave_out(session, part, wanted['without'])
    # Nothing outside the copies may be written.
    for other in session.Parts:
        if os.path.normcase(os.path.dirname(os.path.abspath(other.FullPath))) != os.path.normcase(os.path.abspath(folder)):
            raise RuntimeError('복사본이 아닌 파일이 열려서 저장하지 않았습니다. ' + other.FullPath)
    print('변경된 파트: ' + ', '.join(os.path.basename(p.FullPath) for p in session.Parts if p.IsModified))
    sys.stdout.flush()
    no = ('FalseValue', 'False', 'False_')

    def save(item, kinds=no):
        return unsaved(item.Save(native(NXOpen.BasePart.SaveComponents, *kinds), native(NXOpen.BasePart.CloseAfterSave, *no)))
    if wanted['how'] == 'each':
        # The files that NX saves together with the SIM, one by one. After a crash the stage names the one.
        refused = []
        for other in [p for p in session.Parts if p.IsModified and p is not part]:
            name = os.path.basename(other.FullPath)
            job.stage('저장 ' + name)
            try:
                if save(other):
                    refused.append(name)
            except NXOpen.NXException as error:
                refused.append('%s (%s)' % (name, line(error)))
        return '저장하지 못한 파트: ' + ', '.join(refused) if refused else ''
    job.stage('저장')
    if wanted['how'] == 'renamed':
        # The FEM and its _i.prt no longer have the same base name.
        part.SaveAs(os.path.join(folder, 'save_test_fem1.fem'))
        left = save(part, ('TrueValue', 'True', 'True_'))
    elif wanted['how'] == 'as':
        left = unsaved(part.SaveAs(os.path.join(folder, 'save_as_test.sim')))
    else:
        left = save(part, ('TrueValue', 'True', 'True_') if wanted['how'] == 'all' else no)
    return '저장하지 못한 파트 %d개' % left if left else ''


job.run(main)
