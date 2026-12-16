# -*- coding: utf-8 -*-
"""Run the pinned NX ASSY journal with Longeron-only cleanup and selection rules."""
import hashlib
import importlib.util
import json
import os


class CatalogRunner:
    """Reuse the native copy/child traversal and 3D capture, skip feature analysis."""
    def __init__(self, session, part, model, job, report):
        if not job['preview'] or job['promote']:
            raise ValueError('부품 목록 작성 중에는 편집할 수 없습니다.')
        self.count = {'HOLE': 0, 'BLEND': 0}

    def process(self, preview):
        if not preview:
            raise ValueError('부품 목록은 미리보기 전용입니다.')
        return 'preview', '입력 형상 미리보기'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rail_runner(journal, recovery):
    """Apply connected blend retries and keep the original planes of filled recesses."""
    class RailRunner(recovery.install(journal)):
        def snapshot(self, stage='후보 검사', allow_stop=True):
            snap = super().snapshot(stage, allow_stop)
            levels = [c for c in snap.candidates if c.kind == 'LEVEL' and c.eligible]
            if not levels:
                return snap
            table = {face.tag: face for face in snap.rows}
            for c in levels:
                # Removing a smaller but higher pad can destroy the outer datum.
                # Only add material. Let the rail solver use the higher plane instead.
                if c.profile != 'STEPDOWN' or c.volume_delta <= 0:
                    c.eligible, c.reason = False, '돌출부 유지 · 후속 플랜지 높이 판정'
                elif any(recovery.locked(journal, snap.refs[t]) for t in (*c.tags, *getattr(c, 'rail_support', (c.base,)))):
                    c.eligible, c.reason = False, '단차 또는 기준면에 보호 지정'
                else:
                    # Copy numbers before NX invalidates the original faces.
                    c.rail_planes = [(t, table[t].point, table[t].direction)
                                     for t in c.tags if table[t].kind == journal.PLANE]
            return snap

        def record(self, c, status, message=''):
            super().record(c, status, message)
            if c.kind != 'LEVEL' or status != '처리':
                return
            # NX has checked Heal, volume delta, reference plane and cap removal.
            # Never store failed candidates or planes from a rolled-back edit.
            def xyz(v):
                return ' '.join(format(float(n), '.17g') for n in v)
            with open(self.report.path + '.levels', 'a', encoding='ascii') as stream:
                for tag, point, normal in c.rail_planes:
                    stream.write('%d|%d|%s|%s\n' %
                                 (self.count['LEVEL'], tag, xyz(point), xyz(normal)))
    return RailRunner


def main(journal=None):
    path = os.environ['NX_IDEALIZE_JOB']
    with open(path, 'rb') as stream:
        raw = stream.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != os.environ.get('LONG_SELECTION_SHA256'):
        raise ValueError('부품 선택 정보가 변경되었습니다.')
    request = json.loads(raw.decode('utf-8-sig'))
    mode = request.get('selection')
    catalog = mode == 'catalog'
    sources = request.get('inputs', [request['input']])
    if (mode is None and ('inputs' in request or request.get('pool_role') or request['workers'] != 1)):
        raise ValueError('단일 작업 설정이 올바르지 않습니다.')
    if mode is not None and (mode not in ('catalog', 'checked') or not isinstance(sources, list) or not sources
            or request['input'] != sources[0] or request['workers'] != 1 or request['exclude_text']
            or request['preview'] is not catalog or request.get('pool_role')
            or (catalog and (request['promote'] or sources != [request['assembly']]))):
        raise ValueError('부품 목록 또는 이상화 설정이 올바르지 않습니다.')

    if journal is None:
        source = os.path.join(os.path.dirname(path), 'NX_Assy_37.py')
        journal = _load(source, 'longeron_assy37')

    allowed = {os.path.normcase(os.path.abspath(s)) for s in sources}
    original_node = journal.process_node
    original_queue = journal.queue_children
    original_runner = journal.Runner

    def scoped_node(job, report, state, *api):
        if job['preview'] is not catalog or job['inputs'] != sources:
            raise ValueError('작업 중 선택한 부품이 변경되었습니다.')
        if not catalog:
            if os.path.normcase(job['input']) not in allowed:
                raise ValueError('선택하지 않은 부품입니다. ' + job['input'])
            if state['batch'] is None:
                # A single explicit input also needs a summary row and a saved
                # unchanged part. Multi-input jobs already have a PartBatch.
                original_queue(job, report, state, [])
        return original_node(job, report, state, *api)

    try:
        if mode:
            journal.process_node = scoped_node
        if catalog:
            journal.Runner = CatalogRunner
        else:
            recovery = _load(os.path.join(os.path.dirname(path), 'BlendRecovery.py'),
                             'longeron_blend_recovery')
            journal.Runner = rail_runner(journal, recovery)
        if mode == 'checked':
            # NX can read references needed for a selected subassembly, but
            # only the explicit source list may schedule actual CAD edits.
            journal.queue_children = lambda job, report, state, children: None
        if catalog:
            journal.main()
        else:
            policy = _load(os.path.join(os.path.dirname(path), 'StepPolicy.py'),
                           'longeron_step_policy')
            with policy.installed(journal, request):
                journal.main()
    finally:
        journal.Runner = original_runner
        journal.queue_children = original_queue
        journal.process_node = original_node
    with open(path + '.selection', 'x', encoding='ascii') as stream:
        stream.write(digest)


if __name__ == '__main__':
    main()
