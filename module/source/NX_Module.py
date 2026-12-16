# -*- coding: utf-8 -*-
# NX_ASSY_37_ENTRYPOINT
"""NX Module 3.9.1 | 2D Box and Foot | QUAD4 | Windows / NX 2007.
One saved assembly -> one native Idealized Part -> one native structural FEM.
Run NX_Module_3.9.1.exe or use Tools > Journal > Play on this file in NX.
The original assembly is never saved. No external Python packages required.
"""
from __future__ import print_function
import collections
import contextlib
import hashlib
import itertools
import struct
import io
import json
import math
import os
import re
import tempfile
import time
import traceback
import uuid

EPS = 0.0001  # millimetres
PLANE = 22


class StopRequested(Exception):
    """Cooperative cancellation. Never interrupt a native NX call or final copy."""


class RunMonitor(object):
    """A per-run, nonblocking UI bridge. Never call NX on a background thread."""
    def __init__(self, jobfile, inputs):
        self.stop_path = jobfile + '.stop'
        self.live_path = jobfile + '.live'
        self.path = jobfile + '.progress.json'
        self.total = max(1,len(set(os.path.normcase(x) for x in inputs)))
        self.source = os.path.basename(inputs[0])
        self.done = 0
        self.seq = 0
        self.stopping = False
        self.last_write = self.last_poll = -10.
        self.last_stage = ''
        self.problem = ''

    def requested(self, force=False):
        now = time.monotonic()
        if not self.stopping and (force or now-self.last_poll >= .15):
            self.last_poll = now
            self.stopping = os.path.isfile(self.stop_path)
        return self.stopping

    def update(self, stage, done=None, total=0, unit='개', force=False, check=True):
        if check and self.requested(force):
            raise StopRequested('사용자 중지 요청 · ' + stage)
        now = time.monotonic()
        if not force and now-self.last_write < .35:
            return
        self.last_write, self.last_stage = now, stage
        completed, count = self.done, self.total
        pct = min(100, int(100 * completed / max(count,1)))
        overall = '처리 %d / 확인 %d개 · %d%%' % (completed,count,pct)
        detail = ''
        if done is not None:
            if total:
                detail = str(max(0,min(100, int(100*done/total))))
                stage += ' · %s / %s%s' % (format(done,','), format(total,','),unit)
            else:
                stage += ' · %s%s' % (format(done,','),unit)
        self.seq += 1
        obj = dict(file=self.source,stage=stage,overall=overall,percentage=str(pct),
                   detail_percent=detail,seq=str(self.seq))
        # Never truncate a status file that the launcher might be reading.
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb',dir=os.path.dirname(self.path),
                                             prefix='nx_progress_',suffix='.tmp',delete=False) as out:
                tmp = out.name
                out.write(json.dumps(obj,ensure_ascii=False).encode('utf-8'))
            os.replace(tmp,self.path)
            tmp = None
            self.problem = ''
        except OSError as exc:
            self.problem = str(exc)
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def pulse(report, stage, done=None, total=0, unit='개', force=False):
    mon = getattr(report,'monitor',None)
    if mon is not None:
        mon.update(stage,done,total,unit,force)


def stopped(report):
    mon = getattr(report,'monitor',None)
    return mon is not None and mon.requested(True)


def delta(a, b):
    return tuple(x-y for x, y in zip(a, b))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def unit(v):
    n = math.sqrt(dot(v, v))
    return tuple(x/n for x in v) if n > 1.e-14 else (0., 0., 0.)


def scaled(numbers, factor):
    return tuple(float(x)*factor for x in numbers)


def unit_factor(part):
    units = part.PartUnits
    if units == NXOpen.BasePart.Units.Millimeters:
        return 1.0
    if units == NXOpen.BasePart.Units.Inches:
        return 25.4
    raise RuntimeError('부품의 길이 단위가 mm 또는 inch인지 확인하세요.')


def query_mass_volume(model, solids):
    # UF_MODL_ask_mass_props_3d, unit system 4 = kg, m. [1] is volume.
    tags = [b.Tag for b in solids]
    accuracy = [0.99999] + [0.0]*10
    for args in ((tags, len(tags), 1, 4, 1., 1, accuracy),
                 (tags, 1, 4, 1., 1, accuracy)):
        try:
            props, _ = model.AskMassProps3d(*args)
            vol = float(props[1])*1.e9
            if vol > 0 and math.isfinite(vol):
                return vol
        except Exception:
            pass
    return None


def one_line(e):
    try:
        detail = ' '.join(str(e).split()) or type(e).__name__
    except Exception:
        detail = type(e).__name__
    if isinstance(e, BaseException):
        code = _read(e, 'ErrorCode')
        if code is not None and ('NX %s' % code) not in detail:
            detail = 'NX %s · %s' % (code, detail)
        if _read(e, 'nx_option_restore_error'):
            detail += ' · ' + e.nx_option_restore_error
        if _read(e, 'nx_close_error'):
            detail += ' · ' + e.nx_close_error
    return detail[:700]


def failure_message(exc):
    detail = one_line(exc)
    # Prefer a journal line over an internal Python library or mock line.
    tb = exc.__traceback__
    location = ''
    while tb:
        code = tb.tb_frame.f_code
        if tb.tb_frame.f_globals is globals():
            location = '%s L%d' % (code.co_name, tb.tb_lineno)
        tb = tb.tb_next
    return ('[%s] ' % location if location else '') + detail


def close_copy(part):
    part.Close(NXOpen.BasePart.CloseWholeTree.FalseValue,
               NXOpen.BasePart.CloseModified.CloseModified, None)


def ensure_copy(session, path):
    work = session.Parts.Work
    if work is None or os.path.normcase(os.path.realpath(work.FullPath)) != os.path.normcase(os.path.realpath(path)):
        raise RuntimeError('NX 작업 파트가 지정한 파일과 일치하지 않습니다. 편집을 중단합니다.')
    return work


class MissingPart(RuntimeError):
    """Only a proven file-search failure is eligible for search retries."""


class OptionUnavailable(RuntimeError):
    pass


def load_rows(status, report=None):
    if status is None:
        return []
    try:
        def field(method, i, fallback):
            try:
                return getattr(status, method)(i)
            except Exception:
                return fallback
        rows = []
        for i in range(status.NumberUnloadedParts):
            name = str(field('GetPartName', i, '') or '(파일명 미제공)')
            code = field('GetStatus', i, None)
            desc = str(field('GetStatusDescription', i, '') or '(설명 미제공)')
            rows.append((name, code, desc))
        return rows
    finally:
        try:
            status.Dispose()
        except Exception as err:
            if report is not None:
                report.row('정리 진단', 'PartLoadStatus.Dispose · ' + one_line(err))


def is_missing(code, desc):
    s = ' '.join(str(desc).lower().split())
    return (str(code) == '641044' or
            ('find file using current search options' in s and 'unloaded' in s))


def describe_load(row):
    name, code, desc = row
    return 'NX %s · %s · %s' % (code if code is not None else '?', name, desc)


def verify_rows(rows, phase, report):
    failures = []
    for row in rows:
        if str(row[1]) in ('0', '641058') and not is_missing(row[1], row[2]):
            report.row('로드 안내', phase + ' · ' + describe_load(row))
        else:
            report.row('로드 진단', phase + ' · ' + describe_load(row))
            failures.append(row)
    if failures:
        fatal = [r for r in failures if not is_missing(r[1], r[2])]
        if fatal:
            raise RuntimeError(phase + ' · ' + describe_load(fatal[0]) + '')
        raise MissingPart(phase + ' · ' + describe_load(failures[0]) +
                          (' 외 %d건' % (len(failures)-1) if len(failures) > 1 else ''))


def _read(obj, attr, default=None):
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def _text(value):
    if isinstance(value, (tuple, list)):
        value = value[0] if value else ''
    return value.strip() if isinstance(value, str) else ''


def direct_components(part):
    root = part.ComponentAssembly.RootComponent
    return list(root.GetChildren()) if root is not None else []


@contextlib.contextmanager
def _temporary_load_options(options, report):
    """Remember original values before setters (even a rejected setter may mutate NX)."""
    saved = []
    def read(key):
        if key != 'SearchDirectories':
            return getattr(options, key)
        dirs, flags = options.GetSearchDirectories()
        pair = (list(dirs or []), list(flags or []))
        if len(pair[0]) != len(pair[1]):
            raise ValueError('검색 폴더와 하위 검색 설정의 개수가 다릅니다.')
        return pair

    def write(key, value):
        if key == 'SearchDirectories':
            options.SetSearchDirectories(*value)
        else:
            setattr(options, key, value)

    def change(key, value):
        prior = read(key)
        if prior != value:
            saved.append((key, prior))
            write(key, value)
        actual = read(key)
        shown = '%d개' % len(actual[0]) if key == 'SearchDirectories' else str(actual)
        report.row('로드 설정', '%s = %s' % (key, shown))
        if actual != value:
            raise RuntimeError(key + ' 설정이 적용되지 않았습니다.')

    primary = None
    try:
        yield read, change
    except BaseException as exc:
        primary = exc
        raise
    finally:
        failures = []
        # Attempt every restoration even if another setter or the logger fails.
        for key, old in reversed(saved):
            try:
                try:
                    same = read(key) == old
                except Exception:
                    same = False
                if not same:
                    write(key, old)
            except Exception as exc:
                failures.append(key + ' · ' + one_line(exc))
        for key, old in saved:
            try:
                if read(key) != old:
                    failures.append(key + ' 값 불일치')
            except Exception as exc:
                failures.append(key + ' 확인 불가 · ' + one_line(exc))
        if failures:
            msg = 'NX 로드 설정 복원 실패 · ' + ', '.join(failures)
            if primary is None:
                raise RuntimeError(msg)
            try:
                report.row('복원 오류', msg)
            except Exception:
                pass
            try:
                primary.nx_option_restore_error = msg
            except Exception:
                pass


@contextlib.contextmanager
def load_method(session, mode, source_dir, requested_dir, report, nested=()):
    if mode == '기존 NX 설정':
        yield
        return
    try:
        opts = session.Parts.LoadOptions
    except Exception as exc:
        raise OptionUnavailable('LoadOptions · ' + one_line(exc))
    with _temporary_load_options(opts, report) as pair:
        read, change = pair
        try:
            change('AllowSubstitution', False)
            if mode == '검색 폴더':
                dirs, flags = read('SearchDirectories')
                paths, recurse, positions = [], [], {}
                local=[(p,False) for p in (source_dir,requested_dir)+tuple(nested)]
                for folder, deep in local+list(zip(dirs,flags)):
                    if not folder:
                        continue
                    key = os.path.normcase(os.path.normpath(folder))
                    if key in positions:
                        index = positions[key]
                        recurse[index] = recurse[index] or deep
                    else:
                        positions[key] = len(paths)
                        paths.append(folder)
                        recurse.append(deep)
                if not paths:
                    raise ValueError('검색 폴더를 지정할 수 없습니다.')
                report.row('검색 위치', ' / '.join(x for x in (requested_dir, source_dir) if x)
                           + ' · 기존 NX 검색 폴더 %d개' % len(dirs))
                change('SearchDirectories', (paths, recurse))
                method = _enum_group(NXOpen,'LoadOptions','LoadMethod').SearchDirectories
            elif mode=='같은 폴더':
                method = _enum_group(NXOpen,'LoadOptions','LoadMethod').FromDirectory
            else:
                method = _enum_group(NXOpen,'LoadOptions','LoadMethod').AsSaved
            change('ComponentLoadMethod', method)
        except Exception as exc:
            raise OptionUnavailable(mode + ' · ' + one_line(exc))
        yield


def local_bodies(part):
    # Part.Bodies is the prototype collection. Also reject any occurrence
    # returned by an assembly context, even if its layer is visible.
    for body in part.Bodies:
        if getattr(body, 'IsOccurrence', False):
            continue
        owner = getattr(body, 'OwningPart', None)
        if owner is not None and owner.Tag != part.Tag:
            continue
        yield body


