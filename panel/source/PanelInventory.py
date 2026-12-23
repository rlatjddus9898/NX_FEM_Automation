# -*- coding: utf-8 -*-
"""Retain the complete assembly ledger. Edit only allowed PRT prototypes.

The stock batch queue never schedules excluded files. Descendants of an
excluded assembly must be visible without accidentally becoming edit targets.
"""
import shutil
_assy_part_batch = PartBatch
_panel_load_job = load_job
_panel_process_node = process_node
_assy_excluded_name = excluded_name

# Keep the same filename boundaries and structural exceptions as PartTree37.
# A hardware token is mandatory even when the optional exclusion field is
# blank. The older default list was missing BOLT/M2 and matched inside names.
_panel_hardware = re.compile(
    r'(?<![^\W_])(?:(?:WASHER|BOLT|INSERT|SCREW|NUT|SHCS|HSCS|HARDWARE|'
    r'(?:평|스프링)?와[셔샤]|(?:육각)?볼트|인서트|나사|너트)(?:\d+|[A-Z])?|'
    r'M[1-9]\d?(?:[.,]\d+)?(?:\s*[X×*]\s*\d+(?:[.,]\d+)?L?)*)(?![^\W_]|[.,]\d)', re.I)
_panel_structure = re.compile(
    r'PANEL|PLATE|BRACK(?:ET|TE)|(?<![A-Z])BKT|FRAME|SUPPORT|LONGERON|STIFFENER|REINFORC|'
    r'HOLDER|HOLE|HEAT[ _-]*PIPE|패널|판넬|브래킷|브라켓|보강|지지대|구멍|홀', re.I)
_panel_default_words = exclusion_list(DEFAULT_EXCLUDE)


def excluded_name(value, words):
    leaf = str(value or '').replace('\\', '/').rsplit('/', 1)[-1]
    hardware = _panel_hardware.search(leaf)
    if hardware and not _panel_structure.search(leaf):
        return hardware.group(0)
    # Preserve custom substring rules even when simply appended to defaults.
    if words[:len(_panel_default_words)] == _panel_default_words:
        words = words[len(_panel_default_words):]
    return _assy_excluded_name(leaf, words)


def _child_names(rows):
    return {_bare_file(name) for item in rows
            for name in (item.get('file'), item.get('display')) if name}


def _hardware_reference(name):
    return (excluded_name(name, []) and
            not re.search(r'(?:^|[^A-Z])(WAVE|LINK|MASTER)(?![A-Z])', name, re.I))


def _occurrence_names(part, wanted, report):
    """Match load diagnostics to actual placements, without opening prototypes.

    NX may report a missing grandchild while displaying the newly created
    Idealized Part. Its direct component is the mandatory Master, so a
    direct-child check alone is insufficient at this point.
    """
    names = set()
    pending = [_read(_read(part, 'ComponentAssembly'), 'RootComponent')]
    seen = set()
    while pending and wanted - names:
        component = pending.pop()
        if component is None:
            continue
        tag = _read(component, 'Tag', id(component))
        if tag in seen:
            continue
        seen.add(tag)
        pulse(report, '하위 참조 이름 확인', len(seen))
        try:
            children = list(component.GetChildren())
        except StopRequested:
            raise
        except Exception:
            # An unreadable branch is not evidence of an optional dependency.
            continue
        for child in children:
            for raw in (_read(child, 'DisplayName'), _read(_read(child, 'Prototype'), 'FullPath')):
                if raw:
                    names.add(_bare_file(raw))
            pending.append(child)
    return names


def _required_load_rows(rows, phase, report, part):
    """Only file-search misses for known descendants or hardware may pass.

    Check the master, work part and result explicitly. Missing unrecognised
    external dependencies, damaged files and all other NX errors remain fatal.
    Neither the PartLoadStatus object nor component proxies are retained.
    """
    if not rows:
        return rows
    required = {_bare_file(path) for path in
                ((_read(report, 'item') or {}).get('source'), _read(report, 'target'),
                 _read(part, 'FullPath')) if path}
    aliases = set(_read(report, '_panel_children', ()))
    wanted = {_bare_file(name) for name, code, desc in rows if is_missing(code, desc)}
    unknown = {name for name in wanted - required - aliases
               if name and not _hardware_reference(name)}
    if unknown:
        aliases.update(_occurrence_names(part, unknown, report))
    keep = []
    for row in rows:
        name = _bare_file(row[0])
        if (name and name not in required and str(row[1]) in ('641044', '0', 'None')
                and is_missing(row[1], row[2]) and (name in aliases or _hardware_reference(name))):
            report.row('하위 참조 생략', phase + ' · ' + describe_load(row))
        else:
            keep.append(row)
    return keep


