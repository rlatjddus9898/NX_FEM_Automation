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

With more than one worker the journal runs its own pool: this NX and up to seven more, which run this file as well. A part
that another NX could not do, for lack of a license or memory, is done again by this one, as if there were no pool. The
program may have started those NX before the pool needs them. The largest parts go first, so that none is left alone at the end.
"""
import collections
import glob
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
NAME = os.environ.get('ASSY_NX', 'idealize')  # Of this NX, see EarlyStart.py.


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


working = [False]  # Whether process_node has a part in work. Outside it the journal would take a skipped part for a stop of the whole batch.


def checks(done=None, total=0, unit='', force=False, check=True):
    return check and working[0]


def update(self, stage, *rest, **options):
    if checks(*rest, **options) and getattr(self, 'batch', None) is not None and skipped(leaf_of(self.source)):
        raise PartSkipped(SKIPPED)
    return plain_update(self, stage, *rest, **options)


def pool_update(self, stage, *rest, **options):
    if checks(*rest, **options) and skipped(leaf_of(self.source)):
        raise PartSkipped(SKIPPED)
    return plain_pool_update(self, stage, *rest, **options)


# ---- The pool of the journal ----
def note(name, text):
    """For the program, which reads it at any time."""
    path = os.path.join(WORK, name)
    try:
        with io.open(path + '.new', 'w', encoding='utf-8') as file:
            file.write(text)
        os.replace(path + '.new', path)
    except OSError:
        pass  # Only for the screen.


def pool_init(self, job, *rest):
    plain_init(self, dict(job, journal=os.path.join(WORK, 'Idealize.py')), *rest)
    # again: parts for this NX. tried: which NX could not do them. listed: their components are known from the first try.
    # trouble: why an NX did not do its part.
    self.again, self.tried, self.listed, self.good, self.shown, self.trouble = collections.deque(), {}, set(), set(), None, {}
    # begun: the parts that an NX has taken. launched: how many NX this one started itself.
    self.begun, self.launched, self.ranks = set(), 0, {}


class Early:
    """An NX that the program has started. It tells when that NX has ended."""

    def __init__(self, name, task):
        self.name = name
        with io.open(os.path.join(WORK, name + '.pid')) as file:
            self.pid = int(file.read())
        note(name + '.go', task)

    def poll(self):
        return 0 if os.path.exists(os.path.join(WORK, self.name + '.ended')) else None


def start(self, slot):
    name = 'slot_%d' % slot.slot
    if os.path.exists(os.path.join(WORK, name + '.pid')) and not os.path.exists(os.path.join(WORK, name + '.ended')):
        task = slot.prefix + '.json'
        journal._pool_write(task, dict(pool_role='worker', pool_dir=self.root, pool_slot=slot.slot))
        slot.proc, slot.log = Early(name, task), os.path.join(WORK, name + '.log')
        self.log.row('병렬 실행', '%s · PID %d · 미리 켜 둔 NX' % (name, slot.proc.pid))
        return
    self.launched += 1
    plain_start(self, slot)


def wanted_parts():
    """The parts that get a FEM, as CadView.py found them."""
    try:
        with io.open(os.path.join(WORK, 'cad.sizes'), encoding='utf-8') as file:
            return frozenset(text.split('\t')[0].strip().casefold() for text in file if text.strip())
    except OSError:
        return frozenset()


def largest_first(self):
    """Assemblies without a solid of their own come before all parts, because more parts are below them."""
    pending = self.batch.pending
    for path in pending:
        if path not in self.ranks:
            try:
                self.ranks[path] = leaf_of(path) in WANTED, -os.path.getsize(path)
            except OSError:
                self.ranks[path] = True, 0
    ordered = sorted(pending, key=self.ranks.get)
    pending.clear()
    pending.extend(ordered)


def reports_of(folder, source):
    """The CSV that a lost NX has begun for this part."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(folder), glob.escape(os.path.splitext(os.path.basename(source))[0]) + '_idealized*.csv')):
        with io.open(path, encoding='utf-8-sig') as file:
            if source in file.read(4096):
                found.append(path)
    return found


def clear(folder, source, report):
    """Whether the part can be done again under the same names."""
    try:
        for path in [report] if report else reports_of(folder, source):
            stem = re.sub(r'_idealized((?:_\d+)?)\.csv$', r'\1_i.prt', path)
            if os.path.lexists(stem):
                return False
            os.remove(path)
        return True
    except OSError:
        return False


def last_line(path):
    try:
        with io.open(path, encoding='utf-8', errors='replace') as file:
            return ([t.strip() for t in file if t.strip()] or [''])[-1][:200]
    except OSError:
        return ''


