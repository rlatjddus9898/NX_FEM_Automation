# -*- coding: utf-8 -*-
"""Contacts without bolts in the SIM: a thermal coupling with the conductance the user has chosen, or none.

Coupling.py has already made the two element groups of every contact. The coupling itself is made here by the function
of nx_create_couplings.py, because only the user knows whether a contact is a lead, solder or a thermal pad.
"""
import io
import json
import os
import re
import sys

import NXOpen
import NXOpen.CAE

WORK = __WORK__
HERE = os.path.join(WORK, 'contact')
sys.path.insert(0, HERE)
from SimCommon import Job, load_journal, open_afm, save, show, of_pair, rename  # noqa: E402

job = Job(WORK, 'contact')


class Log(object):
    def w(self, text=''):
        print(text)


def couplings(sim, name):
    """Those of the same pair number, so that one with an older name is replaced too."""
    pair = 'TC' + re.match(r'\[TC\]?\[?(\d+)\]', name).group(1)
    return [o for o in sim.Simulation.SimulationObjects if of_pair(o, pair)]


def test_objects(sim):
    """1.13.0 to 1.17.0 tried the names with an object that some versions of NX keep in the SIM."""
    return [o for o in sim.Simulation.SimulationObjects if (o.Name or '').casefold().startswith('perfect contact test')]


def delete(session, objects, name):
    if not objects:
        return
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, 'Old contact')
    if session.UpdateManager.AddObjectsToDeleteList(objects) or session.UpdateManager.DoUpdate(mark):
        raise RuntimeError('이전 커플링을 지우지 못했습니다. ' + name)
    session.DeleteUndoMark(mark, 'Old contact')


def main():
    paths = job.read()
    session = NXOpen.Session.GetSession()
    cc = load_journal(HERE)
    with io.open(os.path.join(HERE, 'create_couplings.json'), encoding='utf-8') as file:
        config = json.load(file)
    job.stage('조립품과 AFM 열기')
    open_afm(session, paths['master'], paths['afm'])
    job.stage('SIM 열기')
    sim = show(session, paths['sim'])
    contacts = paths['contacts']
    delete(session, test_objects(sim), 'Perfect Contact test')
    for number, contact in enumerate(contacts, 1):
        name = contact['name']
        job.stage('접촉 입력 %d/%d · %s' % (number, len(contacts), name))
        groups = [cc.find_group(sim, group) for group in contact['groups']]
        if None in groups:
            raise RuntimeError('SIM에 이 접촉의 요소 그룹이 없습니다. ' + name)
        # Up to 1.18.2 this could be a Perfect Contact, which the solver refuses. It goes too.
        delete(session, couplings(sim, name), name)
        if contact['value'] is None:
            continue
        notes = set()
        try:
            made = cc.create_coupling(sim, sim.Simulation, name, groups[0], groups[1], contact['value'], config, Log(), notes, contact['text'])
        except RuntimeError as error:
            raise RuntimeError(' '.join(str(error).split()))  # The window shows one line.
        # The function only notes it when NX does not take the value.
        if not any(note.startswith('값 설정: ') for note in notes):
            raise RuntimeError('NX에 W/K 값을 넣지 못했습니다. %s (%s)' % (name, ', '.join(sorted(notes))))
        if not rename(sim.Simulation, made, name):
            raise RuntimeError('NX가 커플링 이름을 바꾸지 않습니다. %s 대신 %s' % (name, made.Name))
    job.stage('SIM 저장')
    save(sim)


job.run(main)