def inspect_tree(scan, rows, phase, report):
    # The original journal calls this both before Promote and on re-open.
    # Keep only text for SetDisplay, which does not receive the scan object.
    children = scan['children']
    report._panel_children = _child_names(children)
    scan['blocked'] = ''
    if rows:
        session = NXOpen.Session.GetSession()
        rows = _required_load_rows(rows, phase, report, session.Parts.Work)
    if not children:
        verify_rows(rows, phase, report)
        return
    try:
        verify_rows(rows, phase, report)
    except RuntimeError as exc:
        scan['blocked'] = one_line(exc)
    report.row('조립 구조', '직속 부품 %d개 · 개별 PRT로 확인' % len(children))


def _show_part(session, part, report):
    # SetDisplay can report unloaded hardware again after OpenBaseDisplay
    # succeeded. Do not weaken verify_rows for standalone saved-result checks.
    if _read(_read(session.Parts, 'Work'), 'Tag') != part.Tag:
        value = session.Parts.SetDisplay(part, False, False)
        if isinstance(value, (tuple, list)) and len(value) > 1 and value[-1] is not None:
            phase = 'Idealized Part 표시'
            rows = load_rows(value[-1], report)
            verify_rows(_required_load_rows(rows, phase, report, part), phase, report)
    active = ensure_copy(session, part.FullPath)
    if active.Tag != part.Tag:
        raise RuntimeError('NX 작업 파트 태그가 다릅니다. 원본 편집을 중단합니다.')
    return active


def load_job(job):
    parsed = _panel_load_job(job)
    names = job.get('selected_parts')
    mode = job.get('panel_scope')
    ledger = job.get('inventory_file')
    if mode in ('panels','selection') and not parsed['preview']:
        if len(parsed['inputs'])!=1 or parsed['workers']!=1:
            raise ValueError('원본과 선택 범위를 확인하세요.')
        if ledger:
            with io.open(ledger, encoding='utf-8-sig', newline='') as stream:
                rows = list(csv.reader(stream))[1:]
            if not rows or any(len(r)!=17 for r in rows):
                raise ValueError('하위 부품 목록 형식 오류 · F5로 갱신하세요.')
            roots = [r for r in rows if r[0]=='1']
            if len(roots)!=1 or PartBatch._key(roots[0][8])!=PartBatch._key(parsed['input']):
                raise ValueError('입력과 하위 부품 목록이 다릅니다. F5로 갱신하세요.')
            parsed['_panel_cache'] = rows
            parsed['_pose_ledger'] = os.path.join(os.path.dirname(ledger), 'assembly-display.tsv')
            # A root with no local solid represents the assembly. A solid
            # selected on its own continues to affect that prototype only.
            if mode=='selection' and names is None and roots[0][9]=='하위 부품만 처리':
                mode='panels'
            parsed['_panel_all'] = mode=='panels'
            known = {os.path.normcase(os.path.abspath(r[8])):r[8] for r in rows
                     if r[8] and not r[10] and r[9] not in ('제외','참조 미해결','순환 참조','하위 파일 없음 · 건너뜀')}
            if mode=='panels':
                words=exclusion_list(parsed['exclude_text'])
                choices=[s for s in known.values() if not excluded_name(s,words) and os.path.isfile(s)]
                if not choices:
                    raise ValueError('처리할 원본 PRT가 없습니다. 파일 경로와 제외어를 확인하세요.')
                parsed['_panel_selection']={PartBatch._key(s):s for s in choices}
                return parsed
            if names is not None and (not isinstance(names,list) or any(not isinstance(p,str) or
                    os.path.normcase(os.path.abspath(p)) not in known for p in names)):
                raise ValueError('현재 조립 트리에 없는 부품입니다. F5로 갱신하세요.')
        elif names is not None:
            raise ValueError('하위 목록이 없습니다. F5로 갱신하세요.')
        if mode=='selection' and names is None and ledger:
            parsed['_panel_selection']={PartBatch._key(parsed['input']):parsed['input']}
            return parsed
    if names is None:
        return parsed
    # Empty or malformed scope must never fall through to a full assembly.
    if (not isinstance(names, list) or not names or parsed['preview'] or
            len(parsed['inputs']) != 1 or parsed['workers'] != 1):
        raise ValueError('선택 이상화 대상과 실행 설정을 확인하세요.')
    words = exclusion_list(parsed['exclude_text'])
    if excluded_name(parsed['input'], words):
        raise ValueError('상위 입력이 제외 대상입니다. ' + parsed['input'])
    root = PartBatch._key(parsed['input'])
    selected = {}
    for path in names:
        if (not isinstance(path, str) or not os.path.isabs(path) or
                not path.lower().endswith('.prt') or not os.path.isfile(path)):
            raise ValueError('선택한 하위 PRT의 절대 경로를 확인하세요. ' + str(path))
        if excluded_name(path, words):
            raise ValueError('선택한 하위 PRT가 제외 대상입니다. ' + path)
        key = PartBatch._key(path)
        if key == root:
            raise ValueError('하위 PRT 선택 목록에 상위 입력이 포함되어 있습니다.')
        selected[key] = path
    parsed['_panel_selection'] = selected
    return parsed


