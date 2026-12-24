# -*- coding: utf-8 -*-
"""Shared by Coupling.py, Heat.py and CadView.py: opening the AFM, creating and saving its SIM, and reporting to the program."""
import importlib.util
import io
import json
import os
import re
import sys
import time
import traceback

import NXOpen
import NXOpen.CAE


# mm. Two faces up to this far apart are offered for a thermal pad that is not modelled.
GAP = 5
JOINTS = 'nx_bolt_scan_joints.csv'
# Set by prepare_scan for ScanSteps.py: Job.stage and Job.brief.
scan_stage, scan_brief = [lambda text: None], [lambda text: None]
# The PRT files that got a FEM, in lower case, and their FEM files.
scan_fems = {}
# Those of them that are circuit boards.
scan_boards = set()


class Stopped(BaseException):
    """Not an Exception, so the coupling journal does not take it for a failed coupling."""


class Job:
    """The files <action>.json, .stop, .stage, .ok, .error and .log in the folder of this run."""

    def __init__(self, work, action):
        self.work, self.action, self.told = work, action, 0

    def at(self, name):
        return os.path.join(self.work, self.action + '.' + name)

    def read(self):
        with io.open(self.at('json'), encoding='utf-8') as file:
            return json.load(file)

    def stage(self, text):
        if os.path.exists(self.at('stop')):
            raise Stopped()
        try:
            write(self.at('stage'), text)
        except OSError:
            pass  # The program is reading it.

    def brief(self, text):
        """For fast loops: at most ten times a second."""
        if not 0 <= time.time() - self.told < .1:
            self.stage(text)
            self.told = time.time()

    def run(self, main):
        """main returns a note for the user."""
        try:
            write(self.at('ok'), main() or '')
        except Stopped:
            print('중지')
        except Exception as error:
            traceback.print_exc()
            write(self.at('error'), line(error))
        sys.stdout.flush()


def write(path, text):
    with io.open(path, 'w', encoding='utf-8') as file:
        file.write(text)


def line(text):
    return ' '.join(('%s' % text).split())


def native(owner, *names):
    """NX names the enum values True and False differently per version."""
    for name in names:
        if hasattr(owner, name):
            return getattr(owner, name)
    raise RuntimeError('NXOpen 값이 없습니다. ' + names[0])


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def show(session, path):
    part, status = session.Parts.OpenBaseDisplay(path)
    if status is not None:
        status.Dispose()
    if part is None or not same(part.FullPath, path):
        raise RuntimeError('파일을 열지 못했습니다. ' + path)
    return part


def open_afm(session, master, path):
    options = session.Parts.LoadOptions
    options.AbortOnFailure = False
    options.AllowSubstitution = False
    options.SetSearchDirectories([os.path.dirname(master)], [False])
    options.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
    options.ComponentsToLoad = NXOpen.LoadOptions.LoadComponents.All
    options.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad
    show(session, master)  # as in PanelAssembly.vb, before its AFM
    return show(session, path)


def coupling_name(pair, primary, secondary):
    """성연's rule: [TC][001][Primary_2_Secondary]. The primary side always comes first, "_2_" means "to"."""
    return '[TC][%s][%s_2_%s]' % (re.sub(r'^TC', '', pair), primary, secondary)


def of_pair(item, pair):
    """Whether this coupling belongs to TC001, under its present name or that of an older version."""
    name = (item.Name or '').upper()
    return name.startswith('[TC][%s]' % re.sub(r'^TC', '', pair)) or name.startswith('[%s]' % pair)


def rename(simulation, item, name):
    """NX may not keep the name given to the builder. Returns whether the coupling now has it."""
    def right():
        return (item.Name or '').casefold() == name.casefold()  # Some versions store capitals.

    def by_builder():
        builder = simulation.CreateBcBuilderForBc(item)
        try:
            builder.BcName = name
            builder.CommitBc()
        finally:
            builder.Destroy()
    for way in (lambda: item.SetName(name), by_builder):
        if right():
            return True
        try:
            way()
        except Exception:
            traceback.print_exc()
    return right()


def add_solution(sim, afm):
    """Couplings and loads also exist without a solution, so a problem here is only a note."""
    solver, analysis = 'NX SPACE SYSTEMS THERMAL', 'Thermal'
    try:
        solver, analysis = afm.GetSolverAndAnalysisType()
    except Exception:
        traceback.print_exc()
    kinds = getattr(NXOpen.CAE.SimSimulation, 'AxisymAbstractionType', None)
    flat = getattr(kinds, 'NotSet', getattr(kinds, 'None_', None))
    errors = []
    for rest in ([flat], []):
        if rest == [None]:
            continue
        try:
            made = sim.Simulation.CreateSolution(solver, analysis, 'Space Systems Thermal', 'Solution 1', *rest)
            if made is not None:
                sim.Simulation.ActiveSolution = made
                return ''
        except Exception as ex:
            errors.append(line(ex))
    return '솔루션은 만들지 못함 (%s)' % ' / '.join(errors)


def new_sim(session, afm, path):
    """The SIM and a note about its solution."""
    if os.path.exists(path):
        raise RuntimeError('SIM 파일이 이미 있습니다. ' + path)
    sim = session.Parts.NewBaseDisplay(path, NXOpen.BasePart.Units.Millimeters)
    if sim is None or not same(sim.FullPath, path):
        raise RuntimeError('NX가 .sim 파트를 만들지 못했습니다.')
    sim.FinalizeCreation(afm, -1, [])
    if sim.Simulation is None:
        raise RuntimeError('SIM에 Simulation이 없습니다.')
    return sim, add_solution(sim, afm)


def save(sim):
    status = sim.Save(native(NXOpen.BasePart.SaveComponents, 'FalseValue', 'False', 'False_'),
                      native(NXOpen.BasePart.CloseAfterSave, 'FalseValue', 'False', 'False_'))
    if status is not None:
        left = status.NumberUnsavedParts
        status.Dispose()
        if left:
            raise RuntimeError('저장하지 못한 SIM 파트가 있습니다.')
    if not os.path.isfile(sim.FullPath):
        raise RuntimeError('SIM 파일이 없습니다.')


def settings(path, **changed):
    """Changes these values of a JSON file."""
    with io.open(path, encoding='utf-8') as file:
        values = json.load(file)
    values.update(changed)
    write(path, json.dumps(values, ensure_ascii=False, indent=1))


def prepare_scan(folder, job, paths):
    """Everything ScanSteps.py in this folder needs. paths has the FEM file of every PRT, and which PRT are circuit boards."""
    scan_stage[0], scan_brief[0] = job.stage, job.brief
    scan_fems.clear()
    scan_fems.update((part.lower(), fem) for part, fem in paths['fems'].items())
    scan_boards.clear()
    scan_boards.update(part.lower() for part in paths['boards'])
    # Without a thickness the scan gives contacts without bolts no conductance. The last two only fill reports about other
    # settings, which nobody reads here.
    settings(os.path.join(folder, 'bolt_scan.json'), bond_thickness=0, contact_near_gap=GAP, sweep=False, snapshot=False)
    os.environ['NX_THERMAL_LOG_DIR'] = folder
    os.environ.pop('NX_THERMAL_INFORMATION', None)  # The log file is only written in the summary mode.


def load_journal(folder, name='nx_create_couplings'):
    """By default the coupling journal, which also knows how to read the elements of a SIM."""
    path = os.path.join(folder, name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
