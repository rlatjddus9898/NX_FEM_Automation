# -*- coding: utf-8 -*-
"""Longeron's two scoped entry points into the unchanged NX ASSY 3.7 journal."""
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


def main(journal=None):
    path = os.environ['NX_IDEALIZE_JOB']
    with open(path, 'rb') as stream:
        raw = stream.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != os.environ.get('LONG_SELECTION_SHA256'):
        raise ValueError('부품 선택 정보가 변경되었습니다.')
    request = json.loads(raw.decode('utf-8-sig'))
    mode = request['selection']
    catalog = mode == 'catalog'
    sources = request['inputs']
    if (mode not in ('catalog', 'checked') or not isinstance(sources, list) or not sources
            or request['input'] != sources[0] or request['workers'] != 1 or request['exclude_text']
            or request['preview'] is not catalog or request.get('pool_role')
            or (catalog and (request['promote'] or sources != [request['assembly']]))):
        raise ValueError('부품 목록 또는 이상화 설정이 올바르지 않습니다.')

    if journal is None:
        source = os.path.join(os.path.dirname(path), 'NX_Assy_37.py')
        spec = importlib.util.spec_from_file_location('longeron_assy37', source)
        journal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(journal)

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
        journal.process_node = scoped_node
        if catalog:
            journal.Runner = CatalogRunner
        else:
            # NX can read references needed for a selected subassembly, but
            # only the explicit source list may schedule actual CAD edits.
            journal.queue_children = lambda job, report, state, children: None
        journal.main()
    finally:
        journal.Runner = original_runner
        journal.queue_children = original_queue
        journal.process_node = original_node
    with open(path + '.selection', 'x', encoding='ascii') as stream:
        stream.write(digest)


if __name__ == '__main__':
    main()