def process_node(job, report, state, session, uf, model):
    selected = job.get('_panel_selection')
    source = job['input']
    cached=job.get('_panel_cache')
    if cached and state['batch'] is None:
        batch=state['batch']=PartBatch(job,report)
        report.target=os.path.join(batch.directory,os.path.basename(report.target))
        batch.use_inventory(cached)
    # With no inventory, allow the stock traversal to queue native children.
    if selected is None or PartBatch._key(source) in selected:
        return _panel_process_node(job, report, state, session, uf, model)
    if cached:
        return 'container', '트리 유지 · 미선택', '', 0, 0
    # Only the stock queue can authorize a prototype encountered under this
    # root. Never submit requested paths as independent jobs. Unselected
    # nodes do not enter copy, Promote, Heal, or save, even with local solids.
    pulse(report, '미선택 부품 목록 확인', force=True)
    children = inventory_children(source, report, original=True)
    queue_children(job, report, state, children)
    message = '미선택 · 원본 및 하위 목록만 조회'
    report.row('미선택', message)
    return 'container', message, '', 0, 0


def _join_child_instances(api, children, rows, found, report):
    """Match one managed occurrence to at most one direct UF instance."""
    # A prototype may occur many times. The occurrence tag and instance
    # tag are different NX identities. Resolve all exact pairs first so a
    # fallback match cannot claim a later occurrence's instance.
    # Preserve the complete direct-instance order when GetChildren only
    # returns a subset. Keep managed labels and suppression on matched rows.
    ordered = collections.OrderedDict(found)
    pending = []
    def accept(row, key):
        item = found.pop(key)
        ordered[key] = row
        if not row['file'] and item['file']:
            row['file'] = item['file']
            row['error'] = ''
        if not row['instance']:
            row['instance'] = item['instance']

    for child, row in zip(children, rows):
        try:
            key = api.AskInstOfPartOcc(child.Tag)
        except Exception:
            key = None
        if key in found:
            accept(row, key)
        else:
            pending.append(row)

    def leaf(row):
        return _bare_file(row['file'] or row['display'])

    def path(row):
        return row['file'].replace('\\', '/').casefold()

    def agrees(a, b):
        if a['instance'] and b['instance'] and a['instance'] != b['instance']:
            return False
        if a['file'] and b['file']:
            if '/' in path(a) and '/' in path(b):
                return path(a) == path(b)
            return leaf(a) == leaf(b)
        return True

    # Match only one-to-one identities. An instance name on its own may be
    # reused in unrelated subassemblies or with different prototype files.
    for identity in (lambda r: (leaf(r), r['instance']) if leaf(r) and r['instance'] else '',
                     lambda r: r['instance'], path, leaf):
        buckets = collections.defaultdict(list)
        for key, item in found.items():
            buckets[identity(item)].append(key)
        counts = collections.Counter(identity(row) for row in pending)
        keep = []
        for row in pending:
            token = identity(row)
            keys = buckets.get(token, ())
            if token and counts[token] == len(keys) == 1 and agrees(row, found[keys[0]]):
                accept(row, keys[0])
            else:
                keep.append(row)
        pending = keep

    # Repeated occurrences without a usable instance name cannot be paired
    # individually. Preserve multiplicity only for indistinguishable copies.
    copies = collections.defaultdict(list)
    for key, item in found.items():
        copies[(path(item), item['instance'], item['suppressed'])].append(key)
    unresolved = []
    for row in pending:
        group = copies.get((path(row), row['instance'], row['suppressed']))
        if row['file'] and group:
            accept(row, group.pop())
        else:
            unresolved.append(row)
    if unresolved:
        # A fully anonymous managed remainder can be replaced as a set. A
        # conflicting identity must not silently schedule a second edit.
        if (len(found) < len(unresolved) or not all(item['file'] for item in found.values())
                or any(leaf(row) or row['instance'] for row in unresolved)):
            report.row('조립 구조 진단', '인스턴스 대응 불명확 · 미대응 GetChildren %d개 / UF %d개' %
                       (len(unresolved), len(found)))
            return rows
    if found:
        report.row('조립 목록 보완', 'UF에서 직속 인스턴스 %d개 추가' % len(found))
        return list(ordered.values())
    return rows