def _native_path(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _tag_value(value):
    if isinstance(value,(tuple,list)):
        if len(value)!=1:
            raise RuntimeError('NX 단일 태그 응답 형식을 확인할 수 없습니다.')
        value = value[0]
    return getattr(value,'Tag',value)


def _open_documents(session):
    docs = {}
    for attr in ('BaseWork','BaseDisplay','Work','Display'):
        doc = _read(session.Parts,attr)
        if doc is not None and _read(doc,'Tag'):
            docs[doc.Tag] = doc
    try:
        for doc in session.Parts:
            if _read(doc,'Tag'):
                docs[doc.Tag] = doc
    except Exception:
        pass
    return list(docs.values())


def _by_path(session, path):
    key = _native_path(path)
    return next((p for p in _open_documents(session)
                 if _read(p,'FullPath') and _native_path(p.FullPath)==key),None)


def _native_tag_object(session,tag):
    val = _tag_value(tag)
    for obj in _open_documents(session):
        if obj.Tag==val:
            return obj
    for cls,method in ((_read(NXOpen,'TaggedObjectManager'),'GetTaggedObject'),
                       (_read(_read(NXOpen,'Utilities'),'NXObjectManager'),'Get')):
        getter = _read(cls,method)
        if getter:
            try:
                obj = getter(val)
                if obj is not None:
                    return obj
            except Exception:
                pass
    return None


def _native_enum(group,names):
    for name in names:
        v = _read(group,name)
        if v is not None:
            return v
    raise RuntimeError('NX 열거형을 확인할 수 없습니다. '+str(group)+' / '+', '.join(names))


def _enum_group(module,owner,name):
    # Python NXOpen wrappers expose both nested and flat enum names.
    nested=_read(_read(module,owner),name)
    return nested if nested is not None else getattr(module,owner+name)


def _show_part(session, part, report):
    if _read(_read(session.Parts,'Work'),'Tag')!=part.Tag:
        value = session.Parts.SetDisplay(part,False,False)
        if isinstance(value,(tuple,list)) and len(value)>1 and value[-1] is not None:
            rows = load_rows(value[-1],report)
            verify_rows(rows,'Idealized Part 표시',report)
    active = ensure_copy(session,part.FullPath)
    if active.Tag!=part.Tag:
        raise RuntimeError('NX 작업 파트 태그가 다릅니다. 원본 편집을 중단합니다.')
    return active


def _fem_cad_tags(sf, fem, report):
    # Python wrappers may expose the return tag together with the output flag.
    ask = _read(sf, 'FemAskCadPart')
    if not callable(ask):
        return []
    try:
        result = ask(fem.Tag)
        values = result if isinstance(result, (list, tuple)) else (result,)
        tags = [_read(v, 'Tag', v) for v in values]
        return [tag for tag in tags if tag and not isinstance(tag, bool)]
    except Exception as exc:
        report.row('FemAskCadPart', one_line(exc))
        return []


def _resolve_ideal(session, sf, fem, master, requested, previous, names, report):
    # All candidate lookups are read-only. Validate the NX relationship before
    # displaying, modifying or saving anything, even when a pathname matches.
    folder = os.path.dirname(requested)
    nonce = os.path.splitext(os.path.basename(fem.FullPath))[0]
    found, details = {}, []
    def consider(doc, origin):
        tag = _read(doc, 'Tag')
        if not tag or tag in found:
            return
        path = _read(doc, 'FullPath', '') or ''
        info = '%s [%s] %s' % (origin, tag, path or '(미저장)')
        try:
            if tag in (master.Tag, fem.Tag) or tag in previous:
                reason = '기존 문서 또는 원본'
            elif not sf.IsIdealizedPart(tag):
                reason = '이상화 파트 아님'
            elif _tag_value(sf.IdealizedPartAskMasterPart(tag)) != master.Tag:
                reason = 'Master Part가 다릅니다'
            elif path and (os.path.basename(path) != path or os.path.isabs(path)):
                parent, name = os.path.split(path)
                if not os.path.isabs(path) or not os.path.samefile(parent, folder):
                    reason = '입력 폴더 외부'
                elif (os.path.normcase(name) in names or os.path.islink(path)
                      or not name.lower().endswith('.prt') or
                      (os.path.lexists(path) and (not os.path.isfile(path) or os.stat(path).st_nlink > 1))):
                    reason = '기존 파일 또는 잘못된 경로'
                else:
                    reason = ''
            elif path and (os.path.normcase(path) in names or os.path.lexists(path)):
                reason = '기존 파일'
            else:
                reason = ''
        except Exception as exc:
            reason = one_line(exc)
        if not reason:
            found[tag] = doc
        details.append(info + ' · ' + (reason or 'Master 일치'))
        report.row('이상화 파트 확인', details[-1])

    report.row('이상화 요청 경로', requested)
    for attr in ('IdealizedPart', 'AssociatedCadPart'):
        consider(_read(fem, attr), attr)
    for tag in _fem_cad_tags(sf, fem, report):
        consider(_native_tag_object(session, tag), 'FemAskCadPart')
    # Some releases expose the new PRT in Parts before resolving FEM properties.
    # Limit the session fallback to names carrying this run's unique identifier.
    for doc in _open_documents(session):
        path = _read(doc, 'FullPath', '') or ''
        name = os.path.basename(path).lower()
        if name.startswith(nonce.lower()) and name.endswith('.prt'):
            consider(doc, 'Parts')
    if len(found) != 1:
        raise RuntimeError('Master에 연결된 새 Idealized Part %d개 · 요청 %s · NX %s' %
                           (len(found), requested, ' / '.join(details) or '반환된 파트 없음'))
    ip = next(iter(found.values()))
    path = _read(ip, 'FullPath', '') or ''
    if not os.path.isabs(path):
        # For an unnamed NX document, bind a fresh staging path before editing.
        save_as(session, ip, requested)
    report.row('이상화 실제 경로', ip.FullPath)
    return ip


def _idealized_document(session,sf,master,solids,fem_path,ip_path,report):
    # A temporary FEM asks NX itself to instantiate its CAE master relationship.
    # Supply the selected occurrence tags in the master assembly coordinate system.
    previous = {doc.Tag for doc in _open_documents(session)}
    names = {os.path.normcase(n) for n in os.listdir(os.path.dirname(ip_path))}
    fem = None
    create = _read(sf,'CreateFem')
    tags = [s.Tag for s in solids]
    if callable(create):
        report.row('생성 API','UF.Sf.CreateFem · Box 솔리드 %d개 · 임시 FEM' % len(tags))
        try:
            handle = create(fem_path,master.Tag,ip_path,False,len(tags),tags,
                            'NX NASTRAN','Structural',0,[])
        except TypeError:
            # Some Python UF wrappers derive the counts from the two arrays.
            if os.path.exists(ip_path) or os.path.exists(fem_path) or _by_path(session,ip_path) or _by_path(session,fem_path):
                raise
            handle = create(fem_path,master.Tag,ip_path,False,tags,'NX NASTRAN','Structural',[])
        fem = _native_tag_object(session,handle) if handle else None
        if fem is None:
            fem = _by_path(session,fem_path)
    else:
        cae = _read(NXOpen,'CAE')
        if cae is None:
            raise RuntimeError('NXOpen.CAE 및 UF.Sf.CreateFem을 찾지 못했습니다.')
        report.row('생성 API','CAE.FemCreationOptions.SetCadData · 임시 FEM')
        fem = session.Parts.NewBaseDisplay(fem_path,master.PartUnits)
        opts = fem.NewFemCreationOptions()
        sync = fem.NewFemSynchronizeOptions()
        try:
            opts.SetAutoGenIdeal(False)
            opts.SetCadData(master,ip_path)
            opts.SetGeometryOptions(_enum_group(cae,'FemCreationOptions','UseBodiesOption').SelectedBodies,solids,sync)
            ax = _native_enum(_enum_group(cae,'BaseFemPart','AxisymAbstractionType'),
                              ('None','NoneValue','None_','_None','NotSet'))
            opts.SetSolverOptions('NX NASTRAN','Structural',ax)
            opts.SetDescription([])
            fem.FinalizeCreation(opts)
        finally:
            for item in (opts,sync):
                release = _read(item,'Dispose')
                if release:
                    release()
    if fem is None or fem.Tag==master.Tag or _native_path(fem.FullPath)!=_native_path(fem_path):
        raise RuntimeError('임시 FEM 문서를 식별하지 못했습니다.')
    ip = _resolve_ideal(session,sf,fem,master,ip_path,previous,names,report)
    return fem,ip


def _verify_master(session, sf, ip, master, source, staged, report):
    doc = ensure_copy(session,staged)
    if (ip.Tag!=doc.Tag or doc.Tag==master.Tag or _native_path(master.FullPath)!=_native_path(source)
            or _native_path(source)==_native_path(staged)):
        raise RuntimeError('원본과 Idealized Part의 경로 또는 작업 파트가 다릅니다.')
    if not sf.IsIdealizedPart(doc.Tag):
        raise RuntimeError('NX에서 생성한 파일이 Idealized Part로 인식되지 않습니다.')
    actual = _tag_value(sf.IdealizedPartAskMasterPart(doc.Tag))
    if actual!=master.Tag:
        raise RuntimeError('Idealized Part와 연결된 원본 Master Part가 다릅니다.')
    direct = direct_components(doc)
    if len(direct)!=1:
        raise RuntimeError('Idealized Part 안의 Master 컴포넌트가 1개가 아닙니다. 확인 수 %d개' % len(direct))
    ref = direct[0]
    proto = _read(ref,'Prototype')
    if proto is None or _read(proto,'Tag')!=master.Tag:
        raise RuntimeError('Master 컴포넌트가 로드되지 않았거나 원본과 일치하지 않습니다.')
    report.row('원본 연결 확인','IsIdealizedPart=True · Master='+source)
    return ref


def _save_native(ip,path):
    status = ip.Save(_native_enum(NXOpen.BasePart.SaveComponents,('FalseValue','False','False_')),
                     _native_enum(NXOpen.BasePart.CloseAfterSave,('FalseValue','False','False_')))
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX 문서 저장 실패 · 저장되지 않은 파트나 객체가 있습니다.')
        finally:
            status.Dispose()
    if not os.path.isfile(path) or os.stat(path).st_size<=0:
        raise RuntimeError('저장된 NX 문서 파일을 찾지 못했습니다.')


def choose_interactive():
    # NX Journal > Play fallback. Native Windows dialogs; no dependency on Tk.
    import ctypes as ct
    from ctypes import wintypes as wt
    class OPENFILENAME(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('owner', wt.HWND), ('instance', wt.HINSTANCE),
                    ('filters', wt.LPCWSTR), ('custom', wt.LPWSTR), ('max_custom', wt.DWORD),
                    ('index', wt.DWORD), ('file', wt.LPWSTR), ('max_file', wt.DWORD),
                    ('title_file', wt.LPWSTR), ('max_title', wt.DWORD), ('dir', wt.LPCWSTR),
                    ('title', wt.LPCWSTR), ('flags', wt.DWORD), ('offset', wt.WORD),
                    ('ext_offset', wt.WORD), ('ext', wt.LPCWSTR), ('data', wt.LPARAM),
                    ('hook', ct.c_void_p), ('template', wt.LPCWSTR), ('reserved', ct.c_void_p),
                    ('reserved_size', wt.DWORD), ('extra_flags', wt.DWORD)]
    buf = ct.create_unicode_buffer(32768)
    f = OPENFILENAME()
    f.size = ct.sizeof(f)
    get_window = ct.windll.user32.GetActiveWindow
    get_window.restype = wt.HWND
    f.owner = get_window()
    f.filters = 'NX Module Assembly\0*.prt\0\0'
    f.index = 1
    f.file, f.max_file = ct.cast(buf, wt.LPWSTR), len(buf)
    f.title = 'NX Module 3.9.1  |  MODULE_ASSY.prt 선택'
    f.flags = 0x80000 | 0x1000 | 0x800 | 0x08 | 0x04
    if not ct.windll.comdlg32.GetOpenFileNameW(ct.byref(f)):
        error = ct.windll.comdlg32.CommDlgExtendedError()
        if error:
            raise RuntimeError('파일 선택 창 오류 %d' % error)
        return None
    return buf.value

# NX review meshes. Only the selected local solids are sent to the STL writer.

_MESH_LIMIT = 1500000
_MESH_SETTINGS = ((0.04, 12.), (0.16, 20.), (0.64, 32.), (2.56, 48.))


class _MeshTooLarge(RuntimeError):
    pass


def _mesh_checked_frame(frame):
    if len(frame) != 12 or not all(math.isfinite(v) for v in frame):
        raise RuntimeError('NX 작업 좌표계에 유효하지 않은 값이 있습니다.')
    axes = [frame[i:i+3] for i in (3, 6, 9)]
    for i, u in enumerate(axes):
        for j, v in enumerate(axes):
            if abs(sum(a*b for a,b in zip(u,v)) - int(i == j)) > 1.e-6:
                raise RuntimeError('NX 작업 좌표계의 방향을 확인할 수 없습니다.')
    return None if frame == (0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1) else frame


def _mesh_wcs(part, uf, report):
    # Read only. Batch NX can lack the display-dependent WCS object.
    try:
        cs = part.WCS.CoordinateSystem
        o, m = cs.Origin, cs.Orientation
        m = getattr(m, 'Element', m)
        return _mesh_checked_frame((o.X, o.Y, o.Z, m.Xx, m.Xy, m.Xz,
                                    m.Yx, m.Yy, m.Yz, m.Zx, m.Zy, m.Zz))
    except StopRequested:
        raise
    except Exception as exc:
        issue = one_line(exc)
    try:
        # UF_CSYS_ROOT_WCS_COORDS (3) -> UF_CSYS_WORK_COORDS (2).
        # Map the origin and the three unit endpoints into work-part ABS.
        mapper = uf.Csys.MapPoint
        def mapped(point):
            try:
                out = mapper(3, point, 2)
            except TypeError:
                out = [float('nan')]*3
                mapper(3, point, 2, out)
            return tuple(out)
        origin = mapped([0., 0., 0.])
        frame = origin
        for i in range(3):
            p = [0., 0., 0.]
            p[i] = 1.
            frame += tuple(a-b for a,b in zip(mapped(p),origin))
        return _mesh_checked_frame(frame)
    except StopRequested:
        raise
    except Exception as exc:
        report.row('미리보기 좌표', 'WCS 확인 불가 · STL 좌표로 표시합니다. 변경 위치가 다를 수 있습니다. '
                   + issue + ' / ' + one_line(exc))
        return None


def _mesh_xyz(x, y, z, frame):
    ox, oy, oz, xx, xy, xz, yx, yy, yz, zx, zy, zz = frame
    return (ox + x*xx + y*yx + z*zx, oy + x*xy + y*yy + z*zy, oz + x*xz + y*yz + z*zz)


def _read_mesh_stl(path, factor, frame=None, bounds_only=False):
    # Standard binary STL has an arbitrary 80-byte header, a little-endian
    # triangle count and fixed 50-byte records. Ignore normals and attributes.
    record = struct.Struct('<12x9f2x')
    xyz = struct.Struct('<9f')
    data = bytearray()
    lo, hi = [float('inf')]*3, [float('-inf')]*3
    with open(path, 'rb') as stream:
        header = stream.read(84)
        if len(header) != 84:
            raise RuntimeError('STL 헤더가 불완전합니다.')
        n = struct.unpack_from('<I', header, 80)[0]
        if os.fstat(stream.fileno()).st_size != 84 + n * record.size:
            raise RuntimeError('이진 STL의 삼각형 개수와 실제 파일 크기가 일치하지 않습니다.')
        if n > _MESH_LIMIT:
            raise _MeshTooLarge('삼각형 %d개가 미리보기 상한 %d개를 초과했습니다.' % (n, _MESH_LIMIT))
        while n:
            count = min(n, 2048)
            block = stream.read(count * record.size)
            if len(block) != count * record.size:
                raise RuntimeError('STL 삼각형 데이터를 끝까지 읽지 못했습니다.')
            n -= count
            for v in record.iter_unpack(block):
                if frame is not None:
                    v = (_mesh_xyz(v[0], v[1], v[2], frame) +
                         _mesh_xyz(v[3], v[4], v[5], frame) +
                         _mesh_xyz(v[6], v[7], v[8], frame))
                if factor != 1.:
                    v = tuple(t*factor for t in v)
                if not all(math.isfinite(t) and abs(t) <= 3.4028234663852886e38 for t in v):
                    raise RuntimeError('STL에 유효하지 않은 좌표가 있습니다.')
                packed = xyz.pack(*v)
                if frame is not None or factor != 1.:
                    v = xyz.unpack(packed)  # Test and bound the actual float32 vertices.
                ax, ay, az = v[3]-v[0], v[4]-v[1], v[5]-v[2]
                bx, by, bz = v[6]-v[0], v[7]-v[1], v[8]-v[2]
                if ay*bz == az*by and az*bx == ax*bz and ax*by == ay*bx:
                    continue
                if not bounds_only:
                    data.extend(packed)
                for i in range(3):
                    lo[i] = min(lo[i], v[i], v[i+3], v[i+6])
                    hi[i] = max(hi[i], v[i], v[i+3], v[i+6])
    if not math.isfinite(lo[0]):
        raise RuntimeError('STL에 면적이 있는 삼각형이 없습니다.')
    if bounds_only:
        return lo+hi
    return dict(data=data,
                triangles=len(data)//xyz.size, bounds=lo+hi)


def _mesh_write_uf(uf, bodies, path, chord, angle, report=None):
    std = uf.Std
    handle = std.OpenBinaryStlFile(path, False, 'NX ASSY review')
    if isinstance(handle, (tuple, list)) and len(handle) == 1:
        handle = handle[0]
    if handle is None or handle == 0:
        raise RuntimeError('NX에서 이진 STL 파일을 열지 못했습니다.')
    try:
        for i,body in enumerate(bodies):
            pulse(report,getattr(report,'mesh_label','3D 생성')+' · STL 변환',i,len(bodies))
            result = std.PutSolidInStlFile(handle, 0, body.Tag, 0., 0., chord)
            errors = result[0] if isinstance(result, (list, tuple)) and result else result
            if errors:
                raise RuntimeError('솔리드 %s STL 변환 오류 %s건' % (body.Tag, errors))
    finally:
        std.CloseStlFile(handle)


def _mesh_write_dex(uf, bodies, path, chord, angle, report=None):
    builder = NXOpen.Session.GetSession().DexManager.CreateStlCreator()
    try:
        # NX Python journals use either the flat or nested enumeration.
        enum = (_read(NXOpen, 'STLCreatorOutputTypeEnum') or
                _read(_read(NXOpen, 'STLCreator'), 'OutputTypeEnum') or
                _read(builder, 'OutputTypeEnum'))
        if enum is not None:
            builder.OutputType = enum.Binary
        # With no exposed enum, the STL reader still requires valid binary data.
        builder.OutputFile = path
        builder.ChordalTol = chord
        for key, value in (('AngularTol', angle), ('ErrorMessageDisplay', False),
                           ('TriangleDisplay', False), ('NormalDisplay', False),
                           ('ProcessHoldFlag', True)):
            try:
                setattr(builder, key, value)
            except StopRequested:
                raise
            except Exception:
                pass  # Optional settings differ between NX Python releases.
        selected = builder.ExportSelectionBlock
        for i,body in enumerate(bodies):
            pulse(report,getattr(report,'mesh_label','3D 생성')+' · 솔리드 수집',i,len(bodies))
            try:
                added = selected.Add(body)
            except TypeError:
                added = selected.Add([body])
            if added is False:
                raise RuntimeError('솔리드 %s를 STL 변환 목록에 추가할 수 없습니다.' % body.Tag)
        count = _read(selected, 'Size')
        if callable(count):
            count = count()
        if count is None and callable(_read(selected, 'GetArray')):
            count = len(selected.GetArray())
        if count is not None and count != len(bodies):
            raise RuntimeError('STL 선택 개수와 자체 솔리드 개수가 일치하지 않습니다.')
        pulse(report,getattr(report,'mesh_label','3D 생성')+' · STL 내보내기',force=True)
        builder.Commit()
    finally:
        builder.Destroy()


def _mesh_stl_frame(uf, bodies, path, frame, is_uf, report):
    # Check both writers. Avoid applying a non-default WCS twice if the STL
    # already contains work-part ABS coordinates.
    if frame is None:
        return None
    # UF_STD uses the WCS with a null CSYS tag. DEX has no CSYS selector.
    fallback = frame if is_uf else None
    label = 'WCS 변환' if is_uf else 'STL 좌표'
    try:
        model = _read(uf, 'Modeling') or _read(uf, 'Modl')
        boxes = [model.AskBoundingBox(body.Tag) for body in bodies]
        if any(len(b) != 6 or not all(math.isfinite(v) for v in b) for b in boxes):
            raise ValueError('올바르지 않은 경계 상자')
        target = [min(b[i] for b in boxes) for i in range(3)] + [max(b[i] for b in boxes) for i in range(3, 6)]
    except StopRequested:
        raise
    except Exception as exc:
        report.row('미리보기 좌표', '절대 좌표 확인 불가 · %s 사용 · %s' % (label, one_line(exc)))
        return fallback
    raw = _read_mesh_stl(path, 1., bounds_only=True)
    try:
        moved = _read_mesh_stl(path, 1., frame, bounds_only=True)
    except (StopRequested, _MeshTooLarge):
        raise
    except Exception as exc:
        report.row('미리보기 좌표', 'WCS 변환 불가 · STL 좌표 사용 · ' + one_line(exc))
        return None
    def distance(bb):
        return sum(abs(a-b) for a, b in zip(bb, target))
    abs_error, wcs_error = distance(raw), distance(moved)
    if math.isclose(abs_error, wcs_error, rel_tol=1.e-6, abs_tol=1.e-6):
        report.row('미리보기 좌표', '절대 좌표와 WCS의 경계 비교가 모호합니다. %s 사용' % label)
        return fallback
    return frame if wcs_error < abs_error else None


def _mesh_direct(part,uf,bodies,factor,report):
    """Read ABS-space triangles from NX only, without creating a part object.

    The transient face API and Python handling of UF output arrays vary by
    release. Fail closed whenever we cannot inspect every triangle. Never
    call FacetSolid, UpdateModel, Convert, or create JT data in the PRT.
    """
    facet = getattr(uf,'Facet',None)
    if facet is None:
        raise RuntimeError('UF.Facet API가 없습니다.')
    bodies = list(bodies)
    if not bodies or not math.isfinite(factor) or factor<=0:
        raise RuntimeError('자체 솔리드 또는 좌표 변환 단위가 올바르지 않습니다.')
    tags=set()
    for body in bodies:
        if (not body.IsSolidBody or getattr(body,'IsOccurrence',False)
                or getattr(getattr(body,'OwningPart',None),'Tag',part.Tag)!=part.Tag
                or not body.Tag or body.Tag in tags):
            raise RuntimeError('다른 부품, 중복 또는 비솔리드 바디를 미리보기에 사용할 수 없습니다.')
        tags.add(body.Tag)
    label=getattr(report,'mesh_label','3D 생성')+' · UF.Facet'
    record=struct.Struct('<9f')
    data=bytearray()
    lo,hi=[float('inf')]*3,[float('-inf')]*3

    def scalar(value):
        if isinstance(value,(tuple,list)) and len(value)==1:
            return value[0]
        return value

    def budget(n):
        if type(n) is not int or n<=0:
            raise RuntimeError('NX 삼각형 수를 확인할 수 없습니다.')
        total=len(data)//record.size+n
        if total>_MESH_LIMIT:
            raise _MeshTooLarge('삼각형 %d개가 미리보기 상한 %d개를 초과했습니다.' % (total,_MESH_LIMIT))

    def append(vertices):
        vertices=scalar(vertices)
        if len(vertices)==3:
            if any(len(row)!=3 for row in vertices):
                raise RuntimeError('NX 꼭짓점 좌표 배열 형식 오류')
            vertices=[x for row in vertices for x in row]
        if len(vertices)!=9:
            raise RuntimeError('삼각형의 꼭짓점 3개를 읽을 수 없습니다.')
        v=tuple(float(x)*factor for x in vertices)
        if not all(math.isfinite(x) and abs(x)<=3.4028234663852886e38 for x in v):
            raise RuntimeError('NX 삼각형의 좌표가 유효하지 않습니다.')
        packed=record.pack(*v)
        v=record.unpack(packed)
        ax,ay,az=v[3]-v[0],v[4]-v[1],v[5]-v[2]
        bx,by,bz=v[6]-v[0],v[7]-v[1],v[8]-v[2]
        if ay*bz==az*by and az*bx==ax*bz and ax*by==ay*bx:
            raise RuntimeError('면적이 없는 NX 삼각형이 있습니다.')
        data.extend(packed)
        for i in range(3):
            lo[i]=min(lo[i],v[i],v[i+3],v[i+6])
            hi[i]=max(hi[i],v[i],v[i+3],v[i+6])

    def parameter_type():
        mod=getattr(NXOpen,'UF',None)
        for module in (facet,getattr(mod,'Facet',None),getattr(mod,'UFFacet',None)):
            cls=getattr(module,'TessellationParameters',None)
            if callable(cls):
                return cls
        raise RuntimeError('UF.Facet.TessellationParameters를 지원하지 않는 NX Python입니다.')

    def read_faces():
        # UF_FACET_tessellate_face returns a temporary tessellation handle,
        # not a model tag. Free it on every exit, including stop and overflow.
        methods=('TessellateFace','AskNumFacetsInTessellation','AskFaceOfTessellation',
                 'AskErrorsDuringTessellation','AskFacetDataOfTessellation','DeleteTessellation')
        if not all(callable(getattr(facet,k,None)) for k in methods):
            raise RuntimeError('NX Python의 임시 면 분할 API가 불완전합니다.')
        make=parameter_type()
        chord=_MESH_SETTINGS[0][0]/factor
        use_buffers=False
        for number,body in enumerate(bodies,1):
            pulse(report,label+' · 면 목록',number-1,len(bodies))
            faces=list(body.GetFaces())
            if not faces or len({f.Tag for f in faces})!=len(faces):
                raise RuntimeError('분할할 원본 면을 확인할 수 없습니다.')
            budget(len(faces))
            stage=label+' · 솔리드 %d/%d' % (number,len(bodies))
            for i,face in enumerate(faces):
                pulse(report,stage,i,len(faces),'면')
                params=make()
                params.specify_surface_dist_tolerance=True
                params.surface_dist_tolerance=chord
                params.specify_curve_dist_tolerance=True
                params.curve_dist_tolerance=chord
                raw=facet.TessellateFace(face.Tag,params)
                if isinstance(raw,(tuple,list)) and len(raw)==2 and isinstance(raw[0],type(params)):
                    raw=raw[1]
                handle=scalar(raw)
                if not handle:
                    raise RuntimeError('임시 면 분할 핸들이 없습니다.')
                try:
                    if scalar(facet.AskFaceOfTessellation(handle))!=face.Tag:
                        raise RuntimeError('면 분할 결과가 원본 면과 일치하지 않습니다.')
                    errors,count=facet.AskErrorsDuringTessellation(handle)
                    if errors or count!=0:
                        raise RuntimeError('NX 면 분할 오류 · 면 %s' % face.Tag)
                    n=scalar(facet.AskNumFacetsInTessellation(handle))
                    budget(n)
                    for index in range(n):
                        if index%128==0:
                            pulse(report,stage,i,len(faces),'면')
                        if not use_buffers:
                            try:
                                result=facet.AskFacetDataOfTessellation(handle,index)
                            except TypeError:
                                # Some bindings require two writable 3x3
                                # output arrays. Unfilled rows must fail.
                                use_buffers=True
                        if use_buffers:
                            vertices=[[float('nan')]*3 for _ in range(3)]
                            normals=[[float('nan')]*3 for _ in range(3)]
                            result=facet.AskFacetDataOfTessellation(handle,index,vertices,normals)
                            if result is None:
                                result=vertices
                        # UF supplies the vertices first and normals second.
                        append(result[0] if len(result)==2 else result)
                finally:
                    facet.DeleteTessellation(handle)
        return '임시 면 분할 · 공차 %g mm' % _MESH_SETTINGS[0][0]

    def read_current():
        # GetFacetedBody returns the associated JT cache and upToDate.
        # Some releases do not expose JT vertices via UF.Facet. In that case
        # reject the mesh rather than converting JT or inventing triangles.
        for number,body in enumerate(bodies,1):
            pulse(report,label+' · 기존 분할 확인',number-1,len(bodies))
            model,current=body.GetFacetedBody()
            if model is None or not current or not model.Tag or getattr(model,'IsOccurrence',False):
                raise RuntimeError('최신 상태의 자체 솔리드 분할 데이터가 없습니다.')
            if getattr(getattr(model,'OwningPart',None),'Tag',part.Tag)!=part.Tag:
                raise RuntimeError('다른 부품의 분할 데이터입니다.')
            n=scalar(facet.AskNFacetsInModel(model.Tag))
            budget(n)
            # UF_FACET_NULL_FACET_ID is -1. Zero is a valid first facet.
            seen=set()
            fid=-1
            use_buffer=False
            stage=label+' · 솔리드 %d/%d' % (number,len(bodies))
            for i in range(n):
                if i%128==0:
                    pulse(report,stage,i,n,'삼각형')
                fid=scalar(facet.CycleFacets(model.Tag,fid))
                if type(fid) is not int or fid<0 or fid in seen:
                    raise RuntimeError('NX 분할 데이터가 중복되거나 누락되었습니다.')
                seen.add(fid)
                if not use_buffer:
                    try:
                        count,vertices=facet.AskVerticesOfFacet(model.Tag,fid)
                    except TypeError:
                        if scalar(facet.AskMaxFacetVerts(model.Tag))!=3:
                            raise RuntimeError('NX 꼭짓점 배열의 삼각형 크기를 확인할 수 없습니다.')
                        use_buffer=True
                if use_buffer:
                    vertices=[[float('nan')]*3 for _ in range(3)]
                    count=scalar(facet.AskVerticesOfFacet(model.Tag,fid,vertices))
                    if isinstance(count,(list,tuple)) and len(count)==2:
                        count,vertices=count
                if count!=3:
                    raise RuntimeError('삼각형 이외의 NX 분할 면이 있습니다.')
                append(vertices)
            if scalar(facet.CycleFacets(model.Tag,fid))!=-1:
                raise RuntimeError('NX 분할 면 수와 순회 결과가 다릅니다.')
        return '기존 최신 분할 데이터'

    errors=[]
    for reader in (read_faces,read_current):
        pulse(report,label,force=True)
        try:
            method=reader()
        except (StopRequested,_MeshTooLarge):
            raise
        except Exception as exc:
            errors.append(one_line(exc))
            # A later body may have failed. Never combine an incomplete
            # attempt with triangles acquired through the other API.
            data.clear()
            lo[:],hi[:]=[float('inf')]*3,[float('-inf')]*3
            continue
        n=len(data)//record.size
        pulse(report,label,n,n,'삼각형',True)
        if report is not None:
            report.row('미리보기','UF.Facet · %s · 솔리드 %d개 · 삼각형 %d개' % (method,len(bodies),n))
        return dict(data=data,triangles=n,bounds=lo+hi)
    raise RuntimeError('UF.Facet · '+' / '.join(errors))


def capture_mesh(part, uf, report, selected=None):
    """Read solid triangles in mm. Log any uncertainty about absolute coordinates."""
    try:
        bodies = list(selected) if selected is not None else [b for b in local_bodies(part) if b.IsSolidBody]
        if not bodies:
            raise RuntimeError('미리보기를 만들 자체 솔리드가 없습니다.')
        factor, frame = unit_factor(part), _mesh_wcs(part, uf, report)
        diagnostics = []
        for name, writer in (('UF.Std', _mesh_write_uf), ('STLCreator', _mesh_write_dex)):
            for chord, angle in _MESH_SETTINGS:
                pulse(report,getattr(report,'mesh_label','3D 생성')+' · %s · 공차 %g mm' % (name,chord),force=True)
                try:
                    with tempfile.TemporaryDirectory(prefix='NXmesh_') as folder:
                        path = os.path.join(folder, 'preview.stl')
                        writer(uf, bodies, path, chord/factor, angle, report)
                        pulse(report,getattr(report,'mesh_label','3D 생성')+' · 삼각형 확인',force=True)
                        use = _mesh_stl_frame(uf, bodies, path, frame, writer is _mesh_write_uf, report)
                        mesh = _read_mesh_stl(path, factor, use)
                    report.row('미리보기', '%s · 솔리드 %d개 · 공차 %g mm · 삼각형 %d개' %
                               (name, len(bodies), chord, mesh['triangles']))
                    return mesh
                except StopRequested:
                    raise
                except _MeshTooLarge as exc:
                    report.row('미리보기 공차', '%s · %g mm · %s' % (name, chord, exc))
                    if chord == _MESH_SETTINGS[-1][0]:
                        diagnostics.append(name + ' · ' + one_line(exc))
                        break
                except Exception as exc:
                    diagnostics.append(name + ' · ' + one_line(exc))
                    report.row('미리보기 진단', diagnostics[-1])
                    break
        if _read(uf,'Facet') is not None:
            try:
                return _mesh_direct(part,uf,bodies,factor,report)
            except StopRequested:
                raise
            except Exception as exc:
                diagnostics.append('UF.Facet · ' + one_line(exc))
                report.row('미리보기 진단',diagnostics[-1])
        raise RuntimeError(' / '.join(diagnostics))
    except StopRequested:
        raise
    except Exception as exc:
        raise RuntimeError('3D 미리보기 생성 실패 · ' + one_line(exc)) from exc


def review_item(src):
    return dict(name=os.path.basename(src),source=src,output='',report='',status='',message='',
                holes=0,blends=0,engravings=0,before=None,after=None,mesh_error='')


# NXCM1 is the existing launcher’s append-only comparison index.
def _review_publish(path, data):
    """Write the entire payload beside its target, then publish by rename."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb',dir=os.path.dirname(path),
                                         prefix='nxcmp_',suffix='.tmp',delete=False) as stream:
            tmp = stream.name
            if stream.write(data) != len(data):
                raise IOError('비교 데이터 저장 중 쓰기 오류')
        os.replace(tmp,path)
        tmp = None
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _review_field(value, limit):
    text = re.sub(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]', ' ', str(value))
    raw = text.encode('utf-8','replace')
    if len(raw) > limit:
        return (raw[:limit-3].decode('utf-8','ignore')+'…').encode('utf-8')
    return raw


class ReviewBook(object):
    """Publish live native 3D comparison data independently of CAD success."""
    def __init__(self, job, log):
        self.log = log
        self.number = 1
        self.original_ready = False
        self.mesh_problems = 0
        self.path = self.problem = self.notice = ''
        try:
            stem = time.strftime('NX_%y%m%d_%H%M%S')
            for n in range(1,10001):
                leaf = stem + ('' if n==1 else '_%02d'%n) + '_compare'
                self.folder = os.path.abspath(os.path.join(job['output_dir'],leaf))
                try:
                    os.mkdir(self.folder)
                    break
                except FileExistsError:
                    continue
            else:
                raise IOError('비교 폴더를 만들 수 없습니다.')
            index = os.path.join(self.folder,'review.nxcmp')
            with open(index,'xb') as out:
                out.write(b'NXCM1\t1\n' if job['preview'] else b'NXCM1\t0\n')
            self.path = index
        except Exception as exc:
            self._fail(exc)
            return
        self._note('비교 자료',self.path)
        mon = job.get('_monitor')
        if mon is not None:
            try:
                _review_publish(mon.live_path, self.path.encode('utf-8'))
            except Exception as exc:
                # The final job reply will still reference the index.
                self.notice = '실시간 비교 연결 실패 · 작업 후 비교 창을 열어주세요. ' + one_line(exc)
                self._note('실시간 비교 경고',self.notice)

    def _note(self, state, message):
        try:
            self.log.row(state,message)
        except Exception:
            pass  # A viewer diagnostic must never invalidate a saved PRT.

    def _fail(self, exc):
        self.problem = one_line(exc)
        self._note('비교 자료 오류',self.problem)

    def _append(self, raw):
        if len(raw)>6000:
            raise ValueError('비교 목록 행이 너무 깁니다.')
        # One writer per unique directory. The Win32 reader shares writes.
        with open(self.path,'ab') as out:
            if out.write(raw)!=len(raw):
                raise IOError('비교 목록 쓰기 오류')
            out.flush()

    def _asset(self, suffix, data):
        path = os.path.join(self.folder,'%08d.%s'%(self.number,suffix))
        _review_publish(path,data)

    def _save_mesh(self, suffix, mesh):
        n = mesh['triangles']
        if not (1<=n<=_MESH_LIMIT and len(mesh['data'])==36*n):
            raise ValueError('표시용 솔리드의 삼각형 개수가 올바르지 않습니다.')
        if any(abs(x)>1.e8 for x in mesh.get('bounds',())):
            raise ValueError('표시용 솔리드 좌표가 비교 창 범위를 초과합니다.')
        self._asset(suffix,mesh['data'])

    def _row(self, item, draft=False):
        flags = 0
        issues = [item['mesh_error']] if item.get('mesh_error') else []
        if item['before']:
            try:
                if not self.original_ready:
                    self._save_mesh('a',item['before'])
                    self.original_ready = True
                flags |= 1
            except Exception as exc:
                issues.append('원본 저장 실패 · '+one_line(exc))
        if not draft and item['after']:
            if item['after']=='same':
                if flags & 1:
                    flags |= 4
            else:
                try:
                    self._save_mesh('b',item['after'])
                    flags |= 2
                except Exception as exc:
                    issues.append('처리 후 형상 저장 실패 · '+one_line(exc))
        if issues:
            flags |= 16
            if not draft:
                self.mesh_problems += 1
                self._note('비교 자료 경고',item['name']+' · '+' · '.join(issues))
        message = ' · '.join(issues+[item['message']]) if issues else item['message']
        values = (self.number,item['status'],item['holes'],item['blends'],item['engravings'],
                  flags,item['name'],message,item['source'])
        limits = (8,20,12,12,12,3,768,2000,3072)
        self._append(b'\t'.join(_review_field(v,n)
                                for v,n in zip(values,limits))+b'\n')

    def draft(self,item):
        if self.problem:
            return
        pending=dict(item,status='working',after=None,
                     message='일체형 Foot을 포함한 Box 본체를 선택하세요.')
        try:
            self._row(pending,True)
        except Exception as exc:
            self._fail(exc)

    def add(self, item):
        if self.problem:
            return
        try:
            self._row(item)
            self.original_ready = False
            self.number += 1
        except Exception as exc:
            self._fail(exc)

    def finish(self,result):
        if not self.problem:
            try:
                self._append(('END\t%s\n'%result['status']).encode('ascii'))
            except Exception as exc:
                self._fail(exc)
        result['review'] = self.path
        if self.mesh_problems:
            result['message'] += '\n3D 표시 제한 %d개 · 비교 창에서 사유 확인' % self.mesh_problems
        if self.problem:
            result['message'] += '\n비교 자료 저장 실패 · '+self.problem
        elif self.notice:
            result['message'] += '\n'+self.notice
        return result


# ---------- Module-specific journal UI and reporting ----------
TITLE = 'NX Module 3.9.1'
def message(text, flags=0, title=TITLE):
    import ctypes as ct
    return ct.windll.user32.MessageBoxW(None, str(text), title, flags | 0x40000 | 0x10000)

def put_json(path, data):
    t = path+'.new'
    with io.open(t,'w',encoding='utf-8') as fp:
        json.dump(data,fp,ensure_ascii=False,allow_nan=False)
    os.replace(t,path)


class ModuleLog(object):
    def __init__(self, path, src):
        self.path = path
        self.monitor = RunMonitor(path,[src]) if path else None
        self.phase = 'NX 시작'
        self.saved_ip = ''
        self.warnings = []
        self.journal = []
    def row(self, state, msg='', c=None):
        if c is None or state=='실패':
            self.journal.append(str(state)+'  '+str(msg))
    def stage(self, text):
        self.phase = text
        self.row('진행',text)
        pulse(self,text,force=True)
    def warn(self,text):
        self.warnings.append(text)
        self.row('주의',text)


def settings_dialog(candidates,job,resume=False):
    """Native dialog in the NX process. Same form for Journal Play and run_journal."""
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL('user32',use_last_error=True)
    L=c.c_ssize_t
    H=w.HWND
    handler=c.WINFUNCTYPE(L,H,w.UINT,w.WPARAM,w.LPARAM)
    def bind(name,ret,*args):
        fn=getattr(u,name)
        fn.argtypes=args
        fn.restype=ret
        return fn
    send=bind('SendDlgItemMessageW',L,H,c.c_int,w.UINT,w.WPARAM,w.LPARAM)
    end=bind('EndDialog',w.BOOL,H,L)
    read=bind('GetDlgItemTextW',w.UINT,H,c.c_int,w.LPWSTR,c.c_int)
    dialog=bind('DialogBoxIndirectParamW',L,w.HINSTANCE,c.c_void_p,H,handler,w.LPARAM)
    getowner=bind('GetActiveWindow',H)
    def wide(text):
        return (text+'\0').encode('utf-16le')
    controls=[]
    def add(cls,ident,x,y,cx,cy,text='',style=0,ex=0):
        controls.append((cls,ident,x,y,cx,cy,text,0x50000000|style,ex))
    def label(x,y,cx,txt):
        add(0x82,65535,x,y,cx,12,txt,0x80)
    label(10,9,376,os.path.basename(job['input'])+'    →    '+os.path.basename(job['ip'])+'    +    '+os.path.basename(job['fem']))
    label(10,27,365,'저장된 이상화 파트에서 FEM만 생성합니다.' if resume else 'Box를 선택하세요. 같은 부품도 조립 위치별로 구분됩니다.')
    add(0x83,100,10,42,370,85,'',0x00b10101,0x200)
    fields=[('size',101,10,135,105,'목표 요소 크기 (mm)',8.0)]
    if not resume:
        fields.extend([('wall_mm',105,135,135,100,'벽·덮개 두께 (mm)',1.),
                       ('floor_mm',106,250,135,100,'바닥 두께 (mm)',1.)])
    for key,no,x,y,width,txt,default in fields:
        label(x,y,width,txt)
        add(0x81,no,x,y+13,77,15,'%g'%job.get(key,default),0x10080,0x200)
    label(10,174,370,'박스 여섯 면과 Foot을 2D 시트로 만듭니다. 두께 0은 예시값 1 mm를 사용합니다.')
    label(10,189,370,'작은 홀, 모서리 라운드와 내부 세부 형상은 생략합니다.')
    label(10,210,371,'최상위 조립품을 Master로 유지합니다. CAD 저장 후 FEM 생성 여부를 확인합니다.')
    label(10,224,371,'Foot 두께는 자동 설정됩니다. 재질과 해석 조건은 NX에서 지정하세요.')
    add(0x80,1,223,244,78,18,'형상 확인' if resume else '시트 만들기',0x10001)
    add(0x80,2,308,244,72,18,'취소',0x10000)
    data=bytearray(struct.pack('<IIHhhhh',0x80c808c0,0,len(controls),0,0,390,272))
    data.extend(b'\x00'*4+wide(TITLE)+struct.pack('<H',9)+wide('Malgun Gothic'))
    for cls,no,x,y,cx,cy,t,style,ex in controls:
        data.extend(b'\x00'*(-len(data)%4))
        data.extend(struct.pack('<IIhhhhHHH',style,ex,x,y,cx,cy,no,65535,cls)+wide(t)+b'\x00\x00')
    result={}
    @handler
    def proc(hwnd,msg,wp,lp):
        try:
            if msg==0x110:
                for item in candidates:
                    s=c.create_unicode_buffer(item['label'])
                    if send(hwnd,100,0x180,0,c.addressof(s))<0:
                        raise RuntimeError('Box 목록 표시 실패')
                send(hwnd,100,0x186,0,0)
                send(hwnd,100,0x194,1800,0)
                return 1
            if msg==0x10 or (msg==0x111 and wp & 65535==2):
                end(hwnd,0)
                return 1
            if msg==0x111 and wp & 65535==1:
                idx=send(hwnd,100,0x188,0,0)
                if not 0<=idx<len(candidates):
                    return 1
                for key,no,x,y,width,txt,default in fields:
                    b=c.create_unicode_buffer(200)
                    read(hwnd,no,b,len(b))
                    try:
                        val=float(b.value.replace(',','.'))
                        if not math.isfinite(val) or val<0 or (key=='size' and val<=0):
                            raise ValueError
                    except ValueError:
                        message(txt+' 값을 확인하세요.',48)
                        return 1
                    result[key]=val or 1.
                result['index']=idx
                end(hwnd,1)
                return 1
        except Exception as e:
            result['error']=one_line(e)
            end(hwnd,0)
            return 1
        return 0
    raw=c.create_string_buffer(bytes(data))
    code=dialog(None,raw,getowner(),proc,0)
    if code<0 or 'error' in result:
        raise RuntimeError(result.get('error') or '설정 창을 열 수 없습니다. Win32 %d'%c.get_last_error())
    if not code:
        raise StopRequested('사용자가 취소했습니다.')
    selected=candidates[result.pop('index')]
    job.update(result)
    return selected


# ---------- One master, no per-part queue ----------
def solids_of(part):
    return [b for b in local_bodies(part) if b.IsSolidBody]


def _local_parts(folder,report):
    """Index names only. NX opens exactly the members used by the assembly."""
    paths=[folder]
    index=collections.defaultdict(list)
    todo=collections.deque([folder])
    recurse=os.path.dirname(folder)!=folder
    seen=set()
    while todo:
        directory=todo.popleft()
        key=_native_path(directory)
        if key in seen:
            continue
        seen.add(key)
        pulse(report,'입력 폴더의 참조 PRT 확인',len(seen),unit='폴더')
        sub=[]
        has_parts=False
        try:
            with os.scandir(directory) as entries:
                for e in entries:
                    if e.name.lower().endswith('.prt') and e.is_file():
                        index[e.name.casefold()].append(e.path)
                        has_parts=True
                    elif recurse and e.is_dir(follow_symlinks=False):
                        # Skip junctions and symbolic links into other projects.
                        if os.name!='nt' or not getattr(e.stat(follow_symlinks=False),'st_file_attributes',0)&0x400:
                            sub.append(e.path)
        except OSError as exc:
            report.row('참조 검색 제외',directory+' · '+one_line(exc))
        if has_parts and directory!=folder:
            paths.append(directory)
        todo.extend(sorted(sub,key=str.casefold))
    report.row('자동 참조','입력 폴더 '+folder+' · PRT 하위 폴더 %d개'%(len(paths)-1))
    return paths,index


def _check_references(part,folder,index,report):
    # An NX session can have a component of the same name already loaded.
    # Check actual prototypes including nested assemblies before selecting CAD.
    root=_read(_read(part,'ComponentAssembly'),'RootComponent')
    if root is None:
        return
    pending=list(root.GetChildren())
    seen=set()
    matches=set()
    external=set()
    while pending:
        c=pending.pop()
        if _read(c,'IsSuppressed',False):
            continue
        tag=_read(c,'Tag',id(c))
        if tag in seen:
            continue
        seen.add(tag)
        pulse(report,'ASSY 내부 PRT 경로 확인',len(seen),unit='개')
        proto=c.Prototype
        actual=_read(proto,'FullPath','')
        if not actual:
            raise MissingPart('하위 PRT를 찾을 수 없습니다. '+str(_read(c,'DisplayName',''))+' · '+folder)
        if not _read(proto,'IsFullyLoaded',True):
            raise MissingPart('참조 PRT가 부분 로드 상태입니다. '+actual)
        choices=index.get(os.path.basename(actual).casefold(),[])
        if choices:
            direct=[p for p in choices if os.path.dirname(p)==folder]
            preferred=direct or choices
            if len(preferred)>1:
                raise RuntimeError('여러 하위 폴더에 같은 이름의 참조 PRT가 있습니다. 사용할 파일을 입력 폴더에 두세요. '+
                                   ' / '.join(preferred[:3]))
            expected=preferred[0]
            if _native_path(actual)!=_native_path(expected):
                raise RuntimeError('같은 이름의 다른 PRT가 로드됐습니다. NX에서 해당 조립품을 닫고 다시 실행하세요. '+
                                   '입력 폴더 파일 '+expected+' · NX 로드 파일 '+actual)
            matches.add(actual)
        else:
            external.add(actual)
        pending.extend(c.GetChildren())
    for path in sorted(matches|external):
        report.row('참조 PRT',path)
    summary='PRT 자동 참조 · 입력 폴더 및 하위 %d개 · 외부 참조 %d개'%(len(matches),len(external))
    report.row('ASSY 자동 참조',summary)
    viewer=_read(report,'viewer')
    if viewer is not None:
        viewer.meta['notice']=summary
    if external and callable(_read(report,'warn')):
        report.warn('입력 폴더에 없는 부품 %d개는 기존 NX 참조에서 읽었습니다. %s'%(
                    len(external),' / '.join(sorted(external)[:2])))


def open_design(session,path,report):
    parts=session.Parts
    folder=os.path.dirname(os.path.abspath(path))
    prior=_by_path(session,path)
    if _read(prior,'IsModified',False):
        raise RuntimeError('저장하지 않은 변경이 있는 파트입니다. '+path)
    paths,index=_local_parts(folder,report)
    problem=None
    modes=['검색 폴더','기존 NX 설정','저장 당시 경로']
    if _read(_enum_group(NXOpen,'LoadOptions','LoadMethod'),'FromDirectory') is not None:
        modes.insert(1,'같은 폴더')
    for mode in modes:
        part=None
        try:
            with load_method(session,mode,folder,'',report,paths[1:]):
                with _temporary_load_options(parts.LoadOptions,report) as (_,change):
                    change('ComponentsToLoad',_enum_group(NXOpen,'LoadOptions','LoadComponents').All)
                    change('PartLoadOption',_enum_group(NXOpen,'LoadOptions','LoadOption').FullyLoad)
                    if prior is not None:
                        part=_show_part(session,prior,report)
                    else:
                        part,status=parts.OpenDisplay(path)
                        verify_rows(load_rows(status,report),mode,report)
                        part=ensure_copy(session,path)
                    verify_rows(load_rows(parts.EnsurePartsLoadedFully([part],True),report),mode,report)
                    if not _read(part,'IsFullyLoaded',True):
                        raise RuntimeError('어셈블리가 부분 로드 상태입니다.')
                    _check_references(part,folder,index,report)
                    return part
        except Exception as exc:
            if prior is None and part is not None and not _read(part,'IsModified',False):
                try:
                    close_copy(part)
                except Exception as close_error:
                    raise RuntimeError(one_line(exc)+' · 조립품 정리 실패 '+one_line(close_error)) from exc
            if _read(exc,'nx_option_restore_error'):
                raise
            if not isinstance(exc,(MissingPart,OptionUnavailable)):
                if not is_missing(_read(exc,'ErrorCode'),one_line(exc)):
                    raise
                exc=MissingPart(one_line(exc))
            report.row('참조 재시도',mode+' · '+one_line(exc))
            problem=problem if isinstance(problem,MissingPart) else exc
    raise RuntimeError('어셈블리 참조 로드 실패 · 검색 시작 '+folder+' · '+str(problem))


def find_occurrence(session,uf,comp,body):
    if comp is None:
        return body
    try:
        occ=comp.FindOccurrence(body)
    except Exception:
        occ=None
    if occ is None:
        occ=_native_tag_object(session,uf.Assem.FindOccurrence(comp.Tag,body.Tag))
    if occ is None or not _read(occ,'IsOccurrence',False) or _tag_value(occ.Prototype)!=body.Tag:
        raise RuntimeError('선택한 Box의 배치 바디를 찾지 못했습니다. NX Reference Set을 확인하세요.')
    owner=_read(occ,'OwningComponent')
    if owner is not None and owner.Tag!=comp.Tag:
        raise RuntimeError('Box의 배치 위치가 일치하지 않습니다.')
    return occ


def rank_name(text):
    tokens=re.findall(r'[A-Z]+|[가-힣]+',text.upper())
    if any(t in tokens for t in ('COVER','PCB','PWB','PCBA','SPACER','BLOCK','WALL','SCREW',
            'INSERT','NUT','BOLT','WASHER','CONNECTOR','FASTENER','LID','기판','커버','스페이서','볼트','블록')):
        return -5
    if any(t in text.upper() for t in ('BOX','HOUSING','박스','하우징')):
        return 5
    if any(t in tokens for t in ('CHASSIS','ENCLOSURE','CASE','BASE','바닥','케이스')):
        return 3
    return 0


def box_candidates(uf,master,model,report):
    rows=[]
    def visit(part,comp,labels):
        pulse(report,'조립 위치별 Box 후보 확인',len(rows),unit='개')
        if not part.IsFullyLoaded or _read(part,'IsModified',False):
            raise RuntimeError('완전 로드 및 저장이 필요한 구성품입니다. '+labels[-1])
        bodylist=solids_of(part)
        for i,body in enumerate(bodylist):
            bname=_text(_read(body,'Name')) or 'Solid %d'%(i+1)
            score=rank_name(' '.join([labels[-1],os.path.basename(part.FullPath),bname]))
            # Sort by likely housing role without hiding other referenced PRTs.
            try:
                box=model.AskBoundingBox(body.Tag)
                volume=abs(product3(delta(box[3:],box[:3])))*unit_factor(part)**3
            except Exception:
                volume=0.
            title=('Box 후보' if score>0 else '직접 확인')+'   |   '+'  /  '.join(labels)+'   ·   '+bname
            rows.append(dict(label=title,score=score,volume=volume,comp=comp,bodies=[body]))
        children=direct_components(part) if comp is None else comp.GetChildren()
        for i,child in enumerate(children):
            if child.IsSuppressed:
                continue
            proto=child.Prototype
            name=child.DisplayName
            if proto is None:
                raise RuntimeError('참조 파트가 로드되지 않았습니다. '+name)
            filename=os.path.basename(proto.FullPath)
            label=filename if name.casefold() in (filename.casefold(),os.path.splitext(filename)[0].casefold()) else name+' · '+filename
            visit(proto,child,labels+['%s [%d]'%(label,i+1)])
    visit(master,None,[os.path.basename(master.FullPath)])
    if not rows and not getattr(report,'viewer',None):
        raise RuntimeError('선택 가능한 Box 솔리드를 찾지 못했습니다. 참조 경로와 부품 이름을 확인하세요.')
    return sorted(rows,key=lambda r:(-r['score'],-r['volume'],r['label']))


def blank_master(ref,report):
    try:
        ref.Blank()
    except Exception as exc:
        report.warn('Master 표시 숨김 실패 · FEM에는 재생성한 바디만 사용합니다. '+one_line(exc))


# ---------- Live before / after display for the 3.7 desktop ----------
# All NX objects stay on the journal thread. The launcher sees only immutable
# NXCM1 review buffers and a session-specific request. No CAD is read from the viewer.
def _mesh_join(items):
    count=sum(x['triangles'] for x in items)
    if count>_MESH_LIMIT or not count:
        raise RuntimeError('표시할 삼각형 수가 허용 범위를 벗어났습니다. %d'%count)
    return dict(data=b''.join(x['data'] for x in items),triangles=count,
                bounds=[(min if i<3 else max)(x['bounds'][i] for x in items) for i in range(6)])


def _solid_position(uf,body,mesh,factor):
    model=_read(uf,'Modeling') or _read(uf,'Modl')
    query=_read(model,'AskBoundingBox')
    if not callable(query):
        return
    try:
        bb=scaled(query(body.Tag),factor)
    except Exception:
        return
    if len(bb)==6:
        # UF boxes can be loose, but cannot exclude vertices of the occurrence.
        margin=max(.2, max(bb[k+3]-bb[k] for k in XYZ)*.002)
        if any(mesh['bounds'][k]<bb[k]-margin or mesh['bounds'][k+3]>bb[k+3]+margin for k in XYZ):
            raise RuntimeError('미리보기와 원본의 조립 위치가 일치하지 않습니다.')


def _occurrence_mesh(master,uf,body,report):
    try:
        mesh=capture_mesh(master,uf,report,[body])
        _solid_position(uf,body,mesh,unit_factor(master))
        return mesh
    except StopRequested:
        raise
    except Exception as exc:
        if not _read(body,'IsOccurrence',False):
            raise
        report.row('배치 바디 표시 재시도',one_line(exc))
        # Some versions export occurrences in prototype coordinates.
        part=body.Prototype.OwningPart
        frame=occurrence_frame(master,uf,body,part)
        mesh=capture_mesh(part,uf,report,[body.Prototype])
        if frame is not None:
            mesh=transform_mesh(mesh,frame,report)
        _solid_position(uf,body,mesh,unit_factor(master))
        return mesh


class LiveReview(object):
    def __init__(self,report,src):
        self.report=report
        self.jobfile=report.path
        self.item=review_item(src)
        self.book=ReviewBook(dict(output_dir=os.path.dirname(report.path),preview=False,
                                  _monitor=report.monitor),report)
        if self.book.problem:
            raise RuntimeError(self.book.problem)
        self.meta=dict(groups=[],candidates=[],solids=[],omitted=[],info='',summary='',notice='')
        self.sequence=0
    def event(self,stage,wait=False):
        self.sequence+=1
        data=dict(self.meta,phase=stage,seq=self.sequence,token=uuid.uuid4().hex,
                  warnings=self.report.warnings,wait=wait)
        put_json(self.jobfile+'.view.json',data)
        if not wait:
            return
        filename=self.jobfile+'.reply.'+data['token']
        while not os.path.isfile(filename):
            if stopped(self.report):
                raise StopRequested('사용자가 중지했습니다.')
            try:
                if time.time()-os.path.getmtime(self.jobfile+'.alive')>120:
                    raise StopRequested('비교 창과 연결이 끊겼습니다.')
            except OSError:
                pass
            time.sleep(.12)
        with io.open(filename,encoding='utf-8') as fp:
            command=json.load(fp)
        if command.get('token')!=data['token'] or command.get('phase')!=stage:
            raise RuntimeError('잘못된 3D 검토 요청입니다.')
        return command
    def before(self,session,master,uf,rows):
        self.report.stage('입력 조립품 3D 읽기')
        self.report.mesh_label='원본 조립품'
        todo=[]
        def collect(part,comp):
            for b in solids_of(part):
                todo.append((comp,b))
            for c in (direct_components(part) if comp is None else comp.GetChildren()):
                if not c.IsSuppressed and c.Prototype is not None:
                    collect(c.Prototype,c)
        collect(master,None)
        group_ids={}
        meshes=[]
        n=0
        for i,(comp,b) in enumerate(todo):
            name=(comp.DisplayName if comp else os.path.basename(master.FullPath))
            pulse(self.report,'원본 조립품 3D · '+name,i,len(todo),'개')
            try:
                occ=find_occurrence(session,uf,comp,b)
                data=_occurrence_mesh(master,uf,occ,self.report)
            except StopRequested:
                raise
            except Exception as exc:
                self.meta['omitted'].append(name)
                self.report.row('표시 제외',name+' · '+one_line(exc))
                continue
            n+=data['triangles']
            if n>_MESH_LIMIT:
                raise RuntimeError('조립품 3D 표시 한도를 초과했습니다. 최대 %s개 삼각형'%format(_MESH_LIMIT,','))
            group_ids[(_read(comp,'Tag'),b.Tag)]=len(meshes)
            meshes.append(data)
            self.meta['groups'].append(dict(name=name,count=data['triangles']))
        if not meshes:
            raise RuntimeError('원본 조립품의 3D를 읽지 못했습니다. NX 진단 로그를 확인하세요.')
        for row in rows:
            ids=[group_ids.get((_read(row['comp'],'Tag'),b.Tag)) for b in row['bodies']]
            self.meta['candidates'].append(dict(label=row['label'],ids=ids if None not in ids else []))
        if self.meta['omitted']:
            self.report.warn('원본 3D에서 솔리드 %d개 표시 누락 · %s'%(len(self.meta['omitted']),', '.join(self.meta['omitted'][:4])))
        self.item['before']=_mesh_join(meshes)
        self.book.draft(self.item)
        if not self.book.original_ready or self.book.problem:
            raise RuntimeError('원본 3D 비교 데이터 기록 실패 · '+self.book.problem)
        self.event('original')
    def choose(self,rows,job,resume):
        self.meta['resume']=resume
        self.report.stage('원본 3D 검토 및 설정 대기')
        if not resume and not any(c['ids'] for c in self.meta['candidates']):
            raise RuntimeError('화면에서 확인할 수 있는 Box 후보가 없습니다.')
        reply=self.event('select',True)
        if reply.get('action')!='start':
            raise StopRequested('사용자가 취소했습니다.')
        size=float(reply['size'])
        if not math.isfinite(size) or size<=0:
            raise ValueError('목표 요소 크기를 확인하세요.')
        job['size']=size
        if not resume:
            for key,wire in (('wall_mm','step_mm'),('floor_mm','pocket_mm')):
                value=float(reply.get(wire,0.))
                if not math.isfinite(value) or value<0:
                    raise ValueError('벽과 바닥의 셸 두께를 확인하세요.')
                job[key]=value or 1.
            index=int(reply['index'])
            if not 0<=index<len(rows) or not self.meta['candidates'][index]['ids']:
                raise RuntimeError('선택된 Box의 미리보기와 원본이 일치하지 않습니다.')
            self.meta['index']=index
            return rows[index]
    def after(self,ip,uf,bodies,info):
        self.report.stage('저장된 PRT의 Box와 Foot 시트 확인')
        self.report.mesh_label='이상화 결과'
        # Use the actual verified sheet edges. The STL writer only accepts solids.
        model=_read(uf,'Modeling') or _read(uf,'Modl')
        grid=read_box(ip,bodies,model,self.report)
        data=[]
        for i,(b,tile) in enumerate(zip(grid.sheet_bodies,grid.tiles)):
            pulse(self.report,'시트 미리보기',i,len(bodies),'개')
            corners=[grid.world(p) for p in _sheet_corners(tile)]
            lo,hi=bounds_of(corners)
            coords=[x for j in (0,1,2,0,2,3) for x in corners[j]]
            data.append(dict(data=struct.pack('<18f',*coords),triangles=2,bounds=lo+hi))
            self.meta['solids'].append(dict(name=b.Name,count=2))
        self.item.update(after=_mesh_join(data),status='ok',message=info,output=ip.FullPath)
        self.book.add(self.item)
        self.book.finish(dict(status='ok',message=''))
        if self.book.problem or self.book.mesh_problems:
            raise RuntimeError('이상화 결과 3D 기록 오류 · '+self.book.problem)
        self.meta.update(info=info,changes={})
        self.event('pair')
    def approve(self,grid,plan):
        self.meta.update(volume=plan['area'],elements=len(plan['elements']),nodes=len(plan['points']),
                         aspect=plan['aspect'],summary=mesh_summary(plan))
        reply=self.event('review',True)
        if reply.get('action') not in ('approve','cad'):
            raise StopRequested('승인 요청을 취소했습니다.')
        return reply['action']=='approve'


# ---------- Analytic NX geometry. Distances in mm, coordinates in assembly space. ----------
XYZ=range(3)
def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def as_xyz(p):
    return (float(p.X),float(p.Y),float(p.Z))


def axis_sign(v):
    v=unit(v)
    return tuple(-x for x in v) if v[max(XYZ,key=lambda i:abs(v[i]))]<0 else v


def infer_frame(planes):
    weights=collections.Counter()
    vectors={}
    for p,n,weight in planes:
        v=axis_sign(n)
        key=tuple(round(x,6) for x in v)
        if dot(v,v)>.99:
            weights[key]+=weight
            vectors[key]=v
    for key,_ in weights.most_common():
        z=vectors[key]
        for other,_ in weights.most_common():
            v=vectors[other]
            if abs(dot(v,z))<1.e-6:
                y=unit(cross(z,v))
                x=unit(cross(y,z))
                return (x,y,z)
    raise RuntimeError('서로 직교하는 Box 기준면을 찾지 못했습니다.')


def product3(t):
    return t[0]*t[1]*t[2]


def at(cell,a,value):
    return cell[:a]+(value,)+cell[a+1:]


def merged_levels(values):
    levels=[]
    for x in sorted(values):
        if not levels or x-levels[-1]>EPS:
            levels.append(x)
    if len(levels)<2:
        raise RuntimeError('Box의 외곽 치수를 결정하지 못했습니다.')
    return levels


class Grid(object):
    def __init__(self,axes,levels,cells=()):
        self.axes=axes
        self.levels=levels
        self.cells=set(cells)
        if abs(dot(axes[0],cross(axes[1],axes[2]))-1)>1.e-7:
            raise RuntimeError('오른손 좌표계 확인 실패')
    def shape(self):
        return tuple(len(v)-1 for v in self.levels)
    def world(self,p):
        return tuple(sum(self.axes[j][i]*p[j] for j in XYZ) for i in XYZ)
    def lower(self,c):
        return tuple(self.levels[i][c[i]] for i in XYZ)
    def lengths(self,c):
        return tuple(self.levels[i][c[i]+1]-self.levels[i][c[i]] for i in XYZ)
    def volume(self):
        return math.fsum(product3(self.lengths(c)) for c in self.cells)
    def validate(self):
        if not self.cells:
            raise RuntimeError('Box의 내부 재료 영역이 비어 있습니다.')
        if any(b-a<=EPS for v in self.levels for a,b in zip(v,v[1:])):
            raise RuntimeError('0 두께 또는 지나치게 얇은 구간이 있습니다.')
        visited=set()
        todo=[next(iter(self.cells))]
        while todo:
            c=todo.pop()
            if c in visited:
                continue
            visited.add(c)
            for a in XYZ:
                for d in (-1,1):
                    n=at(c,a,c[a]+d)
                    if n in self.cells and n not in visited:
                        todo.append(n)
        if len(visited)!=len(self.cells):
            raise RuntimeError('면으로 이어지지 않는 솔리드가 있습니다. Box 선택과 접합면을 확인하세요.')


# The original silhouette is measured in prototype coordinates in mm.
IDENTITY = ((1.,0.,0.), (0.,1.,0.), (0.,0.,1.))


def project(p, axes):
    return tuple(dot(p,v) for v in axes)


def bounds_of(points):
    points=list(points)
    return tuple(map(min,zip(*points))),tuple(map(max,zip(*points)))


def analytic_faces(body,model,factor,report):
    records=[]
    faces=list(body.GetFaces())
    for i,face in enumerate(faces):
        if i%50==0:
            pulse(report,'생성된 블록 평면 확인',i,len(faces),'면')
        kind,p,n,bb,_,_,_=model.AskFaceData(face.Tag)
        if kind!=PLANE:
            continue
        vertices=[scaled(as_xyz(v),factor) for e in face.GetEdges() for v in e.GetVertices()]
        if len(vertices)<3:
            continue
        low,high=bounds_of(vertices)
        lengths=sorted(delta(high,low))
        if lengths[1]>EPS:
            records.append((scaled(p,factor),unit(n),lengths[1]*lengths[2],vertices))
    return records


# Project the selected solid along three local axes. A ray records all depths
# so the outer contour and material thickness can be estimated independently.
# Each ray has one vote regardless of the number of CAD faces or facet density.
OUTLINE_SAMPLES=35


def outline_frame(mesh,report):
    """Area-weighted facet directions, including rotated and fragmented parts."""
    bins={}
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if not i%4096:
            pulse(report,'전체 외곽의 주 방향 추정',i,mesh['triangles'],'면')
        normal=cross(delta(v[3:6],v[:3]),delta(v[6:],v[:3]))
        area=math.sqrt(dot(normal,normal))
        if area<1.e-12:
            continue
        if normal[max(XYZ,key=lambda a:abs(normal[a]))]<0:
            normal=scaled(normal,-1.)
        key=tuple(round(n/area,2) for n in normal)
        acc=bins.setdefault(key,[0.,0.,0.,0.])
        acc[0]+=area
        for j in XYZ:
            acc[j+1]+=normal[j]
    if not bins:
        raise RuntimeError('선택한 바디의 표시 삼각형에 유효 면적이 없습니다.')
    ranked=sorted(bins.values(),reverse=True)[:60]
    z=unit(ranked[0][1:])
    # Prefer an orthogonal family. For inclined walls use the projection of
    # the largest remaining family into the transverse plane.
    vectors=[unit(row[1:]) for row in ranked[1:]]
    x=next((v for v in vectors if abs(dot(z,v))<.015),None)
    if x is None:
        x=next((v for v in vectors if abs(dot(z,v))<.85),
               min(IDENTITY,key=lambda v:abs(dot(v,z))))
    y=unit(cross(z,x))
    return unit(cross(y,z)),y,z


def _outline_bounds(mesh,axes,report):
    lo=[float('inf')]*3
    hi=[-float('inf')]*3
    for i,(x,y,z) in enumerate(struct.iter_unpack('<3f',mesh['data'])):
        if i%16384==0:
            pulse(report,'외곽 범위 확인',i,mesh['triangles']*3,'점')
        for a,(u,v,w) in enumerate(axes):
            q=u*x+v*y+w*z
            if q<lo[a]:
                lo[a]=q
            if q>hi[a]:
                hi[a]=q
    if any(not math.isfinite(h-l) or h-l<=EPS for l,h in zip(lo,hi)):
        raise RuntimeError('선택한 Box의 3차원 외곽 범위를 확인하세요.')
    return lo,hi


def _project_triangle(p,q,r,a,lo,step,buffer):
    """Rasterize a triangle in a local orthographic view, retaining depth."""
    b,c=(a+1)%3,(a+2)%3
    u=(p[b]-lo[b])/step[b]-.5
    v=(p[c]-lo[c])/step[c]-.5
    s,t=(q[b]-p[b])/step[b],(q[c]-p[c])/step[c]
    m,n=(r[b]-p[b])/step[b],(r[c]-p[c])/step[c]
    det=s*n-m*t
    if abs(det)<1.e-10:
        return
    size=OUTLINE_SAMPLES
    left=max(0,math.ceil(u+min(0,s,m)-1.e-8))
    right=min(size-1,math.floor(u+max(0,s,m)+1.e-8))
    bottom=max(0,math.ceil(v+min(0,t,n)-1.e-8))
    top=min(size-1,math.floor(v+max(0,t,n)+1.e-8))
    if left>right or bottom>top:
        return
    du,dv=q[a]-p[a],r[a]-p[a]
    for j in range(bottom,top+1):
        for i in range(left,right+1):
            x=((i-u)*n-(j-v)*m)/det
            y=((j-v)*s-(i-u)*t)/det
            if x>=-1.e-8 and y>=-1.e-8 and x+y<=1.+1.e-8:
                buffer[size*j+i].append(p[a]+du*x+dv*y)


def _outline_views(mesh,axes,lo,hi,tol,report):
    size=OUTLINE_SAMPLES
    step=[(hi[k]-lo[k])/size for k in XYZ]
    buffers=[[[] for _ in range(size*size)] for a in XYZ]
    limits=[{} for a in XYZ]
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if i%2048==0:
            pulse(report,'정면·측면·평면 외곽 투영',i,mesh['triangles'],'면')
        p,q,r=(project(v[k:k+3],axes) for k in (0,3,6))
        for a in XYZ:
            _project_triangle(p,q,r,a,lo,step,buffers[a])
            # Track ends of supported planes, not individual face boundaries.
            if max(p[a],q[a],r[a])-min(p[a],q[a],r[a])<tol*.1:
                key=round((p[a]+q[a]+r[a])/(3*tol))
                if key not in limits[a]:
                    limits[a][key]=[list(p),list(p)]
                l,h=limits[a][key]
                for k in XYZ:
                    l[k]=min(l[k],p[k],q[k],r[k])
                    h[k]=max(h[k],p[k],q[k],r[k])
    views=[]
    for a,buffer in enumerate(buffers):
        rows=[]
        for idx,depths in enumerate(buffer):
            if not depths:
                continue
            depths.sort()
            hits=[depths[0]]
            for v in depths[1:]:
                if v-hits[-1]>tol:
                    hits.append(v)
            uvw=[0.]*3
            uvw[(a+1)%3]=(idx%size+.5)/size
            uvw[(a+2)%3]=(idx//size+.5)/size
            rows.append((uvw,hits))
        views.append(rows)
    return views,limits


def _median(values):
    return sorted(values)[len(values)//2]


def _peak(values,tol,ratio=.08,side=0):
    """Dominant depth of a visible surface. A gentle taper has no single peak."""
    if not values:
        return None
    bins=collections.defaultdict(list)
    for v in values:
        bins[round(v/tol)].append(v)
    group=max(bins.values(),key=lambda items:(len(items),side*items[0]))
    if len(group)<ratio*len(values):
        return None
    return _median(group)


def _central(rows,a):
    return [hits for pos,hits in rows if all(.18<pos[k]<.82 for k in XYZ if k!=a)]


def _broad_span(views,lo,hi,a):
    """Approximate limits of the full-width body, independent of tall feet/ribs."""
    size=OUTLINE_SAMPLES
    profile=[0.]*size
    for k in XYZ:
        if a==k:
            continue
        for pos,hits in views[k]:
            profile[int(pos[a]*size)]+=(hits[-1]-hits[0])/(hi[k]-lo[k])
    threshold=.55*max(profile)
    rows=[i for i,v in enumerate(profile) if v>=threshold]
    # For a forest of columns only the floor may be continuous. A narrow
    # band alone is insufficient evidence to trim the rest of the housing.
    if len(rows)<size/4:
        return lo[a],hi[a]
    step=(hi[a]-lo[a])/size
    return lo[a]+rows[0]*step,lo[a]+(rows[-1]+1)*step


def _opening(views,lo,hi,spans):
    # Look for a broad cap at one end and free space at the opposite end.
    # Holes, bosses and ribs only affect rays passing directly through them.
    scores=[]
    for a in XYZ:
        start,end=spans[a]
        length=end-start
        central=_central(views[a],a)
        for sign in (1,-1):
            gap=0.
            for hits in central:
                lower=max(0.,min(1.,(hits[0]-start)/length))
                upper=max(0.,min(1.,(end-hits[-1])/length))
                support,air=(lower,upper) if sign>0 else (upper,lower)
                gap+=max(0.,air-support-.10)
            scores.append((gap/(OUTLINE_SAMPLES*.64)**2,-length,sign,a))
    score,_,sign,a=max(scores)
    if score<.08:
        # Very dense or capped parts: choose the broadest base, with the
        # principal axis pointing upwards unless a near-base flange suggests
        # the other end. Do not refuse an otherwise usable silhouette.
        a=min(XYZ,key=lambda k:spans[k][1]-spans[k][0])
        sign=1
        ends=[0.,0.]
        for k in XYZ:
            if k==a:
                continue
            for pos,hits in views[k]:
                if pos[a]<.25 or pos[a]>.75:
                    ends[int(pos[a]>.75)]+=(hits[-1]-hits[0])/(hi[k]-lo[k])
        if ends[1]>1.04*ends[0]:
            sign=-1
    return a,sign,score


def _edge_depths(rows,side,lo,hi,tol):
    outer=[hits[0] if side<0 else hits[-1] for hits in rows]
    limit=lo if side<0 else hi
    width=hi-lo
    near=[d for d in outer if abs(d-limit)<.43*width]
    level=_peak(near,tol,side=side)
    if level is None:
        level=limit
    widths=[]
    for hits in rows:
        if len(hits)<2:
            continue
        edge,inner=(hits[0],hits[1]) if side<0 else (hits[-1],hits[-2])
        if abs(edge-level)<2*tol and tol<abs(edge-inner)<.32*width:
            widths.append(abs(inner-edge))
    thick=_peak(widths,tol,.16)
    if len(widths)<max(3,.035*len(rows)):
        thick=None
    return level,thick


def clip(poly,axis,level,side):
    """Keep a polygon in the chosen half-space, including plane intersections."""
    out=[]
    if poly:
        a=poly[-1]
        for b in poly:
            left=(a[axis]-level)*side>=0.
            right=(b[axis]-level)*side>=0.
            if left!=right:
                t=(level-a[axis])/(b[axis]-a[axis])
                out.append(at(tuple(a[k]+t*(b[k]-a[k]) for k in XYZ),axis,level))
            if right:
                out.append(b)
            a=b
    return out


class Patches(object):
    """Weld only vertices beyond the wall. The wall cannot bridge two feet."""
    def __init__(self,axis,level,side,tol):
        self.axis,self.level,self.side,self.tol=axis,level,side,tol
        self.parent=[]
        self.vertex={}
        self.polys=[]

    def root(self,i):
        while self.parent[i]!=i:
            self.parent[i]=self.parent[self.parent[i]]
            i=self.parent[i]
        return i

    def add(self,triangle):
        a,h,s=self.axis,self.level,self.side
        outer=[p for p in triangle if (p[a]-h)*s>self.tol]
        if not outer:
            return
        index=len(self.parent)
        self.parent.append(index)
        self.polys.append(clip(triangle,a,h,s))
        for v in outer:
            previous=self.vertex.setdefault(v,index)
            self.parent[self.root(previous)]=self.root(index)

    def groups(self):
        parts=collections.defaultdict(list)
        for i,p in enumerate(self.polys):
            parts[self.root(i)].append(p)
        return list(parts.values())


def _box_edge(views,limits,lo,hi,spans,up,side,tol):
    # Snap the broad band to a visible face. A tall isolated post can set
    # an extreme coordinate but cannot set the height of the entire case.
    extent=spans[up]
    end=extent[int(side>0)]
    band=max(.14*(extent[1]-extent[0]),1.2*(hi[up]-lo[up])/OUTLINE_SAMPLES)
    values=[hits[0 if side<0 else -1] for _,hits in views[up]]
    depth=_peak([q for q in values if abs(q-end)<=band],tol,side=side)
    if depth is not None:
        return depth
    # Thin rims and dividers can fall between sample rays.
    faces=[(p[up]+q[up])*.5 for p,q in limits[up].values()
           if all(q[k]-p[k]>.45*(spans[k][1]-spans[k][0]) for k in XYZ if k!=up)]
    return min(faces,key=lambda d:abs(d-end)) if faces else end


def _base_section(tri,z):
    # Interpolate from the same end on neighboring triangles, so the two
    # section segments share a vertex even when the triangle order differs.
    section=[]
    for a,b in zip(tri,tri[1:]+tri[:1]):
        if a[2]>b[2]:
            a,b=b,a
        if a[2]<=z<b[2]:
            t=(z-a[2])/(b[2]-a[2])
            section.append((a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1]),z))
    return section


def _pad_height(tops,lo,hi,tol):
    # Vote by actual projected area inside this footprint. A through-hole,
    # bevel, raised fastener or many tiny facets must not define pad height.
    area=collections.Counter()
    height={}
    for z,p,q,poly in tops:
        if any(p[a]>=hi[a] or q[a]<=lo[a] for a in (0,1)):
            continue
        for a in (0,1):
            poly=clip(clip(poly,a,lo[a],1),a,hi[a],-1)
        if len(poly)<3:
            continue
        key=round(z/tol)
        area[key]+=abs(sum((a[0]-lo[0])*(b[1]-lo[1])-(a[1]-lo[1])*(b[0]-lo[0])
                           for a,b in zip(poly,poly[1:]+poly[:1])))*.5
        height[key]=z
    if area:
        # Prefer the first substantial shelf. A connector passing above the
        # foot may cover the entire footprint again at a different height.
        threshold=max(.08*(hi[0]-lo[0])*(hi[1]-lo[1]),.20*max(area.values()))
        return min((height[k] for k in area if area[k]>=threshold),default=None)


def _base_pads(mesh,axes,lo,hi,tol,report):
    size=delta(hi,lo)
    minimum=max(4*tol,.01*min(size[:2]))
    base=lo[2]
    z=base+max(2*tol,min(.003*size[2],.4*minimum))
    sides=[Patches(a,level,sign,tol) for a in (0,1)
           for level,sign in ((lo[a],-1),(hi[a],1))]
    below=Patches(2,base,-1,tol)
    tops=[]
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if not i%2048:
            pulse(report,'바닥 접합부와 Foot 외곽 확인',i,mesh['triangles'],'면')
        tri=[project(v[k:k+3],axes) for k in (0,3,6)]
        p,q=bounds_of(tri)
        if p[2]<base-tol:
            below.add(tri)
        if p[2]<=z<q[2]:
            # Only material at the base can connect pads. A raised bridge
            # or a side boss higher on the wall must not close an air gap.
            cut=_base_section(tri,z)
            for side in sides:
                side.add(cut)
        if p[2]>z and q[2]-p[2]<tol and any(
                p[a]<lo[a]-tol or q[a]>hi[a]+tol for a in (0,1)):
            tops.append(((p[2]+q[2])*.5,p,q,tri))
    pads=[]
    for side in sides+[below]:
        a=side.axis
        for patch in side.groups():
            p,q=bounds_of(itertools.chain.from_iterable(patch))
            if a==2:
                if q[2]<base-tol or any(min(q[k],hi[k])-max(p[k],lo[k])<=tol for k in (0,1)):
                    continue
                q=at(q,2,base)
            else:
                # Discard closed loops inside a lug (slots and holes). The
                # outside loop must meet the body and share a lateral face.
                if abs((q if side.side<0 else p)[a]-side.level)>tol:
                    continue
                b=1-a
                p,q=at(p,b,max(p[b],lo[b])),at(q,b,min(q[b],hi[b]))
                if side.side<0:
                    q=at(q,a,lo[a])
                else:
                    p=at(p,a,hi[a])
                if min(delta(q,p)[:2])<minimum or q[b]-p[b]>.9*size[b]:
                    continue
                top=_pad_height(tops,p,q,tol)
                if top is None or top-base>.75*size[2]:
                    continue
                p,q=at(p,2,base),at(q,2,top)
            if min(delta(q,p))>=minimum:
                pads.append((p,q))
    # Align equivalent starts with starts and ends with ends. Never snap
    # opposite edges across a real air gap just to simplify meshing.
    planes=[[[] for _ in XYZ] for end in (0,1)]
    shifts=[]
    def snap(a,end,v):
        for t in (lo[a],hi[a]):
            if abs(v-t)<=tol:
                return t
        nearby=planes[end][a]
        for t in nearby:
            if abs(v-t)<=max(tol,min(.1*minimum,.001*size[a])):
                if abs(v-t)>tol:
                    shifts.append(abs(v-t))
                return t
        nearby.append(v)
        return v
    result=[]
    for pad in sorted(pads):
        p,q=[tuple(snap(a,end,v[a]) for a in XYZ) for end,v in enumerate(pad)]
        # Nested outlines, e.g. a hole through a bottom support, cannot
        # contribute overlapping blocks.
        if any(all(min(q[k],y[k])-max(p[k],x[k])>EPS for k in XYZ) for _,x,y in result):
            continue
        result.append(('FOOT',p,q))
    if shifts and report is not None:
        report.warn('Foot의 미세 단차를 단순화했습니다. 최대 위치 차이 %.4g mm'%max(shifts))
    return result


def _support_count(rows,axis,end,side,tol):
    # A closed case has no opening. Look for multiple separated supports
    # projecting beyond one broad cap, rather than a lone post on the lid.
    cells={(int(uv[(axis+1)%3]*OUTLINE_SAMPLES),int(uv[(axis+2)%3]*OUTLINE_SAMPLES))
           for uv,h in rows if side*(h[0 if side<0 else -1]-end)>tol}
    count=0
    while cells:
        pending=[cells.pop()]
        area=0
        while pending:
            x,y=pending.pop()
            area+=1
            for cell in ((x+1,y),(x-1,y),(x,y+1),(x,y-1)):
                if cell in cells:
                    cells.remove(cell)
                    pending.append(cell)
        if area>=3:
            count+=1
    return count


def simple_box(mesh,report):
    """One filled housing and coarse mounting feet in local millimetres."""
    basis=outline_frame(mesh,report)
    lo,hi=_outline_bounds(mesh,basis,report)
    tol=max(.005,max(abs(v) for v in lo+hi)*3.e-7)
    views,limits=_outline_views(mesh,basis,lo,hi,tol,report)
    spans=[_broad_span(views,lo,hi,a) for a in XYZ]
    up,sign,score=_opening(views,lo,hi,spans)
    ends=[_box_edge(views,limits,lo,hi,spans,up,s,tol) for s in (-1,1)]
    if score<.08:
        counts=[_support_count(views[up],up,d,s,tol) for s,d in zip((-1,1),ends)]
        if max(counts)>=2 and counts[0]!=counts[1]:
            sign=1 if counts[0]>counts[1] else -1
        else:
            # A single pair of narrow lateral feet can disappear from the
            # average of an entire end quarter. Compare the slices nearest
            # the two caps, evaluated inside the main housing.
            widths=[0.,0.]
            for a in XYZ:
                if a==up:
                    continue
                profile=collections.Counter()
                for pos,depths in views[a]:
                    z=lo[up]+pos[up]*(hi[up]-lo[up])
                    if ends[0]<z<ends[1]:
                        profile[z]+=(depths[-1]-depths[0])/(hi[a]-lo[a])
                if profile:
                    widths[0]+=profile[min(profile)]
                    widths[1]+=profile[max(profile)]
            if abs(widths[0]-widths[1])>.002*max(widths):
                sign=1 if widths[0]>widths[1] else -1
        if report is not None:
            report.warn('바닥 방향을 넓은 면과 돌출부 위치로 추정했습니다. Foot 위치를 확인하세요.')
    # Positive local Z always points away from the mounting plane.
    x,y=(up+1)%3,(up+2)%3
    axes=(basis[x],scaled(basis[y],sign),scaled(basis[up],sign))
    base,top=ends if sign>0 else (-ends[1],-ends[0])
    if top-base<4*tol:
        raise RuntimeError('본체 높이가 외곽 측정 공차보다 작습니다.')
    def fraction(pos):
        z=lo[up]+pos[up]*(hi[up]-lo[up])
        return (sign*z-base)/(top-base)
    low,high=[],[]
    for a in (x,y):
        middle=[h for pos,h in views[a] if .28<fraction(pos)<.96]
        lower=[h for pos,h in views[a] if .08<fraction(pos)<.34]
        upper=[h for pos,h in views[a] if .77<fraction(pos)<.96]
        pair=[]
        for s in (-1,1):
            d,_=_edge_depths(middle,s,lo[a],hi[a],tol)
            for rows in (lower,upper):
                if len(rows)<OUTLINE_SAMPLES//2:
                    continue
                rim,_=_edge_depths(rows,s,lo[a],hi[a],tol)
                if (d-rim)*s>tol:
                    d=rim
            pair.append(d)
        l,h=(-pair[1],-pair[0]) if a==y and sign<0 else pair
        low.append(l)
        high.append(h)
    low,high=tuple(low+[base]),tuple(high+[top])
    if min(delta(high,low))<=4*tol:
        raise RuntimeError('Box 본체의 길이·폭·높이를 확인하세요.')
    feet=_base_pads(mesh,axes,low,high,tol,report)
    if report is not None:
        report.row('Box 외곽','%.5g × %.5g × %.5g mm · Foot %d개'%(delta(high,low)+(len(feet),)))
    return axes,[('BOX',low,high)]+feet


def grid_from_blocks(axes,blocks,allow_overlap=False):
    # Keep the body a single CAD block. Subdivide only for contact and meshing.
    levels=[merged_levels(p[a] for _,lo,hi in blocks for p in (lo,hi)) for a in XYZ]
    grid=Grid(axes,levels)
    grid.up,grid.sign=2,1
    if product3(grid.shape())>350000:
        raise RuntimeError('외곽 분할면이 너무 많습니다. Box와 Foot 선택을 확인하세요.')
    grid.blocks=[]
    def index(a,value):
        return min(range(len(levels[a])),key=lambda j:abs(levels[a][j]-value))
    for name,lo,hi in blocks:
        if not all(math.isfinite(t) for t in lo+hi) or min(delta(hi,lo))<=EPS:
            raise RuntimeError('외곽 블록에 잘못된 치수가 있습니다.')
        ranges=[range(index(a,lo[a]),index(a,hi[a])) for a in XYZ]
        cells=set(itertools.product(*ranges))
        if not cells:
            raise RuntimeError('외곽 블록의 두께가 0입니다.')
        if grid.cells.isdisjoint(cells):
            grid.blocks.append((name,lo,hi))
        elif not allow_overlap or name!='FOOT':
            raise RuntimeError('Box 바디 사이에 중복 체적이 있습니다.')
        else:
            # A corner pad may be visible beyond two sides or below the base.
            # Keep only its uncovered portion, never stack overlapping solids.
            for cell in sorted(cells-grid.cells):
                end=tuple(levels[a][cell[a]+1] for a in XYZ)
                grid.blocks.append((name,grid.lower(cell),end))
        grid.cells.update(cells)
    grid.validate()
    return grid


def transform_mesh(mesh,frame,report,bounds_only=False):
    data=bytearray()
    low=[float('inf')]*3
    high=[-float('inf')]*3
    for i,v in enumerate(struct.iter_unpack('<3f',mesh['data'])):
        if i%8192==0:
            pulse(report,'원본 조립 위치 확인',i,mesh['triangles']*3,'점')
        q=_mesh_xyz(*v,frame=frame)
        if not bounds_only:
            data.extend(struct.pack('<3f',*q))
        for j in XYZ:
            low[j]=min(low[j],q[j])
            high[j]=max(high[j],q[j])
    if bounds_only:
        return dict(bounds=low+high)
    return dict(data=data,triangles=mesh['triangles'],bounds=low+high)


def occurrence_frame(master,uf,occurrence,proto):
    if not _read(occurrence,'IsOccurrence',False):
        return None
    ask=uf.Assem.AskTransformOfOcc
    tag=occurrence.OwningComponent.Tag
    try:
        transform=ask(tag)
    except TypeError:
        transform=[[float('nan')]*4 for _ in range(4)]
        ask(tag,transform)
    if len(transform)==16:
        transform=[transform[i:i+4] for i in range(0,16,4)]
    if len(transform)!=4 or any(len(row)!=4 for row in transform):
        raise RuntimeError('NX 조립 배치 행렬 확인 실패')
    factor=unit_factor(master)
    if factor!=unit_factor(proto):
        raise RuntimeError('Box와 조립품의 길이 단위가 다릅니다. 조립 위치를 확인하세요.')
    frame=tuple(transform[r][3]*factor for r in XYZ)+tuple(transform[r][k] for k in XYZ for r in XYZ)
    return _mesh_checked_frame(frame)


class Runner(object):
    """Read one integral housing. Never promote or edit source detail features."""
    def __init__(self,master,uf,model,solids,report,wall_mm=1.,floor_mm=1.):
        self.wall,self.floor=wall_mm or 1.,floor_mm or 1.
        self.master,self.uf,self.model,self.report=master,uf,model,report
        if len(solids)!=1:
            raise RuntimeError('일체형 Foot이 붙은 Box 솔리드 한 개를 선택하세요.')
        self.occ=solids[0]

    def rebuild(self):
        occ=self.occ
        body=occ.Prototype if _read(occ,'IsOccurrence',False) else occ
        part=body.OwningPart
        factor=unit_factor(part)
        frame=occurrence_frame(self.master,self.uf,occ,part)
        self.report.mesh_label='Box와 Foot 외곽'
        mesh=capture_mesh(part,self.uf,self.report,[body])
        _solid_position(self.uf,body,mesh,factor)
        if _read(occ,'IsOccurrence',False):
            moved=transform_mesh(mesh,frame,self.report,True) if frame is not None else mesh
            _solid_position(self.uf,occ,moved,unit_factor(self.master))
        axes,blocks=simple_box(mesh,self.report)
        if frame is not None:
            # Measure the prototype once, then place all blocks in assembly coordinates.
            axes=tuple(_mesh_xyz(*v,frame=(0.,0.,0.)+frame[3:]) for v in axes)
            shift=project(frame[:3],axes)
            def move(p):
                return tuple(p[a]+shift[a] for a in XYZ)
            blocks=[(name,move(lo),move(hi)) for name,lo,hi in blocks]
        grid=grid_from_blocks(axes,blocks,True)
        grid.wall,grid.floor=self.wall,self.floor
        _,lo,hi=grid.blocks[0]
        count=len(grid.blocks)-1
        info='박스 6면 %.4g × %.4g × %.4g mm · Foot %d개' % (delta(hi,lo)+(count,))
        if not count:
            self.report.warn('바닥에서 Foot을 찾지 못했습니다. 박스 외곽을 확인하세요.')
        info+=' · 벽·덮개 %g mm / 바닥 %g mm'%(self.wall,self.floor)
        return grid,info


def require_shell(bodies):
    names=sorted(_text(_read(b,'Name')) for b in bodies)
    if (len(names)<6 or sum(n.startswith('MODULE_BOX_') for n in names)<5 or
            any(not _read(b,'IsSheetBody',False) or b.IsSolidBody for b in bodies) or
            not all(re.fullmatch(r'MODULE_(BOX|FOOT)_[0-9]{4,}',n) for n in names) or
            sorted(int(n.rsplit('_',1)[1]) for n in names)!=list(range(1,len(names)+1))):
        raise RuntimeError('기존 _i.prt가 Box와 Foot의 2D 시트 형식이 아닙니다. 기존 파일을 변경하지 않았습니다. '
                           '다시 만들려면 _i.prt와 _i.fem을 별도 보관한 뒤 원본을 선택하세요.')


def read_box(ip,bodies,model,report):
    """Rebuild the plan from saved, independently checked rectangular NX sheets."""
    require_shell(bodies)
    ordered=sorted(bodies,key=lambda b:int(b.Name.rsplit('_',1)[1]))
    factor=unit_factor(ip)
    try:
        axes=tuple(tuple(map(float,v)) for v in json.loads(ordered[0].GetStringUserAttribute('MODULE_AXES',-1)))
        if (len(axes)!=3 or any(len(v)!=3 for v in axes) or
                not all(abs(dot(a,b)-float(i==j))<1.e-7 for i,a in enumerate(axes) for j,b in enumerate(axes))):
            raise ValueError
    except Exception as exc:
        raise RuntimeError('시트의 저장 좌표계를 읽을 수 없습니다.') from exc
    grid=Grid(axes,[])
    grid.tiles=[]
    grid.sheet_bodies=ordered
    for i,b in enumerate(ordered):
        pulse(report,'박스 및 Foot의 실제 시트 경계 대조',i,len(ordered),'개')
        try:
            role,axis,sign,low,high,t=json.loads(b.GetStringUserAttribute('MODULE_SHEET',-1))
            if (type(axis)!=int or type(sign)!=int or role!=b.Name.split('_')[1] or
                    not math.isfinite(t) or t<=0):
                raise ValueError
            tile=role,axis,sign,tuple(map(float,low)),tuple(map(float,high)),float(t)
        except Exception as exc:
            raise RuntimeError('시트의 종류·위치·두께 기록을 확인하세요. '+b.Name) from exc
        _check_sheet_geometry(b,tile,grid,model,factor)
        grid.tiles.append(tile)
    grid.levels,_=_sheet_mesh_cells(grid.tiles)
    return grid


def _sheet_corners(tile):
    """Loop in local mm. The right-hand rule gives the desired shell normal."""
    role,axis,sign,lo,hi,t=tile
    if (role not in ('BOX','FOOT') or axis not in XYZ or sign not in (-1,1)
            or len(lo)!=3 or len(hi)!=3 or not all(math.isfinite(x) for x in tuple(lo)+tuple(hi))
            or lo[axis]!=hi[axis] or any(hi[j]-lo[j]<=EPS for j in XYZ if j!=axis)):
        raise RuntimeError('Box 또는 Foot의 시트 평면과 폭을 확인하세요.')
    a,b=(axis+sign)%3,(axis-sign)%3
    lo,hi=tuple(lo),tuple(hi)
    return lo,at(lo,a,hi[a]),hi,at(lo,b,hi[b])


def _check_sheet_geometry(body,tile,grid,model,factor):
    if not body.IsSheetBody or body.IsSolidBody:
        raise RuntimeError('독립된 시트 바디가 아닙니다. '+body.Name)
    faces=body.GetFaces()
    edges=body.GetEdges()
    if len(faces)!=1 or len(edges)!=4 or model.AskFaceData(faces[0].Tag)[0]!=PLANE:
        raise RuntimeError('한 개의 직사각형 평면이 아닙니다. '+body.Name)
    # Check every undirected edge. NX can reverse or reorder the four edges.
    corners=[grid.world(p) for p in _sheet_corners(tile)]
    remaining={frozenset((i,(i+1)%4)) for i in range(4)}
    linear=_enum_group(NXOpen,'Edge','EdgeType').Linear
    for edge in edges:
        if edge.SolidEdgeType!=linear:
            raise RuntimeError('시트 경계가 직선이 아닙니다. '+body.Name)
        ids=[]
        for point in edge.GetVertices():
            world=scaled(as_xyz(point),factor)
            match=[j for j,p in enumerate(corners) if all(abs(d)<=EPS for d in delta(world,p))]
            if len(match)!=1:
                raise RuntimeError('시트의 조립 위치 또는 꼭짓점 불일치 · '+body.Name)
            ids.append(match[0])
        pair=frozenset(ids)
        if pair not in remaining:
            raise RuntimeError('시트의 모서리 연결 불일치 · '+body.Name)
        remaining.remove(pair)


def _bounded_sheet(part,grid,tile,factor):
    points=[NXOpen.Point3d(*scaled(grid.world(p),1./factor)) for p in _sheet_corners(tile)]
    lines=[part.Curves.CreateLine(points[i],points[(i+1)%4]) for i in range(4)]
    null=_read(_read(NXOpen.Features,'BoundedPlane'),'Null')
    builder=part.Features.CreateBoundedPlaneBuilder(null)
    try:
        section=builder.BoundingCurves
        section.SetAllowedEntityTypes(_enum_group(NXOpen,'Section','AllowTypes').OnlyCurves)
        rule=part.ScRuleFactory.CreateRuleCurveDumb(lines)
        mode=_enum_group(NXOpen,'Section','Mode').Create
        section.AddToSection([rule],lines[0],None,None,points[0],mode,False)
        feature=builder.CommitFeature()
        bodies=feature.GetBodies()
        if len(bodies)!=1 or not bodies[0].IsSheetBody or bodies[0].IsSolidBody:
            raise RuntimeError('NX 경계 평면에서 시트 한 개를 생성하지 못했습니다.')
        body=bodies[0]
    finally:
        builder.Destroy()
    # Keep the four associative source curves out of the idealized display.
    for line in lines:
        line.Blank()
    if body.IsBlanked:
        body.Unblank()
    return body


def replace_box(session,part,old,grid,model,report):
    """Replace only local geometry in the new idealized part, under one undo mark."""
    ensure_copy(session,part.FullPath)
    factor=unit_factor(part)
    tiles=list(shell_tiles(grid))
    if not tiles:
        raise RuntimeError('생성할 Box 및 Foot 시트가 없습니다.')
    if set(b.Tag for b in old)!={b.Tag for b in local_bodies(part)}:
        raise RuntimeError('이상화 파트의 교체 대상 바디가 일치하지 않습니다.')
    mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Module sheets')
    try:
        created=[]
        update=_enum_group(NXOpen,'Update','Option').Later
        for i,tile in enumerate(tiles):
            pulse(report,'Box 및 Foot 시트 생성',i,len(tiles),'개')
            body=_bounded_sheet(part,grid,tile,factor)
            body.SetName('MODULE_%s_%04d'%(tile[0],i+1))
            data=json.dumps(tile,allow_nan=False,separators=(',',':'))
            body.SetUserAttribute('MODULE_SHEET',-1,data,update)
            if i==0:
                axes=json.dumps(grid.axes,allow_nan=False,separators=(',',':'))
                body.SetUserAttribute('MODULE_AXES',-1,axes,update)
            created.append(body)
        if old:
            delete=part.Features.CreateDeleteBodyBuilder(_read(_read(NXOpen.Features,'DeleteBody'),'Null'))
            try:
                rule=part.ScRuleFactory.CreateRuleBodyDumb(old)
                if delete.BodyToDelete is None:
                    delete.BodyToDelete=part.ScCollectors.CreateCollector()
                delete.BodyToDelete.ReplaceRules([rule],False)
                if delete.CommitFeature() is None:
                    raise RuntimeError('자동 생성된 원본 복사 바디 제거 실패')
            finally:
                delete.Destroy()
        if session.UpdateManager.DoUpdate(mark):
            raise RuntimeError('Box 및 Foot 시트 생성 후 NX 업데이트 실패')
        actual={b.Tag:b for b in local_bodies(part)}
        if len(actual)!=len(tiles) or set(actual)!={b.Tag for b in created}:
            raise RuntimeError('Box 또는 Foot 외의 형상이 남았거나 시트가 누락되었습니다.')
        result=[actual[b.Tag] for b in created]
        for body,tile in zip(result,tiles):
            _check_sheet_geometry(body,tile,grid,model,factor)
            if body.IsBlanked:
                raise RuntimeError('생성된 시트가 숨김 상태입니다. '+body.Name)
        return result
    except Exception:
        session.UndoToMark(mark,None)
        raise
    finally:
        session.DeleteUndoMark(mark,None)


def shell_tiles(grid):
    """Outer Box sheets and mounting pads with a single layer at every contact."""
    boxes=[(lo,hi) for label,lo,hi in grid.blocks if label=='BOX']
    if len(boxes)!=1 or any(b[0] not in ('BOX','FOOT') for b in grid.blocks):
        raise RuntimeError('단일 Box와 Foot으로 이상화된 형상이 필요합니다.')
    if grid.up not in XYZ or grid.sign not in (-1,1):
        raise RuntimeError('Foot 기준면의 방향이 잘못되었습니다.')
    w=grid.up
    u,v=(w+1)%3,(w+2)%3
    low,high=boxes[0]
    base=(low if grid.sign>0 else high)[w]
    if any(not all(math.isfinite(t) for t in tuple(a)+tuple(b)) or
           min(delta(b,a))<=EPS for _,a,b in grid.blocks):
        raise RuntimeError('Box 또는 Foot의 치수가 잘못되었습니다.')

    # Project the solid blocks onto the mounting plane. A corner can be seen
    # from several sides. Count its area only once and add real stacked layers
    # without including air between them in the physical shell thickness.
    levels=[]
    indices=[]
    for axis in (u,v):
        raw=sorted({p[axis] for _,a,b in grid.blocks for p in (a,b)})
        levels.append(merged_levels(raw))
        index={}
        k=0
        for x in raw:
            if x-levels[-1][k]>EPS:
                k+=1
            index[x]=k
        indices.append(index)
    def bounds(a,b):
        return (indices[0][a[u]],indices[0][b[u]],indices[1][a[v]],indices[1][b[v]])
    x0,x1,y0,y1=bounds(low,high)
    columns=collections.defaultdict(list)
    for label,a,b in grid.blocks:
        if label=='FOOT':
            i0,i1,j0,j1=bounds(a,b)
            for cell in itertools.product(range(i0,i1),range(j0,j1)):
                columns[cell].append((a[w],b[w]))
    pads={}
    for cell,spans in columns.items():
        top=-float('inf')
        height=0.
        for a,b in sorted(spans):
            height+=max(0.,b-max(a,top))
            top=max(b,top)
        pads[cell]=round(height,6)
    del columns


    wall=getattr(grid,'wall',1.) or 1.
    floor=getattr(grid,'floor',1.) or 1.
    if not all(math.isfinite(t) and t>0 for t in (wall,floor)):
        raise RuntimeError('Box 셸 두께는 양수여야 합니다.')
    result=[]
    for axis in XYZ:
        for direction in (-1,1):
            if axis==w and direction==-grid.sign:
                continue
            value=(low if direction<0 else high)[axis]
            result.append(('BOX',axis,direction,at(tuple(low),axis,value),
                           at(tuple(high),axis,value),wall))

    # Remove artificial boundaries of equal-thickness fragments. Keep the
    # Box perimeter as a split even where a pad crosses under a side wall.
    rows=collections.defaultdict(list)
    for i,j in itertools.product(range(x0,x1),range(y0,y1)):
        if (i,j) not in pads:
            rows[j].append((i,('BOX',floor,True)))
    for (i,j),t in pads.items():
        rows[j].append((i,('FOOT',t,x0<=i<x1 and y0<=j<y1)))
    rectangles=[]
    prior={}
    for j,row in sorted(rows.items()):
        runs=[]
        for i,label in sorted(row):
            if runs and runs[-1][1]==i and runs[-1][2]==label:
                runs[-1]=(runs[-1][0],i+1,label)
            else:
                runs.append((i,i+1,label))
        current={}
        for run in runs:
            r=prior.get(run)
            if r is None or r[2]!=j:
                r=[run,j,j+1]
                rectangles.append(r)
            else:
                r[2]=j+1
            current[run]=r
        prior=current
    def corner(i,j):
        p=[0.,0.,0.]
        p[u],p[v],p[w]=levels[0][i],levels[1][j],base
        return tuple(p)
    for (i,k,(role,t,_)),j,l in rectangles:
        result.append((role,w,-grid.sign,corner(i,j),corner(k,l),t))
    return result


def _sheet_mesh_cells(plates):
    # A single coordinate table makes long edges inherit all the cuts of
    # their neighbours. Reopened sheets can be unordered, flipped or tilted.
    if not plates:
        raise RuntimeError('분할할 2D 시트가 없습니다.')
    levels=[]
    indices=[]
    for axis in XYZ:
        raw=sorted({p[axis] for _,_,_,a,b,_ in plates for p in (a,b)})
        levels.append(merged_levels(raw))
        index={}
        k=0
        for x in raw:
            if not math.isfinite(x):
                raise RuntimeError('2D 시트의 좌표가 잘못되었습니다.')
            if x-levels[-1][k]>EPS:
                k+=1
            index[x]=k
        indices.append(index)
    tiles={}
    box=[]
    foot=None
    for role,axis,sign,lo,hi,t in plates:
        if (role not in ('BOX','FOOT') or axis not in XYZ or sign not in (-1,1) or
                not math.isfinite(t) or round(t,6)<=0):
            raise RuntimeError('2D 시트의 종류, 방향 또는 두께가 잘못되었습니다.')
        lower=tuple(indices[k][lo[k]] for k in XYZ)
        upper=tuple(indices[k][hi[k]] for k in XYZ)
        if lower[axis]!=upper[axis] or any(lower[k]>=upper[k] for k in XYZ if k!=axis):
            raise RuntimeError('축에 정렬된 직사각형 시트가 필요합니다.')
        if role=='BOX':
            box.extend((lower,upper))
        else:
            p=axis,lower[axis],sign
            if foot is not None and foot!=p:
                raise RuntimeError('Foot 기준면 및 법선 방향이 일치하지 않습니다.')
            foot=p
        ranges=[range(lower[k],upper[k]+int(k==axis)) for k in XYZ]
        for cell in itertools.product(*ranges):
            key=axis,cell
            if key in tiles:
                raise RuntimeError('같은 위치에 중복되는 2D 시트가 있습니다.')
            tiles[key]=(role,sign,round(t,6))
            if len(tiles)>500000:
                raise RuntimeError('예상 2D QUAD4 요소가 50만 개를 넘습니다.')
    # All six outer faces must be covered exactly once. A mounting pad
    # below the base owns its contact patch instead of doubling the floor.
    if not box:
        raise RuntimeError('Box 시트가 없습니다.')
    low,high=bounds_of(box)
    if min(delta(high,low))<=0:
        raise RuntimeError('Box 시트 범위 확인 실패')
    expected=2*sum((high[(a+1)%3]-low[(a+1)%3])*(high[(a+2)%3]-low[(a+2)%3]) for a in XYZ)
    covered=0
    for (axis,c),(role,sign,t) in tiles.items():
        if c[axis]!=(low if sign<0 else high)[axis]:
            raise RuntimeError('시트 평면 위치 또는 외향 법선이 잘못되었습니다.')
        if all(low[k]<=c[k]<high[k] for k in XYZ if k!=axis):
            covered+=1
        elif role!='FOOT':
            raise RuntimeError('Box 외곽 범위를 벗어난 시트가 있습니다.')
    if covered!=expected:
        raise RuntimeError('Box 여섯 외곽면에 누락된 영역이 있습니다.')
    return levels,tiles


def _check_shell_edges(elements,regions,report):
    """Require one component via complete endpoint pairs, never point contact."""
    n=len(elements)
    parent=list(range(n))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    owners={}
    joints=set()
    for i,quad in enumerate(elements):
        if i%4096==0:
            pulse(report,'Box와 Foot 공통 모서리 확인',i,n,'요소')
        if len(quad)!=4 or len(set(quad))!=4:
            raise RuntimeError('서로 다른 절점 4개가 필요한 2D QUAD4입니다.')
        for u,v in zip(quad,quad[1:]+quad[:1]):
            edge=(u,v) if u<v else (v,u)
            j=owners.setdefault(edge,i)
            if j!=i:
                parent[root(i)]=root(j)
                if (regions[i]=='FOOT')!=(regions[j]=='FOOT'):
                    joints.add(edge)
    if not n or any(root(i)!=root(0) for i in range(1,n)):
        raise RuntimeError('2D 셸 접합선 단절 · Box와 Foot이 한 모서리의 두 절점을 모두 공유해야 합니다.')
    if 'FOOT' in regions and not joints:
        raise RuntimeError('Foot과 Box의 공유 모서리가 없습니다.')
    return sorted(joints)


def plan_mesh(grid,target,report):
    if not math.isfinite(target) or target<=0:
        raise ValueError('요소 크기는 양수여야 합니다.')
    plates=getattr(grid,'tiles',None)
    levels,tiles=_sheet_mesh_cells(shell_tiles(grid) if plates is None else plates)
    widths=[[y-x for x,y in zip(v,v[1:])] for v in levels]
    if any(x/target>500000 for axis in widths for x in axis):
        raise RuntimeError('예상 2D QUAD4 요소가 50만 개를 넘습니다.')
    steps=[[max(1,int(math.ceil(x/target-1.e-9))) for x in v] for v in widths]
    # Share segment counts between adjoining plates, limiting in-plane aspect.
    pairs=set()
    for a,c in tiles:
        b,d=(a+1)%3,(a+2)%3
        pairs.add((b,c[b],d,c[d]))
    while True:
        changed=False
        for b,i,d,j in sorted(pairs):
            thin=min(widths[b][i]/steps[b][i],widths[d][j]/steps[d][j])
            for a,k in ((b,i),(d,j)):
                count=int(math.ceil(widths[a][k]/(5.*thin)-1.e-8))
                if count>steps[a][k]:
                    steps[a][k]=count
                    changed=True
        if not changed:
            break
    expected=sum(math.prod(steps[k][c[k]] for k in XYZ if k!=a) for a,c in tiles)
    if expected>500000:
        raise RuntimeError('예상 2D QUAD4 %s개 · 50만 개까지 처리합니다. 요소 크기와 미세 단차를 확인하세요.'%format(expected,','))
    ids={}
    points=[]
    elements=[]
    regions=[]
    thickness=[]
    def node(cell,u,v,i,j):
        # Canonicalize an interval end to the next interval's start.
        pos=[]
        for k in XYZ:
            offset=i if k==u else j if k==v else 0
            index=cell[k]
            if offset and offset==steps[k][index]:
                index+=1
                offset=0
            pos.append((index,offset))
        key=tuple(pos)
        label=ids.get(key)
        if label is None:
            local=tuple(levels[k][idx]+(widths[k][idx]*t/steps[k][idx] if t else 0.)
                        for k,(idx,t) in enumerate(pos))
            label=len(points)
            points.append(grid.world(local))
            ids[key]=label
        return label
    aspect=1.
    area=foot_area=0.
    min_jac=float('inf')
    for (a,c),(role,sign,t) in sorted(tiles.items(),key=lambda item:item[1][2]):
        u,v=(a+1)%3,(a+2)%3
        nu,nv=steps[u][c[u]],steps[v][c[v]]
        w,h=widths[u][c[u]],widths[v][c[v]]
        dx,dy=w/nu,h/nv
        area+=w*h
        if role=='FOOT':
            foot_area+=w*h
        aspect=max(aspect,dx/dy,dy/dx)
        min_jac=min(min_jac,dx*dy/4.)
        row=[node(c,u,v,i,0) for i in range(nu+1)]
        for j in range(nv):
            upper=[node(c,u,v,i,j+1) for i in range(nu+1)]
            for i in range(nu):
                if len(elements)%2000==0:
                    pulse(report,'2D QUAD4 시트 분할',len(elements),expected,'요소')
                q=(row[i],row[i+1],upper[i+1],upper[i])
                elements.append(q if sign>0 else q[::-1])
                regions.append(role)
                thickness.append(t)
            row=upper
    del ids
    if (not math.isfinite(area) or min_jac<=0. or aspect>5.00001 or
            len(elements)!=expected or not thickness or min(thickness)<=0):
        raise RuntimeError('2D QUAD4 면적, 두께 또는 종횡비 검사 실패')
    joints=_check_shell_edges(elements,regions,report)
    quads=collections.OrderedDict()
    for t,q in zip(thickness,elements):
        quads.setdefault(t,[]).append(q)
    nf=regions.count('FOOT')
    return dict(points=points,elements=elements,thickness=thickness,regions=regions,quads=quads,
                aspect=aspect,jac=min_jac,area=area,volume=0.,foot_edges=joints,hex_count=0,
                foot_area=foot_area,foot_count=nf,box_count=len(elements)-nf)


def activate_fem(session,sf,fem,ip,report):
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        result=session.Parts.SetDisplay(fem,False,False)
        if isinstance(result,(tuple,list)) and len(result)>1:
            verify_rows(load_rows(result[-1],report),'FEM 전환',report)
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        fem.SetFemAsWork()
    if session.Parts.BaseWork.Tag!=fem.Tag or not sf.IsFem(fem.Tag):
        raise RuntimeError('NX 작업 파트가 대상 FEM과 일치하지 않습니다.')
    related=[_read(fem,'IdealizedPart'),_read(fem,'AssociatedCadPart')]
    if not any(_read(p,'Tag')==ip.Tag for p in related):
        if ip.Tag not in _fem_cad_tags(sf, fem, report):
            raise RuntimeError('FEM과 승인된 이상화 파트의 연결이 일치하지 않습니다.')
    if abs(unit_factor(fem)-unit_factor(ip))>1.e-9:
        raise RuntimeError('PRT와 FEM 길이 단위가 다릅니다.')


def sync_solids(fem,bodies):
    opt=_enum_group(NXOpen.CAE,'FemPart','UseBodiesOption').SelectedBodies
    sync=fem.NewFemSynchronizeOptions()
    try:
        fem.SetGeometryData(opt,bodies,sync)
    finally:
        sync.Dispose()
    fem.BaseFEModel.UpdateFemodel()
    check_solids(fem,bodies)


def check_solids(fem,bodies):
    mode,actual,opts=fem.GetGeometryData()
    try:
        if (mode!=_enum_group(NXOpen.CAE,'FemPart','UseBodiesOption').SelectedBodies or
            {b.Tag for b in actual}!={b.Tag for b in bodies}):
            raise RuntimeError('FEM의 동기화 대상이 승인한 Box 바디와 다릅니다.')
    finally:
        if opts is not None:
            opts.Dispose()


def _mesh_ranges(plan):
    rows=plan['elements']
    if not rows or plan.get('hex_count',0)!=0 or any(len(e)!=4 for e in rows):
        raise RuntimeError('2D CQUAD4 요소만 지원합니다.')
    n=0
    groups=[]
    for t,quads in plan.get('quads',{}).items():
        end=n+len(quads)
        if not quads or not math.isfinite(t) or t<=0 or end>len(rows):
            raise RuntimeError('셸 두께 또는 요소 수 오류')
        if any(tuple(rows[i])!=tuple(q) for i,q in enumerate(quads,n)):
            raise RuntimeError('셸 두께별 요소 순서 불일치')
        groups.append((n,end,t))
        n=end
    if n!=len(rows):
        raise RuntimeError('PSHELL 두께 미지정')
    return groups


def _property_key(table,*names):
    # NX templates can vary in spacing and in the neutral property names.
    def key(text):
        return re.sub('[^a-z0-9]','',text.lower())
    if not callable(_read(table,'GetPropertyCount')):
        return names[0]
    actual=[table.GetPropertyNameByIndex(i) for i in range(table.GetPropertyCount())]
    for name in names:
        for prop in actual:
            if key(name)==key(prop):
                return prop
    raise RuntimeError('NX 속성 없음 · %s / %s'%(names[0],', '.join(actual)))


def _shell_mm(fem):
    units=fem.UnitCollection
    if callable(_read(units,'FindObject')):
        return units.FindObject('MilliMeter')
    for u in (units.ToArray() if hasattr(units,'ToArray') else units):
        if u.Symbol=='mm' or u.TypeName=='MilliMeter':
            return u
    raise RuntimeError('셸 두께의 mm 단위를 찾을 수 없습니다.')


def _shell_builder(fem,collector):
    mgr=fem.BaseFEModel.MeshManager
    # Read an existing collector without committing its builder on inspection.
    errors=[]
    for kind in ('ThinShell','Shell'):
        try:
            return mgr.CreateCollectorBuilder(collector,kind)
        except Exception as exc:
            errors.append(one_line(exc))
    raise RuntimeError('셸 컬렉터 접근 실패 · '+' / '.join(errors))


def _pshell_value(fem,table,key,mm):
    get=_read(table,'GetBaseScalarWithDataPropertyValue') or table.GetScalarWithDataPropertyValue
    value,u=get(key)
    if u is None:
        raise RuntimeError('PSHELL 두께 단위 없음')
    return fem.UnitCollection.Convert(u,mm,value)


def _shell_collector(fem,index,t,mm):
    name='MODULE_SHELL_%03d'%index
    # One physical property per measured sheet thickness.
    make=fem.PhysicalPropertyTables.CreatePhysicalPropertyTable
    errors=[]
    for library in ('NX NASTRAN - Structural','NX NASTRAN','STRUCTURAL'):
        try:
            shell=make('PSHELL',library,'NX NASTRAN',name,7000+index)
            break
        except Exception as exc:
            errors.append(one_line(exc))
    else:
        raise RuntimeError('PSHELL 생성 실패 · '+' / '.join(errors))
    table=shell.PropertyTable
    key=_property_key(table,'element thickness','shell thickness','thickness','T')
    put=_read(table,'SetBaseScalarWithDataPropertyValue') or table.SetScalarWithDataPropertyValue
    try:
        put(key,float(t),mm)
    except TypeError:
        put(key,'%.12g'%t,mm)
    value=_pshell_value(fem,table,key,mm)
    if not math.isfinite(value) or abs(value-t)>1.e-6*max(1.,t):
        raise RuntimeError('PSHELL 두께 불일치 · %g / %g mm'%(value,t))
    cb=_shell_builder(fem,_read(NXOpen.CAE.MeshCollector,'Null'))
    try:
        cb.CollectorName=name
        props=cb.PropertyTable
        key=_property_key(props,'Shell Property','PSHELL','physical property')
        props.SetNamedPropertyTablePropertyValue(key,shell)
        collector=cb.Commit()
        if collector is None:
            raise RuntimeError('셸 컬렉터 생성 실패')
        return collector
    finally:
        cb.Destroy()


def _shell_thickness(fem,collector,mm):
    cb=_shell_builder(fem,collector)
    try:
        props=cb.PropertyTable
        key=_property_key(props,'Shell Property','PSHELL','physical property')
        shell=props.GetNamedPropertyTablePropertyValue(key)
        if shell is None:
            raise RuntimeError('PSHELL 연결 없음')
        table=shell.PropertyTable
        key=_property_key(table,'element thickness','shell thickness','thickness','T')
        return _pshell_value(fem,table,key,mm)
    finally:
        cb.Destroy()


def _configure_quad(builder,index,collector):
    cae=NXOpen.CAE
    builder.MeshName='MODULE_CQUAD4_%03d'%index
    builder.NewMeshOption=_enum_group(cae,'MultipleElementCreateBuilder','NewMeshType').Create
    el=builder.ElementType
    el.ElementDimension=_enum_group(cae,'ElementTypeBuilder','ElementType').QuadShell
    el.ElementOrder=_enum_group(cae,'ElementTypeBuilder','ElementOrderType').Linear
    names=list(el.GetElementTypeNames() or [])
    choices={re.sub('[^0-9A-Z]','',n.upper()):n for n in names}
    selected=choices.get('CQUAD4') or choices.get('QUAD4')
    if names and not selected:
        raise RuntimeError('NX Nastran 선형 CQUAD4를 사용할 수 없습니다. '+', '.join(names[:12]))
    el.ElementTypeName=selected or 'CQUAD4'
    el.DestinationCollector.AutomaticMode=False
    el.DestinationCollector.ElementContainer=collector


def write_mesh(fem,plan,report):
    fe=fem.BaseFEModel
    mgr=fe.NodeElementMgr
    factor=unit_factor(fem)
    points,elements=plan['points'],plan['elements']
    groups=_mesh_ranges(plan)
    # Reject malformed connectivity before committing any NX objects.
    for start,end,t in groups:
        size=4
        for i in range(start,end):
            conn=elements[i]
            if len(conn)!=size or len(set(conn))!=size or min(conn)<0 or max(conn)>=len(points):
                raise RuntimeError('CQUAD4 절점 구성 오류 · 요소 %d'%(i+1))
    mm=_shell_mm(fem) if plan.get('quads') else None
    report.stage('NX CAE 절점 생성')
    builder=mgr.CreateMultipleNodeCreateBuilder(len(points))
    try:
        builder.StartLabel=1
        builder.LabelIncrement=1
        for i in range(0,len(points),8192):
            pulse(report,'NX CAE 절점 생성',i,len(points),'개')
            builder.AddNodes([NXOpen.Point3d(*scaled(p,1./factor)) for p in points[i:i+8192]])
        nodes=sorted(builder.CommitNodes(),key=lambda n:n.Label)
    finally:
        builder.Destroy()
    if len(nodes)!=len(points) or any(n.Label!=i+1 for i,n in enumerate(nodes)):
        raise RuntimeError('NX 절점 수 또는 번호가 일치하지 않습니다.')
    group=0
    for start,end,t in groups:
        kind='CQUAD4'
        report.stage('NX CAE 공유 절점 CQUAD4 생성')
        group+=1
        collector=_shell_collector(fem,group,t,mm)
        builder=mgr.CreateMultipleElementCreateBuilder(end-start)
        try:
            builder.StartLabel=start+1
            builder.LabelIncrement=1
            _configure_quad(builder,group,collector)
            explicit=True
            for i in range(start,end):
                if (i-start)%250==0:
                    pulse(report,'NX CAE %s 생성'%kind,i,len(elements),'개')
                row=[nodes[j] for j in elements[i]]
                if explicit:
                    try:
                        builder.AddElement(row,i+1)
                    except TypeError:
                        if i!=start:
                            raise
                        # Some wrappers only expose automatic StartLabel numbering.
                        explicit=False
                if not explicit:
                    builder.AddElement(row)
            created=builder.CommitElements()
            if len(created)!=end-start or sorted(e.Label for e in created)!=list(range(start+1,end+1)):
                raise RuntimeError('NX CAE %s 생성 개수 또는 번호 불일치'%kind)
        finally:
            builder.Destroy()
    fe.UpdateFemodel()


def verify_mesh(fem,sf,plan,report,full):
    counts=(int(_tag_value(sf.CountAllNodesOfValidElements())),int(_tag_value(sf.CountAllValidElements())))
    expected=len(plan['points']),len(plan['elements'])
    if counts!=expected:
        raise RuntimeError('유효 절점·요소 수 불일치 · NX %s / 계획 %s'%(counts,expected))
    groups=_mesh_ranges(plan)
    fe=fem.BaseFEModel
    factor=unit_factor(fem)
    if full:
        nodes=fe.FenodeLabelMap
        try:
            if nodes.NumNodes!=expected[0]:
                raise RuntimeError('미사용 또는 중복 절점이 있습니다.')
            for i,pt in enumerate(plan['points']):
                if i%500==0:
                    pulse(report,'저장된 절점 위치 검증',i,expected[0],'개')
                node=nodes.GetNode(i+1)
                xyz=scaled(as_xyz(node.Coordinates),factor)
                if node.Label!=i+1 or not all(math.isfinite(d) and abs(d)<=EPS for d in delta(xyz,pt)):
                    raise RuntimeError('조립 좌표와 절점 위치가 다릅니다. 절점 %d'%(i+1))
        finally:
            nodes.Dispose()
    shapes=_enum_group(NXOpen.CAE,'ElementTypes','Shape')
    mm=_shell_mm(fem) if plan.get('quads') else None
    thickness={}
    elements=fe.FeelementLabelMap
    try:
        if elements.NumElements!=expected[1]:
            raise RuntimeError('전체 요소 수 불일치')
        for start,end,t in groups:
            # A quick check at save boundaries, then every element after reopen.
            shape,size=shapes.Quad,4
            for i in (range(start,end) if full else (start,)):
                if (i-start)%250==0:
                    pulse(report,'저장된 요소 연결·두께 검증',i,expected[1],'개')
                e=elements.GetElement(i+1)
                if e.Label!=i+1 or e.Shape!=shape or e.NumberOfCornerNodes!=size:
                    raise RuntimeError('CQUAD4 형식 불일치 · 요소 %d'%(i+1))
                actual=tuple(n.Label-1 for n in e.GetNodes())
                if len(actual)!=size or actual!=tuple(plan['elements'][i]):
                    raise RuntimeError('공유 절점 또는 요소 방향 불일치 · 요소 %d'%(i+1))
                mc=e.Mesh.MeshCollector
                if mc is None:
                    raise RuntimeError('셸 컬렉터 누락 · 요소 %d'%(i+1))
                tag=mc.Tag
                if tag not in thickness:
                    thickness[tag]=_shell_thickness(fem,mc,mm)
                value=thickness[tag]
                if not math.isfinite(value) or abs(value-t)>1.e-6*max(1.,t):
                    raise RuntimeError('PSHELL 두께 불일치 · 요소 %d · %g / %g mm'%(i+1,value,t))
    finally:
        elements.Dispose()


# ---------- Transaction boundaries ----------


def filenames(src):
    source=os.path.abspath(src)
    base,ext=os.path.splitext(source)
    if ext.lower()!='.prt' or not os.path.isfile(source):
        raise ValueError('저장된 원본 NX 어셈블리(.prt) 한 개를 선택하세요.')
    if base.lower().endswith('_i'):
        raise ValueError('원본 조립품 PRT를 선택하세요. 기존 _i.prt는 자동으로 확인합니다.')
    return source,base+'_i.prt',base+'_i.fem'


def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while True:
            buf=f.read(1048576)
            if not buf:
                return h.hexdigest()
            h.update(buf)


def file_unchanged(path,expected):
    if sha(path)!=expected:
        raise RuntimeError('처리 중 파일이 변경되었습니다. '+path)


def absent(session,path):
    if os.path.lexists(path) or _by_path(session,path) is not None:
        raise FileExistsError('기존 결과를 덮어쓸 수 없습니다. '+path)


def _failed_fem(path):
    # Preserve the user's file, but never present a failed SaveAs as a result.
    return path+'.failed-'+str(os.stat(path).st_mtime_ns)+'.txt'


def save_as(session,part,path):
    absent(session,path)
    status=part.SaveAs(path)
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX Save As 미저장 파트 또는 객체가 있습니다.')
        finally:
            status.Dispose()
    if _native_path(part.FullPath)!=_native_path(path) or not os.path.isfile(path) or os.path.getsize(path)<=0:
        raise RuntimeError('NX Save As 파일 검증 실패 · '+path)


def from_approved(session,sf,ip,bodies,temp,report):
    # Never create a second idealized part from the approved part.
    create=_read(sf,'CreateFem')
    if callable(create):
        tags=[b.Tag for b in bodies]
        try:
            handle=create(temp,ip.Tag,'',False,len(tags),tags,'NX NASTRAN','Structural',0,[])
        except TypeError:
            absent(session,temp)
            handle=create(temp,ip.Tag,'',False,tags,'NX NASTRAN','Structural',[])
        fem=_native_tag_object(session,handle) if handle else None
        if fem is None:
            fem=_by_path(session,temp)
    else:
        cae=NXOpen.CAE
        fem=session.Parts.NewBaseDisplay(temp,ip.PartUnits)
        opts=fem.NewFemCreationOptions()
        sync=fem.NewFemSynchronizeOptions()
        try:
            opts.SetAutoGenIdeal(False)
            opts.SetCadData(ip,'')
            opts.SetGeometryOptions(_enum_group(cae,'FemCreationOptions','UseBodiesOption').SelectedBodies,bodies,sync)
            ax=_native_enum(_enum_group(cae,'BaseFemPart','AxisymAbstractionType'),('None','NoneValue','None_','_None','NotSet'))
            opts.SetSolverOptions('NX NASTRAN','Structural',ax)
            opts.SetDescription([])
            fem.FinalizeCreation(opts)
        finally:
            opts.Dispose()
            sync.Dispose()
    if fem is None or _native_path(fem.FullPath)!=_native_path(temp):
        raise RuntimeError('승인된 PRT의 FEM 생성 경로를 확인할 수 없습니다.')
    return fem


def mesh_summary(plan):
    return '2D QUAD4 · 박스 %s개 / Foot %s개 · 총면적 %.4g mm²'%(
        format(plan['box_count'],','),format(plan['foot_count'],','),plan['area'])


def confirm_cad(job,report,grid,plan,bodies,info):
    dims=sorted((v[-1]-v[0] for v in grid.levels),reverse=True)
    lines=['CAD 저장 및 형상 확인 완료',job['ip'],'',info,
           '외곽 치수   %.4g × %.4g × %.4g mm'%tuple(dims),
           '2D 시트 %d개'%len(bodies),
           mesh_summary(plan),'절점 %s개 · 최대 종횡비 %.2f'%(format(len(plan['points']),','),plan['aspect'])]
    lines.extend(report.warnings)
    lines+=['','승인하고 '+os.path.basename(job['fem'])+'을 생성하시겠습니까?',
            '아니요를 누르면 PRT만 유지합니다. NX에서 검토한 뒤 같은 원본을 다시 선택하면 됩니다.',
            '박스와 Foot 두께는 셸 속성으로 적용합니다. 재질과 해석 조건을 별도로 지정하세요.']
    return message('\n'.join(lines),0x124,TITLE+'  |  CAD 승인')==6


def run_module(session,uf,model,src,report):
    source,ipath,final=filenames(src)
    job=dict(input=source,ip=ipath,fem=final,size=8.,wall_mm=1.,floor_mm=1.)
    folder=os.path.dirname(source)
    token='nxmod_'+uuid.uuid4().hex
    temp=os.path.join(folder,token+'.fem')
    retry=os.path.join(folder,token+'_cad.fem')
    draft=os.path.join(folder,token+'_i.prt')
    staged=draft
    sf=uf.Sf
    viewer=getattr(report,'viewer',None)
    readonly=bool(viewer and os.path.isfile(final) and os.path.isfile(ipath))
    if readonly and (not os.path.getsize(final) or os.path.isfile(_failed_fem(final))):
        raise RuntimeError('이전 FEM 저장 또는 검증이 실패했습니다. 해당 FEM을 다른 이름으로 보관하고 원본 PRT를 다시 선택하세요. '+final)
    if not readonly:
        absent(session,final)
    absent(session,temp)
    absent(session,draft)
    absent(session,retry)
    resume=os.path.lexists(ipath)
    if resume and (not os.path.isfile(ipath) or os.path.islink(ipath) or os.path.samefile(ipath,source)):
        raise RuntimeError('기존 이상화 파트 경로를 확인하세요. '+ipath)
    if not resume:
        absent(session,ipath)
    initial=sha(source)
    old_ip=sha(ipath) if resume else None
    existing={p.Tag for p in _open_documents(session)}
    original_display=_read(session.Parts,'BaseDisplay')
    original_work=_read(session.Parts,'BaseWork')
    master=ip=fem=None
    try:
        report.stage('입력 폴더와 하위 폴더에서 조립품 참조 PRT 로드')
        master=open_design(session,source,report)
        if sf.IsIdealizedPart(master.Tag):
            raise ValueError('이미 이상화된 입력입니다. 원본 어셈블리를 선택하세요.')
        if viewer:
            rows=[] if resume else box_candidates(uf,master,model,report)
            viewer.meta['resume']=resume
            viewer.before(session,master,uf,rows)
        if resume:
            report.stage('저장된 이상화 파트와 Master 연결 확인')
            ip=open_design(session,ipath,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            bodies=list(local_bodies(ip))
            if not bodies:
                raise RuntimeError('기존 이상화 파트에 셸 시트가 없습니다.')
            require_shell(bodies)
            report.saved_ip=ipath
            info='저장된 박스와 Foot 2D 시트 재사용 · 새로 만들려면 기존 _i.prt와 _i.fem을 별도 보관하세요.'
            if viewer:
                viewer.after(ip,uf,bodies,info)
                if readonly:
                    return dict(state='view',ip=ipath,fem=final,message='기존 CAD 비교 전용 · 기존 FEM은 수정하지 않았습니다.')
                viewer.choose([],job,True)
            else:
                settings_dialog([dict(label=os.path.basename(ipath)+'   ·   시트 %d개'%len(bodies))],job,True)
            file_unchanged(ipath,old_ip)
        else:
            if viewer:
                selected=viewer.choose(rows,job,False)
            else:
                rows=box_candidates(uf,master,model,report)
                report.stage('Box 선택 및 이상화 조건 입력 대기')
                selected=settings_dialog(rows,job)
            file_unchanged(source,initial)
            report.row('선택',selected['label'])
            root_solids=[find_occurrence(session,uf,selected['comp'],b) for b in selected['bodies']]
            report.stage('선택한 Box 전체 외곽과 일체형 Foot 투영')
            grid,note=Runner(master,uf,model,root_solids,report,job['wall_mm'],job['floor_mm']).rebuild()
            info=selected['label']+'\n'+note
            report.row('외곽 재구성',note)
            # Only sheets belong in the CAD stage. Prepare the QUAD plan from the saved geometry.
            _sheet_mesh_cells(shell_tiles(grid))
            report.stage('새 Idealized Part · 원본 Master 연결')
            fem,ip=_idealized_document(session,sf,master,root_solids,temp,draft,report)
            staged=ip.FullPath
            at_target=_native_path(staged)==_native_path(ipath)
            target_version=sha(ipath) if at_target and os.path.isfile(ipath) else None
            ip=_show_part(session,ip,report)
            ref=_verify_master(session,sf,ip,master,source,staged,report)
            ensure_copy(session,staged)
            old=list(local_bodies(ip))
            report.stage('본체 6면과 Foot을 2D 시트로 생성')
            bodies=replace_box(session,ip,old,grid,model,report)
            blank_master(ref,report)
            _verify_master(session,sf,ip,master,source,staged,report)
            verified=read_box(ip,bodies,model,report)
            if list(verified.tiles)!=list(shell_tiles(grid)):
                raise RuntimeError('Box 또는 Foot의 시트 경계와 설계값이 다릅니다.')
            file_unchanged(source,initial)
            report.stage('이상화 파트 저장')
            if at_target:
                if target_version:
                    file_unchanged(ipath,target_version)
                elif os.path.lexists(ipath):
                    raise FileExistsError('기존 결과를 덮어쓸 수 없습니다. '+ipath)
                _save_native(ip,ipath)
            else:
                save_as(session,ip,ipath)
            _verify_master(session,sf,ip,master,source,ipath,report)
            report.saved_ip=ipath
            old_ip=sha(ipath)
            if viewer:
                viewer.after(ip,uf,list(local_bodies(ip)),info)
        report.stage('저장된 Box와 Foot 시트에서 2D QUAD 메시 계획 수립')
        bodies=list(local_bodies(ip))
        grid=read_box(ip,bodies,model,report)
        plan=plan_mesh(grid,job['size'],report)
        report.row('생성 계획',mesh_summary(plan))
        report.stage('CAD 사용자 승인 대기')
        approved=viewer.approve(grid,plan) if viewer else confirm_cad(job,report,grid,plan,bodies,info)
        if not approved:
            return dict(state='cad',ip=ipath,message='이상화 PRT를 유지했습니다. 같은 원본을 다시 선택하면 FEM 단계부터 이어집니다.')
        file_unchanged(source,initial)
        file_unchanged(ipath,old_ip)
        absent(session,final)
        report.stage('승인된 Box 및 Foot 시트를 NX Nastran FEM에 연결')
        if fem is None:
            fem=from_approved(session,sf,ip,bodies,temp,report)
        try:
            activate_fem(session,sf,fem,ip,report)
            sync_solids(fem,bodies)
        except StopRequested:
            raise
        except Exception as exc:
            if resume:
                raise
            # The temporary FEM can still have references to the original occurrence.
            # Retry once with the saved, approved idealized part as the CAE input.
            report.row('초기 FEM 동기화 오류',one_line(exc))
            report.stage('승인된 PRT에서 FEM 연결 다시 생성')
            close_copy(fem)
            fem=None
            _show_part(session,ip,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            file_unchanged(ipath,old_ip)
            fem=from_approved(session,sf,ip,bodies,retry,report)
            activate_fem(session,sf,fem,ip,report)
            sync_solids(fem,bodies)
        working_fem=fem.FullPath
        write_mesh(fem,plan,report)
        verify_mesh(fem,sf,plan,report,False)
        report.stage('임시 FEM 저장 후 다시 열기')
        _save_native(fem,working_fem)
        close_copy(fem)
        fem=None
        fem,status=session.Parts.OpenBaseDisplay(working_fem)
        verify_rows(load_rows(status,report),'FEM 재열기',report)
        if _native_path(fem.FullPath)!=_native_path(working_fem):
            raise RuntimeError('다시 연 FEM 경로가 다릅니다.')
        activate_fem(session,sf,fem,ip,report)
        check_solids(fem,bodies)
        report.stage('재열기 후 연결·절점·요소와 셸 두께 검사')
        verify_mesh(fem,sf,plan,report,True)
        file_unchanged(ipath,old_ip)
        file_unchanged(source,initial)
        report.stage('최종 FEM 저장')
        try:
            save_as(session,fem,final)
            activate_fem(session,sf,fem,ip,report)
            check_solids(fem,bodies)
            verify_mesh(fem,sf,plan,report,False)
            file_unchanged(source,initial)
            file_unchanged(ipath,old_ip)
        except Exception as exc:
            if os.path.isfile(final) and _native_path(_read(fem,'FullPath') or working_fem)==_native_path(final):
                try:
                    with io.open(_failed_fem(final),'x',encoding='utf-8-sig') as note:
                        note.write('NX Module 3.9.1 · FEM 검증 실패\n'+one_line(exc))
                except OSError as problem:
                    report.row('실패 기록',one_line(problem))
            raise
        return dict(state='ok',ip=ipath,fem=final,
            message=mesh_summary(plan)+'\n재질과 해석 조건은 NX에서 지정하세요.')
    finally:
        # Never close unsaved documents belonging to the user's interactive session.
        visited=set()
        for doc in (fem,_by_path(session,temp),_by_path(session,retry),ip,_by_path(session,draft)):
            if doc is None or id(doc) in visited:
                continue
            visited.add(id(doc))
            tag=_read(doc,'Tag')
            if not tag or tag in existing or tag not in {p.Tag for p in _open_documents(session)}:
                continue
            try:
                close_copy(doc)
            except Exception as exc:
                report.warn('문서 닫기 실패 · '+one_line(exc))
        cleanup = [draft,temp,retry]
        if (staged != draft and os.path.basename(staged).lower().startswith(token.lower())
                and _native_path(os.path.dirname(staged)) == _native_path(folder)):
            cleanup.append(staged)
        for p in cleanup:
            if not os.path.islink(p) and os.path.isfile(p) and _by_path(session,p) is None:
                try:
                    os.unlink(p)
                except OSError as exc:
                    report.warn('임시 문서 정리 실패 · '+one_line(exc))
        if original_display is not None:
            try:
                st=session.Parts.SetDisplay(original_display,False,False)
                if isinstance(st,(tuple,list)) and len(st)>1:
                    load_rows(st[-1],report)
                if original_work is not None and session.Parts.BaseWork.Tag!=original_work.Tag:
                    session.Parts.SetWork(original_work)
            except Exception as exc:
                report.warn('기존 표시 파트 복원 실패 · '+one_line(exc))


def main():
    global NXOpen
    path=os.environ.get('NX_IDEALIZE_JOB','')
    report=None
    try:
        if path:
            with io.open(path,'r',encoding='utf-8-sig') as fp:
                request=json.load(fp)
                src=request['input']
        else:
            src=choose_interactive()
            if not src:
                return
        report=ModuleLog(path,src)
        if path and request.get("review")==1:
            report.viewer=LiveReview(report,src)
        import NXOpen
        import NXOpen.UF
        import NXOpen.Features
        import NXOpen.Assemblies
        import NXOpen.CAE
        try:
            import NXOpen.Utilities
        except ImportError:
            pass
        session=NXOpen.Session.GetSession()
        uf=NXOpen.UF.UFSession.GetUFSession()
        model=getattr(uf,'Modeling',None)
        result=run_module(session,uf,model if model is not None else uf.Modl,src,report)
    except StopRequested as exc:
        result=dict(state='cancel',message=one_line(exc))
    except Exception as exc:
        result=dict(state='error',message=(report.phase+'\n' if report else '')+failure_message(exc))
        if report:
            report.row('오류',traceback.format_exc())
    if report:
        if report.saved_ip:
            result['ip']=report.saved_ip
        result['warnings']=report.warnings
        if path and (result['state']=='error' or report.warnings):
            try:
                with io.open(path+'.log','w',encoding='utf-8-sig') as fp:
                    fp.write('\n'.join(report.journal))
            except OSError:
                pass
    if path:
        put_json(path+'.result.json',result)
    else:
        lines=[result['message'],result.get('ip',''),result.get('fem','')]+result.get('warnings',[])
        message('\n'.join(filter(None,lines)),16 if result['state']=='error' else 64)


if __name__=='__main__':
    main()

