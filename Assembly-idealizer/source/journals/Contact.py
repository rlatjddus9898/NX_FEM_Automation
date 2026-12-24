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


# NX names every type of the Thermal Coupling dialog with a descriptor. Only "Contact Thermal Coupling" is known from a recording,
# the names of the Perfect Contact type are not documented. A name that NX does not know is refused without an effect.
PERFECT = ['Perfect Contact Thermal Coupling', 'Perfect Contact', 'Perfect Thermal Contact', 'Perfect Thermal Coupling',
           'Thermal Coupling Perfect Contact', 'Thermal Perfect Contact', 'Perfect Contact Coupling']


def descriptor_of(item):
    try:
        return item.DescriptorName or ''
    except Exception:
        return ''


def report(sim, refused):
    """What this NX calls its couplings and their properties, for contacts that were refused."""
    lines = ['Perfect Contact 이름으로 시도: ' + ', '.join(PERFECT), 'NX의 답: ' + refused, '']
    for item in sim.Simulation.SimulationObjects:
        lines.append('%s : %s' % (item.Name, descriptor_of(item)))
        try:
            table = item.PropertyTable
            lines += ['    ' + table.GetPropertyNameByIndex(i) for i in range(table.GetPropertyCount())]
        except Exception as error:
            lines.append('    ' + str(error))
    with io.open(os.path.join(WORK, 'contact_report.txt'), 'w', encoding='utf-8') as file:
        file.write('\n'.join(lines) + '\n')


def perfect_names(sim, known):
    """The names to try. A Perfect Contact that the user has made in the SIM tells it."""
    names = [d for d in map(descriptor_of, sim.Simulation.SimulationObjects) if 'PERFECT' in d.upper()]
    return list(dict.fromkeys(names + [known] * bool(known) + PERFECT))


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
    contacts, refused = paths['contacts'], []
    perfect, sure, answer = perfect_names(sim, paths['perfect']), False, ''
    delete(session, test_objects(sim), 'Perfect Contact test')
    for number, contact in enumerate(contacts, 1):
        name = contact['name']
        job.stage('접촉 입력 %d/%d · %s' % (number, len(contacts), name))
        if contact['perfect'] and not perfect:
            refused.append(name)
            continue
        groups = [cc.find_group(sim, group) for group in contact['groups']]
        if None in groups:
            raise RuntimeError('SIM에 이 접촉의 요소 그룹이 없습니다. ' + name)
        old, made = couplings(sim, name), None
        if contact['value'] is None:
            delete(session, old, name)
            continue
        if not contact['perfect'] or sure:
            delete(session, old, name)
            old = []
        # The coupling itself shows which name this NX takes, so nothing is made only for a test. Until then the old coupling stays.
        while made is None:
            notes = set()
            kind = dict(config, bc_type_descriptor=perfect[0]) if contact['perfect'] else config
            try:
                made = cc.create_coupling(sim, sim.Simulation, name, groups[0], groups[1], contact['value'], kind, Log(), notes, contact['text'])
            except RuntimeError as error:
                # Without a builder nothing was made: NX does not know the name.
                if not contact['perfect'] or sure or any(note.startswith('BC builder: ') for note in notes):
                    raise RuntimeError(' '.join(str(error).split()))  # The window shows one line.
                answer = str(error)
                perfect.pop(0)
                if not perfect:
                    break
        if made is None:
            refused.append(name)
            continue
        if contact['perfect'] and not sure:
            sure = True
            with io.open(os.path.join(WORK, 'contact.perfect'), 'w', encoding='utf-8') as file:
                file.write(perfect[0])
        delete(session, old, name)
        # The function only notes it when NX does not take the value.
        if not contact['perfect'] and not any(note.startswith('값 설정: ') for note in notes):
            raise RuntimeError('NX에 W/K 값을 넣지 못했습니다. %s (%s)' % (name, ', '.join(sorted(notes))))
        if not rename(sim.Simulation, made, name):
            raise RuntimeError('NX가 커플링 이름을 바꾸지 않습니다. %s 대신 %s' % (name, made.Name))
    if refused:
        report(sim, answer)
        with io.open(os.path.join(WORK, 'contact.refused'), 'w', encoding='utf-8') as file:
            file.write('\n'.join(refused))
        if len(refused) == len(contacts):
            return
    job.stage('SIM 저장')
    save(sim)


job.run(main)