def _display_pose(child):
    # Direct occurrence coordinates belong to this work part. Do not
    # retain a component handle, open its prototype or change load options.
    try:
        origin, axes = child.GetPosition()
        values = [origin.X, origin.Y, origin.Z]
        values.extend(getattr(axes, x+y) for x in 'XYZ' for y in 'xyz')
        return '\t'.join(format(float(v), '.17g') for v in values)
    except Exception:
        return ''


def _query_panel_children(uf, work, report):
    # Named GetChildren results can still be partial. Cross-check the count
    # even when every returned component has a valid prototype filename.
    failed = ''
    try:
        managed = direct_components(work)
    except StopRequested:
        raise
    except Exception as exc:
        failed = 'GetChildren · ' + one_line(exc)
        report.row('조립 구조 진단', failed)
        managed = []
    root = _read(_read(work, 'ComponentAssembly'), 'RootComponent')
    root_tag = _read(root, 'Tag')
    occurrences = set()
    # Compare lexical absolute paths only. A scan can run on a temporary
    # NXID copy. Never strip suffixes or probe unloaded network references.
    current = _read(work, 'FullPath', '')
    def key(path):
        return os.path.normcase(os.path.normpath(path))
    own = {key(current)} if current else set()
    if current and _assy_part_batch._scratch.fullmatch(os.path.basename(current)):
        source = (_read(report, 'item') or {}).get('source')
        if source:
            own.add(key(source))

    def self_reference(row):
        path = row.get('file') or ''
        if path and os.path.isabs(path) and key(path) in own:
            report.row('조립 구조 진단', '상위 PRT 자체 참조 생략 · ' + path)
            return True
        return False

    children, rows = [], []
    for i, child in enumerate(managed):
        pulse(report, '조립품 구성 읽기', i, len(managed))
        # Compare occurrence tags, never filenames or prototype tags.
        # Two placements of a single PRT must remain two child nodes.
        tag = _read(child, 'Tag')
        parent = _read(_read(child, 'Parent'), 'Tag')
        if child is root or (tag and (tag == root_tag or tag in occurrences)):
            report.row('조립 구조 진단', '루트 또는 중복 배치 태그 생략 · ' + str(tag))
            continue
        if parent and root_tag and parent != root_tag:
            report.row('조립 구조 진단', '직속이 아닌 배치 생략 · ' + str(tag))
            continue
        if tag:
            occurrences.add(tag)
        try:
            row = describe_child(uf, child)
        except StopRequested:
            raise
        except Exception as exc:
            row = dict(file='', display=_text(_read(child, 'DisplayName')),
                       instance=_text(_read(child, 'Name')),
                       suppressed=bool(_read(child, 'IsSuppressed', False)), error=one_line(exc))
        if not self_reference(row):
            pose = _display_pose(child)
            if pose:
                row['_display_pose'] = pose
            children.append(child)
            rows.append(row)
    for attr in ('Assem', 'Assembly'):
        api = _read(uf, attr)
        cycle = _read(api, 'CycleInstOfPart')
        if not callable(cycle):
            continue
        tags, tag = collections.OrderedDict(), 0
        try:
            while True:
                pulse(report, '하위 부품 참조 조회', len(tags))
                tag = cycle(work.Tag, tag)
                if not tag:
                    break
                if tag in tags:
                    raise RuntimeError('동일한 인스턴스 태그가 반복됩니다.')
                tags[tag] = None
        except StopRequested:
            raise
        except Exception as exc:
            report.row('조립 구조 진단', attr + '.CycleInstOfPart · ' + one_line(exc))
            continue
        if not tags:
            continue
        report.row('직속 부품 조회', 'GetChildren %d개 / UF %d개' % (len(rows), len(tags)))
        if len(tags) <= len(rows) and all(row['file'] for row in rows):
            return rows
        for tag in list(tags):
            pulse(report, '하위 파일 이름 확인')
            tags[tag] = _uf_instance_row(api, tag)
            if self_reference(tags[tag]):
                del tags[tag]
        return _join_child_instances(api, children, rows, tags, report)
    if failed:
        raise RuntimeError(failed + ' · UF에서도 직속 부품을 확인할 수 없습니다.')
    if not rows and _read(_read(work, 'ComponentAssembly'), 'RootComponent') is not None:
        report.row('조립 구조 진단', '루트는 있으나 하위 인스턴스가 확인되지 않았습니다.')
    return rows