def record(self, slot, result):
    source, listed = slot.task['source'], slot.children
    if result['status'] != 'error':
        self.good.add(slot.slot)
        return plain_record(self, slot, result)
    if slot.slot == 1 and source in self.tried:
        # The part fails in every NX.
        self.trouble.pop(self.tried[source], None)
    if slot.slot == 1 or source in self.tried or self.mon.requested(True) or not clear(self.batch.directory, source, result.get('report')):
        return plain_record(self, slot, result)
    self.trouble[slot.slot] = 'NX #%d · %s' % (slot.slot, ' '.join(result['message'].split())[:200])
    self.log.row('병렬 경고', 'NX #%d에서 처리하지 못해 NX #1에서 다시 함 · %s · %s' % (slot.slot, source, result['message']))
    self.batch.finish_part = lambda *args: None
    try:
        plain_record(self, slot, result)
    finally:
        del self.batch.finish_part
    self.tried[source] = slot.slot
    if listed:
        self.listed.add(source)
    self.again.append(source)
    if slot.slot not in self.good:
        # Without a license it would fail with every other part, too.
        slot.dead = slot.given_up = True


def assign(self, slot, source):
    self.begun.add(leaf_of(source))
    plain_assign(self, slot, source)
    slot.children = source in self.listed


def step(self):
    first = self.slots[0]
    if self.again and self.mon.requested(True):
        while self.again:
            self.batch.finish_part(self.again.popleft(), 'pending', '중지 시점에 대기 중이던 부품')
    if self.again and first.ready and not first.dead and not first.task:
        self._assign(first, self.again.popleft())
    largest_first(self)
    more = plain_step(self)
    names = [os.path.basename(s.task['source']) for s in self.slots if s.task]
    # The program starts the NX for the FEMs once no part waits any more.
    waiting = sum(name not in self.begun and not skipped(name) for name in WANTED) + len(self.again) if WANTED else -1
    if (names, waiting) != self.shown:
        self.shown = names, waiting
        note('pool.active', '\n'.join(names))
        note('pool.waiting', '%d' % waiting)
    return more or bool(self.again)


def pool_run(self):
    plain_run(self)
    lost = [s for s in self.slots if s.dead and (s.slot in self.trouble or not getattr(s, 'given_up', False))]
    reason = ([self.trouble.get(s.slot) or s.log and last_line(s.log) for s in lost] + [''])[0]
    note('pool.txt', '%d\t%d\t%d\t%s' % (self.peak, self.launched, len(lost), reason.replace('\t', ' ')))


def passed_holes():
    try:
        with io.open(os.path.join(WORK, 'cad.holes'), encoding='utf-8') as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


# What reaches into the part in work, how many of its holes the journal would have filled, and all its holes for holes.txt.
here, spared, told = [], [0], {}


def plan(rows, *rest, **options):
    found = plain_plan(rows, *rest, **options)
    holes = [c for c in found if c.kind == 'HOLE']
    if not holes:
        return found
    sys.path[:0] = [] if os.path.join(WORK, 'cad') in sys.path else [os.path.join(WORK, 'cad')]
    from PassingHoles import SMALLEST, part_in
    count = 0
    for c in holes:
        inside, ignored = part_in(c.bounds, c.size, here) if c.eligible else (None, None)
        if inside:
            c.eligible, c.reason = False, '다른 부품이 지나가는 홀 · ' + inside
            count += 1
        text = '남김, ' + c.reason if not c.eligible else '메움, ' + ('제외한 부품만 지나감 · ' + ignored if ignored else
               '%g mm보다 작음' % SMALLEST if c.size < SMALLEST else '지나가는 부품 없음')
        told.setdefault(tuple(round(v, 1) for v in c.center), '  (%s) 폭 %.4g: %s' % (', '.join('%.4g' % v for v in c.center), c.size, text))
    spared[0] = max(spared[0], count)
    return found


def tell_holes(leaf):
    if told:
        # One file per NX. The program puts them together.
        with io.open(os.path.join(WORK, 'holes.%d.part' % os.getpid()), 'a', encoding='utf-8') as file:
            file.write('%s, 들어와 있는 부품 %s\n%s\n' % (leaf, ', '.join(sorted(set(row[2] for row in here))) or '없음', '\n'.join(told.values())))
    told.clear()


def process_node(job, report, *rest):
    here[:], spared[0] = passed_holes().get(leaf_of(job['input']), []), 0
    told.clear()
    working[0] = True
    try:
        if skipped(leaf_of(job['input'])):
            raise PartSkipped(SKIPPED)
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
    finally:
        working[0] = False
        tell_holes(leaf_of(job['input']))


journal.excluded_name = excluded_name
plain_update, journal.RunMonitor.update = journal.RunMonitor.update, update
plain_pool_update, journal._PoolMonitor.update = journal._PoolMonitor.update, pool_update
pool = journal._PoolDispatch
plain_init, pool.__init__ = pool.__init__, pool_init
plain_record, pool._record = pool._record, record
plain_assign, pool._assign = pool._assign, assign
plain_step, pool._step = pool._step, step
plain_start, pool._start = pool._start, start
plain_run, pool.run = pool.run, pool_run
journal._POOL_START_SECONDS = 300.  # Eight NX at a time take longer to start than one.
plain_plan, journal.plan = journal.plan, plan
plain_process, journal.process_node = journal.process_node, process_node
WANTED = frozenset()


def main():
    global WANTED
    sys.path.insert(0, WORK)
    from EarlyStart import wait
    task = wait(WORK, NAME)
    if task is None:
        return
    if task:
        # One of the pool. The first NX has written its job file.
        os.environ['NX_IDEALIZE_JOB'] = task
    WANTED = wanted_parts()
    journal.main()


if __name__ == '__main__':
    main()
