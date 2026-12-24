# -*- coding: utf-8 -*-
"""Runs the unmodified NX_Assy_37.py with name patterns in exclude_text, and leaves out parts that the user skips.

V#### means V and exactly four digits, so V4501-125 is skipped and V45012 is not. The letters may not continue a word,
and "V 2004", "V-2004" and "V_2004" count too. A pattern with M counts only at the start of a name (M4104), because M
and digits elsewhere are often a size. [con] is a word of its
own: CON1 and J_CON_2, but not CONVERTER. =NAME is the whole name of one part, with ? for a comma. The assembly itself is
never skipped for its name.

Holes that another part goes through (cad.holes, see PassingHoles.py) are not filled.

The program adds a line to skip.txt for every part that the user skips during the run. A part that waits is excluded.
The part in work ends like after a stop, without a result, but the batch goes on.
"""
import importlib.util
import io
import json
import os
import re
import sys

WORK = __WORK__
spec = importlib.util.spec_from_file_location('NX_Assy_37', os.path.join(WORK, 'NX_Assy_37.py'))
journal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(journal)
plain = journal.excluded_name
with io.open(os.path.join(WORK, 'job.json'), encoding='utf-8-sig') as file:
    TOP = os.path.basename(json.load(file)['input']).casefold()


def pattern(word):
    """The expression for a word such as V#### or [con], or None for a plain text."""
    if re.match(r'\[[^\[\]]+\]$', word):
        # Only as a word of its own: CON1 and J_CON_2, but not CONVERTER. Korean letters next to it do not count.
        return '(?<![a-z])' + re.escape(word[1:-1]) + '(?![a-z])'
    found = re.match(r'([^\W\d_]+)[ _-]?(#+)$', word)
    if not found:
        return None
    letters, digits = found.groups()
    start = '^' if letters == 'm' else r'(?<![^\W\d_])'
    return start + letters + r'[ _-]?[0-9]{%d}(?![0-9])' % len(digits)


def leaf_of(value):
    return str(value or '').replace('\\', '/').rsplit('/', 1)[-1].casefold()


SKIP, SKIPPED = os.path.join(WORK, 'skip.txt'), '실행 중에 건너뜀'
known = [0, frozenset()]


def skipped(leaf):
    """Whether the user has skipped this file."""
    try:
        size = os.path.getsize(SKIP)
        if size != known[0]:
            with io.open(SKIP, encoding='utf-8') as file:
                # The program may be writing the last line.
                known[:] = size, frozenset(t.strip().casefold() for t in file if t.endswith('\n'))
    except OSError:
        pass  # Not there yet, or in use for a moment.
    return leaf != TOP and (leaf in known[1] or leaf + '.prt' in known[1])


def excluded_name(value, words):
    leaf = leaf_of(value)
    if leaf == TOP:
        return ''
    if skipped(leaf):
        return SKIPPED
    for word in words:
        if word.startswith('='):
            if word[1:].replace('?', ',') in (leaf, os.path.splitext(leaf)[0]):
                return word
            continue
        expression = pattern(word)
        if re.search(expression, leaf) if expression else plain(leaf, (word,)):
            return word
    return ''


class PartSkipped(journal.StopRequested):
    """The journal lets this one pass everywhere and cleans up as after a stop."""


def update(self, stage, *rest, **options):
    if options.get('check', True) and getattr(self, 'batch', None) is not None and skipped(leaf_of(self.source)):
        raise PartSkipped(SKIPPED)
    return plain_update(self, stage, *rest, **options)


def passed_holes():
    try:
        with io.open(os.path.join(WORK, 'cad.holes'), encoding='utf-8') as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


# The holes to keep in the part in work, and how many of them the journal would have filled.
here, spared = [], [0]


def plan(rows, *rest, **options):
    found = plain_plan(rows, *rest, **options)
    if not here:
        return found
    sys.path[:0] = [] if os.path.join(WORK, 'cad') in sys.path else [os.path.join(WORK, 'cad')]
    from PassingHoles import same_hole
    faces, count = {f.tag: f for f in rows}, 0
    for c in found:
        if c.kind == 'HOLE' and c.eligible:
            by = next((hole[4] for hole in here for tag in c.tags if same_hole(hole, faces[tag])), None)
            if by is not None:
                c.eligible, c.reason = False, '다른 부품이 지나가는 홀 · ' + by
                count += 1
    spared[0] = max(spared[0], count)
    return found


def process_node(job, report, *rest):
    here[:], spared[0] = passed_holes().get(leaf_of(job['input']), []), 0
    try:
        status, message, *more = plain_process(job, report, *rest)
        if spared[0]:
            message += ' · 부품이 지나가서 남긴 홀 %d개' % spared[0]
        return (status, message) + tuple(more)
    except PartSkipped:
        # Nothing of this part was saved.
        report.item['after'] = None
        for change in report.item['changes']:
            change['result'] = 'cancelled'
        report.row('제외', SKIPPED)
        return 'excluded', SKIPPED, '', 0, 0


journal.excluded_name = excluded_name
plain_update, journal.RunMonitor.update = journal.RunMonitor.update, update
plain_plan, journal.plan = journal.plan, plan
plain_process, journal.process_node = journal.process_node, process_node
if __name__ == '__main__':
    journal.main()