def list_child_rows(uf, work, report):
    rows = _query_panel_children(uf, work, report)
    # NX may remove unloaded occurrences from GetChildren after loading
    # this part fully. Preserve the initial, named references for the normal
    # inventory/path checks only if the new list is an exact sub-multiset.
    key = work.Tag, _read(work, 'FullPath', '')
    prior = _read(report, '_panel_initial_children')
    if not _read(work, 'IsFullyLoaded', True):
        report._panel_initial_children = key, rows
    elif prior is not None:
        report._panel_initial_children = None
        if prior[0] == key and len(rows) < len(prior[1]):
            def identity(row):
                return (row.get('file') or row.get('display'), row.get('instance'), row.get('suppressed'))
            rest = collections.defaultdict(collections.deque)
            for row in rows:
                rest[identity(row)].append(row)
            lost, merged = [], []
            for row in prior[1]:
                name = identity(row)
                if rest[name]:
                    merged.append(rest[name].popleft())
                else:
                    lost.append(row)
                    merged.append(row)
            if not any(rest.values()) and all(identity(row)[0] for row in lost):
                report.row('하위 참조 확인', '전체 로드 후 보이지 않는 초기 참조 %d개 · 경로 개별 확인' % len(lost))
                rows = merged
    return rows


def inventory_children(source, report, original=False):
    session = NXOpen.Session.GetSession()
    uf = NXOpen.UF.UFSession.GetUFSession()
    previous = _read(session.Parts, 'BaseDisplay')
    existing = _by_path(session, source)
    work = existing
    try:
        if existing is None:
            with parent_only(session, report):
                work, status = session.Parts.OpenBaseDisplay(source)
                load_rows(status, report)
            if not work or _native_path(work.FullPath) != _native_path(source):
                raise RuntimeError('하위 PRT 경로 불일치')
        rows = list_child_rows(uf, work, report)
        if original:
            try:
                if any(b.IsSolidBody for b in local_bodies(work)):
                    capture_review(work, uf, report, 'before')
            except StopRequested:
                raise
            except Exception as exc:
                report.row('원본 표시 제한', one_line(exc))
        return rows
    finally:
        if existing is None and work is not None:
            # No Promote, save, or editing in this inventory pass.
            if _native_path(work.FullPath) == _native_path(source):
                close_copy(work)
            if previous is not None and _read(previous, 'Tag'):
                _show_part(session, previous, report)


class _PanelOutputRoots(set):
    """Extend the stock indexer's directory exclusions without a second walk."""
    def __init__(self, skip):
        set.__init__(self, skip)
        self.owners = {}

    def owner(self, folder):
        # The stock batch supplies canonical absolute paths. A folder name
        # alone must not hide a user's own source directory.
        if folder not in self.owners:
            parent = os.path.dirname(folder)
            if (os.path.isfile(os.path.join(folder, '.panellab-output')) or
                    (folder.lower().endswith('_i') and os.path.isfile(os.path.join(folder, 'Panel.log')))):
                self.owners[folder] = folder
            else:
                self.owners[folder] = None if parent == folder else self.owner(parent)
        return self.owners[folder]

    def __contains__(self, folder):
        return set.__contains__(self, folder) or self.owner(folder) is not None


class PartBatch(_assy_part_batch):
    _names = dict(_assy_part_batch._names, unselected='미선택', absent='하위 파일 없음 · 건너뜀')

    def __init__(self, job, top_report):
        self.inventory = collections.deque()
        self.seen_inventory = {}
        self._display_poses = {}
        self.root_is_container = any(r[0]=='1' and r[9]=='하위 부품만 처리'
                                     for r in job.get('_panel_cache', ()))
        self._pose_ledger = job.get('_pose_ledger')
        self.selection = job.get('_panel_selection')
        self.all_panels=job.get('_panel_all',False)
        self.cached = bool(job.get('_panel_cache'))
        self.selected_outputs = set()
        _assy_part_batch.__init__(self, job, top_report)
        self._skip = _PanelOutputRoots(self._skip)
        self._input_results = {self._skip.owner(os.path.dirname(self._key(path)))
                               for path in job['inputs']}

    def use_inventory(self, rows):
        # The first scan already established occurrence IDs, order and links.
        # Queue only selected prototypes. Never open a sibling for its display.
        paths={os.path.normcase(os.path.abspath(p)) for p in self.selection.values()}
        for r in rows:
            if r[0]=='1':
                continue
            self._serial=max(self._serial,int(r[0]))
            if r[8] and not r[10] and os.path.normcase(os.path.abspath(r[8])) in paths:
                key=self._key(r[8])
                if key in self._parts:
                    raise ValueError('트리에서 원본 부품이 중복되었습니다. F5로 갱신하세요.')
                info=dict(num=int(r[0]),parent=int(r[1]),depth=int(r[2]),source=r[3],
                    child=dict(display=r[4],instance=r[5],file=r[6],suppressed=r[7]=='억제'),
                    path=r[8],notes=[])
                self._parts[key]=info
                self.pending.append(r[8])
            else:
                row=list(r)
                if row[8] and not row[10] and row[9] not in ('제외','참조 미해결','순환 참조','하위 파일 없음 · 건너뜀'):
                    if row[9]!='하위 부품만 처리':
                        row[9]='미선택'
                        row[16]=''
                row[11:16]=['']*5
                self.buffer.append(row)
        self.flush()

    def add_children(self, source, children):
        if not self.cached:
            _assy_part_batch.add_children(self,source,children)

    def _find_index(self):
        # A PRT may explicitly be opened from an earlier result. Do not
        # search all previous runs for a similarly named missing component.
        if self._skip.owner(self._key(self.reference)) is not None:
            self._index = {}
            return
        _assy_part_batch._find_index(self)

    def _resolve(self, source, value, trusted):
        path, note = _assy_part_batch._resolve(self, source, value, trusted)
        if not path:
            return path, note
        key = self._key(path)
        owner = self._skip.owner(os.path.dirname(key))
        if owner is None:
            return path, note
        # NX can supply a full path from a previous recursive load. Accept
        # generated siblings only for an explicitly opened result assembly,
        # and only if the actual reference resolves to that exact path.
        if trusted and owner in self._input_results and self._skip.owner(
                os.path.dirname(self._key(source))) == owner:
            raw = value if value.lower().endswith('.prt') else value + '.prt'
            if self._key(os.path.join(os.path.dirname(source), raw)) == key:
                return path, note
        return '', '이상화 결과는 원본 참조 검색에서 제외됩니다. ' + path

    def _write(self, item, state, msg, output='', report='', holes='', blends='', first='', texts=''):
        # Only a negative file lookup is optional. Ambiguous paths, blocked
        # outputs, and incomplete directory searches keep the original error.
        if (state == 'missing' and item['parent'] and not item['path']
                and msg.startswith('정확히 일치하는 PRT를 찾지 못함 · ')):
            state = 'absent'
        if self.selection is not None and (output or state == 'container'):
            key = self._key(item['path'])
            if output:
                if key not in self.selection:
                    raise RuntimeError('선택 범위 밖의 출력이 감지되었습니다. ' + item['path'])
                self.selected_outputs.add(key)
            elif key not in self.selection:
                if not item['parent'] and self.root_is_container:
                    msg='자체 솔리드 없음 · 하위 부품만 처리'
                else:
                    state = 'unselected'
        if state == 'excluded' and item['parent'] and not item['path']:
            child = item['child']
            ref = str(child.get('file') or '').strip()
            leaf = (ref or str(child.get('display') or '').strip()).replace('\\', os.sep)
            try:
                path, info = self._resolve(item['source'], leaf, bool(ref))
                if path:
                    item['path'] = path
                    key = self._key(path)
                    prior = self._parts.get(key) or self.seen_inventory.get(key)
                    if prior:
                        first = prior['num']
                        # Ancestors can be referenced by an excluded branch.
                        # Do not expand such a reference indefinitely in the UI.
                        if key in item.get('_parents', ()):
                            state = 'cycle'
                    else:
                        self.seen_inventory[key] = item
                        self.inventory.append(item)
                elif info:
                    item['notes'].append(info)
            except (OSError, ValueError, RuntimeError) as exc:
                item['notes'].append(one_line(exc))
        pose = item['child'].get('_display_pose')
        if pose:
            self._display_poses[item['num']] = pose
        _assy_part_batch._write(self, item, state, msg, output, report, holes, blends, first, texts)

    def result(self):
        while self.inventory and not stopped(self.log):
            owner = self.inventory.popleft()
            source = owner['path']
            if self._key(source) in self._parts:
                continue
            try:
                pulse(self.log, '제외된 하위 조립품 구조 조회')
                children = inventory_children(source, self.log)
            except StopRequested:
                break
            except Exception as exc:
                self.log.row('하위 목록 확인 필요', source+' · '+one_line(exc))
                continue
            for row in children:
                self._serial += 1
                item = dict(num=self._serial, parent=owner['num'], depth=owner['depth']+1,
                            source=source, child=row, path='', notes=[],
                            _parents=owner.get('_parents', ())+(self._key(source),))
                self._write(item, 'excluded', '상위 제외 · 트리 표시만')
        self.flush()
        result = _assy_part_batch.result(self)
        # Separate temporary display data leaves the 17-column CSV and
        # the selection/suppression/mapping logic intact across subset runs.
        try:
            path = os.path.join(self.directory, 'assembly-display.tsv')
            if self._pose_ledger and os.path.isfile(self._pose_ledger):
                with io.open(self._pose_ledger, 'rb') as src, io.open(path, 'xb') as dst:
                    shutil.copyfileobj(src, dst)
            elif self._display_poses:
                with io.open(path, 'x', encoding='utf-8') as stream:
                    for ident, values in sorted(self._display_poses.items()):
                        stream.write(str(ident)+'\t'+values+'\n')
        except (OSError, ValueError) as exc:
            self.log.row('조립품 화면 배치 생략', one_line(exc))
        if (not self.preview and not self._outputs and result['status']=='unchanged'
                and (self._counts['container'] or self._counts['empty'])):
            result['message']=('저장된 I_PRT가 없습니다. 자체 솔리드 없는 조립품 %d개 · 솔리드 없는 단품 %d개 · 제외 %d개. '
                               '하위 PRT 경로와 자체 솔리드를 확인하세요.' %
                               (self._counts['container'],self._counts['empty'],self._counts['excluded']))
        if self._counts['absent']:
            result['message'] += ' · 하위 파일 없음 %d개 건너뜀' % self._counts['absent']
        if self.selection is not None and not self.all_panels and result['status'] != 'stopped':
            missed = [path for key, path in self.selection.items() if key not in self.selected_outputs]
            if missed:
                result['status'] = 'partial' if self.selected_outputs else 'error'
                result['message'] += '\n선택한 PRT 중 미생성 %d개 · 소속·제외·자체 솔리드 확인 · %s' % (
                    len(missed), ' / '.join(missed[:5]))
        return result
