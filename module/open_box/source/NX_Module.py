# -*- coding: utf-8 -*-
# NX_ASSY_37_ENTRYPOINT
"""NX Module 5.3.5 | Solid rectangular box and single-block mounting feet | Windows / NX 2007.
One assembly -> Master-linked DUMMY PRT -> Space Systems Thermal 2D QUAD4 FEM.
Run NX_Module_5.3.5.exe or use Tools > Journal > Play on this file in NX.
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


_COMPONENT_VERSION = re.compile(
    r'\bis\s+not\s+a\s+valid\s+version\s+of\s+(?:the\s+)?componen(?:t|et)\s+part\b',
    re.IGNORECASE)


def _version_notice(report,where,code,description):
    # Never classify a missing file, damaged database or duplicate by this text.
    if (str(code) in ('906','1020004','641044') or
            not _COMPONENT_VERSION.search(str(description)) or
            is_missing(code,description) or _storage_error(description) or _name_collision(description)):
        return False
    if report is not None:
        report.version_notice=True
        report.row('구성품 버전 안내 · 계속',str(where)+' · NX '+str(code)+' · '+one_line(description))
    return True


def _load_call(report,where,method,*args):
    """Only loader calls returning a status. The caller still validates actual NX objects."""
    try:
        return method(*args)
    except StopRequested:
        raise
    except Exception as exc:
        if (_read(exc,'nx_option_restore_error') or _read(exc,'nx_close_error') or
                not _version_notice(report,where,_read(exc,'ErrorCode'),exc)):
            raise
        return None


def _open_call(session,path,report,opener):
    try:
        part,status=opener(path)
    except StopRequested:
        raise
    except Exception as exc:
        if (_read(exc,'nx_option_restore_error') or _read(exc,'nx_close_error') or
                not _version_notice(report,path,_read(exc,'ErrorCode'),exc)):
            raise
        # Only reuse the exact document registered by NX. Do not take ownership.
        return _loaded_design(session,path,report,True),None,False
    return part,status,part is not None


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
            if _version_notice(report,name,code,desc):
                continue
            if is_missing(code,desc) and _optional_hardware(name,report):
                report.row('체결품 참조 생략',name+' · '+desc)
                continue
            rows.append((name, code, desc))
            if _read(report,'reference_mode') and is_missing(code,desc):
                key=_file_key(name)
                if key and key not in report.load_missing:
                    report.load_missing[key]=name
                    choices=report.catalog[1].get(key,())
                    report.row('NX 미로드 '+str(code),name+' → '+(' / '.join(choices) or '입력 폴더에 일치 파일 없음'))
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
            'find file using current search options' in s or
            'file not found' in s or 'unable to find file' in s or 'could not find file' in s or
            '파일을 찾을 수 없' in s or '파트를 찾을 수 없' in s or '부품을 찾을 수 없' in s)


def describe_load(row):
    name, code, desc = row
    return 'NX %s · %s · %s' % (code if code is not None else '?', name, desc)


def verify_rows(rows, phase, report):
    failures = []
    for row in rows:
        if _version_notice(report,phase+' · '+str(row[0]),row[1],row[2]):
            continue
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

    def equivalent(key,left,right):
        if key!='SearchDirectories':
            return left==right
        def canonical(pair):
            return ([os.path.normcase(os.path.normpath(p)) for p in pair[0]],list(map(bool,pair[1])))
        return canonical(left)==canonical(right)

    def change(key, value):
        prior = read(key)
        if not equivalent(key,prior,value):
            saved.append((key, prior))
            write(key, value)
        actual = read(key)
        shown = '%d개' % len(actual[0]) if key == 'SearchDirectories' else str(actual)
        report.row('로드 설정', '%s = %s' % (key, shown))
        if not equivalent(key,actual,value):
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
                    same = equivalent(key,read(key),old)
                except Exception:
                    same = False
                if not same:
                    write(key, old)
            except Exception as exc:
                failures.append(key + ' · ' + one_line(exc))
        for key, old in saved:
            try:
                if not equivalent(key,read(key),old):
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
    if mode in ('기존 NX 설정','현재 입력 폴더'):
        yield
        return
    try:
        opts = session.Parts.LoadOptions
    except Exception as exc:
        raise OptionUnavailable('LoadOptions · ' + one_line(exc))
    with _temporary_load_options(opts, report) as pair:
        read, change = pair
        try:
            if _read(opts,'AllowSubstitution') is not None:
                change('AllowSubstitution', False)
            if mode in ('검색 폴더','하위 폴더 검색'):
                dirs, flags = read('SearchDirectories')
                paths, recurse, positions = [], [], {}
                # Prefer a deterministic directory order. Some NX versions
                # reject large lists, so retry with one recursive root.
                local=([(source_dir,True)] if mode=='하위 폴더 검색' else
                       [(p,False) for p in (source_dir,requested_dir)+tuple(nested)])
                # The live Module job uses only the selected input tree.
                # The outer context restores the original NX list on exit.
                prior=[] if requested_dir or _read(report,'reference_mode') else list(zip(dirs,flags))
                for folder, deep in local+prior:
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
                report.row('검색 위치',' / '.join(paths)+(' · 하위 폴더 포함' if any(recurse) else ''))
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
    for obj in _open_documents(session) if session is not None else ():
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


def _show_part(session, part, report, loading=None):
    if _read(_read(session.Parts,'Work'),'Tag')!=part.Tag:
        value = _load_call(report,'PRT 표시',session.Parts.SetDisplay,part,False,False)
        if isinstance(value,(tuple,list)) and len(value)>1 and value[-1] is not None:
            rows = load_rows(value[-1],report)
            if loading is None:
                verify_rows(rows,'PRT 표시',report)
            else:
                # A newly displayed master may still have unloaded children.
                # Forward every status to the normal occurrence validation.
                loading.extend(rows)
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
    # The canonical IP name can be unrelated to the temporary FEM name.
    for doc in _open_documents(session):
        path = _read(doc, 'FullPath', '') or ''
        name = os.path.basename(path).lower()
        if ((name.startswith(nonce.lower()) and name.endswith('.prt')) or
                (os.path.isabs(path) and _native_path(path)==_native_path(requested))):
            consider(doc, 'Parts')
    if len(found) != 1:
        raise RuntimeError('Master에 연결된 새 Idealized Part %d개 · 요청 %s · NX %s' %
                           (len(found), requested, ' / '.join(details) or '반환된 파트 없음'))
    ip = next(iter(found.values()))
    path = _read(ip, 'FullPath', '') or ''
    if not os.path.isabs(path):
        _name_new_ip(session,ip,requested,report)
    report.row('이상화 실제 경로', ip.FullPath)
    return ip


def _name_new_ip(session,ip,requested,report):
    # Only for a verified, newly created IP. Never SaveAs a Master tree.
    if _native_path(ip.FullPath or '.')==_native_path(requested):
        return
    absent(session,requested)
    rename=_read(_read(_read(report,'uf'),'Part'),'Rename')
    if not callable(rename):
        raise RuntimeError('새 이상화 파트의 NX 경로를 지정할 수 없습니다. '+requested)
    rename(ip.Tag,requested)
    if not os.path.isabs(ip.FullPath) or _native_path(ip.FullPath)!=_native_path(requested):
        raise RuntimeError('새 이상화 파트 이름과 저장 경로가 다릅니다. '+requested)
    report.row('새 DUMMY 경로 지정',requested)


def _idealized_document(session,sf,master,solids,fem_path,ip_path,report):
    # A temporary FEM asks NX itself to instantiate its CAE master relationship.
    # Supply the selected occurrence tags in the master assembly coordinate system.
    previous = {doc.Tag for doc in _open_documents(session)}
    names = {os.path.normcase(n) for n in os.listdir(os.path.dirname(ip_path))}
    fem = None
    create = _read(sf,'CreateFem')
    tags = [s.Tag for s in solids]
    if callable(create) and not callable(_read(session.Parts,'FileNew')):
        report.row('생성 API','UF.Sf.CreateFem · Box 솔리드 %d개 · 임시 FEM' % len(tags))
        try:
            handle = create(fem_path,master.Tag,ip_path,False,len(tags),tags,
                            _SPACE,'Thermal',0,[])
        except TypeError:
            # Some Python UF wrappers derive the counts from the two arrays.
            if os.path.exists(ip_path) or os.path.exists(fem_path) or _by_path(session,ip_path) or _by_path(session,fem_path):
                raise
            handle = create(fem_path,master.Tag,ip_path,False,tags,_SPACE,'Thermal',[])
        fem = _native_tag_object(session,handle) if handle else None
        if fem is None:
            fem = _by_path(session,fem_path)
    else:
        cae = _read(NXOpen,'CAE')
        if cae is None:
            raise RuntimeError('NXOpen.CAE 및 UF.Sf.CreateFem을 찾지 못했습니다.')
        report.row('생성 API','CAE.FemCreationOptions.SetCadData · 임시 FEM')
        fem = _space_new(session,fem_path,master.PartUnits,report)
        opts = fem.NewFemCreationOptions()
        sync = fem.NewFemSynchronizeOptions()
        try:
            opts.SetAutoGenIdeal(False)
            opts.SetCadData(master,ip_path)
            opts.SetGeometryOptions(_enum_group(cae,'FemCreationOptions','UseBodiesOption').SelectedBodies,solids,sync)
            ax = _native_enum(_enum_group(cae,'BaseFemPart','AxisymAbstractionType'),
                              ('None','NoneValue','None_','_None','NotSet'))
            opts.SetSolverOptions(_SPACE,'Thermal',ax)
            opts.SetDescription([])
            fem.FinalizeCreation(opts)
        finally:
            for item in (opts,sync):
                release = _read(item,'Dispose')
                if release:
                    release()
    if fem is None or fem.Tag==master.Tag or _native_path(fem.FullPath)!=_native_path(fem_path):
        raise RuntimeError('임시 FEM 문서를 식별하지 못했습니다.')
    if callable(_read(fem,'GetSolverAndAnalysisType')):
        _check_space(fem)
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
    if (proto is None or _read(proto,'Tag')!=master.Tag or
            not _read(proto,'FullPath') or _native_path(proto.FullPath)!=_native_path(source)):
        raise RuntimeError('Master 컴포넌트가 로드되지 않았거나 원본과 일치하지 않습니다.')
    report.row('원본 연결 확인','IsIdealizedPart=True · Master='+source)
    return ref


def _new_linked_dummy(session,sf,master,solids,cad,report):
    """Obtain the NX Master link, then discard the seed FEM before any edits."""
    folder=os.path.dirname(cad.path)
    temp=os.path.join(folder,'nxmod_'+uuid.uuid4().hex+'.fem')
    absent(session,temp)
    cad.prepare(session,report)
    absent(session,cad.path)
    previous={p.Tag for p in _open_documents(session)}
    seed=None
    try:
        seed,ip=_idealized_document(session,sf,master,solids,temp,cad.path,report)
        _name_new_ip(session,ip,cad.path,report)
        cad.bind(ip,previous)
        cad.written=_result_version(cad.path)
        _show_part(session,ip,report)
    finally:
        # Only remove the unique seed owned by this call. The native IP,
        # Master and all input components remain loaded in the same session.
        if seed is None:
            seed=_by_path(session,temp)
        if (seed is not None and seed.Tag not in previous and
                _native_path(seed.FullPath)==_native_path(temp)):
            close_copy(seed)
        if _by_path(session,temp) is None and os.path.isfile(temp) and not os.path.islink(temp):
            try:
                os.unlink(temp)
            except OSError as exc:
                report.warn('임시 FEM 정리 실패 · '+one_line(exc))
    _show_part(session,ip,report)
    cad.written=_result_version(cad.path)
    report.row('DUMMY 준비','Master 연결 생성 후 임시 FEM 닫기 · '+cad.path)
    return ip


def _same_dummy(expected,actual):
    # Equal volume alone cannot catch a moved mounting pad or swapped wall.
    if len(expected.blocks)!=len(actual.blocks) or abs(actual.volume()/expected.volume()-1.)>2.e-5:
        raise RuntimeError('DUMMY 바디 수 또는 체적이 설계한 외곽과 다릅니다.')
    def corners(grid,block):
        _,lo,hi=block
        return (grid.world(p) for p in itertools.product(*zip(lo,hi)))
    for i,(a,b) in enumerate(zip(expected.blocks,actual.blocks),1):
        pairs=zip(corners(expected,a),corners(actual,b))
        if a[0]!=b[0] or any(max(map(abs,delta(u,v)))>EPS for u,v in pairs):
            raise RuntimeError('DUMMY 블록 %d의 위치 또는 크기가 달라졌습니다.'%i)


def _save_native(ip,path):
    status = ip.Save(_native_enum(NXOpen.BasePart.SaveComponents,('FalseValue','False','False_')),
                     _native_enum(NXOpen.BasePart.CloseAfterSave,('FalseValue','False','False_')))
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX 문서 저장 실패 · 저장되지 않은 파트나 객체가 있습니다.')
        finally:
            status.Dispose()
    for _ in range(20):
        if os.path.isfile(path) and os.stat(path).st_size>0:
            return
        time.sleep(.1)
    raise RuntimeError('저장 파일 없음 또는 빈 파일 · '+path)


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
    f.title = 'NX Module 5.3.5  |  원본 조립품 PRT 선택'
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
                    with tempfile.TemporaryDirectory(prefix='NXmesh_',dir=_read(report,'reference_dir') or None) as folder:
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
                     message='직사각형으로 단순화할 Box 본체를 선택하세요.')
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
TITLE = 'NX Module 5.3.5'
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
        self.path=path
        self.restart(src)
    def restart(self,src):
        seq=getattr(getattr(self,'monitor',None),'seq',0)
        self.monitor=RunMonitor(self.path,[src]) if self.path else None
        if self.monitor:
            self.monitor.seq=seq
        self.source=os.path.abspath(src) if src else ''
        self.thermal_dump=None
        self.reference_dir=os.path.dirname(self.source)
        self.catalog=self.reference_mode=None
        self.load_missing={}
        self.version_notice=False
        self.unresolved=set()
        self.source_tags=set()
        self.input_paths=set()
        self.mesh_label=''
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


class ResetRequested(StopRequested):
    """Return to the file picker only after the NX transaction has unwound."""


def _reset_template():
    # Standard modeless Win32 tool window. Keep its controls in the NX
    # thread, independent of the separate review application's message pump.
    def wide(text):
        return (text+'\0').encode('utf-16le')
    data=bytearray(struct.pack('<IIHhhhh',0x80c000c0,0x80,1,0,0,110,32))
    data.extend(b'\0'*4+wide(TITLE)+struct.pack('<H',9)+wide('Malgun Gothic'))
    data.extend(b'\0'*(-len(data)%4))
    data.extend(struct.pack('<IIhhhhHHH',0x50010000,0,6,5,98,22,3,65535,0x80))
    return bytes(data)+wide('입력 초기화')+b'\0\0'


def _review_window(c,w,u):
    # Locate just the NX Module launcher that started this job. Another
    # review window on the same desktop may be running a different job.
    kernel=c.WinDLL('kernel32',use_last_error=True)
    class Entry(c.Structure):
        _fields_=[('size',w.DWORD),('usage',w.DWORD),('pid',w.DWORD),
                  ('heap',c.c_size_t),('module',w.DWORD),('threads',w.DWORD),
                  ('parent',w.DWORD),('priority',w.LONG),('flags',w.DWORD),
                  ('file',w.WCHAR*260)]
    snap=kernel.CreateToolhelp32Snapshot
    snap.restype=w.HANDLE
    handle=snap(2,0)
    if handle in (None,c.c_void_p(-1).value):
        return None
    parents={}
    try:
        row=Entry()
        row.size=c.sizeof(row)
        step=kernel.Process32FirstW
        while step(w.HANDLE(handle),c.byref(row)):
            parents[row.pid]=row.parent
            step=kernel.Process32NextW
    finally:
        kernel.CloseHandle(w.HANDLE(handle))
    chain=set()
    pid=os.getpid()
    while pid in parents and parents[pid] not in chain:
        pid=parents[pid]
        chain.add(pid)
    find=u.FindWindowExW
    find.argtypes=[w.HWND,w.HWND,w.LPCWSTR,w.LPCWSTR]
    find.restype=w.HWND
    hwnd=None
    while True:
        hwnd=find(None,hwnd,'NXModule37Review',None)
        if not hwnd:
            return None
        owner=w.DWORD()
        u.GetWindowThreadProcessId(w.HWND(hwnd),c.byref(owner))
        if owner.value in chain:
            return hwnd


class _InputButton:
    """Expose reset while waiting for a Box selection or CAD approval."""
    def __init__(self,viewer):
        import ctypes as c
        from ctypes import wintypes as w
        u=c.WinDLL('user32',use_last_error=True)
        handler=c.WINFUNCTYPE(c.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPARAM)
        self.clicked=False
        @handler
        def proc(hwnd,msg,wp,lp):
            if msg==0x111 and (wp&65535)==3 and (wp>>16)==0:
                self.clicked=True
                return 1
            return int(msg==0x10)
        self.proc=proc
        self.template=c.create_string_buffer(_reset_template())
        create=u.CreateDialogIndirectParamW
        create.argtypes=[w.HINSTANCE,c.c_void_p,w.HWND,handler,w.LPARAM]
        create.restype=w.HWND
        owner=_review_window(c,w,u)
        self.hwnd=w.HWND(create(None,self.template,owner,proc,0))
        if not self.hwnd:
            raise c.WinError(c.get_last_error())
        def pump():
            msg=w.MSG()
            while u.PeekMessageW(c.byref(msg),self.hwnd,0,0,1):
                u.TranslateMessage(c.byref(msg))
                u.DispatchMessageW(c.byref(msg))
            if self.clicked:
                raise ResetRequested('입력을 초기화했습니다.')
        self.poll=pump
        self.close=lambda: u.DestroyWindow(self.hwnd)
        try:
            # Put the small movable tool alongside the review window.
            rect=w.RECT()
            if owner and u.GetWindowRect(w.HWND(owner),c.byref(rect)):
                box=w.RECT()
                u.GetWindowRect(self.hwnd,c.byref(box))
                width,height=box.right-box.left,box.bottom-box.top
                x=rect.left+12
                y=rect.bottom+4
                if y+height>u.GetSystemMetrics(77)+u.GetSystemMetrics(79):
                    y=rect.top+40
                    x=max(x,rect.right-width-16)
                u.SetWindowPos(self.hwnd,None,x,y,0,0,0x15)
            elif not owner:
                u.SetWindowPos(self.hwnd,w.HWND(-1),24,80,0,0,0x11)
            if owner and not viewer.controls:
                # Snapshot only the launcher's own input controls on its
                # first selection, before any overrides are accepted.
                viewer.controls=_default_edits(c,w,u,owner)
            u.ShowWindow(self.hwnd,4)
        except Exception:
            self.close()
            raise


def _default_edits(c,w,u,owner):
    # User32 marshals WM_GETTEXT / WM_SETTEXT. Never target a window by
    # title alone. Check the owning process and the parent again on reset.
    find=u.FindWindowExW
    send=u.SendMessageTimeoutW
    send.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM,w.UINT,w.UINT,c.POINTER(c.c_size_t)]
    send.restype=c.c_ssize_t
    initial=[]
    item=None
    while True:
        item=find(owner,item,'Edit',None)
        if not item:
            break
        buf=c.create_unicode_buffer(96)
        length=c.c_size_t()
        if send(item,13,96,c.addressof(buf),2,150,c.byref(length)):
            if re.fullmatch(r'\s*[0-9]+(?:[.,][0-9]+)?\s*',buf.value):
                initial.append((item,buf.value))
    if not initial:
        return None
    def restore():
        if _review_window(c,w,u)!=owner:
            return
        for item,value in initial:
            if u.IsChild(w.HWND(owner),w.HWND(item)):
                buf=c.create_unicode_buffer(value)
                send(item,12,0,c.addressof(buf),2,150,c.byref(c.c_size_t()))
    return restore


@contextlib.contextmanager
def _reset_button(viewer):
    button=None
    if os.name=='nt' and not getattr(viewer.report,'tabs',False):
        try:
            button=_InputButton(viewer)
        except Exception as exc:
            viewer.report.warn('입력 초기화 버튼 표시 실패 · '+one_line(exc))
    try:
        yield button.poll if button else lambda: None
    finally:
        if button:
            button.close()


def settings_dialog(candidates,job):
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
    label(10,27,365,'Box를 선택하세요. 같은 부품도 조립 위치별로 구분됩니다.')
    add(0x83,100,10,42,370,85,'',0x00b10101,0x200)
    fields=[('size',101,10,135,300,'목표 요소 크기 (mm) · 0은 자동 최대',0.0)]
    for key,no,x,y,width,txt,default in fields:
        label(x,y,width,txt)
        add(0x81,no,x,y+13,77,15,'%g'%job.get(key,default),0x10080,0x200)
    label(10,174,370,'Space Systems Thermal mm · Mesh Mating · Glue Coincident')
    label(10,189,370,'본체 6면과 Foot 밑면에만 2D 요소를 만듭니다.')
    label(10,210,371,'원본과 Master 연결을 유지하고 DUMMY의 바디만 2D FEM에 사용합니다.')
    label(10,224,371,'2D QUAD4 전용  ·  셸 물성과 재질은 NX에서 설정하세요.')
    add(0x80,3,10,244,86,18,'입력 초기화',0x10000)
    add(0x80,1,223,244,78,18,'외곽 만들기',0x10001)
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
            if msg==0x111 and wp & 65535==3:
                end(hwnd,3)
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
                        if not math.isfinite(val) or val<0:
                            raise ValueError
                    except ValueError:
                        message(txt+' 값을 확인하세요.',48)
                        return 1
                    result[key]=val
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
    if code==3:
        raise ResetRequested('입력을 초기화했습니다.')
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
                    if e.name.lower().endswith('.prt') and e.is_file(follow_symlinks=False):
                        if not _inside_folder(e.path,folder):
                            continue
                        index[e.name.casefold()].append(e.path)
                        has_parts=True
                    elif recurse and e.is_dir(follow_symlinks=False):
                        src=getattr(report,'source','')
                        if src and _native_path(e.path)==_native_path(os.path.splitext(src)[0]+'_i'):
                            continue
                        if (e.name.casefold().endswith('_i') and
                                any(os.path.isfile(os.path.join(e.path,k)) for k in ('Module.log','Panel.log'))):
                            continue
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


def _file_key(name):
    leaf=_text(name).strip('"').replace('\\','/').rsplit('/',1)[-1].strip().casefold()
    leaf=re.sub(r'\.prt\.\d+$','.prt',leaf.strip('"').strip("'"))
    if not leaf or leaf in ('.','..','(파일명 미제공)'):
        return ''
    return leaf if leaf.endswith('.prt') else leaf+'.prt'


# Match filename tokens, never a parent directory or a complete occurrence chain.
# Keep this in sync with PanelDesk for direct multi-file drops (verified at build).
_HARDWARE_PATTERN = r'(?<![^\W_])(?:(?:WASHER|BOLT|INSERT|SCREW|NUT|SHCS|HSCS|CHCS|HARDWARE|FASTENER|(?:평|스프링)?와[셔샤]|(?:육각)?볼트|인서트|나사|너트)(?:\d+|[A-Z]|M\d+(?:[.,]\d+)?)?|M\s*(?:12(?:[.,]0+)?|(?:1[01]|[1-9])(?:[.,]\d+)?))(?:\s*[X×*]\s*\d+(?:[.,]\d+)?L?)*(?![^\W_]|[.,]\d)'
_STRUCTURE_PATTERN = r'PANEL|PLATE|BRACK(?:ET|TE)|(?<![A-Z])BKT|FRAME|SUPPORT|LONGERON|STIFFENER|REINFORC|HOLDER|HOLE|HEAT[ _-]*PIPE|BOX|HOUSING|CHASSIS|ENCLOSURE|패널|판넬|브래킷|브라켓|보강|지지대|구멍|홀|박스|하우징'
_hardware_token = re.compile(_HARDWARE_PATTERN,re.I)
_structure_token = re.compile(_STRUCTURE_PATTERN,re.I)


def _hardware_name(name):
    stem=_file_key(name)[:-4]
    return bool(_hardware_token.search(stem) and not _structure_token.search(stem))


def _optional_hardware(name,report):
    key=_file_key(name)
    return (_read(report,'reference_mode') and key!=_file_key(_read(report,'source')) and
            _hardware_name(key) and not re.search(r'(?<![a-z])(?:wave|link|master)(?![a-z])',key))


def _local_reference(name,folder,index,parent='',resolved=None):
    # Anchor the lookup at the input. A renamed project tree can still
    # contain two files of the same name, so prefer an explicit parent
    # directory over an arbitrary enumeration order.
    key=_file_key(name)
    choices=index.get(key,())
    if not choices:
        return None
    for base in (folder,parent):
        if not base:
            continue
        direct=[p for p in choices if _native_path(os.path.dirname(p))==_native_path(base)]
        if direct:
            choices=direct
            break
    if len(choices)>1 and resolved and resolved.get(key) in choices:
        return resolved[key]
    if len(choices)>1:
        raise RuntimeError('여러 하위 폴더에 같은 이름의 참조 PRT가 있습니다. 사용할 파일을 입력 폴더에 두세요. '+
                           ' / '.join(choices[:3]))
    return choices[0]


def _assembly_apis(uf):
    for attr in ('Assem','Assembly'):
        api=_read(uf,attr)
        if api is not None:
            yield api


def _instances(api,part):
    seen=set()
    tag=0
    while True:
        tag=_tag_value(api.CycleInstOfPart(part.Tag,tag))
        if not tag or tag in seen:
            return
        seen.add(tag)
        yield tag


def _assembly_children(uf,part,comp=None):
    """Use real occurrences from this placement, even in an incomplete NX tree."""
    root=comp if comp is not None else _read(_read(part,'ComponentAssembly'),'RootComponent')
    failure=None
    try:
        children=list(root.GetChildren()) if root is not None else []
    except Exception as exc:
        children=[]
        failure=exc
    # PanelInventory._query_panel_children: reject root, indirect children
    # and duplicate occurrence tags, never repeated placements of one part.
    parent_tag=_read(root,'Tag')
    managed,children=children,[]
    seen=set()
    for child in managed:
        tag=_read(child,'Tag')
        owner=_read(_read(child,'Parent'),'Tag')
        if child is root or (tag and (tag==parent_tag or tag in seen)):
            continue
        if owner and parent_tag and owner!=parent_tag:
            continue
        if tag:seen.add(tag)
        children.append(child)
    for api in _assembly_apis(uf):
        try:
            parent=_read(root,'Tag')
            if not parent and comp is None:
                parent=_tag_value(api.AskRootPartOcc(part.Tag))
            if not parent:
                continue
            try:
                tags=api.AskPartOccChildren(parent)
            except Exception:
                tags=[]
            # Depending on the NX Python binding, the array is returned
            # directly or together with the number of child occurrences.
            if tags:
                tags=next((v for v in tags if isinstance(v,(tuple,list))),tags)
            # Map UF instance records through this particular parent. A
            # prototype may occur several times at different positions.
            if not tags and not children and callable(_read(api,'AskPartOccOfInst')):
                tags=(api.AskPartOccOfInst(parent,t) for t in _instances(api,part))
            for value in tags or ():
                tag=_tag_value(value)
                if not tag or tag==parent or tag in seen:
                    continue
                child=_native_tag_object(None,tag)
                if _read(child,'Tag')==tag and callable(_read(child,'GetChildren')):
                    children.append(child)
                    seen.add(tag)
        except Exception:
            continue
    if failure and not children:
        raise failure
    return children


def _uf_filename(api,instance,occurrence=None):
    if instance:
        try:
            name=_text(api.AskPartNameOfChild(instance))
            if name:
                return name
        except Exception:
            pass
    for tag in (occurrence,instance):
        if tag:
            try:
                name=_text(api.AskComponentData(tag))
                if name:
                    return name
            except Exception:
                pass
    return ''


def _member_name(uf,child):
    # DisplayName is a user editable occurrence label, frequently unrelated
    # to the prototype filename. Prefer the NX assembly record for unloaded
    # occurrences. The instance tag is not the same as the occurrence tag.
    proto=_read(child,'Prototype')
    path=_text(_read(proto,'FullPath'))
    if path and os.path.isabs(path) and os.path.isfile(path):
        return path
    tag=_read(child,'Tag')
    if tag:
        for api in _assembly_apis(uf):
            try:
                instance=_tag_value(api.AskInstOfPartOcc(tag))
            except Exception:
                instance=None
            name=_uf_filename(api,instance,tag)
            if name:
                return name
    return path


def _child_files(uf,part,report):
    """Read names while the parent is current, before loading any child."""
    try:
        children=_assembly_children(uf,part)
    except Exception as exc:
        report.row('조립 구조 진단','GetChildren · '+one_line(exc))
        children=[]
    names=[]
    suppressed_children=[]
    for c in children:
        if _read(c,'IsSuppressed',False):
            suppressed_children.append(c)
            continue
        name=_member_name(uf,c)
        if name:
            names.append(name)
    # Some NX versions return an empty GetChildren() in structure-only
    # mode. Read the instance records of this prototype directly. Never
    # zip them to children by list order or use the parent as a child.
    for api in _assembly_apis(uf):
        cycle=_read(api,'CycleInstOfPart')
        if not callable(cycle):
            continue
        # A visible sibling does not prove that all other instances
        # are visible. Supplement even a partially populated tree.
        ignored=set()
        for c in suppressed_children:
            try:
                ignored.add(_tag_value(api.AskInstOfPartOcc(c.Tag)))
            except Exception:
                pass
        found=[]
        try:
            for count,tag in enumerate(_instances(api,part),1):
                if tag in ignored:
                    continue
                pulse(report,'UF 인스턴스 참조 확인',count,unit='개')
                try:
                    suppressed=api.AskSuppressState(tag)
                    if (suppressed[0] if isinstance(suppressed,(tuple,list)) else suppressed):
                        continue
                except Exception:
                    pass
                name=_uf_filename(api,tag)
                if name:
                    found.append(name)
        except StopRequested:
            raise
        except Exception as exc:
            report.row('UF 참조 조회 진단',one_line(exc))
        if found:
            report.row('UF 인스턴스 참조','%d개'%len(found))
            return list(dict.fromkeys(names+found))
    # User-edited display labels cannot establish that a particular
    # file is required. Use them only for unresolved occurrences later.
    return names


def _snapshot_members(part,report):
    """Publish actual direct references before opening any member or asking for bodies."""
    if not vars(report).get('desktop_scan') or not report.path:
        return
    try:
        uf=report.uf
        names=_child_files(uf,part,report)
        display={}
        for path in names:
            leaf=_file_key(path)
            if leaf and leaf!=_file_key(report.source) and not _hardware_name(leaf):
                display[leaf]=os.path.basename(path.replace(chr(92),'/'))
        try:
            children=_assembly_children(uf,part)
        except StopRequested:
            raise
        except Exception as exc:
            children=[]
            report.row('초기 배치 확인',one_line(exc))
        for c in children:
            path=_member_name(uf,c)
            label=_text(_read(c,'DisplayName'))
            if (path or label) and not _hardware_name(path or label):
                leaf=_file_key(path or label)
                if leaf!=_file_key(report.source):
                    display[leaf]=os.path.basename(path.replace(chr(92),'/')) or label
        if display:
            report.scan_names.update(display)
            index=(report.catalog or ([],{}))[1]
            parts=[dict(id=i+1,parent=0,name=name,state='참조 확인 중' if key in index else '참조 경로 확인 중',keys=[])
                   for i,(key,name) in enumerate(report.scan_names.items())]
            put_json(report.path+'.parts.json',dict(parts=parts))
    except StopRequested:
        raise
    except Exception as exc:
        report.row('초기 목록 생략',one_line(exc))


def _parent_mode(components):
    # Python bindings expose the no-children value under several names.
    for key in ('NotSet','NoneValue','None','NoneOption','None_','_None'):
        value=_read(components,key)
        if value is not None:
            return value
    return None


def _self_load(part,report):
    if _read(part,'IsFullyLoaded',True):
        return []
    load=_read(part,'LoadThisPartFully')
    if not callable(load):
        return []
    return load_rows(_load_call(report,'PRT 완전 로드',load),report)


class _RegistrationConflict(RuntimeError):
    """A path in the NX session could not be reconciled with the request."""


def _already_open(code,detail):
    # Handle the NX error only around opening an existing design. A conflict
    # in SaveAs, NewPart or FEM publication remains a hard failure.
    return str(code)=='1020004' or (code is None and re.search(r'\b1020004\b',detail))


def _loaded_design(session,path,report,after_error=False):
    """Re-read the current NX session. A leaf name is a hint, never proof."""
    key=_native_path(path)
    leaf=os.path.basename(path)
    names=(path,leaf,os.path.splitext(leaf)[0])
    def candidates():
        parts=session.Parts
        # FindObject also sees documents which are neither Work nor Display.
        find=_read(parts,'FindObject')
        if callable(find):
            for name in names:
                try:
                    yield find(name)
                except Exception:
                    pass
        for p in _open_documents(session):
            yield p
        if after_error:
            ask=_read(_read(_read(report,'uf'),'Part'),'AskPartTag')
            if callable(ask):
                for name in names:
                    try:
                        tag=_tag_value(ask(name))
                        if tag:
                            yield _native_tag_object(session,tag)
                    except Exception:
                        pass
    other=None
    for candidate in candidates():
        actual=_text(_read(candidate,'FullPath'))
        if not actual or not os.path.isabs(actual):
            continue
        if os.path.basename(actual).casefold()!=leaf.casefold():
            continue
        if _native_path(actual)!=key:
            other=actual
            continue
        return candidate
    if other:
        raise _RegistrationConflict('NX에 다른 경로의 동명 PRT가 열려 있습니다. 요청 '+path+
                                    ' · 열린 파일 '+other+' · 두 파일을 변경하지 않았습니다.')
    return None


def _open_prt(session,path,report,opener,display=False):
    """One open attempt. NX may register the part even if the call throws."""
    part=_loaded_design(session,path,report)
    rows=[]
    created=False
    if part is None and callable(opener):
        operation=getattr(opener,'__name__','PRT 열기')
        report.row('NX 열기',operation+' · '+path)
        try:
            part,status,created=_open_call(session,path,report,opener)
        except Exception as exc:
            code,detail=_read(exc,'ErrorCode'),one_line(exc)
            duplicate=_already_open(code,detail)
            if not duplicate and not is_missing(code,detail):
                raise
            report.row('NX 열기 진단',path+' · '+detail)
            part=_loaded_design(session,path,report,True)
            if part is None:
                if duplicate:
                    raise _RegistrationConflict('NX 1020004 · '+operation+' · '+path+
                        ' · 같은 경로로 열린 PRT를 확인하지 못했습니다. 원본과 결과를 유지했습니다.') from exc
                raise
            # Continue through full member loading and occurrence validation.
            # A registered master alone is no evidence of a complete assembly.
        else:
            rows=load_rows(status,report)
            duplicates=[r for r in rows if _already_open(r[1],str(r[2]))]
            if part is None and (duplicates or _read(report,'version_notice') or any(is_missing(r[1],r[2]) for r in rows)):
                part=_loaded_design(session,path,report,True)
            if duplicates and part is not None:
                # Only an exact duplicate of this document can be recovered
                # here. Diagnostics for any other member must remain visible.
                for row in duplicates:
                    if (_file_key(row[0])==_file_key(path) and
                            _native_path(_read(part,'FullPath',''))==_native_path(path) and
                            _loaded_design(session,path,report,True) is not None):
                        report.row('NX 등록 확인',describe_load(row))
                        rows.remove(row)
                        created=False
    if part is not None:
        actual=_text(_read(part,'FullPath'))
        if not os.path.isabs(actual) or _native_path(actual)!=_native_path(path):
            raise _RegistrationConflict('요청한 PRT와 NX가 연 경로가 다릅니다. '+path+' · '+actual)
        # NX can mark a newly opened document modified while resolving its
        # members. Use the in-session input, never save or reload it to clear
        # that flag. Path and occurrence checks still apply to every member.
        if not created:
            report.row('열린 PRT 재사용',actual)
        if display:
            if _native_path(path)==_native_path(report.source):
                _snapshot_members(part,report)
            part=_show_part(session,part,report,rows)
    return part,rows,created


def _preload_members(session,part,folder,index,report,rows):
    """Read one level at a time, then open only referenced local prototypes.

    Like the panel/longeron inventory, no temporary origin geometry is used
    as an assembly occurrence. Binding and position checks follow this pass.
    """
    uf=_read(report,'uf')
    parts=session.Parts
    opener=_read(parts,'OpenBase') or _read(parts,'Open')
    lookup={}
    seen={_native_path(part.FullPath)}
    pending=collections.deque([(part,rows)])
    while pending:
        parent,diagnostics=pending.popleft()
        parent_dir=os.path.dirname(parent.FullPath)
        names=_child_files(uf,parent,report)
        was_partial=not _read(parent,'IsFullyLoaded',True)
        more=_self_load(parent,report)
        if was_partial:
            names.extend(_child_files(uf,parent,report))
        diagnostics=diagnostics+more
        verify_rows([r for r in diagnostics if not is_missing(r[1],r[2])],'조립 구조 읽기',report)
        # Stale-path load messages can describe a grandchild. Resolve real
        # direct references first, before resorting to a diagnostic name.
        missing=[r[0] for r in diagnostics if is_missing(r[1],r[2])]
        if not names:
            names=missing
        elif _read(report,'reference_mode'):
            names.extend(n for n in missing if _file_key(n) in index)
        for name in dict.fromkeys(names):
            # Let NX resolve hardware as part of the master. It is never a
            # mandatory standalone prototype for the module inventory.
            if _optional_hardware(name,report):
                continue
            local=_local_reference(name,folder,index,parent_dir,lookup)
            if not local:
                if _file_key(name):
                    lookup.setdefault(_file_key(name),None)
                report.row('입력 폴더 밖 참조 확인',str(name))
                continue
            key=_file_key(name)
            if lookup.get(key) and lookup[key]!=local:
                raise RuntimeError('하위 조립품의 동명 PRT 경로가 다릅니다. '+lookup[key]+' / '+local)
            if _native_path(local)==_native_path(part.FullPath):
                continue
            lookup[key]=local
            tag=_native_path(local)
            if tag in seen:
                continue
            seen.add(tag)
            pulse(report,'입력 폴더에서 하위 PRT 읽기 · '+os.path.basename(local),len(seen)-1,unit='개')
            report.row('하위 PRT 참조',os.path.basename(parent.FullPath)+' → '+local)
            try:
                proto,nested,_=_open_prt(session,local,report,opener)
            except Exception as exc:
                if isinstance(exc,_RegistrationConflict) or not is_missing(_read(exc,'ErrorCode'),one_line(exc)):
                    raise
                report.row('부품 연결 재시도',local+' · '+one_line(exc))
                continue
            if proto is None:
                if not callable(opener):
                    continue
                verify_rows(nested,'하위 PRT 직접 열기',report)
                if _read(report,'version_notice'):
                    # Do not prevent other siblings from loading. The required map
                    # still includes this file for final occurrence validation.
                    continue
                raise MissingPart('참조 파일을 열지 못했습니다. '+local)
            pending.append((proto,nested))
    return lookup


def _part_map(report):
    session=_read(report,'session')
    return {p.Tag:p for p in _open_documents(session)} if session is not None else {}


def _component_part(c,docs):
    # An unloaded component can expose a generic NXObject. The only
    # interchangeable document is one with exactly the same NX tag.
    proto=_read(c,'Prototype')
    tag=_read(proto,'Tag')
    if tag and tag in docs and _read(proto,'Bodies') is None:
        doc=docs[tag]
        path=_text(_read(proto,'FullPath'))
        if (_read(doc,'Bodies') is not None and _read(doc,'FullPath') and
                (not path or _native_path(path)==_native_path(doc.FullPath))):
            return doc
    return proto


def _reference_tree(part,report):
    docs=_part_map(report)
    uf=_read(report,'uf')
    pending=_assembly_children(uf,part)
    seen=set()
    while pending:
        c=pending.pop()
        if _read(c,'IsSuppressed',False):
            continue
        tag=_read(c,'Tag',id(c))
        if tag in seen:
            continue
        seen.add(tag)
        pulse(report,'ASSY 내부 PRT 경로 확인',len(seen),unit='개')
        proto=_component_part(c,docs)
        if not _read(proto,'FullPath') or not _read(proto,'IsFullyLoaded',True):
            if _optional_hardware(_member_name(uf,c) or _read(c,'DisplayName'),report):
                continue
        yield c,proto
        # Query descendants only when their parent is available. The next
        # traversal can discover another level after its parent is opened.
        if _read(proto,'FullPath') and _read(proto,'IsFullyLoaded',True):
            pending.extend(_assembly_children(uf,proto,c))


def _check_references(part,folder,index,report,required):
    # An NX session can have a component of the same name already loaded.
    matches=set()
    external=set()
    modified={part.FullPath} if _read(part,'IsModified',False) else set()
    for c,proto in _reference_tree(part,report):
        actual=_read(proto,'FullPath','')
        if not actual:
            name=_member_name(_read(report,'uf'),c) or _read(c,'DisplayName','')
            raise MissingPart('하위 PRT를 찾을 수 없습니다. '+str(name)+' · '+folder)
        if not _read(proto,'IsFullyLoaded',True):
            raise MissingPart('참조 PRT가 부분 로드 상태입니다. '+actual)
        expected=_local_reference(actual,folder,index,resolved=required)
        if expected:
            if _native_path(actual)!=_native_path(expected):
                raise RuntimeError('같은 이름의 다른 PRT가 로드됐습니다. NX에서 해당 조립품을 닫고 다시 실행하세요. '+
                                   '입력 폴더 파일 '+expected+' · NX 로드 파일 '+actual)
            matches.add(actual)
        else:
            if _read(report,'reference_mode'):
                raise _RegistrationConflict('입력 폴더에 없는 PRT가 외부 경로에서 로드됐습니다. '+
                                            '필요한 파일 '+os.path.basename(actual)+' · 입력 폴더 '+folder+
                                            ' · 외부 파일 '+actual)
            external.add(actual)
        if _read(proto,'IsModified',False):
            modified.add(actual)
    # A successful OpenBase alone does not prove that the occurrence in
    # the original assembly now references this file.
    missing={k for k in required if not _optional_hardware(k,report)}-{_file_key(p) for p in matches|external}
    if missing:
        raise MissingPart('조립품에 연결되지 않은 필수 PRT · '+', '.join(sorted(missing)[:8])+' · '+folder)
    if _read(report,'input_paths') is not None:
        report.input_paths.update(_native_path(p) for p in matches|external)
    for path in sorted(matches|external):
        report.row('참조 PRT',path)
    for path in sorted(modified):
        report.row('미저장 변경 유지','현재 NX 형상을 사용합니다. 원본은 저장하지 않습니다. '+path)
    summary='PRT 자동 참조 · 입력 폴더 및 하위 %d개 · 외부 참조 %d개 · %s'%(len(matches),len(external),folder)
    report.row('ASSY 자동 참조',summary)
    viewer=_read(report,'viewer')
    if viewer is not None:
        viewer.meta['notice']=summary
    if external and callable(_read(report,'warn')):
        report.warn('입력 폴더에 없는 부품 %d개는 기존 NX 참조에서 읽었습니다. %s'%(
                    len(external),' / '.join(sorted(external)[:2])))


def _complete_references(session,part,folder,index,report,mode,rows,required):
    """Resolve only missing members using exact local paths, then bind occurrences."""
    parts=session.Parts
    open_base=_read(parts,'OpenBase') or _read(parts,'Open')
    open_components=_read(_read(part,'ComponentAssembly'),'OpenComponents')
    cls=_read(NXOpen,'Assemblies')
    opt=_read(_read(cls,'ComponentAssembly'),'OpenOption') or _read(cls,'ComponentAssemblyOpenOption')
    component_only=_read(opt,'ComponentOnly')
    attempted={_native_path(part.FullPath)}
    rebound=set()
    def missing(status_rows):
        verify_rows([r for r in status_rows if not is_missing(r[1],r[2])],mode,report)
        return [r for r in status_rows if is_missing(r[1],r[2])]
    def full():
        try:
            ensure=_read(parts,'EnsurePartsLoadedFully')
            if not callable(ensure):
                return missing(_self_load(part,report))
            status=_load_call(report,'ASSY 완전 로드',ensure,[part],True)
        except Exception as exc:
            code,detail=_read(exc,'ErrorCode'),one_line(exc)
            if not is_missing(code,detail):
                raise
            # Some NX versions throw instead of returning PartLoadStatus.
            # Keep the failure until a later full load actually succeeds.
            return [('(파일명 미제공)',code,detail)]
        return missing(load_rows(status,report))
    rows=missing(rows)
    # An early status may still report the original, no longer valid
    # paths. Refresh it now that local members are present in NX.
    if required or not rows:
        rows=full()
    while True:
        partial=[(c,proto) for c,proto in _reference_tree(part,report)
                 if not _read(proto,'FullPath') or not _read(proto,'IsFullyLoaded',True)]
        if not partial:
            if not rows:
                break
            # The parent can repeat a load warning for the former path
            # even after all occurrences have been bound. Accept only if
            # the named file is present, fully loaded and attached in A.
            bound={}
            for child,proto in _reference_tree(part,report):
                path=_text(_read(proto,'FullPath'))
                if path and os.path.isfile(path) and (not _read(report,'reference_mode') or _read(proto,'Bodies') is not None):
                    bound[_file_key(path)]=_native_path(path)
            unresolved=[]
            for row in rows:
                local=_local_reference(row[0],folder,index,resolved=required)
                if (local and is_missing(row[1],row[2])
                        and bound.get(_file_key(row[0]))==_native_path(local)):
                    report.row('재연결 확인',str(row[0])+' → '+local)
                else:
                    unresolved.append(row)
            rows=unresolved
            if not rows:
                break
        # Prefer NX's actual unloaded part names. Only use a component's
        # display name if no more precise part name is available.
        names=collections.deque(r[0] for r in rows if r[0]!='(파일명 미제공)')
        for c,proto in partial:
            name=_member_name(_read(report,'uf'),c)
            if name:
                names.append(name)
            elif not rows or all(r[0]=='(파일명 미제공)' for r in rows):
                names.append(_read(c,'DisplayName'))
        progressed=False
        while names and callable(open_base):
            name=names.popleft()
            local=_local_reference(name,folder,index,resolved=required)
            if not local:
                continue
            key=_native_path(local)
            if key in attempted:
                continue
            attempted.add(key)
            pulse(report,'누락된 하위 PRT 직접 열기 · '+os.path.basename(local),force=True)
            report.row('입력 폴더 재연결',str(name)+' → '+local)
            proto,diagnostics,created=_open_prt(session,local,report,open_base)
            nested=missing(diagnostics)
            if proto is None:
                verify_rows(nested,mode,report)
                if _read(report,'version_notice'):
                    continue
                raise MissingPart('참조 PRT를 열지 못했습니다. '+local)
            if not created:
                ensure=_read(parts,'EnsurePartsLoadedFully')
                more=load_rows(_load_call(report,'하위 PRT 완전 로드',ensure,[proto],False),report) if callable(ensure) else _self_load(proto,report)
                nested.extend(missing(more))
            names.extend(r[0] for r in nested)
            # A just-loaded prototype can unblock an earlier failed bind.
            # Each local path is attempted at most once.
            rebound.clear()
            progressed=True
        if callable(open_components) and component_only is not None and partial:
            # One pass per unresolved occurrence. A newly opened subassembly
            # may expose previously invisible components on the next pass.
            targets=[]
            for c,proto in partial:
                tag=_read(c,'Tag',id(c))
                if tag not in rebound:
                    rebound.add(tag)
                    targets.append(c)
            if targets:
                report.row('하위 구성품 로드','%d개'%len(targets))
                result=_load_call(report,'하위 부품 연결',open_components,component_only,targets)
                status=result
                if isinstance(result,tuple):
                    # The status and per-component array can be reversed.
                    status=next((s for s in result if hasattr(s,'NumberUnloadedParts')),None)
                    if status is None and not any(s is None for s in result):
                        raise RuntimeError('하위 구성품 로드 결과를 확인할 수 없습니다.')
                nested=missing(load_rows(status,report))
                if nested:
                    rows=nested
                    continue
                progressed=True
        if not progressed:
            verify_rows(rows,mode,report)
            break
        rows=full()
    _check_references(part,folder,index,report,required)


def _open_assembly(session,path,report,display,folder,index,required):
    """Some NX loaders report one missing child at a time, without a master."""
    opened={_native_path(path)}
    parts=session.Parts
    opener=_read(parts,'OpenBase') or _read(parts,'Open')
    active=_read(report,'reference_mode')
    while True:
        try:
            part,rows,created=_open_prt(session,path,report,display,True)
        except Exception as exc:
            code=_read(exc,'ErrorCode')
            detail=one_line(exc)
            if (not active or isinstance(exc,(_RegistrationConflict,StopRequested)) or
                    not is_missing(code,detail)):
                raise
            # A localized NX exception may carry only a quoted filename or
            # the former Windows path. Never guess from part-name fragments.
            names=re.findall(r'(?:^|[\\/"“‘\x27]|:\s+)([^\\/:*?"<>|“”‘’\r\n]+?\.prt)(?=$|[\s"”’\x27),;:])',
                             str(exc),re.I)
            rows=[(n,code,detail) for n in names if _file_key(n) in index
                  and _file_key(n)!=_file_key(path)]
            if not rows:
                raise
            part,created=None,False
        if part is not None or not active or not rows or not callable(opener):
            return part,rows,created
        verify_rows([r for r in rows if not is_missing(r[1],r[2])],'원본 ASSY',report)
        loaded=False
        for name,code,detail in rows:
            if not is_missing(code,detail):
                continue
            local=_local_reference(name,folder,index)
            if not local or _native_path(local) in opened:
                continue
            opened.add(_native_path(local))
            report.row('ASSY 열기 전 참조 복구',name+' → '+local)
            proto,more,_=_open_prt(session,local,report,opener)
            verify_rows([r for r in more if not is_missing(r[1],r[2])],'참조 PRT',report)
            if proto is not None:
                required[_file_key(local)]=local
                loaded=True
        if not loaded:
            return None,rows,False


def _usable_subset(session,part,folder,index,report,required):
    # Allow selection only from fully loaded, placed local components.
    # A loose PRT opened during recovery cannot supply placement evidence.
    if not _read(part,'IsFullyLoaded',False):
        return False
    bound=set()
    missing=set()
    verified=set()
    for c,proto in _reference_tree(part,report):
        actual=_text(_read(proto,'FullPath'))
        if not actual or not _read(proto,'IsFullyLoaded',False) or _read(proto,'Bodies') is None:
            key=_file_key(actual or _member_name(report.uf,c) or _read(c,'DisplayName'))
            if not key:
                key='unresolved-'+str(_read(c,'Tag',len(missing)+1))
            missing.add(key)
            continue
        local=_local_reference(actual,folder,index,resolved=required)
        if not local or _native_path(actual)!=_native_path(local):
            return False
        bound.add(_file_key(actual))
        report.input_paths.add(_native_path(actual))
        for body in solids_of(proto):
            try:
                find_occurrence(session,report.uf,c,body)
                verified.add((c.Tag,body.Tag))
            except Exception:
                continue
    missing.update(k for k in (set(report.load_missing)|set(required))-bound if not _optional_hardware(k,report))
    if not verified or not missing or _file_key(part.FullPath) in missing:
        return False
    report.verified=verified
    report.unresolved=missing
    for key in sorted(missing):
        report.row('참조 미해결',key)
        for path in index.get(key,()):
            report.input_paths.add(_native_path(path))
    note='참조 미해결 %d종 · 연결된 부품만 표시 · '%len(missing)+', '.join(sorted(missing)[:5])
    report.warn(note)
    if _read(report,'viewer') is not None:
        report.viewer.meta['notice']=note
    return True


def _load_enum(name):
    try:
        return _enum_group(NXOpen,'LoadOptions',name)
    except AttributeError:
        return None


def _configure_load(options,change,report):
    # Panel parent_only tolerates locked or unavailable preferences. Actual
    # reference paths and geometry are checked separately after opening.
    for key,value in (('AllowSubstitution',False),('AbortOnFailure',False),
                      ('ComponentsToLoad',_read(_load_enum('LoadComponents'),'All')),
                      ('PartLoadOption',_read(_load_enum('LoadOption'),'FullyLoad')),
                      ('UsePartialLoading',False)):
        if value is None or _read(options,key) is None:
            continue
        try:
            change(key,value)
            if key=='PartLoadOption':break
        except StopRequested:
            raise
        except Exception as exc:
            report.row('NX 로드 옵션 유지',key+' · '+one_line(exc))


def open_design(session,path,report):
    parts=session.Parts
    folder=_read(report,'reference_dir') or os.path.dirname(os.path.abspath(path))
    paths,index=_read(report,'catalog') or _local_parts(folder,report)
    problem=None
    modes=['검색 폴더','기존 NX 설정','저장 당시 경로']
    same=_read(_load_enum('LoadMethod'),'FromDirectory') is not None
    if same:
        modes.insert(1,'같은 폴더')
    if len(paths)>1:
        modes.insert(1,'하위 폴더 검색')
    active=_read(report,'reference_mode')
    if active:
        # Keep a normal full-load attempt available after the structure pass.
        modes=[active]
        if same and active!='같은 폴더':
            modes.append('같은 폴더')
        if active=='검색 폴더' and len(paths)>1:
            modes.append('하위 폴더 검색')
        modes.append('현재 입력 폴더')
        modes=list(dict.fromkeys(modes))
        if _read(report,'desktop_scan') and len(modes)==1:modes.append('기존 NX 설정')
    required={}
    owned=set()
    for i,mode in enumerate(modes):
        part=None
        try:
            report.row('조립품 열기','%d/%d · %s · %s'%(i+1,len(modes),mode,path))
            with load_method(session,mode,folder,'',report,paths[1:]):
                options=_read(parts,'LoadOptions')
                with _temporary_load_options(options,report) as (_,change):
                    _configure_load(options,change,report)
                    # Only retry after an explicit version warning. Keep the NX option
                    # scoped to this attempt; _check_references still enforces exact
                    # local paths and the original assembly's actual occurrences.
                    if (active and i and _read(report,'version_notice') and
                            mode in ('검색 폴더','하위 폴더 검색','같은 폴더','현재 입력 폴더') and
                            _read(options,'AllowSubstitution') is not None and
                            _read(report,'reference_mode')!='현재 입력 폴더'):
                        try:
                            change('AllowSubstitution',True)
                        except Exception as err:
                            report.row('버전 재시도 옵션 유지',one_line(err))
                    rows=[]
                    none=_parent_mode(_load_enum('LoadComponents'))
                    early=bool(active and _read(report,'desktop_scan') and not i)
                    structure=((early if _read(report,'desktop_scan') else
                               (mode=='현재 입력 폴더' if active else mode in ('검색 폴더','하위 폴더 검색')))
                               and _read(options,'ComponentsToLoad') is not None
                               and none is not None
                               and _read(report,'uf') is not None
                               and callable(_read(parts,'OpenBaseDisplay')))
                    if active and mode=='현재 입력 폴더' and report.load_missing:
                        # Reopen with all named siblings resident before NX
                        # resolves the original assembly's saved paths.
                        opener=_read(parts,'OpenBase') or _read(parts,'Open')
                        for key,name in list(report.load_missing.items()):
                            local=_local_reference(name,folder,index,resolved=required)
                            if not local or _native_path(local)==_native_path(path) or not callable(opener):
                                continue
                            try:
                                proto,more,_=_open_prt(session,local,report,opener)
                                verify_rows([r for r in more if not is_missing(r[1],r[2])],mode,report)
                                if proto is not None:
                                    required[key]=local
                            except Exception as err:
                                if isinstance(err,(_RegistrationConflict,StopRequested)) or not is_missing(_read(err,'ErrorCode'),one_line(err)):
                                    raise
                                report.row('참조 복구 보류',local+' · '+one_line(err))
                        if required:
                            structure=False
                    if structure:
                        with _temporary_load_options(options,report) as (_,scope):
                            try:
                                scope('ComponentsToLoad',none)
                            except Exception as exc:
                                raise OptionUnavailable('조립 구조 먼저 열기 · '+one_line(exc))
                            part,rows,created=_open_prt(session,path,report,parts.OpenBaseDisplay,True)
                            if part is None:
                                verify_rows(rows,mode,report)
                                raise MissingPart('조립 구조를 열지 못했습니다. '+path)
                            if created:
                                owned.add(part.Tag)
                        part=_show_part(session,part,report,rows)
                    else:
                        display=_read(parts,'OpenDisplay') or _read(parts,'OpenBaseDisplay')
                        try:
                            part,rows,created=_open_assembly(session,path,report,display,folder,index,required)
                            if part is None:
                                verify_rows(rows,mode,report)
                        except Exception as exc:
                            if (active or none is None or part is not None or isinstance(exc,_RegistrationConflict) or
                                    not (isinstance(exc,MissingPart) or is_missing(_read(exc,'ErrorCode'),one_line(exc)))):
                                raise
                            if not isinstance(problem,MissingPart):
                                problem=MissingPart(one_line(exc))
                            report.row('참조 재시도','조립 구조 우선 · '+one_line(exc))
                            with _temporary_load_options(options,report) as (_,scope):
                                scope('ComponentsToLoad',none)
                                part,more,created=_open_prt(session,path,report,display,True)
                                rows.extend(more)
                        if part is None:
                            verify_rows(rows,mode,report)
                            raise MissingPart('원본 어셈블리를 열지 못했습니다. '+path)
                        if created:
                            owned.add(part.Tag)
                    if structure or active:
                        for key,local in _preload_members(session,part,folder,index,report,rows).items():
                            if local or key not in required:
                                required[key]=local
                    _complete_references(session,part,folder,index,report,mode,rows,required)
                    if not _read(part,'IsFullyLoaded',True):
                        if _read(report,'version_notice'):
                            raise MissingPart('원본 ASSY가 부분 로드 상태입니다.')
                        raise RuntimeError('어셈블리가 부분 로드 상태입니다.')
                    return part
        except Exception as exc:
            retry=(not isinstance(exc,(StopRequested,_RegistrationConflict)) and
                   not _read(exc,'nx_option_restore_error') and
                   (isinstance(exc,(MissingPart,OptionUnavailable)) or
                    is_missing(_read(exc,'ErrorCode'),one_line(exc))))
            if (active and retry and i+1==len(modes) and isinstance(exc,MissingPart)
                    and part is not None and _usable_subset(session,part,folder,index,report,required)):
                return part
            keep=active and retry and i+1<len(modes)
            if (keep and isinstance(exc,MissingPart) and part is not None and
                    _read(part,'Tag') in owned and not _read(part,'IsModified',True)
                    and report.load_missing and i+1==len(modes)-1):
                # Only this job's clean master can be reopened. Never close
                # the component tree or discard any modified document.
                report.row('원본 다시 열기','참조 PRT를 유지하고 ASSY만 다시 엽니다.')
                keep=False
            if (not keep and part is not None and _read(part,'Tag') in owned and
                    not _read(part,'IsModified',True)):
                try:
                    close_copy(part)
                except Exception as close_error:
                    raise RuntimeError(one_line(exc)+' · 조립품 정리 실패 '+one_line(close_error)) from exc
            if not retry:
                if problem and isinstance(exc,_RegistrationConflict):
                    raise _RegistrationConflict(one_line(exc)+' · 최초 참조 오류 '+one_line(problem)) from exc
                raise
            report.row('참조 재시도',mode+' · '+one_line(exc))
            if not isinstance(exc,(MissingPart,OptionUnavailable)):
                exc=MissingPart(one_line(exc))
            problem=problem if isinstance(problem,MissingPart) else exc
            last=exc
    detail=str(problem)
    if str(last)!=detail:
        detail+=' · 최종 진단 '+str(last)
    files=_read(report,'load_missing',{})
    if files:
        detail='미로드 보고 %d종 · 폴더에 없음 %d종 · %s · '%(
            len(files),len(set(files)-set(index)),', '.join(sorted(files)[:4]))+detail
    raise MissingPart('어셈블리 참조 로드 실패 · 검색 시작 '+folder+' · '+detail)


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
    docs=_part_map(report)
    rows=[]
    members=[]
    def visit(part,comp,labels,node=None):
        pulse(report,'조립 위치별 Box 후보 확인',len(rows),unit='개')
        bodylist=[]
        if not _read(part,'IsFullyLoaded',True):
            report.warn('부분 로드 · '+labels[-1])
        elif _read(part,'Bodies') is None:
            report.warn('바디 목록 확인 불가 · '+labels[-1])
        elif comp is not None or not _read(report,'unresolved'):
            try:
                bodylist=solids_of(part)
            except StopRequested:
                raise
            except Exception as exc:
                report.warn('솔리드 확인 생략 · '+labels[-1]+' · '+one_line(exc))
        for i,body in enumerate(bodylist):
            if _read(report,'unresolved') and (comp.Tag,body.Tag) not in report.verified:
                continue
            bname=_text(_read(body,'Name')) or 'Solid %d'%(i+1)
            # Preserve the original ordinal for CAD keys and multi-solid filenames.
            if _hardware_name(bname):
                continue
            score=rank_name(' '.join([labels[-1],os.path.basename(part.FullPath),bname]))
            try:
                box=model.AskBoundingBox(body.Tag)
                volume=abs(product3(delta(box[3:],box[:3])))*unit_factor(part)**3
            except Exception:
                volume=0.
            title=('Box 후보' if score>0 else '직접 확인')+'   |   '+'  /  '.join(labels)+'   ·   '+bname
            rows.append(dict(label=title,score=score,volume=volume,comp=comp,bodies=[body],
                             file=part.FullPath,ordinal=i+1,multi=len(bodylist)>1))
            if node is not None:node['keys'].append(_component_key(rows[-1]))
        try:
            children=_assembly_children(uf,part,comp)
        except StopRequested:
            raise
        except Exception as exc:
            report.warn('하위 참조 확인 생략 · '+labels[-1]+' · '+one_line(exc))
            return
        if node is not None and not node['keys'] and not children:
            node['state']='솔리드 없음' if _read(part,'IsFullyLoaded',True) and _read(part,'Bodies') is not None else '참조 안 됨'
        for i,child in enumerate(children):
            tag=_read(child,'Tag') or id(child)
            if tag in seen:
                continue
            seen.add(tag)
            proto=_component_part(child,docs)
            name=_text(_read(child,'DisplayName')) or 'Component %d'%(i+1)
            path=_text(_read(proto,'FullPath'))
            display=path or _member_name(uf,child) or name
            if _hardware_name(display):
                continue
            info=dict(id=len(members)+1,parent=node['id'] if node else 0,
                      name=os.path.basename(display.replace(chr(92),'/')),keys=[],state='')
            members.append(info)
            if _read(child,'IsSuppressed',False):
                info['state']='억제'
                continue
            if not path:
                info['state']='참조 안 됨'
                report.warn('참조 안 됨 · '+name)
                continue
            filename=os.path.basename(path)
            label=filename if name.casefold() in (filename.casefold(),os.path.splitext(filename)[0].casefold()) else name+' · '+filename
            visit(proto,child,labels+['%s [%d]'%(label,i+1)],info)
    seen=set()
    visit(master,None,[os.path.basename(master.FullPath)])
    if _read(report,'desktop_scan'):
        known={_file_key(m['name']) for m in members if not m['parent']}
        for key,name in vars(report).get('scan_names',{}).items():
            if key not in known and not _hardware_name(name):
                members.append(dict(id=len(members)+1,parent=0,name=name,keys=[],state='참조 안 됨'))
        report.scan_members=members
        if members and report.path:
            put_json(report.path+'.parts.json',dict(parts=members))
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
        if self.book.problem and not getattr(report,'desktop_scan',False):
            raise RuntimeError(self.book.problem)
        self.meta=dict(groups=[],candidates=[],solids=[],omitted=[],info='',summary='',notice='')
        self.sequence=0
        self.controls=None
    def clear(self):
        if self.controls:
            self.controls()
        self.report.monitor.source=''
        self.input_path('')
        self.item=review_item('')
        self.meta=dict(groups=[],candidates=[],solids=[],omitted=[],info='',summary='',
                       notice='입력을 초기화했습니다. 새 원본 PRT를 선택하세요.',resume=False)
        self.book=ReviewBook(dict(output_dir=os.path.dirname(self.jobfile),preview=False,
                                  _monitor=self.report.monitor),self.report)
        if self.book.problem:
            raise RuntimeError(self.book.problem)
        self.report.stage('입력 초기화 · 새 PRT 선택 대기')
        # No old comparison data or reply token belongs to the next selection.
        self.event('reset')
    def input_path(self,src):
        # Keep the EXE's diagnostic job and the comparison index consistent
        # when the user changes the source folder in the same session.
        if os.path.isfile(self.jobfile):
            with io.open(self.jobfile,encoding='utf-8-sig') as fp:
                job=json.load(fp)
            job['input']=src
            job['reference_dir']=os.path.dirname(os.path.abspath(src)) if src else ''
            put_json(self.jobfile,job)
    def event(self,stage,wait=False):
        self.sequence+=1
        data=dict(self.meta,phase=stage,seq=self.sequence,token=uuid.uuid4().hex,
                  warnings=self.report.warnings,wait=wait)
        if not wait:
            put_json(self.jobfile+'.view.json',data)
            return
        filename=self.jobfile+'.reply.'+data['token']
        with _reset_button(self) as poll:
            put_json(self.jobfile+'.view.json',data)
            self._wait(filename,poll)
        with io.open(filename,encoding='utf-8') as fp:
            command=json.load(fp)
        if command.get('token')!=data['token'] or command.get('phase')!=stage:
            raise RuntimeError('잘못된 3D 검토 요청입니다.')
        return command
    def _wait(self,filename,poll):
        while not os.path.isfile(filename):
            poll()
            if stopped(self.report):
                raise StopRequested('사용자가 중지했습니다.')
            try:
                if time.time()-os.path.getmtime(self.jobfile+'.alive')>120:
                    raise StopRequested('비교 창과 연결이 끊겼습니다.')
            except OSError:
                pass
            time.sleep(.055)
    def before(self,session,master,uf,rows):
        self.report.stage('입력 조립품 3D 읽기')
        self.report.mesh_label='원본 조립품'
        # Use exactly the accepted body/placement pairs. Walking the raw
        # tree a second time also visits unresolved NXObject placeholders.
        todo=[(row['comp'],b) for row in rows for b in row['bodies']]
        group_ids={}
        meshes=[]
        n=0
        for i,(comp,b) in enumerate(todo):
            name=_text(_read(comp,'DisplayName')) or os.path.basename(master.FullPath)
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
            if n+data['triangles']>_MESH_LIMIT:
                if not getattr(self.report,'desktop_scan',False):
                    raise RuntimeError('조립품 3D 표시 한도를 초과했습니다. 최대 %s개 삼각형'%format(_MESH_LIMIT,','))
                self.meta['omitted'].append(name)
                continue
            n+=data['triangles']
            group_ids[(_read(comp,'Tag'),b.Tag)]=len(meshes)
            meshes.append(data)
            self.meta['groups'].append(dict(name=name,count=data['triangles']))
        if not meshes:
            raise RuntimeError('원본 조립품의 3D를 읽지 못했습니다. NX 진단 로그를 확인하세요.')
        for row in rows:
            ids=[group_ids.get((_read(row['comp'],'Tag'),b.Tag)) for b in row['bodies']]
            self.meta['candidates'].append(dict(label=row['label'],ids=ids if None not in ids else [],
                key=_component_key(row),name=_component_name(row),score=row.get('score',0)))
        if self.meta['omitted']:
            self.report.warn('원본 3D에서 솔리드 %d개 표시 누락 · %s'%(len(self.meta['omitted']),', '.join(self.meta['omitted'][:4])))
        self.item['before']=_mesh_join(meshes)
        self.book.draft(self.item)
        if not self.book.original_ready or self.book.problem:
            raise RuntimeError('원본 3D 비교 데이터 기록 실패 · '+self.book.problem)
        if not getattr(self.report,"batch_master",None):
            self.event("original")
    def choose(self,rows,job,resume):
        self.meta['resume']=resume
        self.report.stage('원본 3D 검토 및 설정 대기')
        if not resume and not any(c['ids'] for c in self.meta['candidates']):
            raise RuntimeError('화면에서 확인할 수 있는 Box 후보가 없습니다.')
        reply=self.event('select',True)
        self.report.reset_log=bool(reply.get('reset_log',False))
        if reply.get('action')!='start':
            raise StopRequested('사용자가 취소했습니다.')
        size=float(reply['size'])
        if not math.isfinite(size) or size<=0:
            raise ValueError('목표 요소 크기를 확인하세요.')
        mode=float(reply.get('step_mm',0))
        if mode not in (0,1):
            raise ValueError('수동=1 칸에 자동 최대는 0, 수동은 1을 입력하세요.')
        job['size']=size if mode else 0.
        if not resume:
            # Legacy numeric fields are inactive in the Thermal workflow.
            job.pop('wall_mm',None)
            job.pop('floor_mm',None)
            index=int(reply['index'])
            if not 0<=index<len(rows) or not self.meta['candidates'][index]['ids']:
                raise RuntimeError('선택된 Box의 미리보기와 원본이 일치하지 않습니다.')
            self.meta['index']=index
            return rows[index]
    def after(self,ip,uf,bodies,info):
        self.report.stage('Master에 연결된 DUMMY의 솔리드 3D 읽기')
        self.report.mesh_label='DUMMY 결과'
        # Show the solids that were read back from the saved DUMMY.
        data=[]
        for i,b in enumerate(bodies):
            pulse(self.report,'DUMMY 형상 3D',i,len(bodies),'개')
            mesh=capture_mesh(ip,uf,self.report,[b])
            data.append(mesh)
            self.meta['solids'].append(dict(name=_read(b,'Name','') or 'Solid %d'%(i+1),count=mesh['triangles']))
        self.item.update(after=_mesh_join(data),status='ok',message=info,output=ip.FullPath)
        self.book.add(self.item)
        self.book.finish(dict(status='ok',message=''))
        if self.book.problem or self.book.mesh_problems:
            raise RuntimeError('DUMMY 결과 3D 기록 오류 · '+self.book.problem)
        self.meta.update(info=info,changes={})
        self.event('pair')
    def approve(self,grid,plan):
        self.meta.update(volume=grid.volume(),elements=len(plan['elements']),nodes=len(plan['points']),
                         aspect=plan['aspect'],summary='Thermal 예상 · Foot 공유 모서리 %d개 · Mesh Mating'%len(plan['foot_edges']))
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
Shell = collections.namedtuple('Shell', 'axes x y z')
IDENTITY = ((1.,0.,0.), (0.,1.,0.), (0.,0.,1.))


def project(p, axes):
    return tuple(dot(p,v) for v in axes)


def bounds_of(points):
    points=list(points)
    return tuple(map(min,zip(*points))),tuple(map(max,zip(*points)))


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


def _project_triangle(p,q,r,a,lo,step,buffer,shape=None):
    """Rasterize a triangle in a local orthographic view, retaining depth."""
    b,c=(a+1)%3,(a+2)%3
    u=(p[b]-lo[b])/step[b]-.5
    v=(p[c]-lo[c])/step[c]-.5
    s,t=(q[b]-p[b])/step[b],(q[c]-p[c])/step[c]
    m,n=(r[b]-p[b])/step[b],(r[c]-p[c])/step[c]
    det=s*n-m*t
    if abs(det)<1.e-10:
        return
    size,rows=shape or (OUTLINE_SAMPLES,OUTLINE_SAMPLES)
    left=max(0,math.ceil(u+min(0,s,m)-1.e-8))
    right=min(size-1,math.floor(u+max(0,s,m)+1.e-8))
    bottom=max(0,math.ceil(v+min(0,t,n)-1.e-8))
    top=min(rows-1,math.floor(v+max(0,t,n)+1.e-8))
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
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if i%2048==0:
            pulse(report,'정면·측면·평면 외곽 투영',i,mesh['triangles'],'면')
        p,q,r=(project(v[k:k+3],axes) for k in (0,3,6))
        for a in XYZ:
            _project_triangle(p,q,r,a,lo,step,buffers[a])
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
    return views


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
                # Looking through two opposite walls is not evidence of the
                # open end, even if a long Foot extends the projection.
                if len(hits)>=4:
                    continue
                lower=max(0.,min(1.,(hits[0]-start)/length))
                upper=max(0.,min(1.,(end-hits[-1])/length))
                support,air=(lower,upper) if sign>0 else (upper,lower)
                gap+=max(0.,air-support-.10)
            scores.append((gap/(OUTLINE_SAMPLES*.64)**2,-length,sign,a))
    score,_,sign,a=max(scores)
    if score<.08:
        # Two thick sides may leave only a narrow slot. A repeated section
        # with one flat base and one recessed face still identifies the open
        # direction. Do not turn that housing onto its shortest side.
        start,end=spans[a]
        length=end-start
        sections=collections.Counter()
        for hits in _central(views[a],a):
            if len(hits)!=2:
                continue
            lower,upper=(hits[0]-start)/length,(end-hits[-1])/length
            support,air=(lower,upper) if sign>0 else (upper,lower)
            if abs(support)<.04 and air>.1:
                sections[round(air,3)]+=1
        if max(sections.values(),default=0)>=2*int(OUTLINE_SAMPLES*.64):
            return a,sign,score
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


def _edge_depths(rows,side,lo,hi,tol,floor=False):
    outer=[hits[0] if side<0 else hits[-1] for hits in rows]
    limit=lo if side<0 else hi
    width=hi-lo
    near=[d for d in outer if abs(d-limit)<.43*width]
    level=_peak(near,tol,side=side)
    if level is None and not floor:
        level=_peak(outer,tol,side=side)
    if level is None:
        level=limit
    paired=[]
    single=[]
    for hits in rows:
        if len(hits)<2:
            continue
        edge,inner=(hits[0],hits[1]) if side<0 else (hits[-1],hits[-2])
        t=abs(edge-inner)
        if abs(edge-level)>=2*tol or t<=tol:
            continue
        if floor:
            # A ray stopped by the inside of the floor has room above it.
            # Discard a ray through a full-height wall even with a projecting
            # pad below the base or a taller boss above the housing.
            if side*(inner-(hi if side<0 else lo))>tol:
                single.append(t)
        elif len(hits)>=4 and t<width-tol:
            # The air gap and the opposite side confirm a real wall pair.
            # A thick wall may occupy more than a third of the part.
            paired.append(t)
        elif t<width*.5:
            # An interrupted opposite side can leave only the near wall.
            single.append(t)
    minimum=max(3,.035*len(rows))
    for samples in (paired,single):
        if len(samples)>=minimum:
            thick=_peak(samples,tol,.16)
            if thick is not None:
                return level,thick
    return level,None


def _wall_seed(mesh,report,wall_mm,floor_mm):
    """Use repeated sections only to locate the Foot roots and infer gauges."""
    basis=outline_frame(mesh,report)
    lo,hi=_outline_bounds(mesh,basis,report)
    tol=max(.005,max(abs(v) for v in lo+hi)*3.e-7)
    views=_outline_views(mesh,basis,lo,hi,tol,report)
    spans=[_broad_span(views,lo,hi,a) for a in XYZ]
    up,sign,score=_opening(views,lo,hi,spans)
    if score<.08 and not getattr(report,'solid_box',False):
        report.warn('형상 안내 · 개구부가 좁거나 불명확합니다. 승인 전 바닥과 개방 방향을 확인하세요.')
    # Cyclic permutation and a paired reversal keep the frame right-handed.
    order=((up+1)%3,(up+2)%3,up)
    axes=(basis[order[0]],scaled(basis[order[1]],sign),scaled(basis[up],sign))
    central=_central(views[up],up) or [h for _,h in views[up]]
    start,end=spans[up]
    base,bottom=_edge_depths(central,-sign,start,end,tol,floor=True)
    base*=sign
    top=hi[up] if sign>0 else -lo[up]
    height=top-base
    if height<2*tol:
        raise RuntimeError('본체 높이가 외곽 측정 공차보다 작습니다.')
    # Sample relative to the broad housing; long underside supports and
    # narrow dividers can extend far beyond its true height.
    def fraction(pos):
        coordinate=lo[up]+pos[up]*(hi[up]-lo[up])
        return ((coordinate-start) if sign>0 else (end-coordinate))/(end-start)
    sides=[]
    for a in order[:2]:
        rows=[hits for pos,hits in views[a] if .33<fraction(pos)<.84]
        high=[hits for pos,hits in views[a] if .84<=fraction(pos)<.97]
        # Use the last populated slice too. An almost full-height lug can
        # cover the entire high band but still leave the actual rim visible.
        rim=max((fraction(pos) for pos,hits in views[a] if fraction(pos)<=1.),default=0.)
        top_row=[hits for pos,hits in views[a] if abs(fraction(pos)-rim)<1.e-7]
        pair=[]
        for s in (-1,1):
            q,t=_edge_depths(rows,s,lo[a],hi[a],tol)
            # Wide mounting pads may cover most of a short housing. A
            # consistent inner wall at the rim separates pads from the wall.
            for band in (high,top_row):
                if len(band)<OUTLINE_SAMPLES//2:
                    continue
                edge,thin=_edge_depths(band,s,lo[a],hi[a],tol)
                if thin and t is None and abs(q-edge)<=2*tol:
                    t=thin
                if (thin and t and (q-edge)*s>tol and
                        abs((q-s*t)-(edge-s*thin))<=2*tol):
                    q,t=edge,thin
            pair.append((q,t))
        if a==order[1] and sign<0:
            pair=[(-q,t) for q,t in pair[::-1]]
        sides.extend(pair)
    widths=[sides[k+1][0]-sides[k][0] for k in (0,2)]
    known=[t for q,t in sides if t is not None and t<.4*min(widths)]
    nominal=min(.03*min(widths),height*.15)
    # Geometric fallback for unseen faces. Never represent this as a
    # measured thickness; show the assumption before the user approves FEM.
    fallback=_median(known) if known else (bottom or nominal)
    fallback=min(fallback,.22*min(widths))
    estimates=[]
    dims=[]
    for k,(pos,thick) in enumerate(sides):
        if not wall_mm and thick is None:
            estimates.append('벽%d'%(k+1))
        # Do not let a manual FEM gauge move the original perimeter.
        t=thick or fallback
        inside=pos+(t if k%2==0 else -t)
        dims.extend([pos,inside] if k%2==0 else [inside,pos])
    if bottom is not None and bottom>=top-base-tol:
        bottom=None
    if bottom is None and not floor_mm:
        estimates.append('바닥')
    z=(base,base+(bottom or min(fallback,.2*(top-base))),top)
    shell=Shell(axes,tuple(dims[:4]),tuple(dims[4:]),z)
    if getattr(report,'solid_box',False):
        return shell
    if estimates:
        report.warn('두께 추정 적용 · '+', '.join(estimates)+' · 치수를 확인하고 필요하면 직접 입력하세요.')
    def reason(manual,value):
        return '입력' if manual else ('측정' if value is not None else '추정')
    report.row('바닥 두께','%.6g mm (%s)'%(floor_mm or z[1]-z[0],reason(floor_mm,bottom)))
    report.row('벽 두께',' / '.join('벽%d %.6g mm (%s)'%
               (i+1,wall_mm or abs(dims[2*i+1]-dims[2*i]),reason(wall_mm,t))
               for i,(pos,t) in enumerate(sides)))
    report.row('외곽 판정','개방 방향 점수 %.3f · 직접 입력 벽 %g / 바닥 %g mm'%(score,wall_mm,floor_mm))
    return shell


def shell_blocks(shell):
    x,y,z=shell.x,shell.y,shell.z
    return [('SHELL',(x[0],y[0],z[0]),(x[3],y[3],z[1])),
            ('SHELL',(x[0],y[0],z[1]),(x[1],y[3],z[2])),
            ('SHELL',(x[2],y[0],z[1]),(x[3],y[3],z[2])),
            ('SHELL',(x[1],y[0],z[1]),(x[2],y[1],z[2])),
            ('SHELL',(x[1],y[2],z[1]),(x[2],y[3],z[2]))]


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


_Bore=collections.namedtuple('_Bore','p q diameter')


def _bore_segment(face,model,factor,point,axis,box,radius):
    """Get an inward cylinder's axial limits, angular extent and seams in mm/radians."""
    tau=2.*math.pi
    point=scaled(point,factor)
    axis=unit(axis)
    k=max(XYZ,key=lambda j:abs(axis[j]))
    if not abs(axis[k])>.5:
        return None
    if axis[k]<0:
        axis=scaled(axis,-1.)
    anchor=delta(point,scaled(axis,dot(point,axis)))
    span=None
    try:
        uv=model.AskFaceUvMinmax(face.Tag)
        span=abs(uv[1]-uv[0])
    except Exception:
        uv=None
    try:
        edges=face.GetEdges()
    except Exception:
        edges=()
    depths=[]
    seams=set()
    arcs=[]
    for edge in edges:
        try:
            for v in edge.GetVertices():
                p=as_xyz(v) if hasattr(v,'X') else v
                depths.append(dot(scaled(p,factor),axis))
        except Exception:
            pass
        if span is not None and abs(span-tau)<=1.e-4:
            continue
        tag=_read(edge,'Tag')
        if tag is not None:
            seams.add(tag)
        try:
            if str(edge.SolidEdgeType).split('.')[-1].lower()=='circular':
                arcs.append(float(edge.GetLength())/radius)
        except Exception:
            pass
    if arcs:
        if any(abs(v-tau)<=1.e-4 for v in arcs):
            span=tau
        elif span is None or span<=0:
            # A sector has one circular arc at each end of the bore.
            span=math.fsum(arcs)*.5
    if not span or not 0<span<=tau+1.e-4:
        return None
    r=radius*factor
    if uv is not None and (not depths or max(depths)-min(depths)<=EPS):
        try:
            depths=[dot(scaled(model.AskFaceProps(face.Tag,[(uv[0]+uv[1])*.5,v])[0],
                               factor),axis) for v in uv[2:4]]
        except Exception:
            pass
    if depths and max(depths)-min(depths)>EPS:
        lo,hi=min(depths),max(depths)
    else:
        # The axis-aligned bounds include the radial projection on a tilted
        # cylinder. Subtract it along the best-conditioned coordinate.
        offset=r*math.sqrt(max(0.,1.-axis[k]**2))
        lo=(box[k]*factor+offset-anchor[k])/axis[k]
        hi=(box[k+3]*factor-offset-anchor[k])/axis[k]
    if hi-lo>EPS and all(map(math.isfinite,(lo,hi,r)+anchor)):
        return anchor,axis,(lo,hi,r,span,seams)


def _bolt_bores(body,model,factor,report):
    """Closed inner cylinders, including split faces and blind bores, before simplification."""
    if not callable(_read(body,'GetFaces')) or not callable(_read(model,'AskFaceData')):
        return []
    groups={}
    lost=0
    faces=list(body.GetFaces())
    for i,face in enumerate(faces):
        if i%128==0:
            pulse(report,'원본 볼트홀 측정',i,len(faces),'면')
        try:
            kind,p,n,box,r,_,sign=model.AskFaceData(face.Tag)
            if kind!=16 or sign>=0 or not r>0:
                continue
            segment=_bore_segment(face,model,factor,p,n,box,r)
            if not segment:
                lost+=1
                continue
            anchor,axis,part=segment
            key=(tuple(round(t,4) for t in anchor),tuple(round(t,7) for t in axis))
            groups.setdefault(key,(anchor,axis,[]))[2].append(part)
        except StopRequested:
            raise
        except Exception:
            lost+=1
    if lost and report is not None:
        report.row('볼트홀 측정','원본 면 %d개의 형상 또는 원통 범위를 읽지 못했습니다.'%lost)
    result=[]
    tau=2.*math.pi
    for anchor,axis,parts in groups.values():
        bands=[]
        # Only sum sectors occupying a common axial interval. Opposing
        # partial fillets at different depths must never complete a ring.
        levels=merged_levels(v for part in parts for v in part[:2])
        for lo,hi in zip(levels,levels[1:]):
            rings=collections.defaultdict(list)
            for a,b,r,angle,edges in parts:
                if a<(lo+hi)*.5<b:
                    rings[round(r,6)].append((r,angle,edges))
            for ring in rings.values():
                if abs(math.fsum(v[1] for v in ring)-tau)>1.e-4:
                    continue
                if len(ring)>1 and all(v[2] for v in ring):
                    counts=collections.Counter(e for _,_,edges in ring for e in edges)
                    if any(sum(counts[e]>1 for e in edges)<2 for _,_,edges in ring):
                        continue
                # Adjacent coaxial stages form a single hole. The narrowest
                # stage is its bolt diameter, irrespective of recess size.
                diameter=2.*min(v[0] for v in ring)
                if bands and lo-bands[-1][1]<=EPS:
                    start,end,d=bands[-1]
                    bands[-1]=(start,max(end,hi),min(d,diameter))
                else:
                    bands.append((lo,hi,diameter))
        def center(t):
            return tuple(x+t*y for x,y in zip(anchor,axis))
        result.extend(_Bore(center(a),center(b),d) for a,b,d in bands)
    return result


FOOT_DIAMETER_MM=5.


def _bolt_hits(bore,lo,hi,tol):
    """Does a finite bore axis pass through this actual pad in local space?"""
    start,end=0.,1.
    for k in XYZ:
        v=bore.q[k]-bore.p[k]
        if abs(v)<1.e-10:
            if bore.p[k]<lo[k]-tol or bore.p[k]>hi[k]+tol:
                return False
        else:
            a,b=sorted(((lo[k]-bore.p[k])/v,(hi[k]-bore.p[k])/v))
            start,end=max(start,a),min(end,b)
            if end-start<1.e-7:
                return False
    return True


def _peripheral(lo,hi,seed,tol):
    # An underside pad borders a wall if its plan touches the original
    # outer wall band. Manually entered shell thickness must not affect it.
    return any(lo[k]<=side[1]+tol or hi[k]>=side[2]-tol
               for k,side in enumerate((seed.x,seed.y)))


def _pad_valley(strips,l,h,root,tol):
    # Sweep the projected outside edge at every strip boundary. A bore
    # inside the pad cannot cause a dip in the outermost reach.
    import heapq
    spans=sorted((u,v,t) for u,v,t in strips if v>l and u<h and v-u>1.e-7)
    edges=sorted({x for u,v,t in spans for x in (u,v)})
    active=[]
    j=0
    profile=[]
    for x,y in zip(edges,edges[1:]):
        while j<len(spans) and spans[j][0]<=x:
            u,v,t=spans[j]
            heapq.heappush(active,(-t,v))
            j+=1
        while active and active[0][1]<=x:
            heapq.heappop(active)
        if active:
            tip=-active[0][0]
            if profile and abs(profile[-1][0]-tip)<=tol:
                profile[-1][1]+=y-x
            else:
                profile.append([tip,y-x])
    # Split at the deepest recess with projecting material on both sides.
    left=root
    for row in profile:
        row.append(left)
        left=max(left,row[0])
    right=root
    dips=[]
    for t,w,left in reversed(profile):
        if w>tol and root+tol<t<min(left,right)-tol:
            dips.append(t)
        right=max(right,t)
    return min(dips,default=None)


def _side_rectangles(patch,a,side,level,box,tol,strip_flange=True,passes=0):
    """Split edge protrusions into rectangular footprints before checking their holes."""
    lo,hi=bounds_of(itertools.chain.from_iterable(patch))
    b=1-a
    wall=(box.x,box.y)[b]
    depth=hi[a]-lo[a]
    width=hi[b]-lo[b]
    bottom=max(box.z[0],lo[2])
    if min(depth,width,hi[2]-bottom)<=tol:
        return
    ledges=collections.Counter()
    for poly in patch:
        p,q=bounds_of(poly)
        if q[2]-p[2]>tol or not bottom+tol<p[2]<hi[2]-tol:
            continue
        ledges[round(p[2],4)]+=abs(sum(
            u[0]*v[1]-u[1]*v[0] for u,v in zip(poly,poly[1:]+poly[:1])))*.5
    # A real shoulder or a bridge above two feet ends their base layer.
    end=min([z for z,area in ledges.items() if area>.04*depth*width]+[hi[2]])
    # Project each disconnected strip of the base separately. A common
    # upper lip must never bridge two pads. Interior holes leave no cutouts.
    inset=min((end-bottom)*.1,max(.01,2*tol))
    strips=[]
    for face in patch:
        poly=clip(clip(face,2,bottom+inset,1),2,end-inset,-1)
        if poly:
            p,q=bounds_of(poly)
            tip=side*(p[a] if side<0 else q[a])
            if tip-side*level>tol:
                # Inset sections separate shoulders. Measure the actual end
                # of each contributing face all the way to its base edges.
                full=clip(clip(face,2,bottom,1),2,end,-1)
                strips.append((p[b],q[b],max(side*x[a] for x in full)))
    intervals=[]
    for l,h,tip in sorted(strips):
        if intervals and l<=intervals[-1][1]+tol:
            old=intervals[-1]
            intervals[-1]=(old[0],max(h,old[1]),max(tip,old[2]))
        else:
            intervals.append((l,h,tip))
    for l,h,tip in intervals:
        if min(h,wall[-1])-max(l,wall[0])<=tol:
            continue
        full_span=strip_flange and l<=wall[0]+tol and h>=wall[-1]-tol
        cutoff=_pad_valley(strips,l,h,side*level,tol) if len(intervals)==1 and passes<8 else None
        split=cutoff is not None
        if full_span and not split:
            samples=[]
            for k in range(35):
                y=l+(h-l)*(k+.5)/35.
                samples.append(max((t for u,v,t in strips if u<=y<=v),default=side*level))
            cutoff=sorted(samples)[3]
        if cutoff is not None and side*level+tol<cutoff<tip-tol:
            outer=Patches(a,side*cutoff,side,tol)
            for face in patch:
                outer.add(face)
            children=[pad for group in outer.groups()
                      for pad in _side_rectangles(group,a,side,side*cutoff,box,tol,False,passes+1)]
            children.sort(key=lambda pair:pair[0][b])
            if children and (full_span or len(children)>1) and all(
                    r[b]-q[b]>tol for (_,q),(r,_) in zip(children,children[1:])):
                yield from children
                continue
        p,q=[0.,0.,lo[2]],[0.,0.,end]
        p[b],q[b]=l,h
        # The hole can cross the low common flange between a strip
        # and the repeated side wall. Test the whole pad up to that wall.
        root=(box.x,box.y)[a][0 if side<0 else -1]
        p[a],q[a]=sorted((root,side*tip))
        if min(delta(q,p))>tol:
            yield tuple(p),tuple(q)


def _contact(p,q,r,s,tol):
    gaps=[min(q[k],s[k])-max(p[k],r[k]) for k in XYZ]
    return min(gaps)>=-tol and sum(g>tol for g in gaps)>=2


def _foot_patches(seed,bores,mesh,report,tol):
    """Only an edge patch containing a qualifying bolt bore can become a Foot."""
    levels=seed[1:]
    base=seed.z[0]
    if not bores:
        return [],[],set(),[]
    used=set()
    def matches(lo,hi):
        found=[j for j,b in enumerate(bores) if _bolt_hits(b,lo,hi,tol)]
        used.update(found)
        return bool(found)
    patches=[Patches(a,v[i],sign,tol) for a,v in enumerate(levels[:2])
             for i,sign in ((0,-1),(-1,1))]
    patches.append(Patches(2,base,-1,tol))
    for i,values in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if i%1024==0:
            pulse(report,'가장자리 Ø5 mm 이상 볼트홀과 Foot 대조',i,mesh['triangles'],'면')
        tri=[project(values[k:k+3],seed.axes) for k in (0,3,6)]
        for group in patches:
            group.add(tri)

    sides=[]
    underside=[]
    masked=set()
    masks=[]
    # A shoulder may be triangulated separately from its supporting pad,
    # with no common vertices along the contact. Keep it with that pad
    # only if it starts at the pad top and has no direct wall connection.
    detached=[]
    for group in patches:
        a,side=group.axis,group.side
        for patch in group.groups():
            lo,hi=bounds_of(itertools.chain.from_iterable(patch))
            root=group.level
            bands=None
            if a==2:
                if not (min(delta(hi,lo))>tol and abs(hi[2]-base)<=tol and
                        all(min(hi[k],v[-1])-max(lo[k],v[0])>tol for k,v in enumerate(levels[:2]))
                        and _peripheral(lo,hi,seed,tol) and matches(lo,hi)):
                    continue
                underside.append((lo,at(hi,2,base)))
            else:
                candidates=list(_side_rectangles(patch,a,side,root,seed,tol))
                pads=[(p,q) for p,q in candidates if matches(p,q)]
                if not pads:
                    if side*((lo[a] if side>0 else hi[a])-root)>tol:
                        detached.append((a,side,lo,hi,patch))
                    continue
                sides.extend((p,q,a,side) for p,q in pads)
                # Keep undrilled parts of a common flange or upper bridge
                # in the raw limits. A hole belongs only to its own strip.
                if (len(pads)!=len(candidates) or
                        any(lo[1-a]<p[1-a]-tol or hi[1-a]>q[1-a]+tol for p,q in pads)):
                    bands=[(p[1-a],q[1-a]) for p,q in pads]
            # Suppress the actual patch, including any stepped shoulders.
            # Another protrusion directly above a pad remains independent.
            for v in itertools.chain.from_iterable(patch):
                # A wrapping pad can extend around a corner exactly on the
                # nominal wall plane. Its transverse tip is still pad material.
                wraps=(a!=2 and (v[1-a]<levels[1-a][0]-tol or
                                 v[1-a]>levels[1-a][-1]+tol or v[2]<base-tol))
                distance=side*(v[a]-root)
                if ((distance>tol or (wraps and distance>=-tol))
                        and (bands is None or any(l-tol<=v[1-a]<=h+tol for l,h in bands))):
                    masked.add(v)
            if bands is None:
                masks.append((a,side,root,lo,hi))
            else:
                for l,h in bands:
                    masks.append((a,side,root,at(lo,1-a,l),at(hi,1-a,h)))
    for a,side,lo,hi,patch in detached:
        if any(a==k and side==s and abs(lo[2]-q[2])<=tol and
               all(p[j]-tol<=lo[j] and hi[j]<=q[j]+tol for j in (0,1))
               for p,q,k,s in sides):
            masked.update(itertools.chain.from_iterable(patch))
            masks.append((a,side,levels[a][0 if side<0 else -1],lo,hi))
    report.row('가장자리 볼트홀','%d개 · %s'%(len(used),
               ', '.join('Ø%.6g'%bores[i].diameter for i in sorted(used)) or '없음'))
    return sides,underside,masked,masks


def _body_limits(mesh,axes,masked,masks,tol,report,body,factor):
    """Min/max of the non-Foot geometry in the component's own frame."""
    lo=[float('inf')]*3
    hi=[-float('inf')]*3
    def include(p):
        for a,t in enumerate(p):
            if t<lo[a]:
                lo[a]=t
            if t>hi[a]:
                hi[a]=t
    # Do not resample these vertices. Even one narrow line can set a bound.
    for i,v in enumerate(struct.iter_unpack('<3f',mesh['data'])):
        if i%16384==0:
            pulse(report,'Foot 제외 최외곽 좌표 확인',i,mesh['triangles']*3,'점')
        p=project(v,axes)
        if p not in masked:
            include(p)
    # The original CAD edge endpoints supplement tessellation, especially
    # on thin ledges. Curved and closed edges are also covered by the facets.
    edges=_read(body,'GetEdges')
    if callable(edges):
        try:
            edges=edges()
        except Exception:
            edges=()
        for i,edge in enumerate(edges):
            if i%512==0:
                pulse(report,'원본 모서리 끝점 대조',i,len(edges),'개')
            try:
                points=[project(scaled(as_xyz(v),factor),axes) for v in edge.GetVertices()]
            except Exception:
                continue
            for p in points:
                if not all(map(math.isfinite,p)) or all(lo[k]<=p[k]<=hi[k] for k in XYZ):
                    continue
                if not any(side*(p[a]-root)>=-tol and
                           all(l[k]-tol<=p[k]<=h[k]+tol for k in XYZ)
                           for a,side,root,l,h in masks):
                    include(p)
    if any(not math.isfinite(h-l) or h-l<=EPS for l,h in zip(lo,hi)):
        raise RuntimeError('Foot을 제외한 본체의 최외곽선을 확인할 수 없습니다.')
    return lo,hi


def _section_walls(mesh,seed,sides,lo,hi,tol,report):
    """Check each mounting plane against 61 transverse sections of the solid."""
    from bisect import bisect_left
    affected={(a,s) for _,_,a,s in sides}
    if not affected:
        return
    # Each station has one vote, regardless of tessellation density.
    # Stagger the section planes away from regularly spaced CAD edges.
    heights=[seed.z[0]+(seed.z[2]-seed.z[0])*(k+.43)/11 for k in range(11)]
    cuts={}
    for a in sorted({a for a,s in affected}):
        span=seed[2-a]
        pos=[span[0]+(span[-1]-span[0])*(j+.419)/61 for j in range(61)]
        cuts[a]=(pos,[[[] for _ in heights] for _ in pos])
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if i%2048==0:
            pulse(report,'Foot 접합 벽 61개 단면 확인',i,mesh['triangles'],'면')
        tri=[project(v[k:k+3],seed.axes) for k in (0,3,6)]
        if max(p[2] for p in tri)<heights[0] or min(p[2] for p in tri)>=heights[-1]:
            continue
        for a,(pos,rows) in cuts.items():
            b=1-a
            p,q,r=sorted(tri,key=lambda pt:pt[b])
            for j in range(bisect_left(pos,p[b]),bisect_left(pos,r[b])):
                t=pos[j]
                # Half-open edge intervals exclude horizontal / parallel edges.
                u,w=(p,q) if t<q[b] else (q,r)
                f=(t-p[b])/(r[b]-p[b])
                g=(t-u[b])/(w[b]-u[b])
                x=p[a]+f*(r[a]-p[a])
                z=p[2]+f*(r[2]-p[2])
                y=u[a]+g*(w[a]-u[a])
                h=u[2]+g*(w[2]-u[2])
                start,end=sorted((bisect_left(heights,z),bisect_left(heights,h)))
                for k in range(start,end):
                    rows[j][k].append(x+(y-x)*(heights[k]-z)/(h-z))
    for a,s in sorted(affected):
        outside,extreme,idx=(lo,min,0) if s<0 else (hi,max,-1)
        wall=seed[a+1][idx]
        votes=0
        for row in cuts[a][1]:
            visible=[extreme(ray) for ray in row if len(ray)>=2]
            if len(visible)>=3 and 2*sum(abs(t-wall)<=2*tol for t in visible)>=len(visible):
                votes+=1
        raw=outside[a]
        if votes>=.62*61 and s*(raw-wall)>tol:
            outside[a]=wall
        report.row('Foot 접합 벽 %s%s'%('XY'[a],'-' if s<0 else '+'),
                   '%d/61개 단면 일치 · 외곽 %.6g mm → 적용 %.6g mm'%(votes,raw,outside[a]))


def _outer_box(seed,lo,hi,report):
    if getattr(report,'solid_box',False):
        return Shell(seed.axes,*zip(lo,hi))
    # Preserve the measured or entered gauges. Only the inner faces move
    # when a gauge changes. Never reduce an exterior dimension to fit it.
    def walls(a,levels):
        return (lo[a],lo[a]+(levels[1]-levels[0]),hi[a]-(levels[3]-levels[2]),hi[a])
    z=(lo[2],lo[2]+(seed.z[1]-seed.z[0]),hi[2])
    shell=Shell(seed.axes,walls(0,seed.x),walls(1,seed.y),z)
    if any(b-a<=EPS for levels in shell[1:] for a,b in zip(levels,levels[1:])):
        raise RuntimeError('벽 또는 바닥 두께가 본체 크기를 초과합니다. 입력값을 줄이거나 0으로 설정하세요.')
    report.row('Foot 제외 최외곽','X %.6g ~ %.6g / Y %.6g ~ %.6g / Z %.6g ~ %.6g mm'%
               (lo[0],hi[0],lo[1],hi[1],lo[2],hi[2]))
    return shell


def _pad_length(levels,lo,hi,tol=EPS):
    for a,level in enumerate(levels):
        if abs(hi[a]-level[0])<=tol or abs(lo[a]-level[-1])<=tol:
            return '%s%s %.6g mm'%('XYZ'[a],'-' if hi[a]<=level[0]+tol else '+',hi[a]-lo[a])
    return '접합부 확인 필요'


def _attached_feet(shell,side_pads,bottom_pads,tol,report):
    levels=shell[1:]
    sides=[]
    underside=[]
    for p,q,a,side in side_pads:
        root=levels[a][0 if side<0 else -1]
        if side<0:
            q=at(q,a,root)
        else:
            p=at(p,a,root)
        if q[a]-p[a]>tol:
            sides.append((p,q))
    for p,q in bottom_pads:
        if shell.z[0]-p[2]>tol:
            underside.append((p,at(q,2,shell.z[0])))
    hidden=len(side_pads)+len(bottom_pads)-len(sides)-len(underside)
    if hidden:
        report.warn('형상 안내 · 본체 최외곽 안에 포함된 장착부 후보 %d개는 별도로 돌출시키지 않았습니다.'%hidden)
    # Prefer the lateral mounting outline where a single pad is visible
    # from two sides or below the floor. Never stack competing rectangles.
    def area(pair):
        p,q=pair
        return (q[0]-p[0])*(q[1]-p[1])
    picked=[]
    for p,q in sorted(sides,key=area,reverse=True)+sorted(underside,key=area,reverse=True):
        if not any(_contact(p,q,r,s,tol) for r,s in picked):
            picked.append((p,q))
    # Coalesce almost coincident cuts without importing detail into a wall.
    snaps=[[list(v) for v in levels] for _ in range(2)]
    span=max(v[-1]-v[0] for v in levels)
    thin=min(b-a for v in levels for a,b in zip(v,v[1:]))
    shifts=[]
    def snap(a,value,length,end):
        # Snapping the end of one pad onto the start of its neighbour
        # erases the gap. Match like edges only.
        nearest=min(snaps[end][a],key=lambda t:abs(value-t))
        if abs(nearest-value)<=max(tol,min(.002*span,.1*thin,.1*length)):
            return nearest
        return value
    result=[]
    for i,(p,q) in enumerate(picked):
        lo=tuple(snap(a,p[a],q[a]-p[a],0) for a in XYZ)
        hi=tuple(snap(a,q[a],q[a]-p[a],1) for a in XYZ)
        # Do not snap the tip of a pad to its slightly shorter neighbour.
        for a,level in enumerate(levels):
            if abs(q[a]-level[0])<=tol and p[a]<level[0]-tol:
                lo=at(lo,a,p[a])
            if abs(p[a]-level[-1])<=tol and q[a]>level[-1]+tol:
                hi=at(hi,a,q[a])
        if (min(delta(hi,lo))<=EPS or
                any(_contact(lo,hi,r,s,EPS) for _,r,s in result) or
                any(_contact(lo,hi,r,s,EPS) for r,s in picked[i+1:])):
            lo,hi=p,q
        for end,(before,after) in enumerate(((p,lo),(q,hi))):
            for a in XYZ:
                if abs(after[a]-before[a])>tol:
                    shifts.append(abs(after[a]-before[a]))
                snaps[end][a].append(after[a])
        result.append(('FOOT',lo,hi))
        report.row('Foot %d 돌출 길이'%(i+1),_pad_length(levels,lo,hi,tol))
    if shifts:
        report.warn('Foot의 미세 단차를 단순화했습니다. 최대 위치 차이 %.4g mm'%max(shifts))
    return result


def _plan_projection(mesh,axes,report):
    """Z projection. Trace the two extreme edges of each scan line, never hole edges."""
    from bisect import bisect_left
    lo,hi=_outline_bounds(mesh,axes,report)
    n=512
    step=[(hi[b]-lo[b])/n for b in (0,1)]
    grid=[[lo[b]+(i+.5)*step[b] for i in range(n)] for b in (0,1)]
    lows=[[hi[1-b]]*n for b in (0,1)]
    highs=[[lo[1-b]]*n for b in (0,1)]
    # Record original breakpoints for snapping the coarse run boundaries.
    knots=[set(),set()]
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if not i%1024:
            pulse(report,'Z축 평면 외곽선 추출',i,mesh['triangles'],'면')
        tri=[project(v[k:k+3],axes) for k in (0,3,6)]
        for b in (0,1):
            a=1-b
            x=grid[b]
            left,right=lows[b],highs[b]
            for p,q in zip(tri,tri[1:]+tri[:1]):
                knots[b].add(p[b])
                if p[b]>q[b]:
                    p,q=q,p
                j=bisect_left(x,p[b])
                end=bisect_left(x,q[b])
                if j==end:
                    continue
                slope=(q[a]-p[a])/(q[b]-p[b])
                for k in range(j,end):
                    y=p[a]+(x[k]-p[b])*slope
                    if y<left[k]:
                        left[k]=y
                    if y>right[k]:
                        right[k]=y
    return lo,hi,step,knots,lows,highs


def _outline_runs(values,low,step,knots,tol):
    # Use the inward flat section even when the end bars of an H are
    # wider than its waist. Narrow notches and bevels cannot set the waist.
    n=len(values)
    root=sorted(values)[int(.01*n)]
    reach=max(values)-root
    if reach<=tol:
        return root,[]
    # Compare a tooth with its own neighbours, not the longest tooth on
    # the side. A shallow bridge between taller peaks remains a gap.
    runs=[]
    start=0
    while start<n:
        if values[start]<=root+tol:
            start+=1
            continue
        end=start+1
        while end<n and values[end]>root+tol:
            end+=1
        threshold=root+max(tol,.37*(max(values[start:end])-root))
        for i in range(start,end):
            if values[i]<=threshold:
                continue
            if runs and i-runs[-1][1]<=1:
                runs[-1][1]=i+1
            else:
                runs.append([i,i+1])
        start=end
    from bisect import bisect_left
    coords=sorted(knots)
    def snap(i):
        x=low+i*step
        j=bisect_left(coords,x)
        near=min(coords[max(0,j-1):j+1],key=lambda t:abs(t-x))
        return near if abs(near-x)<=step*.55 else x
    out=[]
    for i,j in runs:
        if j-i<4:
            continue
        l,h=snap(i),snap(j)
        if h-l>tol:
            out.append((l,h,max(values[i:j])))
    if out:
        # Discard hairline projections relative to the typical bar width.
        typical=_median([h-l for l,h,_ in out])
        out=[r for r in out if r[1]-r[0]>=.16*typical]
    return root,out


def _pad_heights(mesh,axes,pads,tol,report):
    """Read the broad upper and lower faces beyond each root, in local Z."""
    bounds=[[float('inf'),-float('inf')] for _ in pads]
    planes=[collections.defaultdict(float) for _ in pads]
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if i%2048==0:
            pulse(report,'각 Foot의 원본 높이 측정',i,mesh['triangles'],'면')
        tri=[project(v[k:k+3],axes) for k in (0,3,6)]
        low,high=bounds_of(tri)
        for j,(p,q,a,s) in enumerate(pads):
            b=1-a
            root=q[a] if s<0 else p[a]
            cut=root+s*.25*(q[a]-p[a])
            if high[b]<=p[b]+tol or low[b]>=q[b]-tol or s*((high[a] if s>0 else low[a])-cut)<=tol:
                continue
            poly=clip(clip(clip(tri,a,cut,s),b,p[b],1),b,q[b],-1)
            if not poly:
                continue
            l,h=bounds_of(poly)
            bounds[j][0]=min(l[2],bounds[j][0])
            bounds[j][1]=max(h[2],bounds[j][1])
            if h[2]-l[2]<tol:
                area=abs(sum(u[0]*w[1]-u[1]*w[0] for u,w in zip(poly,poly[1:]+poly[:1])))
                if area>EPS:
                    planes[j][round(l[2],4)]+=area
    out=[]
    for (p,q,a,s),(z0,z1),areas in zip(pads,bounds,planes):
        if z1-z0<=tol:
            continue
        # Keep the pad base. A small upper step should not set its thickness.
        top=max((z for z in areas if z>z0+tol),key=areas.get,default=z1)
        if abs(top-z1)<=tol:
            top=z1
        out.append((at(p,2,z0),at(q,2,top),a,s))
    return out


def _vb_outline(mesh,seed,tol,lo,hi):
    import subprocess
    engine=os.environ['NX_MODULE_ENGINE']
    if not os.path.isabs(engine) or not os.path.isfile(engine):
        raise RuntimeError('NX Module 5.3.5 실행 경로 확인 실패')
    with tempfile.TemporaryDirectory(prefix='NXOutline_') as d:
        src=os.path.join(d,'mesh.bin')
        dst=os.path.join(d,'bars.bin')
        with open(src,'xb') as fp:
            fp.write(struct.pack('<3id',500,4,mesh['triangles'],tol))
            for a in XYZ:
                fp.write(struct.pack('<5d',*seed.axes[a],lo[a],hi[a]))
                if a<2:
                    fp.write(struct.pack('<2d',seed[a+1][0],seed[a+1][-1]))
            fp.write(mesh['data'])
        status=subprocess.run([engine,'--plan',src,dst],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if status.returncode:
            raise RuntimeError('VB.NET 외곽 추출 실패 · '+status.stderr.decode('utf8','replace')[:450])
        results={}
        with open(dst,'rb') as fp:
            if struct.unpack('<i',fp.read(4))!=(500,):
                raise ValueError('VB.NET version')
            for b in (0,1):
                for sign in (-1,1):
                    root,count=struct.unpack('<di',fp.read(12))
                    results[b,sign]=root,[struct.unpack('<3d',fp.read(24)) for i in range(count)]
            if fp.read(1):
                raise ValueError('VB.NET outline')
        return results


def _projected_box(mesh,seed,report,wall_mm,floor_mm,tol,body,factor,extra):
    native=None
    if os.environ.get('NX_MODULE_ENGINE'):
        lo,hi=_outline_bounds(mesh,seed.axes,report)
        report.stage('VB.NET · Z축 외곽과 독립 Foot 추출')
        native=_vb_outline(mesh,seed,tol,lo,hi)
        left=right=[None,None]
    else:
        lo,hi,step,knots,left,right=_plan_projection(mesh,seed.axes,report)
    choices=[]
    single=[]
    for b in (0,1):
        a=1-b
        groups=[]
        for sign,edge in ((-1,left[b]),(1,right[b])):
            face=sign*seed[a+1][0 if sign<0 else -1]
            # Transverse fins can extend the scan past the corners. A ray
            # inside the wall is not evidence for a narrower housing.
            if native is not None:
                root,runs=native[b,sign]
            else:
                values=[max(face,sign*t) for t in edge]
                root,runs=_outline_runs(values,lo[b],step[b],knots[b],tol)
            if not runs and root>face+tol:
                # Full-width low rail or a gap narrower than the scan pitch.
                runs=[(lo[b],hi[b],root)]
                root=face
            groups.append((sign,root,runs))
        # The cross direction may see short notches at both ends. Choose
        # the axis with the clearest separated outward bars.
        count=sum(len(r) for _,_,r in groups)
        if not count:
            continue
        if max(len(r) for _,_,r in groups)<2:
            for sign,root,runs in groups:
                face=sign*seed[a+1][0 if sign<0 else -1]
                for l,h,tip in runs:
                    if tip<=face+tol:
                        continue
                    p,q=list(lo),list(hi)
                    p[b],q[b]=l,h
                    p[a],q[a]=sorted((sign*face,sign*tip))
                    single.append((tuple(p),tuple(q),a,sign))
            continue
        area=sum((h-l)*(tip-root) for _,root,r in groups for l,h,tip in r)
        choices.append((area,a,groups))
    if not choices:
        if single:
            for p,q,a,sign in _pad_heights(mesh,seed.axes,single,tol,report):
                if p[2]<.5*(seed.z[0]+seed.z[-1]) and q[2]<seed.z[-1]-tol:
                    extra.append((p,q,a,sign))
        return None
    _,a,groups=max(choices)
    b=1-a
    pads=[]
    levels=seed[a+1]
    for sign,root,runs in groups:
        if not runs:
            continue
        # A thin common step at the root may sit outside the main wall.
        face=sign*levels[0 if sign<0 else -1]
        if 0<root-face<.45*max(t-root for _,_,t in runs):
            root=face
        (lo if sign<0 else hi)[a]=sign*root
        for l,h,tip in runs:
            p,q=list(lo),list(hi)
            p[b],q[b]=l,h
            p[a],q[a]=sorted((sign*root,sign*tip))
            pads.append((tuple(p),tuple(q),a,sign))
    pads=_pad_heights(mesh,seed.axes,pads,tol,report)
    if not pads:
        return None
    # An isolated fin well above a row of feet does not form a rung.
    if len(pads)>2:
        top=_median([q[2] for p,q,_,_ in pads])
        pads=[pad for pad in pads if pad[0][2]<top+tol]
    masks=[(k,s,q[k] if s<0 else p[k],at(p,2,lo[2]),at(q,2,hi[2])) for p,q,k,s in pads]
    # Heights come from the housing alone. Exclude high bosses that
    # belong solely to a pad, even if they are taller than the wall.
    masked=set()
    for v in struct.iter_unpack('<3f',mesh['data']):
        pt=project(v,seed.axes)
        if any(s*(pt[k]-root)>tol and l[1-k]-tol<=pt[1-k]<=h[1-k]+tol for k,s,root,l,h in masks):
            masked.add(pt)
    rawlo,rawhi=_body_limits(mesh,seed.axes,masked,masks,tol,report,body,factor)
    lo[2],hi[2]=rawlo[2],rawhi[2]
    def gauge(k):
        v=seed[k+1]
        width=hi[k]-lo[k]
        def choose(t):
            if wall_mm:
                return wall_mm
            return t if 0<t<.48*width else .03*width
        return (lo[k],lo[k]+choose(v[1]-v[0]),hi[k]-choose(v[-1]-v[2]),hi[k])
    z=(lo[2],lo[2]+(floor_mm or seed.z[1]-seed.z[0]),hi[2])
    shell=_outer_box(Shell(seed.axes,gauge(0),gauge(1),z),lo,hi,report)
    report.plan_outline=True
    report.row('Z축 외곽 돌출','Foot %d개 · 높이 %.6g mm'%(len(pads),hi[2]-lo[2]))
    return shell,_attached_feet(shell,pads,[],tol,report)


def _common_top(mesh,seed,shell,tol,report):
    """Vote by physical perimeter length, independent of triangle count and wall gauge."""
    bands=[]
    for a,wall in enumerate((seed.x,seed.y)):
        along=seed[2-a]
        for start,end in (wall[:2],wall[2:]):
            shape=(3,161) if a==0 else (161,3)
            low=at((along[0],along[0]),a,start)
            length=along[-1]-along[0]
            step=at((length/161.,length/161.),a,(end-start)/3.)
            bands.append((low,step,[[] for _ in range(483)],shape,length/483.))
    for i,v in enumerate(struct.iter_unpack('<9f',mesh['data'])):
        if not i%2048:
            pulse(report,'네 벽의 공통 높이 측정',i,mesh['triangles'],'면')
        p,q,r=(project(v[k:k+3],seed.axes) for k in (0,3,6))
        for low,step,hits,shape,_ in bands:
            _project_triangle(p,q,r,2,low,step,hits,shape)
    samples=[]
    for _,_,hits,_,weight in bands:
        for ray in hits:
            if ray:
                z=max(ray)
                if max(seed.z[1],shell.z[1])+tol<z<=shell.z[2]+tol:
                    samples.append((z,weight))
    if not samples:
        report.warn('벽 높이 표본 없음 · 본체 외곽 높이 적용')
        return shell
    groups=[]
    for z,w in sorted(samples):
        if not groups or z-groups[-1][0][0]>tol:
            groups.append([])
        groups[-1].append((z,w))
    def span(group):
        return math.fsum(w for z,w in group)
    best=max(groups,key=span)
    top=_median([z for z,w in best])
    report.row('네 벽 공통 높이','%.6g mm · 외벽 표본 길이 %.1f%% · 이전 외곽 %.6g mm'%(
        top-shell.z[0],100.*span(best)/span(samples),shell.z[2]-shell.z[0]))
    return shell._replace(z=at(shell.z,2,top))


def outer_model(mesh,report,wall_mm=0.,floor_mm=0.,body=None,factor=1.,model=None):
    if any(t<0 or not math.isfinite(t) for t in (wall_mm,floor_mm)):
        raise ValueError('벽체·바닥 두께는 0 이상의 유한한 수여야 합니다.')
    solid=getattr(report,'solid_box',False)
    seed=_wall_seed(mesh,report,wall_mm,floor_mm)
    tol=max(.015,max(abs(v) for v in mesh['bounds'])*3.e-7)
    report.plan_outline=False
    extra=[]
    result=_projected_box(mesh,seed,report,wall_mm,floor_mm,tol,body,factor,extra)
    if result is not None:
        shell,feet=result
        return (shell if solid else _common_top(mesh,seed,shell,tol,report)),feet
    native=_bolt_bores(body,model,factor,report)
    # The tiny tolerance handles floating-point unit conversion only. A
    # rounded diameter shown in the UI must never promote an undersize bore.
    bores=[_Bore(project(b.p,seed.axes),project(b.q,seed.axes),b.diameter)
           for b in native if b.diameter>=FOOT_DIAMETER_MM-1.e-9]
    report.row('원본 볼트홀','전체 %d개 · Ø5 mm 이상 %d개'%(len(native),len(bores)))
    sides,under,masked,masks=_foot_patches(seed,bores,mesh,report,tol)
    # Keep native dimensions when a bore already located a pad. Add
    # unclaimed low projections before measuring the housing envelope.
    recovered=[]
    for p,q,a,sign in extra:
        if any(k==a and s==sign for _,_,k,s in sides) or under:
            continue
        root=q[a] if sign<0 else p[a]
        sides.append((p,q,a,sign))
        recovered.append((a,sign,root,p,q))
        report.plan_outline=True
        report.row('단독 Foot 외곽 복원','돌출 %.6g mm · 두께 %.6g mm'%(q[a]-p[a],q[2]-p[2]))
    if recovered:
        masks.extend(recovered)
        for v in struct.iter_unpack('<3f',mesh['data']):
            pt=project(v,seed.axes)
            if any(s*(pt[k]-root)>tol and l[1-k]-tol<=pt[1-k]<=h[1-k]+tol
                   and l[2]-tol<=pt[2]<=h[2]+tol for k,s,root,l,h in recovered):
                masked.add(pt)
    measured=seed
    if wall_mm or floor_mm:
        def override(v):
            return (v[0],v[0]+wall_mm,v[3]-wall_mm,v[3]) if wall_mm else v
        seed=seed._replace(x=override(seed.x),y=override(seed.y),
                           z=at(seed.z,1,seed.z[0]+floor_mm) if floor_mm else seed.z)
    lo,hi=_body_limits(mesh,seed.axes,masked,masks,tol,report,body,factor)
    _section_walls(mesh,seed,sides,lo,hi,tol,report)
    shell=_outer_box(seed,lo,hi,report)
    return (shell if solid else _common_top(mesh,measured,shell,tol,report)),_attached_feet(shell,sides,under,tol,report)


def grid_from_blocks(axes,blocks):
    # The original detail coordinates never enter the rectangular grid.
    levels=[merged_levels(p[a] for _,lo,hi in blocks for p in (lo,hi)) for a in XYZ]
    grid=Grid(axes,levels)
    if product3(grid.shape())>350000:
        raise RuntimeError('외곽 분할면이 너무 많습니다. Box 선택을 확인하세요.')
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
        if not grid.cells.isdisjoint(cells):
            raise RuntimeError('Box 바디 사이에 중복 체적이 있습니다.')
        grid.blocks.append((name,lo,hi))
        grid.cells.update(cells)
    grid.validate()
    return grid


def positioned_shell(shell,frame):
    if frame is None:
        return shell
    origin=frame[:3]
    def rotate(v):
        return _mesh_xyz(*v,frame=(0.,0.,0.)+frame[3:])
    axes=tuple(rotate(v) for v in shell.axes)
    shift=project(origin,axes)
    return Shell(axes,*(tuple(q+shift[a] for q in values)
                       for a,values in enumerate(shell[1:])))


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
    def __init__(self,master,uf,model,solids,report,wall_mm=0.,floor_mm=0.):
        self.wall_mm,self.floor_mm=wall_mm,floor_mm
        self.master,self.uf,self.model,self.report=master,uf,model,report
        if len(solids)!=1:
            raise RuntimeError('단순화할 Box 본체 솔리드 한 개를 선택하세요.')
        self.occ=solids[0]

    def rebuild(self,solid=True):
        occ=self.occ
        body=occ.Prototype if _read(occ,'IsOccurrence',False) else occ
        part=body.OwningPart
        factor=unit_factor(part)
        frame=occurrence_frame(self.master,self.uf,occ,part)
        self.report.mesh_label='본체 방향과 장착부 위치 확인'
        mesh=capture_mesh(part,self.uf,self.report,[body])
        _solid_position(self.uf,body,mesh,factor)
        if _read(occ,'IsOccurrence',False):
            moved=transform_mesh(mesh,frame,self.report,True) if frame is not None else mesh
            _solid_position(self.uf,occ,moved,unit_factor(self.master))
        self.report.solid_box=solid
        wall,floor=(0.,0.) if solid else (self.wall_mm,self.floor_mm)
        shell,feet=outer_model(mesh,self.report,wall,floor,body,factor,self.model)
        if not feet:
            self.report.warn('외곽선과 장착홀에서 Foot을 찾지 못했습니다. 본체만 생성했습니다.')
        placed=positioned_shell(shell,frame)
        shift=tuple(placed[a+1][0]-shell[a+1][0] for a in XYZ)
        def move(p):
            return tuple(p[a]+shift[a] for a in XYZ)
        base=[('BOX',)+tuple(zip(*placed[1:]))] if solid else shell_blocks(placed)
        blocks=base+[(name,move(lo),move(hi)) for name,lo,hi in feet]
        grid=grid_from_blocks(placed.axes,blocks)
        if solid:
            grid.gauges=(self.wall_mm or 1.,self.floor_mm)
            return grid,dimension_info(grid)
        method='Z축 외곽선 · Foot 원본 높이' if self.report.plan_outline else '기존 외곽 · 가장자리 볼트홀 Ø5 mm 이상'
        return grid,dimension_info(grid)+'\n'+method


def dimension_info(grid):
    if grid.blocks[0][0]=='BOX':
        _,p,q=grid.blocks[0]
        return ('직육면체 %.6g × %.6g × %.6g mm · Foot %d개\nSpace Systems Thermal · 본체 6면 및 Foot 밑면'%(
            delta(q,p)+(len(grid.blocks)-1,)))
    # The wall blocks sit on top of the floor. Their individual height
    # is smaller than the overall frame height by exactly the floor depth.
    box=_housing(grid)
    x,y,z=box.x,box.y,box.z
    lengths=[_pad_length(box[1:],lo,hi) for name,lo,hi in grid.blocks if name=='FOOT']
    note=('\nFoot 돌출 길이 · '+' / '.join(lengths)) if lengths else ''
    return ('Foot 제외 본체 %.6g × %.6g mm · 전체 높이 %.6g mm · Foot %d개'
            '\n바닥 두께 %.6g mm · 바닥 위 벽 높이 %.6g mm'
            '\n벽 두께 X− / X+ / Y− / Y+   %.6g / %.6g / %.6g / %.6g mm'%
            (x[3]-x[0],y[3]-y[0],z[2]-z[0],len(grid.blocks)-5,
             z[1]-z[0],z[2]-z[1],x[1]-x[0],x[3]-x[2],y[1]-y[0],y[3]-y[2]))+note


def require_shell(bodies):
    names=[_text(_read(b,'Name')) for b in bodies]
    expected={'MODULE_%s_%04d'%('SHELL' if i<=5 else 'FOOT',i) for i in range(1,len(names)+1)}
    if len(names)<5 or set(names)!=expected:
        raise RuntimeError('생성된 솔리드의 수 또는 이름이 중공 Box 형식과 다릅니다. 기존 입력은 유지합니다.')


def _vb_compute(grid,mode,target=0.,report=None):
    """The Windows host exports its own absolute path to the bundled NX job."""
    import subprocess
    engine=os.environ['NX_MODULE_ENGINE']
    if not os.path.isabs(engine) or not os.path.isfile(engine):
        raise RuntimeError('NX Module 5.3.5 실행 경로 확인 실패')
    with tempfile.TemporaryDirectory(prefix='NXM5_') as d:
        src=os.path.join(d,'input.bin')
        dst=os.path.join(d,'output.bin')
        gauge=getattr(grid,'gauges',(1.,0.))
        with open(src,'xb') as stream:
            stream.write(struct.pack('<3i3d',500,mode,len(grid.blocks),target,gauge[0],gauge[1] or 0.))
            for v in grid.axes:
                stream.write(struct.pack('<3d',*v))
            for i,(zone,p,q) in enumerate(grid.blocks):
                if zone!=('BOX' if i==0 else 'FOOT'):
                    raise ValueError('BOX / FOOT 영역 확인')
                stream.write(struct.pack('<6d',*p,*q))
        process=subprocess.run([engine,'--plan',src,dst],stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if process.returncode:
            reason=process.stderr.decode('utf-8','replace').strip()
            raise RuntimeError('VB.NET 계산 오류 '+str(process.returncode)+' '+reason[:450])
        with open(dst,'rb') as stream:
            def unpack(fmt):
                return struct.unpack('<'+fmt,stream.read(struct.calcsize('<'+fmt)))
            if unpack('i')!=(500,):
                raise ValueError('VB.NET 계산 버전 불일치')
            if mode==1:
                result=[]
                for i,(zone,_,_) in enumerate(grid.blocks,1):
                    count,=unpack('i')
                    for j in range(1,count+1):
                        result.append(('MODULE_%s_%04d_%04d'%(zone,i,j),unpack('3d'),unpack('3d')))
                if abs(math.fsum(product3(delta(b,a)) for _,a,b in result)-grid.volume())>max(.001,grid.volume()*2.e-5):
                    raise RuntimeError('Split 전후 체적 불일치')
            elif mode==2:
                result=[]
                for i in range(len(grid.blocks)+5):
                    axis,sign=unpack('2i')
                    lo,hi=unpack('3d'),unpack('3d')
                    thick,z=unpack('di')
                    result.append(_Plate(axis,sign,lo,hi,thick,('BOX','FOOT')[z]))
            else:
                area,aspect,jac,np,ne=unpack('3d2i')
                if not 0<ne<=500000 or not 0<np<=4*ne:
                    raise RuntimeError('QUAD4 계산 결과 크기 오류')
                points=list(struct.iter_unpack('<3d',stream.read(24*np)))
                elements,regions,thickness=[],[],[]
                for a,b,c,e,z,t in struct.iter_unpack('<5id',stream.read(28*ne)):
                    elements.append((a,b,c,e))
                    regions.append(('BOX','FOOT')[z])
                    thickness.append(round(t,6))
                if len(elements)!=ne or len(points)!=np or min(thickness)<=0:
                    raise RuntimeError('VB.NET QUAD4 출력 누락')
                joints=_check_shell_edges(elements,regions,report)
                if report:
                    report.row('VB.NET 5.3.5','QUAD4 %d · 절점 %d · 접합 모서리 %d'%(ne,np,len(joints)))
                result=dict(points=points,elements=elements,regions=regions,thickness=thickness,
                            area=area,aspect=aspect,jac=jac,volume=grid.volume(),foot_edges=joints)
            if stream.read(1):
                raise RuntimeError('VB.NET 계산 출력 길이 불일치')
            return result


def _cached_shape(grid,mode):
    # Only cache immutable, validated geometry. Never retain NX handles.
    key=(os.environ['NX_MODULE_ENGINE'],tuple(map(tuple,grid.axes)),
         tuple((z,tuple(a),tuple(b)) for z,a,b in grid.blocks),tuple(getattr(grid,'gauges',(1.,0.))))
    cache=vars(grid).setdefault('_shape_cache',{})
    if mode not in cache or cache[mode][0]!=key:
        cache[mode]=(key,tuple(_vb_compute(grid,mode)))
    return list(cache[mode][1])


def _split_paths(grid):
    if grid.blocks[0][0]=='BOX' and os.environ.get('NX_MODULE_ENGINE'):
        return _cached_shape(grid,1)
    """Extend planar boundaries in the component frame before NX block creation."""
    if grid.blocks[0][0]!='BOX':
        _housing(grid)
    result=[]
    for i,(region,lo,hi) in enumerate(grid.blocks,1):
        cuts=[[lo[k],hi[k]] for k in XYZ]
        if region=='BOX':
            for k in XYZ:
                cuts[k].extend(x for x in grid.levels[k] if lo[k]+EPS<x<hi[k]-EPS)
        if region=='SHELL':
            for k in (0,1):
                cuts[k].extend(x for x in grid.levels[k] if lo[k]+EPS<x<hi[k]-EPS)
            if i>1:
                for _,p,q in grid.blocks[5:]:
                    if _contact(lo,hi,p,q,EPS):
                        cuts[2].extend(z for z in (p[2],q[2]) if lo[2]+EPS<z<hi[2]-EPS)
        spans=[]
        for levels in cuts:
            values=merged_levels(levels)
            spans.append(list(zip(values,values[1:])))
        for j,cell in enumerate(itertools.product(*spans),1):
            a,b=zip(*cell)
            result.append(('MODULE_%s_%04d_%04d'%(region,i,j),a,b))
    total=math.fsum(product3(delta(b,a)) for _,a,b in result)
    if abs(total-grid.volume())>max(.001,grid.volume()*2.e-5):
        raise RuntimeError('Split 전후 체적 불일치')
    return result


def read_box(ip,bodies,model,report,expected=None):
    """Validate every physical piece and reconstruct the logical midsurface owners."""
    split=any(b.Name.count('_')==3 for b in bodies)
    if not split:
        require_shell(bodies)
    factor=unit_factor(ip)
    groups=collections.defaultdict(list)
    coords={}
    for i,body in enumerate(bodies):
        pulse(report,'DUMMY 분할 솔리드 확인',i,len(bodies),'개')
        name=body.Name
        fields=name.split('_')
        if (len(fields)!=(4 if split else 3) or not fields[2].isdigit() or name in coords):
            raise RuntimeError('분할 바디 이름 중복 또는 누락')
        faces=body.GetFaces()
        edges=body.GetEdges()
        if (len(faces)!=6 or len(edges)!=12 or
                any(model.AskFaceData(f.Tag)[0]!=PLANE for f in faces)):
            raise RuntimeError('DUMMY에 직육면체가 아닌 바디가 있습니다. '+name)
        coords[name]=[scaled(as_xyz(v),factor) for e in edges for v in e.GetVertices()]
        groups[int(fields[2])].append(name)
    solid=expected is not None and expected.blocks[0][0]=='BOX'
    if solid:
        if sorted(groups)!=list(range(1,len(expected.blocks)+1)):
            raise RuntimeError('직육면체 Split 또는 Foot 누락')
        axes=expected.axes
    else:
        if len(groups)<5 or sorted(groups)!=list(range(1,len(groups)+1)):
            raise RuntimeError('DUMMY 바닥·벽·Foot 그룹 누락')
        # The world bounding box of a rotated rectangular group shares its centre.
        def center(i):
            lo,hi=bounds_of(pt for name in groups[i] for pt in coords[name])
            return tuple((x+y)*.5 for x,y in zip(lo,hi))
        x=unit(delta(center(3),center(2)))
        y=unit(delta(center(5),center(4)))
        if abs(dot(x,y))>1.e-6 or min(dot(x,x),dot(y,y))<.99:
            raise RuntimeError('DUMMY PRT의 네 벽 방향이 일치하지 않습니다.')
        z=unit(cross(x,y))
        axes=(x,unit(cross(z,x)),z)
    blocks=[]
    actual={}
    for i in sorted(groups):
        for name in groups[i]:
            pts=[project(v,axes) for v in coords[name]]
            lo,hi=bounds_of(pts)
            for corner in itertools.product(*zip(lo,hi)):
                if not any(max(map(abs,delta(pt,corner)))<=EPS for pt in pts):
                    raise RuntimeError('Box 블록의 방향 또는 꼭짓점이 다릅니다. '+name)
            actual[name]=(lo,hi)
        lo,hi=bounds_of(pt for name in groups[i] for pt in actual[name])
        region=expected.blocks[i-1][0] if solid else ('SHELL' if i<=5 else 'FOOT')
        blocks.append((region,lo,hi))
    grid=grid_from_blocks(axes,blocks)
    if solid:
        grid.gauges=expected.gauges
        _same_dummy(expected,grid)
    else:
        _housing(grid)
    if split:
        paths=_split_paths(grid)
        if len(paths)!=len(actual):
            raise RuntimeError('Split 솔리드 수 불일치')
        for name,p,q in paths:
            if name not in actual or any(max(map(abs,delta(u,v)))>EPS
                                         for u,v in zip(actual[name],(p,q))):
                raise RuntimeError('Split 경계 불일치 · '+name)
    native=query_mass_volume(model,bodies)
    if not native or abs(grid.volume()/native-1.)>2.e-5:
        raise RuntimeError('새 Box의 NX 체적과 메시 대상 체적이 일치하지 않습니다.')
    return grid


def replace_box(session,part,old,grid,model,report):
    """Build rectangular solids locally. Never delete or edit a Master body."""
    if any(_read(b,'IsOccurrence',False) or _read(_read(b,'OwningPart'),'Tag')!=part.Tag for b in old):
        raise RuntimeError('DUMMY 이외의 바디는 편집할 수 없습니다.')
    factor=unit_factor(part)
    paths=_split_paths(grid)
    report.row("DUMMY Split","%d개 → %d개 솔리드"%(len(grid.blocks),len(paths)))
    ensure_copy(session,part.FullPath)
    mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Module Box')
    try:
        created=[]
        for i,(name,lo,hi) in enumerate(paths):
            pulse(report,'Split 솔리드 생성',i,len(paths),'개')
            features=NXOpen.Features
            builder=part.Features.CreateBlockFeatureBuilder(_read(_read(features,'Block'),'Null'))
            try:
                builder.Type=_enum_group(features,'BlockFeatureBuilder','Types').OriginAndEdgeLengths
                if callable(_read(builder,'SetBooleanOperationAndTarget')):
                    create=_enum_group(features,'Feature','BooleanType').Create
                    builder.SetBooleanOperationAndTarget(create,NXOpen.Body.Null)
                else:
                    import NXOpen.GeometricUtilities as geometry
                    builder.BooleanOption.Type=_enum_group(geometry,'BooleanOperation','BooleanType').Create
                corner=scaled(grid.world(lo),1./factor)
                dims=['%.12f'%(d/factor) for d in delta(hi,lo)]
                builder.SetOriginAndLengths(NXOpen.Point3d(*corner),*dims)
                builder.SetOrientation(NXOpen.Vector3d(*grid.axes[0]),NXOpen.Vector3d(*grid.axes[1]))
                feature=builder.CommitFeature()
                bodies=feature.GetBodies()
                if len(bodies)!=1 or not bodies[0].IsSolidBody:
                    raise RuntimeError('NX 블록 생성 결과가 솔리드 한 개가 아닙니다.')
                body=bodies[0]
                body.SetName(name)
                created.append(body.Tag)
                # Check orientation as well as volume. A default-WCS block can have equal volume.
                verts=[scaled(as_xyz(pt),factor) for e in body.GetEdges() for pt in e.GetVertices()]
                for a,v in enumerate(grid.axes):
                    coords=[dot(p,v) for p in verts]
                    if (abs(min(coords)-lo[a])>EPS or
                        abs(max(coords)-hi[a])>EPS):
                        raise RuntimeError('Box 좌표 또는 방향이 원래 조립 위치와 일치하지 않습니다.')
            finally:
                builder.Destroy()
        if old:  # Some NX releases populate the new IP automatically.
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
            raise RuntimeError('Box 재생성 후 NX 업데이트 실패')
        bodies=solids_of(part)
        if set(created)!={b.Tag for b in bodies}:
            raise RuntimeError('재생성한 바디 집합이 일치하지 않습니다. 중복 형상을 확인하세요.')
        actual=query_mass_volume(model,bodies)
        if not actual or abs(actual/grid.volume()-1.)>2.e-5:
            raise RuntimeError('재생성한 형상의 총체적이 일치하지 않습니다.')
        return bodies
    except Exception:
        session.UndoToMark(mark,None)
        raise
    finally:
        session.DeleteUndoMark(mark,None)


# ---------- One connected 2D shell network on the approved CAD midsurfaces ----------
_Plate=collections.namedtuple('_Plate','axis sign lo hi thickness region layers',defaults=[()])


def _housing(grid):
    """Read named blocks in order: floor, X-/X+, Y-/Y+, then pads."""
    blocks=grid.blocks
    if len(blocks)<5 or any(name!=('SHELL' if i<5 else 'FOOT')
                            for i,(name,p,q) in enumerate(blocks)):
        raise RuntimeError('바닥과 네 벽의 블록 구성을 확인하세요.')
    lo,hi=blocks[0][1:]
    x=(lo[0],blocks[1][2][0],blocks[2][1][0],hi[0])
    y=(lo[1],blocks[3][2][1],blocks[4][1][1],hi[1])
    z=(lo[2],hi[2],blocks[1][2][2])
    box=Shell(grid.axes,x,y,z)
    for actual,expected in zip(blocks,shell_blocks(box)):
        for p,q in zip(actual[1:],expected[1:]):
            if max(map(abs,delta(p,q)))>EPS:
                raise RuntimeError('바닥과 벽의 경계가 일치하지 않습니다. 원본에서 외곽을 다시 만드세요.')
    if min(b-a for levels in box[1:] for a,b in zip(levels,levels[1:]))<=EPS:
        raise RuntimeError('벽 또는 바닥 두께가 올바르지 않습니다.')
    # Accept just one rectangular prism per isolated mounting foot. Older
    # idealizations can contain ledges that look like stacked pad blocks.
    for i,(_,p,q) in enumerate(blocks[5:],5):
        under=abs(q[2]-z[0])<=EPS
        side=(min(z[2],q[2])-max(z[0],p[2])>EPS and
              any(abs(q[k]-v[0])<=EPS or abs(p[k]-v[-1])<=EPS
                  for k,v in enumerate((x,y))))
        if not (under or side) or any(_contact(p,q,r,s,EPS) for _,r,s in blocks[5:i]):
            raise RuntimeError('기존 Foot의 접합부가 분리되었거나 서로 겹칩니다. 외곽 치수와 Foot 위치를 확인하세요.')
    return box


def _skin(grid):
    if os.environ.get('NX_MODULE_ENGINE'):
        return _cached_shape(grid,2)
    # One closed exterior, independent of the number of saved Split solids.
    _,lo,hi=grid.blocks[0]
    t,f=grid.gauges
    plates=[]
    for k in XYZ:
        for sign,z in ((-1,lo[k]),(1,hi[k])):
            plates.append(_Plate(k,sign,at(lo,k,z),at(hi,k,z),t,'BOX'))
    for _,p,q in grid.blocks[1:]:
        plates.append(_Plate(2,-1,p,at(q,2,p[2]),f or q[2]-p[2],'FOOT'))
    return plates


def _shell_plates(grid,target):
    if grid.blocks[0][0]=='BOX':
        return _skin(grid)
    box=_housing(grid)
    sides=(box.x,box.y)
    low=tuple(.5*(v[0]+v[1]) for v in sides)
    high=tuple(.5*(v[2]+v[3]) for v in sides)
    base,floor,top=box.z
    mid=(base+floor)*.5
    plates=[_Plate(2,-1,low+(mid,),high+(mid,),floor-base,'FLOOR',((base,floor),))]
    for a,v in enumerate(sides):
        for side,t,d in ((-1,v[1]-v[0],low[a]),(1,v[3]-v[2],high[a])):
            plates.append(_Plate(a,side,at(low+(mid,),a,d),at(high+(top,),a,d),t,'WALL'))
    references=[mid,top]
    for _,p,q in grid.blocks[5:]:
        under=p[2]<base-EPS
        z=mid if under else min(top,max(mid,(p[2]+q[2])*.5))
        near=min(references,key=lambda v:abs(v-z))
        if abs(z-near)<=max(EPS,min(.025*target,.1*(floor-base))):
            z=near
        references.append(z)
        # Extend the root from the outside face to the wall midsurface.
        # At a corner retain a finite common edge even for a narrow lug.
        l,h=list(p[:2]),list(q[:2])
        for a,v in enumerate(sides):
            if abs(q[a]-v[0])<=EPS:
                h[a]=low[a]
            if abs(p[a]-v[3])<=EPS:
                l[a]=high[a]
            if p[a]<v[3]-EPS and q[a]>v[0]+EPS:
                if h[a]<=low[a]+EPS:
                    h[a]=min(high[a],low[a]+min(q[a]-p[a],low[a]-v[0]))
                if l[a]>=high[a]-EPS:
                    l[a]=max(low[a],high[a]-min(q[a]-p[a],v[3]-high[a]))
        plates.append(_Plate(2,-1,tuple(l)+(z,),tuple(h)+(z,),q[2]-p[2],'FOOT',((p[2],q[2]),)))
    return plates


def _plate_tiles(plates):
    # A global set of cut lines makes each T-junction conforming. Subdivide
    # surfaces only. There is no through-thickness sweep or outer "skin".
    levels=[merged_levels(p[a] for plate in plates for p in (plate.lo,plate.hi)) for a in XYZ]
    tiles={}
    for face in plates:
        a=face.axis
        ranges=[]
        for k in XYZ:
            lo,hi=(min(range(len(levels[k])),key=lambda i:abs(levels[k][i]-p[k]))
                   for p in (face.lo,face.hi))
            if k!=a and hi<=lo:
                raise RuntimeError('셸 면의 길이가 너무 짧습니다.')
            ranges.append(range(lo,lo+1 if k==a else hi))
        for cell in itertools.product(*ranges):
            key=(a,cell)
            if key in tiles:
                old=tiles[key]
                if a!=2 or face.region!='FOOT' or old.sign!=face.sign:
                    raise RuntimeError('중복된 셸 면을 발견했습니다.')
                # A corner lug can reach the same root from two directions.
                # Merge overlapping Z intervals so its thickness is counted once.
                layers=[]
                for low,high in sorted(old.layers+face.layers):
                    if layers and low<=layers[-1][1]+EPS:
                        layers[-1]=(layers[-1][0],max(high,layers[-1][1]))
                    else:
                        layers.append((low,high))
                tiles[key]=face._replace(thickness=sum(h-l for l,h in layers),layers=tuple(layers))
            else:
                tiles[key]=face
            if len(tiles)>500000:
                raise RuntimeError('셸 면 분할 수가 50만 개를 초과합니다.')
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
    grid.validate()
    if not math.isfinite(target) or target<=0:
        raise ValueError('요소 크기는 양수여야 합니다.')
    if grid.blocks[0][0]=='BOX' and os.environ.get('NX_MODULE_ENGINE'):
        return _vb_compute(grid,3,target,report)
    plates=_shell_plates(grid,target)
    levels,tiles=_plate_tiles(plates)
    widths=[[y-x for x,y in zip(v,v[1:])] for v in levels]
    steps=[[max(1,int(math.ceil(x/target-1.e-9))) for x in v] for v in widths]
    # Share segment counts between adjoining plates, limiting in-plane aspect.
    pairs=set()
    for a,c in tiles:
        b,d=(a+1)%3,(a+2)%3
        pairs.add((b,c[b],d,c[d]))
    for iteration in range(16):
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
    area=0.
    min_jac=float('inf')
    for (a,c),face in tiles.items():
        u,v=(a+1)%3,(a+2)%3
        nu,nv=steps[u][c[u]],steps[v][c[v]]
        w,h=widths[u][c[u]],widths[v][c[v]]
        dx,dy=w/nu,h/nv
        area+=w*h
        aspect=max(aspect,dx/dy,dy/dx)
        min_jac=min(min_jac,dx*dy/4.)
        row=[node(c,u,v,i,0) for i in range(nu+1)]
        for j in range(nv):
            upper=[node(c,u,v,i,j+1) for i in range(nu+1)]
            for i in range(nu):
                if len(elements)%2000==0:
                    pulse(report,'2D QUAD4 외부 면 분할',len(elements),expected,'요소')
                q=(row[i],row[i+1],upper[i+1],upper[i])
                elements.append(q if face.sign>0 else q[::-1])
                regions.append(face.region)
                thickness.append(round(face.thickness,6))
            row=upper
    del ids
    if (not math.isfinite(area) or min_jac<=0. or aspect>5.00001 or
            len(elements)!=expected or not thickness or min(thickness)<=0):
        raise RuntimeError('2D QUAD4 면적, 두께 또는 종횡비 검사 실패')
    joints=_check_shell_edges(elements,regions,report)
    if report:
        report.row('2D 접합 검사','단일 연결망 · Foot-Box 공유 모서리 %d개 · QUAD4 %d개 · 절점 %d개'%
                   (len(joints),len(elements),len(points)))
    return dict(points=points,elements=elements,thickness=thickness,regions=regions,
                aspect=aspect,jac=min_jac,area=area,volume=grid.volume(),foot_edges=joints)


def _check_dummy_link(sf,fem,ip,master,report):
    # Some NX releases expose both the IP and its Master as FEM metadata.
    # The Master alone is never sufficient evidence of the approved IP.
    cad=_read(fem,'AssociatedCadPart')
    ideal=_read(fem,'IdealizedPart')
    tags={_read(doc,'Tag') for doc in (cad,ideal) if _read(doc,'Tag')}
    raw=[_text(_read(doc,'FullPath')) for doc in (cad,ideal)]
    raw.append(_text(_read(fem,'FullPathForAssociatedCadPart')))
    paths={_native_path(os.path.join(os.path.dirname(fem.FullPath),p)) for p in raw if p}
    target=_native_path(ip.FullPath)
    if ip.Tag not in tags and target not in paths:
        tags.update(_fem_cad_tags(sf,fem,report))
    if ((ip.Tag not in tags and target not in paths) or
            tags-{ip.Tag,master.Tag} or paths-{target,_native_path(master.FullPath)}):
        raise RuntimeError('FEM의 CAD 연결이 승인된 DUMMY와 다릅니다. '+ip.FullPath)
    report.row('FEM 연결 확인',ip.FullPath)


def activate_fem(session,sf,fem,ip,master,report):
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        result=_load_call(report,'FEM 표시',session.Parts.SetDisplay,fem,False,False)
        if isinstance(result,(tuple,list)) and len(result)>1:
            verify_rows(load_rows(result[-1],report),'FEM 전환',report)
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        fem.SetFemAsWork()
    if session.Parts.BaseWork.Tag!=fem.Tag or not sf.IsFem(fem.Tag):
        raise RuntimeError('NX 작업 파트가 대상 FEM과 일치하지 않습니다.')
    _check_dummy_link(sf,fem,ip,master,report)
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


_SPACE='NX SPACE SYSTEMS THERMAL'
_METRIC='femspacesysthermalmetric.fem'


def _key(name):
    return re.sub('[^A-Z0-9]','',str(name).upper())


def _check_space(fem):
    solver,analysis=fem.GetSolverAndAnalysisType()
    if (_key(solver) not in ('NXSPACESYSTEMSTHERMAL','SPACESYSTEMSTHERMAL',
            'SIMCENTERSPACESYSTEMSTHERMAL','SIMCENTER3DSPACESYSTEMSTHERMAL')
            or _key(analysis)!='THERMAL' or unit_factor(fem)!=1.):
        raise RuntimeError('Space Systems Thermal mm 설정 불일치 · %s / %s'%(solver,analysis))


class _TemplateUnavailable(RuntimeError):
    pass


def _metric_template(report=None):
    root=os.environ.get('NX_MODULE_INSTALL_ROOT','')
    folders=[os.path.join(root,'SIMULATION','templates')] if os.path.isabs(root) else []
    if os.name=='nt':
        folders.append(r'C:\Program Files\Siemens\NX2007\SIMULATION\templates')
    for key in ('UGII_BASE_DIR','UGII_ROOT_DIR','UGII_TEMPLATE_DIR'):
        for raw in os.getenv(key,'').split(';'):
            root=os.path.expandvars(raw.strip().strip('"'))
            if not os.path.isabs(root):
                continue
            if key=='UGII_ROOT_DIR':
                root=os.path.dirname(os.path.normpath(root))
            folders.append(root if key=='UGII_TEMPLATE_DIR' else os.path.join(root,'SIMULATION','templates'))
    seen=set()
    for folder in folders:
        path=os.path.abspath(os.path.join(folder,_METRIC))
        if os.path.normcase(path) in seen:continue
        seen.add(os.path.normcase(path))
        if report is not None:report.row('Thermal 템플릿 검색',path)
        try:
            if os.path.isfile(path) and os.path.getsize(path)>0:
                return path
        except OSError:
            continue
    raise _TemplateUnavailable('Thermal FEM 템플릿 누락 · '+_METRIC+' · '+' / '.join(folders))


def _palette(source):
    import xml.etree.ElementTree as ET
    folder=os.path.dirname(source)
    labels=set()
    for name in os.listdir(folder):
        if not name.lower().endswith('.pax'):
            continue
        path=os.path.join(folder,name)
        try:
            if os.path.islink(path) or os.path.getsize(path)>8388608:
                continue
            with open(path,'rb') as f:
                data=f.read()
            if b'<!ENTITY' in data.upper():
                continue
            root=ET.fromstring(data)
        except (OSError,ET.ParseError,ValueError):
            continue
        for entry in root.iter():
            if entry.tag.split('}')[-1].lower()!='paletteentry':
                continue
            fields={x.tag.split('}')[-1].lower():x for x in entry.iter()}
            if not {'filename','units','presentation'}<=fields.keys():
                continue
            if ((fields['filename'].text or '').strip().lower()==_METRIC and
                    _key(fields['units'].text) in ('METRIC','MM','MILLIMETER','MILLIMETERS')):
                label=fields['presentation'].get('name','').strip()
                if label and _key(label).endswith('SPACESYSTEMSTHERMAL'):
                    labels.add(label)
    return labels.pop() if len(labels)==1 else None


def _space_new(session,path,units,report):
    if units!=NXOpen.BasePart.Units.Millimeters:
        raise RuntimeError('Space Systems Thermal mm용 원본 파트가 필요합니다.')
    source=_metric_template(report)
    if _native_path(source)==_native_path(path):
        raise RuntimeError('템플릿과 FEM 저장 경로가 같습니다.')
    for native,key in ((False,_METRIC),(False,source),(True,_METRIC),(True,source),(False,None)):
        palette=key is None
        if palette:
            try:
                key=_palette(source)
            except (OSError,ImportError,LookupError) as exc:
                report.row('PAX',one_line(exc))
                key=None
            if not key:
                break
        mode=('presentation' if palette else ('native-' if native else '')+('absolute' if os.path.isabs(key) else 'filename'))
        report.stage('Thermal FileNew · '+mode+' · '+key)
        new=session.Parts.FileNew()
        accepted=False
        try:
            if not native:
                new.ApplicationName='FemTemplate'
            new.UseBlankTemplate=False
            # PartUnits returns BasePart.Units. FileNew requires the distinct Part.Units enum.
            new.Units=NXOpen.Part.Units.Millimeters
            if palette:
                new.TemplatePresentationName=key
            else:
                new.TemplateFileName=key
            new.MakeDisplayedPart=True
            new.NewFileName=path
            post=_read(new,'AllowTemplatePostPartCreationAction')
            if callable(post):
                post(False)
            fem=new.Commit()
            accepted=True
            if not fem or _native_path(fem.FullPath)!=_native_path(path) or unit_factor(fem)!=1.:
                raise RuntimeError('Thermal FEM 경로 또는 단위 불일치')
            return fem
        except Exception as exc:
            code=str(_read(exc,'ErrorCode',''))
            report.row('FileNew',mode+' · '+code+' · '+one_line(exc))
            if (accepted or os.path.exists(path) or _by_path(session,path) or _storage_error(exc) or _name_collision(exc)
                    or isinstance(exc,StopRequested)
                    or not (code=='3815003' or re.search(r'3815003|template|템플',str(exc),re.I))):
                raise
            last=exc
        finally:
            try:
                new.Destroy()
            except Exception as cleanup:
                if accepted:raise
                report.row('FileNew 실패 후 Destroy',one_line(cleanup))
    raise _TemplateUnavailable('Thermal 템플릿 선택 실패 · '+source+' · '+one_line(last)) from last


_PANEL_THERMAL='// NX Module. Native FEM creation adapted from Panel 0.99.2 Nx.cs.\n// Separate journal only for a failed template lookup. No drawing or mesh edits.\nusing System;\nusing System.IO;\nusing System.Text;\nusing System.Collections.Generic;\nusing NXOpen;\nusing NXOpen.CAE;\nusing File=System.IO.File;\nusing Path=System.IO.Path;\nusing Session=NXOpen.Session;\npublic class ModuleThermalJournal\n{\n    static Session session;\n    static string dir=@"__JOB__";\n    static string femStage="Panel 0.99.2";\n    static Dictionary<string,string> cfg = new Dictionary<string,string>();\n    static string FileAt(string name){return Path.Combine(dir,name);}\n    static string Val(string key){return cfg.ContainsKey(key)?cfg[key]:"";}\n    static void Log(string text){File.AppendAllText(FileAt("panel-fem.log"),text+Environment.NewLine,Encoding.UTF8);}\n    static void Stage(string text){femStage=text;Log(text);}\n    static void Need(bool pass,string message){if(!pass)throw new InvalidOperationException(message);}\n    static string Norm(string value){\n        StringBuilder b=new StringBuilder();\n        foreach(char c in value.ToUpperInvariant())if(Char.IsLetterOrDigit(c))b.Append(c);\n        return b.ToString();\n    }\n    static Part Open(string path){\n        PartLoadStatus status;\n        Part doc=session.Parts.OpenDisplay(path,out status);\n        using(status){\n            if(status!=null&&status.NumberUnloadedParts!=0)Log("PRT load notices "+status.NumberUnloadedParts);\n        }\n        Need(doc!=null && SamePath(doc.FullPath,path) && doc.IsFullyLoaded &&\n             doc.PartUnits==BasePart.Units.Millimeters,"I_PRT 경로 또는 mm 단위 확인");\n        return doc;\n    }\n    // Read only actual displayed names for metric non-blank FEM templates.\n    static string CatalogName(){\n        var b=session.Parts.FileNew();\n        string found=null;\n        try{\n            b.ApplicationName="FemTemplate";\n            b.UseBlankTemplate=false;\n            b.Units=NXOpen.Part.Units.Millimeters;\n            var method=b.GetType().GetMethod("GetTemplates",System.Type.EmptyTypes);\n            if(method==null)return null;\n            var entries=method.Invoke(b,null) as System.Collections.IEnumerable;\n            if(entries==null)return null;\n            bool conflict=false;\n            foreach(object item in entries){\n                if(item==null)continue;\n                try{\n                    var kind=item.GetType();\n                    var units=kind.GetMethod("GetUnits",System.Type.EmptyTypes);\n                    var blank=kind.GetMethod("IsBlank",System.Type.EmptyTypes);\n                    var label=kind.GetMethod("GetName",System.Type.EmptyTypes);\n                    if(units==null||blank==null||label==null)continue;\n                    if(!Object.Equals(units.Invoke(item,null),NXOpen.Part.Units.Millimeters) ||\n                       !Object.Equals(blank.Invoke(item,null),false))continue;\n                    string value=Convert.ToString(label.Invoke(item,null)).Trim();\n                    if(!IsSpaceThermal(value.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)?value.Substring(0,value.Length-4):value))continue;\n                    if(found!=null&&found!=value)conflict=true;\n                    found=value;\n                }catch(Exception ex){TemplateTrace("Catalog item "+ex.Message);}\n                finally{var d=item as IDisposable;if(d!=null)d.Dispose();}\n            }\n            return conflict?null:found;\n        }catch(Exception e){TemplateTrace("Catalog "+e.Message);return null;}\n        finally{ReleaseBuilder(b.Destroy,false,"Template list");}\n    }\n    static bool SamePath(string actual, string expected)\n    {\n        return !String.IsNullOrWhiteSpace(actual) && !String.IsNullOrWhiteSpace(expected) &&\n               String.Equals(Path.GetFullPath(actual), Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase);\n    }\n    static void ReleaseBuilder(System.Action destroy, bool committed, string context)\n    {\n        if (committed)\n        {\n            femStage = context + " · Destroy";\n            destroy();\n            return;\n        }\n        // Report the original creation or CommitMesh error if cleanup fails.\n        try { destroy(); }\n        catch (Exception e)\n        {\n            try { Log("실패 후 Destroy · " + e.Message); } catch (Exception) { }\n        }\n    }\n    static bool IsSpaceThermal(string name)\n    {\n        string key=Norm(name ?? "");\n        return key=="NXSPACESYSTEMSTHERMAL" || key=="SIMCENTERSPACESYSTEMSTHERMAL" ||\n               key=="SIMCENTER3DSPACESYSTEMSTHERMAL" || key=="SPACESYSTEMSTHERMAL";\n    }\n    static void ThermalReadback(FemPart fem, bool verify)\n    {\n        Need(fem.PartUnits==BasePart.Units.Millimeters,"Space Systems Thermal · FEM 길이 단위가 mm가 아닙니다.");\n        string solver,analysis;\n        fem.GetSolverAndAnalysisType(out solver,out analysis);\n        Need(IsSpaceThermal(solver) && Norm(analysis ?? "")=="THERMAL",\n             "Space Systems Thermal 설정 불일치 · "+solver+" / "+analysis);\n        string line=solver+"|"+analysis;\n        string file=FileAt("sweep-template.txt");\n        if (verify) Need(File.ReadAllText(file).Trim()==line,"재열기 후 Solver 불일치");\n        else File.WriteAllText(file,line,Encoding.UTF8);\n        Log("FEM Solver · "+solver+" / "+analysis);\n    }\n    const string MetricSpaceFile="femspacesysthermalmetric.fem";\n    static void TemplateTrace(string message)\n    {\n        File.AppendAllText(FileAt("template-search.txt"),message+Environment.NewLine,Encoding.UTF8);\n    }\n    static string InstalledSpaceTemplate()\n    {\n        var folders=new List<string>();\n        if(!String.IsNullOrWhiteSpace(Val("NxInstallRoot"))) folders.Add(Path.Combine(Val("NxInstallRoot"),"SIMULATION","templates"));\n        if(Path.DirectorySeparatorChar==\'\\\\\')\n            folders.Add(@"C:\\Program Files\\Siemens\\NX2007\\SIMULATION\\templates");\n        foreach(string key in new[]{"UGII_BASE_DIR","UGII_ROOT_DIR","UGII_TEMPLATE_DIR"})\n        {\n            foreach(string raw in (Environment.GetEnvironmentVariable(key)??"").Split(\';\'))\n            {\n                string root=raw.Trim().Trim(\'"\');\n                if(String.IsNullOrWhiteSpace(root)) continue;\n                if(key=="UGII_ROOT_DIR") root=Path.Combine(root,"..");\n                folders.Add(key=="UGII_TEMPLATE_DIR" ? root : Path.Combine(root,"SIMULATION","templates"));\n            }\n        }\n        TemplateTrace("NX SPACE SYSTEMS THERMAL | Thermal | mm");\n        var seen=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);\n        foreach(string folder in folders)\n        {\n            try\n            {\n                if(!Path.IsPathRooted(folder) || folder.StartsWith(@"\\\\") || folder.StartsWith("//")) continue;\n                string home=Path.GetFullPath(folder);\n                if(seen.ContainsKey(home)) continue;\n                seen.Add(home,true);\n                string file=Path.Combine(home,MetricSpaceFile);\n                TemplateTrace("검색 · "+file);\n                if(Path.DirectorySeparatorChar==\'\\\\\' && new DriveInfo(Path.GetPathRoot(home)).DriveType==DriveType.Network) continue;\n                if(!File.Exists(file) || new FileInfo(file).Length==0 ||\n                    (File.GetAttributes(home)&FileAttributes.ReparsePoint)!=0 ||\n                    (File.GetAttributes(file)&FileAttributes.ReparsePoint)!=0) continue;\n                return file;\n            }\n            catch(Exception ex) { TemplateTrace("검색 오류 · "+ex.Message); }\n        }\n        throw new FileNotFoundException("Space Systems Thermal · "+MetricSpaceFile+" 파일 확인 필요 · "+FileAt("template-search.txt"));\n    }\n\n    // FileNew may resolve a native template by its catalog key rather than\n    // a full filesystem path. Never guess a display label or use a blank part.\n    static string MetricPaletteLabel(string selected)\n    {\n        string folder=Path.GetDirectoryName(selected);\n        string found=null;\n        var flags=System.Text.RegularExpressions.RegexOptions.IgnoreCase |\n                  System.Text.RegularExpressions.RegexOptions.Singleline;\n        var timeout=TimeSpan.FromSeconds(1);\n        string[] palettes;\n        try {palettes=Directory.GetFiles(folder,"*.pax");} catch(IOException){return null;} catch(UnauthorizedAccessException){return null;}\n        foreach(string pax in palettes)\n        {\n            try\n            {\n                if((File.GetAttributes(pax)&FileAttributes.ReparsePoint)!=0 || new FileInfo(pax).Length>8388608) continue;\n                string xml=File.ReadAllText(pax);\n                if(xml.IndexOf("<!ENTITY",StringComparison.OrdinalIgnoreCase)>=0) continue;\n                xml=System.Text.RegularExpressions.Regex.Replace(xml,@"<!--.*?-->","",flags,timeout);\n                foreach(System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(\n                    xml,@"<PaletteEntry\\b[^>]*>.*?</PaletteEntry\\s*>",flags,timeout))\n                {\n                    string entry=m.Value;\n                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,\n                        @"<Filename\\b[^>]*>\\s*femspacesysthermalmetric\\.fem\\s*</Filename\\s*>",flags,timeout)) continue;\n                    if(!System.Text.RegularExpressions.Regex.IsMatch(entry,\n                        @"<Units\\b[^>]*>\\s*(?:metric|mm|millimeters?)\\s*</Units\\s*>",flags,timeout)) continue;\n                    string name=System.Text.RegularExpressions.Regex.Match(entry,\n                        @"<Presentation\\b[^>]*?\\sname\\s*=\\s*[""\']([^""\']+)[""\']",flags,timeout).Groups[1].Value.Trim();\n                    if(!IsSpaceThermal(name)) continue;\n                    if(found!=null && found!=name) return null;\n                    found=name;\n                }\n            }\n            catch(Exception ex) { TemplateTrace("PAX · "+ex.Message); }\n        }\n        return found;\n    }\n    static FemPart ThermalTemplate(string path)\n    {\n        Stage("Space Systems Thermal · mm CAE FEM 템플릿 검색");\n        string selected=InstalledSpaceTemplate();\n        Need(!SamePath(selected,path),"FEM 출력 경로가 CAE 템플릿과 같습니다.");\n        string[] modes={"filename","absolute","native-filename","native-absolute","presentation","catalog"};\n        string last="";\n        foreach(string mode in modes)\n        {\n            string key=mode=="catalog"?CatalogName():mode=="presentation" ? MetricPaletteLabel(selected) :\n                       mode.EndsWith("filename",StringComparison.Ordinal) ? MetricSpaceFile : selected;\n            if(String.IsNullOrEmpty(key)) continue;\n            bool accepted=false;\n            Stage("Space Systems Thermal · FileNew · "+mode+" · "+key);\n            try { return CreateThermalDocument(path,selected,key,mode,ref accepted); }\n            catch(Exception error)\n            {\n                var e=error.GetBaseException();\n                var nx=e as NXException;\n                last=(nx==null?"":"NX "+nx.ErrorCode+" · ")+e.Message;\n                TemplateTrace(mode+" · "+femStage+" · "+last);\n                string msg=e.Message.ToLowerInvariant();\n                if(accepted || File.Exists(path) || nx==null || nx.ErrorCode==906 ||\n                   !(nx.ErrorCode==3815003 || msg.Contains("template") || msg.Contains("템플릿") || msg.Contains("템플레이트"))) throw;\n            }\n        }\n        throw new InvalidOperationException("NX FileNew · "+MetricSpaceFile+" · "+last+" · "+FileAt("template-search.txt"));\n    }\n    static FemPart CreateThermalDocument(string path,string selected,string key,string mode,ref bool accepted)\n    {\n        var creator=session.Parts.FileNew();\n        bool committed=false;\n        try\n        {\n            bool native=mode.StartsWith("native-",StringComparison.Ordinal);\n            string app=native ? "NX default" : "FemTemplate";\n            TemplateTrace("시도 · "+mode+" · "+app+" · "+key);\n            if(!native) creator.ApplicationName=app;\n            creator.UseBlankTemplate=false;\n            creator.Units=NXOpen.Part.Units.Millimeters;\n            if(mode=="presentation"||mode=="catalog") creator.TemplatePresentationName=key;\n            else creator.TemplateFileName=key;\n            creator.MakeDisplayedPart=true;\n            creator.NewFileName=path;\n            // No interactive post-creation dialogs in run_journal.\n            var post=creator.GetType().GetMethod("AllowTemplatePostPartCreationAction",new System.Type[]{typeof(bool)});\n            if(post!=null) post.Invoke(creator,new object[]{false});\n            Need(!creator.UseBlankTemplate && creator.Units==NXOpen.Part.Units.Millimeters,\n                 "FileNew · CAE 템플릿 mm 단위 또는 빈 템플릿 설정 오류");\n            Stage("CAE FEM FileNew · "+app+" · "+selected);\n            FemPart result=creator.Commit() as FemPart;\n            accepted=true;\n            committed=true;\n            Need(result!=null && SamePath(result.FullPath,path) && result.PartUnits==BasePart.Units.Millimeters,\n                 "Space Systems Thermal 템플릿 FEM 형식, 경로 또는 단위 불일치");\n            TemplateTrace("선택 완료 · "+mode+" · "+app+" · "+key);\n            File.WriteAllText(FileAt("sweep-cae-template.txt"),app+"|Millimeters|"+selected,Encoding.UTF8);\n            return result;\n        }\n        catch (System.Reflection.TargetInvocationException error)\n        {\n            if (error.InnerException!=null) throw error.InnerException;\n            throw;\n        }\n        finally { ReleaseBuilder(creator.Destroy,committed,"CAE FEM FileNew"); }\n    }\n\n    static void Create()\n    {\n        Need(IsSpaceThermal(Val("Solver")) && Norm(Val("Analysis"))=="THERMAL",\n             "Space Systems Thermal · Solver 설정 오류");\n        string path=Val("Output");\n        Need(!String.IsNullOrWhiteSpace(path) && path.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)\n             && !File.Exists(path),"새 FEM 출력 경로를 확인하세요.");\n        Need(!String.Equals(Path.GetFileNameWithoutExtension(path),Path.GetFileNameWithoutExtension(Val("WorkPart")),\n                            StringComparison.OrdinalIgnoreCase),"FEM과 I_PRT가 같은 기본 이름을 사용합니다.");\n        Stage("I_PRT 열기 · "+Val("WorkPart"));\n        Part master = Open(Val("WorkPart"));\n\n        var geometry = new List<Body>();\n        foreach (Body body in master.Bodies.ToArray())\n            if (body.IsSolidBody && !body.IsOccurrence) geometry.Add(body);\n        Need(geometry.Count>0,"I_PRT에 자체 Solid가 없습니다.");\n        Stage("Space Systems Thermal · 전체 Solid "+geometry.Count+"개 · "+path);\n        FemPart fem=ThermalTemplate(path);\n        Stage("FEM 생성 옵션 · "+geometry.Count+" Body");\n        using (FemSynchronizeOptions sync = fem.NewFemSynchronizeOptions())\n        using (FemCreationOptions opt = fem.NewFemCreationOptions())\n        {\n            opt.SetAutoGenIdeal(false);\n            opt.SetCadData(master,"");\n            sync.SetAllSynchronizeFlags(false);\n            opt.SetGeometryOptions(FemCreationOptions.UseBodiesOption.SelectedBodies,geometry.ToArray(),sync);\n            opt.SetSolverOptions(Val("Solver"),Val("Analysis"),BaseFemPart.AxisymAbstractionType.None);\n            opt.SetDescription(new string[0]);\n            Stage("FinalizeCreation");\n            fem.FinalizeCreation(opt);\n        }\n        Need(SamePath(fem.FullPath,path),"FEM 생성 경로 불일치");\n        Stage("FEM 작업 파트 지정");\n        fem.SetFemAsWork();\n        ThermalReadback(fem,false);\n\n        using(PartSaveStatus saved=fem.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.True)){\n            Need(saved==null||(saved.NumberUnsavedParts==0&&saved.NumberUnsavedObjects==0),"FEM 저장 실패");\n        }\n        Need(File.Exists(path)&&new FileInfo(path).Length>0,"FEM 파일 확인 실패");\n    }\n    public static void Main(string[] args){\n        try{\n            foreach(string row in File.ReadAllLines(FileAt("job.ini"),Encoding.UTF8)){\n                int p=row.IndexOf(\'=\');\n                if(p>0)cfg[row.Substring(0,p)]=row.Substring(p+1);\n            }\n            session=Session.GetSession();\n            Create();\n            File.WriteAllText(FileAt("complete.txt"),Val("Nonce"),Encoding.UTF8);\n        }catch(Exception ex){\n            Exception root=ex.GetBaseException();\n            var nx=root as NXException;\n            File.WriteAllText(FileAt("failure.txt"),femStage+" · "+(nx==null?"":"NX "+nx.ErrorCode+" · ")+root.Message,Encoding.UTF8);\n        }\n    }\n}\n'


def _panel_thermal_create(session,slot,ip,report):
    """Panel 0.99.2 native FileNew + FinalizeCreation. Only a private FEM can be written."""
    import subprocess
    runner=_panel_runner()
    if not runner:
        raise _TemplateUnavailable('Panel FEM 생성용 run_journal.exe 경로를 확인할 수 없습니다.')
    path=slot.path
    if (os.path.lexists(path) or _by_path(session,path) or not os.path.basename(path).lower().startswith('nxm_')
            or _native_path(os.path.dirname(path))!=_native_path(os.path.dirname(ip.FullPath))):
        raise RuntimeError('Panel FEM 작업 경로 충돌 · '+path)
    root=os.path.dirname(runner)
    if os.path.basename(root).lower() in ('ugii','nxbin'):
        root=os.path.dirname(root)
    nonce=uuid.uuid4().hex
    cfg=dict(Output=path,WorkPart=ip.FullPath,Nonce=nonce,NxInstallRoot=root,Solver=_SPACE,Analysis='Thermal')
    if any('\n' in v or '\r' in v for v in cfg.values()):
        raise ValueError('FEM 생성 경로 확인')
    report.stage('Panel 0.99.2 C# · Space Systems Thermal mm · I_PRT 열기 및 FEM 생성')
    with tempfile.TemporaryDirectory(prefix='nxm_panel_fem_') as folder:
        def loc(name):return os.path.join(folder,name)
        def read(name):
            try:
                with open(loc(name),'r',encoding='utf-8-sig',errors='replace') as f:return f.read(32000).strip()
            except OSError:return ''
        with open(loc('job.ini'),'w',encoding='utf-8-sig') as fp:
            fp.write(''.join(k+'='+v+'\n' for k,v in cfg.items()))
        script=loc('PanelThermal.cs')
        with open(script,'w',encoding='utf-8-sig') as fp:
            fp.write(_PANEL_THERMAL.replace('__JOB__',folder.replace('"','""')))
        env=dict(os.environ)
        env.pop('NX_IDEALIZE_JOB',None)
        try:
            with open(loc('console.txt'),'wb') as stream:
                result=subprocess.run([runner,script],cwd=folder,env=env,stdin=subprocess.DEVNULL,
                    stdout=stream,stderr=subprocess.STDOUT,timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        finally:
            for name in ('template-search.txt','panel-fem.log','console.txt'):
                detail=read(name)
                if detail:report.row('Panel · '+name,detail)
        if result.returncode or read('complete.txt')!=nonce or read('failure.txt'):
            msg=read('failure.txt') or read('console.txt')[-700:] or 'NX 저널 결과 없음'
            raise _TemplateUnavailable('Panel FEM · '+msg)
        slot.written=_result_version(path)
        if not slot.written or not slot.written[2]:
            raise RuntimeError('Panel FEM 저장 결과 없음')
    report.stage('Panel FEM 재열기 · I_PRT 연결 및 Thermal mm 확인')
    return slot.reopen(session,report,session.Parts.OpenBaseDisplay)


def _items(collection):
    method=_read(collection,'ToArray')
    return list(method() if callable(method) else collection)


def _mate_count(fe):
    return sum(1 for m in _items(fe.MeshControls) if isinstance(m,NXOpen.CAE.MeshMate))


def _mate(fe,bodies):
    if len(bodies)==1:
        return 0
    if not bodies or _mate_count(fe):
        raise RuntimeError('Mesh Mating 대상 또는 기존 연결 확인 필요')
    b=fe.MeshControls.CreateMmcCreateBuilder(None)
    try:
        def enum(name):
            return _enum_group(NXOpen.CAE,'MMCCreateBuilder',name)
        b.Type=enum('Types').AutoCreate
        b.MeshMatingOption=enum('MeshMatingType').GlueCoincident
        b.FaceSearchOption=enum('FaceSearchType').AllPairs
        b.DistTolerance.RightHandSide='0.0001'
        for body in bodies:
            b.AutoSelection.Add(body)
        if b.AutoSelection.Size!=len(bodies):
            raise RuntimeError('Mesh Mating 대상 누락')
        commit=_read(b,'CommitMmcsAndReturnStatus')
        if callable(commit):
            pair=commit()
            mates,ok=pair[::-1] if isinstance(pair[0],bool) else pair
            if not ok:
                raise RuntimeError('Mesh Mating 접촉면 일부 누락')
        else:
            mates=b.CommitMmcs()
        if not mates or any(m is None for m in mates):
            raise RuntimeError('Glue Coincident 결과 없음')
    finally:
        b.Destroy()
    fe.UpdateFemodel()
    if _mate_count(fe)!=len(mates):
        raise RuntimeError('저장 전 MeshMate 개수 불일치')
    return len(mates)


class _SkinError(RuntimeError):
    pass


def _sf_arrays(method,tag,lengths):
    # The Python wrapper can return arrays or require writable buffers.
    try:
        result=method(tag)
    except TypeError:
        buffers=[[float('nan')]*n for n in lengths]
        result=method(tag,*buffers)
        if result is None:
            result=buffers
    if len(lengths)==1 and len(result)==lengths[0]:
        result=[result]
    return result


def _polygon_points(sf,tag,grid,cache):
    try:
        n,edges=sf.FaceAskEdges(tag)
        if n!=len(edges) or not n:
            raise _SkinError('CAE 모서리 누락')
        pts=[]
        for edge in edges:
            if edge not in cache:
                ends=_sf_arrays(sf.EdgeAskEndPoints,edge,(3,3,3,3))
                points=[project(as_xyz(v) if hasattr(v,'X') else tuple(float(x) for x in v),grid.axes) for v in ends[:2]]
                if len(points)!=2 or not all(len(p)==3 and all(math.isfinite(x) for x in p) for p in points):
                    raise _SkinError('모서리 끝점 좌표 오류')
                cache[edge]=points
            pts.extend(cache[edge])
        return pts
    except (StopRequested,MemoryError):
        raise
    except Exception as exc:
        # A world-axis box only preserves planar limits for aligned modules.
        if _storage_error(exc) or not all(max(map(abs,v))>=1.-1.e-14 for v in grid.axes):
            raise
        box=_sf_arrays(sf.FaceAskBoundingBox,tag,(6,))[0]
        if len(box)!=6 or not all(math.isfinite(x) for x in box):
            raise _SkinError('CAE 면 경계 오류')
        return [project(box[:3],grid.axes),project(box[3:],grid.axes)]


def _skin_faces(fem,sf,plan):
    # Stay entirely in the mated polygon topology. A shared interface may
    # have no reversible CAD face, or may belong to both BOX and FOOT.
    grid=plan['grid']
    _,lo,hi=grid.blocks[0]
    selected={}
    plan['face_groups']={}
    cache={}
    seen={}
    feet=set()
    sides=set()
    for body in _items(fem.Bodies):
        count,tags=sf.BodyAskFaces(body.Tag)
        if not count or count!=len(tags):
            raise _SkinError('CAE 면 개수 불일치 · Body '+str(body.Tag))
        for tag in tags:
            if tag not in seen:
                try:
                    seen[tag]=bounds_of(_polygon_points(sf,tag,grid,cache))
                except (StopRequested,MemoryError):
                    raise
                except Exception as exc:
                    raise _SkinError('CAE 좌표 조회 · Body %s · Face %s · %s'%(
                        body.Tag,tag,one_line(exc))) from exc
        a,b=bounds_of(p for tag in tags for p in seen[tag])
        if all(lo[k]-EPS<=a[k] and b[k]<=hi[k]+EPS for k in XYZ):
            cuts=[(k,z) for k in XYZ for z in (lo[k],hi[k])]
            foot=None
        else:
            hits=[i for i,(_,p,q) in enumerate(grid.blocks) if i and
                  all(abs(a[k]-p[k])<=EPS and abs(b[k]-q[k])<=EPS for k in XYZ)]
            if len(hits)!=1:
                raise _SkinError('Split 바디 위치 불일치 · '+str(body.Tag))
            foot=hits[0]
            cuts=[(2,a[2])]
        for tag in tags:
            p,q=seen[tag]
            for k,z in cuts:
                if abs(p[k]-z)>EPS or abs(q[k]-z)>EPS:
                    continue
                if any(q[j]-p[j]<=EPS for j in XYZ if j!=k):
                    raise _SkinError('퇴화된 CAE 면 · '+str(tag))
                if foot is None:
                    sides.add((k,z))
                else:
                    feet.add(foot)
                if tag not in selected:
                    face=_native_tag_object(None,tag)
                    if face is None or face.Tag!=tag:
                        raise _SkinError('CAE 면 조회 실패 · '+str(tag))
                    selected[tag]=face
                    plan['face_groups'][tag]='BOX' if foot is None else 'FOOT'
                break
    if len(sides)!=6 or len(feet)!=len(grid.blocks)-1:
        raise _SkinError('DUMMY 외곽 누락 · 본체 %d/6 · Foot %d/%d'%(
            len(sides),len(feet),len(grid.blocks)-1))
    return list(selected.values())


class _QuadConfigError(RuntimeError):
    pass


def _quad_size(fem,table,size,report):
    def properties():
        return {_key(k):k for k in (table.GetPropertyNameByIndex(i)
                for i in range(table.GetPropertyCount())) if k}
    keys=properties()
    report.row('2D PropertyTable',', '.join(keys.values()))
    kind=_read(table,'GetBasePropertyType')
    for k in ('AUTOMATICELEMENTSIZEBOOL','AUTOMATICSIZEOPTIONBOOL','AUTOMATICSIZINGBOOL',
              'AUTOMATICSIZEBOOL','USEAUTOMATICELEMENTSIZE','AUTOMATICELEMENTSIZEOPTIONBOOL',
              'MESHINDIVIDUALFACESOPTIONBOOL','ALLOWTRIANGLESBOOL','SPLITPOORQUADSBOOL',
              'MOVENODESOFFGEOMETRYBOOL','MIDNODES'):
        if k not in keys:
            continue
        key=keys[k]
        typ=''
        if callable(kind):
            try:
                typ=_key(kind(key))
            except Exception as exc:
                if str(_read(exc,'ErrorCode'))!='3520035':
                    raise
        integer=typ.endswith('INTEGER') or (k=='MIDNODES' and not typ.endswith('BOOLEAN'))
        setter=table.SetIntegerPropertyValue if integer else table.SetBooleanPropertyValue
        setter(key,0 if integer else False)
    # Options may change dependent properties. Never use a result, local
    # cylinder length, variation, curvature limit or scale factor as size.
    keys=properties()
    names=('QUADMESHOVERALLEDGESIZE','OVERALLEDGESIZE','QUADMESHELEMENTSIZE',
           'QUADMESHSIZE','2DMESHOVERALLEDGESIZE','ELEMENTSIZE','MESHSIZE',
           'GLOBALELEMENTSIZE','GLOBALMESHSIZE','ELEMENTEDGELENGTH',
           'SOURCEFACEELEMENTSIZE','SOURCEELEMENTSIZE','SOURCEFACEMESHSIZE',
           'SOURCEMESHSIZE','SOURCEELEMENTEDGELENGTH','SOURCEMESHOVERALLEDGESIZE',
           'SOURCEFACEOVERALLEDGESIZE')
    key=next((keys[k] for k in names if k in keys),None)
    if not key:
        raise _QuadConfigError('2D 메시 크기 속성 없음 · '+str(list(keys.values())))
    mm=fem.UnitCollection.GetBase('Length')
    report.row('QUAD4 크기 설정','%s · %.12g mm'%(key,size))
    for stem in ('BaseScalarWithData','ScalarWithData'):
        put=_read(table,'Set'+stem+'PropertyValue')
        get=_read(table,'Get'+stem+'PropertyValue')
        if not callable(put) or not callable(get):
            continue
        try:
            try:
                put(key,float(size),mm)
            except TypeError:
                put(key,format(size,'.16g'),mm)
            actual,units=get(key)
            break
        except Exception as exc:
            if stem!='BaseScalarWithData' or not (isinstance(exc,TypeError) or str(_read(exc,'ErrorCode'))=='3520035'):
                raise
    else:
        raise _QuadConfigError('NX 단위 포함 크기 설정 API 없음 · '+key)
    if units is None or mm is None or (units!=mm and
            not (_read(mm,'Tag') and _read(mm,'Tag')==_read(units,'Tag')) and
            not (_read(mm,'TypeName') and _read(mm,'TypeName')==_read(units,'TypeName'))):
        raise _QuadConfigError('2D 크기 단위 불일치 · '+key)
    actual=float(actual)
    if not math.isfinite(actual) or not math.isclose(actual,size,rel_tol=1.e-7,abs_tol=1.e-8):
        raise _QuadConfigError('2D 크기 불일치 · %s 요청 %.12g / NX %.12g'%(key,size,actual))
    report.row('QUAD4 크기 재확인','%.12g mm'%actual)


def _quad_settings(fem,b,size,report):
    el=b.ElementType
    el.ElementDimension=_enum_group(NXOpen.CAE,'ElementTypeBuilder','ElementType').QuadShell
    el.ElementOrder=_enum_group(NXOpen.CAE,'ElementTypeBuilder','ElementOrderType').Linear
    allowed=('QUAD4','QUAD','CQUAD4','SHELL4','QD4')
    try:
        names=list(el.GetElementTypeNames() or [])
    except Exception as exc:
        if str(_read(exc,'ErrorCode'))!='3520035' or _key(el.ElementTypeName) not in allowed:
            raise
        names=[el.ElementTypeName]
        report.row('NX 3520035','요소 목록 조회 미지원 · 현재 선형 '+names[0])
    name=next((v for v in names if _key(v) in allowed),None)
    if not name:
        name=el.ElementTypeName
    if not name or (names and name not in names) or 'TRI' in _key(name):
        raise RuntimeError('Thermal 선형 QUAD4 없음 · '+str(names))
    el.ElementTypeName=name
    el.DestinationCollector.AutomaticMode=True
    _quad_size(fem,b.PropertyTable,size,report)


def write_mesh(fem,plan,report):
    _check_space(fem)
    fe=fem.BaseFEModel
    polygon=_read(fem,'PolygonGeometryMgr')
    if polygon is not None:
        high=_enum_group(NXOpen.CAE,'PolygonGeometryManager','PolygonBodyResolutionType').High
        polygon.SetPolygonBodyResolutionOnFemBodies(high)
        polygon.SetPolygonBodyResolutionWithRecreate(high,_items(fem.Bodies))
        fe.UpdateFemodel()
    bodies=_items(fem.Bodies)
    if len(bodies)!=len(plan['bodies']) or any(b.IsSheetBody for b in bodies):
        raise RuntimeError('Split 솔리드와 CAE Body 불일치')
    report.stage('Mesh Mating · Glue Coincident')
    plan['mates']=_mate(fe,bodies)
    report.row('Mesh Mating','%d개'%plan['mates'])
    if plan['size']:
        _trial_mesh(fem,plan,report,plan['size'])
    else:
        _largest_mesh(fem,plan,report)
    report.row('채택한 QUAD4 목표 크기','%.10g mm'%plan['size'])


def _upper_size(grid):
    return max(math.dist(lo,hi) for _,lo,hi in _split_paths(grid))


def _largest_mesh(fem,plan,report):
    session=plan['session']
    fe=fem.BaseFEModel
    def trial(size,keep=False,reused=False):
        plan["attempts"]=plan.get("attempts",0)+1
        mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Module QUAD4')
        accepted=False
        try:
            try:
                _trial_mesh(fem,plan,report,size)
            except (StopRequested,_SkinError,_QuadConfigError,AttributeError,TypeError,MemoryError):
                raise
            except Exception as exc:
                if _storage_error(exc) or _name_collision(exc) or str(_read(exc,'ErrorCode'))=='3520035':
                    raise
                report.row('QUAD4 실패','%.10g mm · %s'%(size,one_line(exc)))
                if not reused and (size<=minimum or keep and size!=upper):
                    raise
                return False
            accepted=keep
            report.row('QUAD4 통과','%.10g mm'%size)
            return True
        finally:
            try:
                if not accepted:
                    session.UndoToMark(mark,None)
                    fe.UpdateFemodel()
                    plan.pop('actual',None)
                    cells=fe.FeelementLabelMap
                    try:
                        if cells.NumElements or _mate_count(fe)!=plan['mates']:
                            raise RuntimeError('QUAD4 시험 후 원복 실패 · 요소 또는 Mesh Mating 확인')
                    finally:
                        cells.Dispose()
            finally:
                session.DeleteUndoMark(mark,None)

    upper=_upper_size(plan['grid'])
    minimum=upper/1024.
    cached=plan.get('last_auto',0)
    if minimum<cached<upper and trial(cached,True,True):
        report.row('자동 크기 재사용','%.10g mm'%cached)
        return
    if trial(upper,True):
        return
    high=upper
    low=high*.5
    while not trial(low):
        high=low
        low*=.5
    for _ in range(12):
        if high-low<=max(.001,low*.0005):
            break
        mid=(high+low)*.5
        if trial(mid):
            low=mid
        else:
            high=mid
    trial(low,True)


class _MixedMesh(RuntimeError):
    pass


def _trial_mesh(fem,plan,report,size):
    plan['size']=size
    fe=fem.BaseFEModel
    report.stage('Mesh Mating 완료 · CAE 좌표로 본체 외곽 및 Foot 밑면 선택')
    try:
        faces=_skin_faces(fem,plan['sf'],plan)
    except (StopRequested,MemoryError,_SkinError):
        raise
    except Exception as exc:
        raise _SkinError('CAE 외곽 조회 · '+one_line(exc)) from exc
    report.row('CAE 외곽면','%d개 · 본체 6방향 및 Foot 밑면'%len(faces))
    # Try one all-skin commit. Only a mixed NX Mesh needs the old split path.
    session=plan.get('session') if plan.get('tabs') and len(plan['grid'].blocks)>1 else None
    if plan.get('split_commit'):
        for zone in ('BOX','FOOT'):
            subset=[f for f in faces if plan['face_groups'][f.Tag]==zone]
            if not subset:
                raise _SkinError('메시 생성 전 '+zone+' 선택 누락')
            _commit_skin(fem,subset,size,report,zone)
    else:
        mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Module ownership') if session else None
        try:
            _commit_skin(fem,faces,size,report,'전체 외곽')
            fe.UpdateFemodel()
            try:
                verify_mesh(fem,plan['sf'],plan,report,False)
                return
            except _MixedMesh:
                if mark is None:
                    raise
                session.UndoToMark(mark,None)
                fe.UpdateFemodel()
                cells=fe.FeelementLabelMap
                try:
                    if cells.NumElements or _mate_count(fe)!=plan['mates']:
                        raise _SkinError('영역 분리 전 메시 원복 실패')
                finally:
                    cells.Dispose()
                plan['split_commit']=True
                report.row('Collector 분리','단일 Mesh에 두 영역 포함 · 4.6.1 방식으로 재생성')
        finally:
            if mark is not None:
                session.DeleteUndoMark(mark,None)
        return _trial_mesh(fem,plan,report,size)
    report.stage('2D QUAD4 · FE 갱신 및 전체 요소 검사')
    fe.UpdateFemodel()
    verify_mesh(fem,plan["sf"],plan,report,False)


def _commit_skin(fem,faces,size,report,zone):
    fe=fem.BaseFEModel
    report.stage('%s · 2D QUAD4 · 면 선택 및 크기 설정 · %.10g mm'%(zone,size))
    b=fe.MeshManager.CreateMesh2dBuilder(None)
    try:
        for face in faces:
            b.SelectionList.Add(face)
        if b.SelectionList.Size!=len(faces):
            raise _SkinError('Thermal 2D 대상 면 누락')
        try:
            _quad_settings(fem,b,size,report)
        except (StopRequested,MemoryError,_QuadConfigError):
            raise
        except Exception as exc:
            raise _QuadConfigError('2D 설정 · '+one_line(exc)) from exc
        report.stage('%s · 2D QUAD4 · Validate 및 CommitMesh · %.10g mm'%(zone,size))
        try:
            valid=b.Validate()
        except Exception as exc:
            if str(_read(exc,'ErrorCode'))!='3520035':
                raise
            report.row('NX 3520035','Validate 미지원 · CommitMesh 후 전체 요소 검사')
            valid=True
        if not valid:
            raise RuntimeError('Thermal 2D 대상 면 또는 Builder 검증 실패')
        meshes=b.CommitMesh()
        if not meshes:
            raise RuntimeError('Thermal 2D 메시 생성 결과 없음')
        for mesh in meshes:
            if mesh is None:
                raise RuntimeError('CommitMesh 결과 일부 누락')
            try:
                valid=getattr(mesh,'IsValid',None)
                if valid is not None and not (valid() if callable(valid) else valid):
                    raise RuntimeError('CommitMesh 유효하지 않은 메시')
            except Exception as exc:
                if str(_read(exc,'ErrorCode'))!='3520035':
                    raise
                report.row('NX 3520035','Mesh.IsValid 미지원 · 전체 요소 검사')
    except BaseException:
        try:
            b.Destroy()
        except Exception as exc:
            report.row('Builder 정리',one_line(exc))
        raise
    else:
        b.Destroy()


def verify_mesh(fem,sf,plan,report,full):
    _check_space(fem)
    fe=fem.BaseFEModel
    if _mate_count(fe)!=plan['mates']:
        raise RuntimeError('Mesh Mating 연결 수 불일치')
    grid=plan['grid']
    plates=_skin(grid)
    areas=[0.]*len(plates)
    regions=[]
    elems=[]
    positions={}
    # Native labels and counts need not match the rectangular estimate.
    cells=fe.FeelementLabelMap
    signature=hashlib.sha256()
    owners={}
    anchors={}
    sides=collections.defaultdict(set)
    handed=dot(cross(grid.axes[0],grid.axes[1]),grid.axes[2])
    try:
        label=0
        quad=_enum_group(NXOpen.CAE,'ElementTypes','Shape').Quad
        for i in range(cells.NumElements):
            if i%1000==0:
                pulse(report,'Thermal QUAD4 면과 연결 확인',i,cells.NumElements,'요소')
            nxt=cells.AskNextElementLabel(label)
            if nxt<=label:
                raise _QuadConfigError('요소 번호 탐색 오류 · '+str(nxt))
            label=nxt
            e=cells.GetElement(label)
            if e is None or getattr(e,'Label',label)!=label:
                raise _QuadConfigError('요소 번호 불일치 · '+str(label))
            ns=e.GetNodes()
            if not ns or any(n is None for n in ns):
                raise RuntimeError('요소 절점 누락 · '+str(label))
            if e.Shape!=quad or len(ns)!=4:
                raise RuntimeError('QUAD4 이외의 요소 · '+str(label))
            pts=[project(as_xyz(n.Coordinates),grid.axes) for n in ns]
            if not all(math.isfinite(x) for p in pts for x in p):
                raise RuntimeError('유효하지 않은 절점 좌표')
            lo,hi=bounds_of(pts)
            match=[j for j,f in enumerate(plates) if all(f.lo[k]-EPS<=lo[k] and hi[k]<=f.hi[k]+EPS for k in XYZ)]
            if len(match)!=1:
                raise RuntimeError('내부 또는 Foot 윗면·옆면 요소 · '+str(label))
            j=match[0]
            f=plates[j]
            corners=[cross(delta(pts[(k+1)%4],p),delta(pts[k-1],p))[f.axis] for k,p in enumerate(pts)]
            if min(corners)<=0<=max(corners):
                raise RuntimeError('뒤틀리거나 퇴화한 요소 · '+str(label))
            areas[j]+=abs(sum(corners))/4.
            regions.append(f.region)
            if plan.get('tabs'):
                mesh=e.Mesh
                if mesh is None or owners.setdefault(mesh.Tag,(f.region,mesh))[0]!=f.region:
                    raise _MixedMesh('본체와 Foot이 동일한 메시를 사용합니다.')
                anchors.setdefault(mesh.Tag,label)
                sides[mesh.Tag].add('TOP' if corners[0]*f.sign*handed>0 else 'BOTTOM')
            q=tuple(n.Label for n in ns)
            elems.append(q)
            signature.update(struct.pack('<5q',label,*min(q[k:]+q[:k] for k in range(4))))
            for node,point in zip(q,pts):
                if node<=0 or (node in positions and math.dist(positions[node],point)>EPS):
                    raise RuntimeError('공유 절점 번호 또는 좌표 불일치 · '+str(node))
                positions[node]=point
    finally:
        cells.Dispose()
    for f,area in zip(plates,areas):
        expected=math.prod(f.hi[k]-f.lo[k] for k in XYZ if k!=f.axis)
        if abs(expected-area)>max(.001,expected*1.e-5) or not area:
            raise RuntimeError('Thermal 면적 불일치 · %s %.6g / %.6g'%(f.region,area,expected))
    joints=_check_shell_edges(elems,regions,report)
    # Every exterior BOX edge must have two owner elements even at a Foot root.
    incidence=collections.Counter(tuple(sorted((u,v))) for r,q in zip(regions,elems)
                                  if r=='BOX' for u,v in zip(q,q[1:]+q[:1]))
    if any(n!=2 for n in incidence.values()):
        raise RuntimeError('본체 6면의 공통 절점 또는 Mesh Mating 연결 누락')
    counts=(len(elems),len(positions),len(joints))
    if full and counts!=plan['actual']:
        raise RuntimeError('재열기 후 요소·절점·접합부 개수 변경')
    for label in sorted(positions):
        signature.update(struct.pack('<q3q',label,*(round(v/EPS) for v in positions[label])))
    if full and signature.digest()!=plan['mesh_hash']:
        raise RuntimeError('재열기 후 절점 좌표 또는 요소 연결 변경')
    plan['mesh_hash']=signature.digest()
    plan['owners']=owners
    plan['property_labels']={anchors[tag]:(z,next(iter(sides[tag])) if len(sides[tag])==1 else 'MIXED')
                             for tag,(z,_) in owners.items()}
    plan['actual']=counts
    if full and plan.get('preview') and len(elems)<=120000:
        try:
            with open(plan['preview'],'xb') as out:
                pack=struct.Struct('<12f').pack
                world={k:grid.world(p) for k,p in positions.items()}
                for a,b,c,d in elems:
                    out.write(pack(*world[a],*world[b],*world[c],*world[d]))
        except (OSError,OverflowError,struct.error) as exc:
            report.row('메시 표시 생략',one_line(exc))
    report.row('Space Systems Thermal','QUAD4 %d · 절점 %d · 공통 모서리 %d'%counts)


# Thermal shell cards. Values on the UI wire are always SI except thickness in mm.
_FIELDS={
 't':'THICKNESS SHELLTHICKNESS ELEMENTTHICKNESS WALLTHICKNESS THICKSHELL MEMBRANETHICKNESS T',
 'alpha':'SOLARABSORPTIVITY SOLARABSORPTANCE SOLARABSORPTION SOLARABSORPTIONCOEFFICIENT ABSORPTIVITY ABSORPTANCE SOLARALPHA SOLARABSORPTANCEFACTOR SOLARABSORPTIVITYCOEFFICIENT SHORTWAVEABSORPTIVITY SHORTWAVEABSORPTANCE SOLARABSORPTIONFACTOR SOLARABSORPTIVITYVALUE',
 'epsilon':'IREMISSIVITY INFRAREDEMISSIVITY EMISSIVITY THERMALEMISSIVITY HEMISPHERICALEMISSIVITY INFRAREDEMITTANCE IREMITTANCE THERMALEMITTANCE LONGWAVEEMISSIVITY INFRAREDEMISSIVITYVALUE HEMISPHERICALEMITTANCE THERMALIREMISSIVITY'}
_SI={'rho':'KilogramPerCubicMeter KilogramPerMeterCubed KilogramPerMeterCube kg/m3',
     'cp':'JoulePerKilogramCelsius JoulePerKilogramKelvin J/(kg*K) J/kg/K J/(kg*C) J/(kg*degC) JoulePerKilogramDegreeCelsius',
     'k':'WattPerMeterCelsius WattPerMeterKelvin W/(m*K) W/m/K W/(m*C) W/(m*degC) WattPerMeterDegreeCelsius'}


def _material_specs(values,has_foot):
    specs={}
    for zone in (('BOX','FOOT') if has_foot else ('BOX',)):
        data=values[zone]
        name=str(data.get('name') or '').strip()
        if not name or len(name)>50 or any(c in name for c in '\r\n\t'):
            raise ValueError(zone+' 재질 이름 확인')
        spec={'name':name}
        for key in itertools.chain(_FIELDS,_SI):
            v=float(data[key])
            if not math.isfinite(v) or (not 0<=v<=1 if key in ('alpha','epsilon') else v<=0):
                raise ValueError(zone+' 입력 범위 오류 · '+key)
            spec[key]=v
        specs[zone]=spec
    if has_foot and specs['BOX']['name'].casefold()==specs['FOOT']['name'].casefold():
        if any(specs['BOX'][f]!=specs['FOOT'][f] for f in _SI):
            for z in specs:
                specs[z]['name']='MOD_'+z+'_'+specs[z]['name']
        else:
            specs['FOOT']['name']=specs['BOX']['name']
    return specs


def _unit_for(fem,field):
    if field=='t':
        return fem.UnitCollection.GetBase('Length')
    if field not in _SI:
        return None
    names=_SI[field].split()
    for name in names:
        try:
            u=fem.UnitCollection.FindObject(name)
            if u is not None:
                return u
        except Exception as exc:
            if _prop_fatal(exc):
                raise
    for u in _items(fem.UnitCollection):
        if any(_canon_material(_prop_get(u,attr,'')) in [_canon_material(n) for n in names] for attr in ('TypeName','Abbreviation')):
            return u
    raise RuntimeError('열물성 SI 단위 없음 · '+names[0])


def _fields(t):
    return [k for k in dict.fromkeys(t.GetPropertyNameByIndex(i) for i in range(t.GetPropertyCount())) if k and k.strip()]


def _thermal_scalar(fem,t,field,value,write,key=None,access=None,builder=False):
    key=key or next((k for k in _fields(t) if _key(k) in _FIELDS.get(field,'').split()),None)
    if not key:
        raise RuntimeError('열물성 항목 없음 · '+field+' · '+str(_fields(t)))
    unit=_unit_for(fem,field)
    kind=_key(access or _nx_kind(t,key))
    if field in ('alpha','epsilon') and _key(_probe(_nx_kind,t,key) or '').endswith('DOUBLE'):
        kind='DOUBLE'
    if field in ('alpha','epsilon') and kind.endswith(('FIELDWRAPPER','FIELDEXPRESSION')) and not kind.endswith('SCALARFIELDWRAPPER'):
        wrap=kind.endswith('FIELDWRAPPER')
        api='FieldWrapper' if wrap else ('ScalarField' if hasattr(t,'GetScalarFieldPropertyValue') else 'BaseScalarField')
        if write:
            constant=fem.FieldManager.CreateFieldExpression(format(value,'.16g'),None)
            entry=fem.FieldManager.CreateFieldWrapper(constant) if wrap else constant
            getattr(t,'Set'+api+'PropertyValue')(key,entry)
        saved=getattr(t,'Get'+api+'PropertyValue')(key)
        result=float((saved.GetField() if wrap else saved).GetFieldExpressionString())
    elif kind.endswith('SCALARFIELDWRAPPER'):
        if write:
            expr=None
            if builder:
                current=_probe(_prop_get(t,'GetScalarFieldWrapperPropertyValue'),key)
                expr=_probe(_prop_get(current,'GetExpression'))
                if expr is not None:
                    edit=_prop_get(fem.Expressions,'EditWithUnits')
                    try:
                        if not callable(edit):
                            raise AttributeError('EditWithUnits')
                        edit(expr,unit,format(value,'.16g'))
                    except (StopRequested,MemoryError):
                        raise
                    except Exception as exc:
                        if _prop_fatal(exc):
                            raise
                        expr=None
            if expr is None:
                expr=fem.Expressions.CreateSystemExpressionWithUnits(format(value,'.16g'),unit)
                t.SetScalarFieldWrapperPropertyValue(key,fem.FieldManager.CreateScalarFieldWrapperWithExpression(expr))
        expr=t.GetScalarFieldWrapperPropertyValue(key).GetExpression()
        actual=expr.Units
        result=expr.GetValueUsingUnits(_enum_group(NXOpen,'Expression','UnitsOption').Expression)
    elif unit is None and kind.endswith(('DOUBLE','REAL')):
        if write:
            t.SetDoublePropertyValue(key,value)
        result=t.GetDoublePropertyValue(key)
    else:
        if write:
            try:
                t.SetBaseScalarWithDataPropertyValue(key,value,unit)
            except TypeError:
                t.SetBaseScalarWithDataPropertyValue(key,format(value,'.16g'),unit)
        result,actual=t.GetBaseScalarWithDataPropertyValue(key)
    if unit is not None:
        if actual is None:
            raise RuntimeError('열물성 단위 누락 · '+key)
        result=fem.UnitCollection.Convert(actual,unit,result)
    if not math.isclose(result,value,rel_tol=1.e-6,abs_tol=1.e-10):
        raise RuntimeError('%s 물성 불일치 · 요청 %g / NX %g'%(key,value,result))
    return result


def _invalid_om(exc):
    msg=_canon_material(str(exc))
    return 'INVALIDOMDATASTRUCTURE' in msg or ('OM데이터구조' in msg and any(k in msg for k in ('잘못','유효하지','올바르지')))


def _prop_fatal(exc):
    return isinstance(exc,(MemoryError,StopRequested)) or _storage_error(exc) or _invalid_om(exc)


def _prop_get(obj,key,default=None):
    try:
        return getattr(obj,key)
    except Exception as exc:
        if _prop_fatal(exc):
            raise
        return default


def _probe(call,*args):
    if not callable(call):
        return None
    try:
        return call(*args)
    except (StopRequested,MemoryError):
        raise
    except Exception as exc:
        if _prop_fatal(exc):
            raise
        return None


def _unit_info(u):
    return {a:str(_prop_get(u,a,'') or '') for a in ('Measure','TypeName','Abbreviation')}


def _nx_kind(t,key,base=True):
    method=t.GetBasePropertyType if base else t.GetPropertyType
    value=method(key)
    owner='BasePropertyTable' if base else 'PropertyTable'
    group=_probe(_enum_group,NXOpen if base else _prop_get(NXOpen,'CAE'),owner,
                 'BasePropertyType' if base else 'PropertyType')
    
    for enum in (group,type(value)):
        if enum is None or enum in (str,int,float,bool):
            continue
        for member in ('Boolean','Integer','Double','Scalar','ScalarWithData','ScalarWithUnits',
                       'ScalarFieldWrapper','FieldWrapper','ScalarFieldTableWrapper','ScalarTable',
                       'PhysicalMaterial','NamedPropertyTable','NamedPropertyTableArray','Reference',
                       'ComplexScalarFieldWrapper','DoubleArray','IntegerArray','String','StringArray','ReferenceArray',
                       'Real','FieldExpression','ExtMenu','Material','Unknown'):
            v=_prop_get(enum,member)
            if v is not None and (v==value or _prop_get(v,'value',v)==_prop_get(value,'value',value)):
                return member
    name=_prop_get(value,'name') or _prop_get(value,'Name')
    if name and not callable(name):
        return str(name)
    return re.sub(r'[\s:=(]+\s*-?\d+[\s)>]*$','',str(value).strip())


def _inspect_field(t,name):
    kind=_probe(_nx_kind,t,name) or 'Unknown'
    if _key(kind).endswith('UNKNOWN'):
        kind=_probe(_nx_kind,t,name,False) or kind
    desc=_probe(_prop_get(t,'GetPropertyDescriptorName'),name)
    row=dict(name=name,descriptor=str(desc or ''),kind=kind,unit=_unit_info(None))
    code=_key(kind)
    if code.endswith(('BOOLEAN','INTEGER')):
        role='Boolean' if code.endswith('BOOLEAN') else 'Integer'
        row['current']=_probe(_prop_get(t,'Get'+role+'PropertyValue'),name)
        return row
    if any(x in code for x in ('ARRAY','COMPLEX','VECTOR','MATRIX','SCALARTABLE','FIELDTABLE','STRING','COORDINATESYSTEM')):
        return row
    unit=None
    if code.endswith('FIELDWRAPPER'):
        wrapper=_probe(_prop_get(t,'GetScalarFieldWrapperPropertyValue'),name)
        if wrapper is not None and _probe(_prop_get(wrapper,'GetExpression')) is not None:
            unit=_prop_get(_probe(_prop_get(wrapper,'GetExpression')),'Units')
            row['access']='ScalarFieldWrapper'
    if unit is None:
        pair=_probe(_prop_get(t,'GetBaseScalarWithDataPropertyValue'),name)
        if isinstance(pair,(tuple,list)) and len(pair)==2:
            unit=pair[1]
            row.setdefault('access','ScalarWithData')
        elif not _field_role(row):
            wrapper=_probe(_prop_get(t,'GetScalarFieldWrapperPropertyValue'),name)
            if wrapper is not None and _probe(_prop_get(wrapper,'GetExpression')) is not None:
                row['access']='ScalarFieldWrapper'
                unit=_prop_get(_probe(_prop_get(wrapper,'GetExpression')),'Units')
            else:
                for role in ('Boolean','Integer'):
                    v=_probe(_prop_get(t,'Get'+role+'PropertyValue'),name)
                    if type(v) is (bool if role=='Boolean' else int):
                        row.update(access=role,current=v)
                        break
    row['unit']=_unit_info(unit)
    return row


def _material_dump(fem,t,report,zone,phase):
    rows=[_inspect_field(t,name) for name in dict.fromkeys(_fields(t)) if name and name.strip()]
    data=dict(zone=zone,phase=phase,neutral=str(_prop_get(t,'DescriptorNeutralName','')),
              specific=str(_prop_get(t,'DescriptorSpecificName','')),fields=rows,
              units={f:_unit_info(_probe(_unit_for,fem,f)) for f in _SI})
    
    if not getattr(report,'thermal_dump',None):
        folder=os.path.dirname(report.saved_ip) if report.saved_ip else report.reference_dir
        run=tempfile.mkdtemp(prefix='thermal-',dir=folder)
        report.thermal_dump=os.path.join(run,'thermal-fields.txt')
        report.row('열물성 덤프',report.thermal_dump)
    data['snapshot']=uuid.uuid4().hex
    payload=(json.dumps(data,ensure_ascii=False)+'\n').encode('utf-8')
    with open(report.thermal_dump,'ab+') as stream:
        stream.seek(0,2)
        offset=stream.tell()
        stream.write(payload)
        stream.flush()
        stream.seek(offset)
        saved=stream.readline()
    if saved!=payload:
        raise RuntimeError('열물성 덤프 기록 불일치')
    dump=json.loads(saved.decode('utf-8'))
    _match_log(dump,report)
    return dump


def _field_role(row):
    kind=_key(row.get('access',row['kind']))
    if kind.endswith('BOOLEAN'):
        return 'Boolean'
    if kind.endswith('INTEGER'):
        return 'Integer'
    if 'COMPLEX' not in kind and kind.endswith(('SCALAR','SCALARWITHDATA','SCALARWITHUNITS','SCALARFIELDWRAPPER','DOUBLE')):
        return 'scalar'
    return ''


def _canon_material(value):
    import unicodedata
    return ''.join(x for x in unicodedata.normalize('NFKC',str(value)).upper() if x.isalnum())


def _quantity_words(value):
    
    n=_canon_material(value)
    if any(x in n for x in ('ELECTR','RESISTIV','REFERENCE','DERIVATIVE','FACTOR','LIMIT',
            'GRADIENT','EXPANSION','VOLUMETRIC','RELATIVE','SURFACE','AREA','ENERGY','전기','표면')):
        return set()
    roles=set()
    if ('DENSITY' in n or '밀도' in n or n in ('RHO','Ρ','KGM3','GCM3','KGMM3') or
            'KILOGRAMPERCUBICMETER' in n):
        roles.add('rho')
    if ('SPECIFICHEAT' in n or 'HEATCAPACITY' in n or '비열' in n or
            n in ('CP','SPHEAT','JKGK','JKGC','JKGDEGC','KJKGK') or ('JOULEPERKILOGRAM' in n and any(x in n for x in ('KELVIN','CELSIUS','DEGREE')))):
        roles.add('cp')
    if ('CONDUCTIVITY' in n or 'THERMALCONDUCT' in n or '열전도' in n or
            n in ('K','WMK','WMC','WMDEGC','WMMK') or ('WATTPERMETER' in n and any(x in n for x in ('KELVIN','CELSIUS','DEGREE')))):
        roles.add('k')
    return roles



def _auxiliary_material(n):
    return any(x in n for x in (
        'MINIMUM','MAXIMUM','LOWERBOUND','UPPERBOUND','LIMIT','REFERENCE','FACTOR',
        'SCALING','SCALE','OFFSET','MULTIPLIER','RATIO','TOLERANCE','DERIVATIVE',
        'GRADIENT','TEMPERATUREDEPEND','ELECTRIC','LATENT','ENTHALPY','PHASECHANGE',
        'RESISTIVITY','EXPANSION','VOLUMETRIC','잠열','보정계수','SURFACEDENSITY',
        'AREALDENSITY','AREADENSITY','RELATIVEDENSITY','NUMBERDENSITY','ENERGYDENSITY',
        'INSULATIONTHICKNESS','COATINGTHICKNESS','PAINTTHICKNESS','ADHESIVETHICKNESS',
        'FILMTHICKNESS','전기','기준온도','온도의존'))


def _axis_material(n):
    if any(x in n for x in ('ANISOTROP','ORTHOTROP')):
        return True
    n=n.replace('CONDUCTIVITY','').replace('THERMAL','').replace('열전도율','').replace('열전도도','').replace('열전도','')
    if n.endswith(('12','21','13','31','23','32','XY','YZ','ZX','XZ','YX','ZY')):
        return True
    return bool(re.search(r'(?:[XYZ](?:DIRECTION|AXIS)?|[123]{1,2})$',n) or
                re.match(r'^[XYZ]',n))


def _name_roles(text):
    n=_canon_material(text)
    if not n or _auxiliary_material(n):
        return set()
    result=_quantity_words(n)
    if n in ('SOLARABS','SOLARALPHA','ALPHASOLAR','SOLARΑ','ΑSOLAR'):
        result.add('alpha')
    if n in ('IREMISS','IREPSILON','EPSILONIR','IRΕ','ΕIR'):
        result.add('epsilon')
    if 'k' in result and _axis_material(n):
        result.remove('k')
    if 'THICKNESS' in n or '두께' in n or n=='T':
        result.add('t')
    if ('ABSORPT' in n or 'SOLARABSORB' in n or '흡수율' in n or n=='SOLARALPHA') and not any(
            x in n for x in ('INFRARED','LONGWAVE','VISIBLE','IRABSORPT','적외선')):
        result.add('alpha')
    if ('EMISSIV' in n or 'EMITTANCE' in n or '방사율' in n) and not any(
            x in n for x in ('SOLAR','VISIBLE','SHORTWAVE','태양')):
        result.add('epsilon')
    return result


def _specificity(text,role):
    n=_canon_material(text)
    if role not in _name_roles(n):
        return 0
    if any(x in n for x in ('ALTERNATE','ALTERNATIVE','SECONDARY','AUXILIARY','OPTIONAL',
            'DEFAULT','ESTIMATE','AVERAGE','EFFECTIVE','INITIAL','BACKUP','OTHER','DEPRECATED','DUMMY','TESTONLY')):
        return 1
    if role=='rho':
        if n in ('MASSDENSITY','질량밀도'):
            return 6
        if n in ('DENSITY','RHO','밀도'):
            return 5
    elif role=='cp':
        if n in ('SPECIFICHEAT','SPECIFICHEATCAPACITY','비열'):
            return 6
        if n in ('CP','HEATCAPACITY'):
            return 5
    elif role=='k':
        tail=n.replace('THERMAL','').replace('CONDUCTIVITY','').replace('열전도율','').replace('열전도도','').replace('열전도','')
        if len(tail)<=2 and 'THERMAL' in n:
            return 6
        if len(tail)<=3:
            return 5
    elif role=='t':
        if any(x in n for x in ('SHELL','ELEMENT','MEMBRANE','표피')):
            return 6
        if n in ('THICKNESS','두께'):
            return 5
    elif role=='alpha' and any(x in n for x in ('SOLAR','SHORTWAVE','태양')):
        return 6
    elif role=='epsilon' and any(x in n for x in ('INFRARED','IREMISS','LONGWAVE','적외선')):
        return 6
    return 3


def _quantity_candidates(row,units):
    labels=[row['name'],row['descriptor']]
    if any(_auxiliary_material(_canon_material(label)) for label in labels):
        return []
    by_name=set().union(*(_name_roles(label) for label in labels))
    
    by_unit=set()
    for attr in ('Measure','TypeName','Abbreviation'):
        value=_canon_material(row['unit'][attr])
        if not value:
            continue
        hits={f for f,u in units.items() if _canon_material(u[attr])==value}
        if len(hits)==1:
            by_unit.update(hits)
        if value not in ('K','CP','RHO','Ρ'):
            by_unit.update(_quantity_words(value))
    by_name.intersection_update(units)
    by_unit.intersection_update(units)
    if any('k' in _quantity_words(label) and _axis_material(_canon_material(label)) for label in labels):
        return []
    if len(by_unit)>1 or (by_unit and by_name and by_unit!=by_name):
        return []
    return sorted(by_unit or by_name)


def _rank_row(row,role,units):
    primary=_specificity(row['name'],role)
    desc=_specificity(row['descriptor'],role)
    if _canon_material(row['name'])==_canon_material(row['descriptor']):
        desc=0
    rank=max(primary,desc)
    physical=role in _quantity_candidates(dict(row,name='',descriptor=''),units)
    return rank*100+15*bool(primary==rank and rank)+10*bool(desc>=3 and primary>=3)+8*physical+2*(
        _key(row.get('access',row['kind'])).endswith('SCALARFIELDWRAPPER'))


def _resolve_dump(dump,report=None):
    fields={f:[] for f in _SI}
    for row in dump['fields']:
        role=_field_role(row)
        if role and role!='scalar':
            continue
        code=_key(row['kind'])
        if any(s in code for s in ('ARRAY','STRING','MATRIX','COMPLEX','VECTOR','TABLE','MATERIAL','COORDINATE')):
            continue
        hits=_quantity_candidates(row,dump['units'])
        if len(hits)!=1:
            continue
        f=hits[0]
        name=_canon_material(row['name']+' '+row['descriptor'])
        if any(x in name for x in ('SWITCH','ONOFF','ENABLE','DISABLE','CONTROL','활성','스위치')):
            continue
        fields[f].append((_rank_row(row,f,dump['units']),row))
    result={f:[r for score,r in items if score==max(s for s,_ in items)]
            for f,items in fields.items()}
    if report is not None:
        with open(os.path.join(os.path.dirname(report.thermal_dump),'thermal-choice.tsv'),'a',encoding='utf-8-sig') as fp:
            for f,items in fields.items():
                for score,r in items:
                    decision=('selected' if len(result[f])==1 else 'tie') if r in result[f] else 'skipped'
                    
                    fp.write('\t'.join((dump['zone'],dump['phase'],f,decision,str(score),
                                       json.dumps(r['name'],ensure_ascii=False)))+'\n')
    return result


def _shell_key(t,role,report=None,face='TOP'):
    if t is None:
        return None
    rows=[]
    for key in dict.fromkeys(_fields(t)):
        row=_inspect_field(t,key)
        cae=_key(_probe(_nx_kind,t,key,False) or '')
        if any(cae.endswith(v) for v in ('NAMEDPROPERTYTABLE','ARRAY','MATERIAL','REFERENCE','EXTMENU','BOOLEAN','INTEGER','STRING')):
            continue
        labels=(row['name'],row['descriptor'])
        side=_surface_side(' '.join(labels)) if role!='t' else ''
        if side and side!=face:
            continue
        if any(_auxiliary_material(_canon_material(label)) for label in labels):
            continue
        if _field_role(row) in ('Boolean','Integer') or any(x in _key(row['kind']) for x in ('ARRAY','TABLE','COMPLEX','MATERIAL','STRING','REFERENCE','VECTOR','MATRIX')):
            continue
        if any(role in _name_roles(label) for label in labels):
            rows.append((_rank_row(row,role,{})+1000*bool(side),key))
    if not rows:
        return None
    maximum=max(score for score,k in rows)
    keys=[k for score,k in rows if score==maximum]
    if len(keys)>1:
        if report is not None:
            report.row('셸 물성 후보 동점',str((role,keys)))
        if role=='t':
            raise RuntimeError('셸 두께 후보 동점 · '+str(keys))
        return None
    return keys[0]


def _thermal_control(row,dump):
    kind=_field_role(row)
    if kind not in ('Boolean','Integer') or row.get('current') not in (0,1):
        return None
    text=_canon_material(row['name']+' '+row['descriptor'])
    if any(s in text for s in ('DEPEND','TEMPERATURE','TABLE','CURVE','FUNCTION','INHERIT',
               'ANISOTROP','ORTHOTROP','NONLINEAR','RADIATION','EXPANSION','INTERPOLAT','VARIABLE',
               'ELECTRIC','온도','이방성','비선형','의존')):
        return None
    if not (_quantity_candidates(row,dump['units']) or
            any(x in text for x in ('THERMALDATA','THERMALPROPERT','ENABLETHERMAL','THERMALENABLE',
                                    'THERMALCONTROL','HEATTRANSFER','열물성','열전달'))):
        return None
    off=any(x in text for x in ('DISABLE','INACTIVE','NOTDEFINED','비활성','사용안함'))
    binary=off or text.startswith('USE') or any(x in text for x in
        ('ENABLE','ACTIVATE','SWITCH','DEFINED','INCLUDE','ONOFF','ACTIVE','활성','스위치','사용'))
    if not binary and not (kind=='Boolean' and any(x in text for x in
            ('CONTROL','PROPERTY','PROPERTIES','OVERRIDE','APPLY','적용'))):
        return None
    return not off if kind=='Boolean' else int(not off)


def _match_log(dump,report):
    path=os.path.join(os.path.dirname(report.thermal_dump),'thermal-match.tsv')
    with open(path,'a',encoding='utf-8-sig') as fp:
        if not fp.tell():
            fp.write('zone\tphase\tkind\tfield\tdescriptor\tunit\tcandidate\tcontrol\n')
        for r in dump['fields']:
            values=[dump['zone'],dump['phase'],r['kind'],r['name'],r['descriptor'],
                    ' '.join(r['unit'].values()),','.join(_quantity_candidates(r,dump['units'])),
                    _thermal_control(r,dump)]
            fp.write('\t'.join(str(v).replace('\t',' ').replace('\n',' ') for v in values)+'\n')


def _material_values(fem,t,spec,report,zone,write):
    phase='builder' if write else 'readback'
    dump=_material_dump(fem,t,report,zone,phase)
    if not hasattr(report,'field_choices'):
        report.field_choices={}
    cache=report.field_choices
    candidates=_resolve_dump(dump,report)
    if write:
        switches={}
        seen=set()
        while True:
            change=None
            for row in dump['fields']:
                key=row['name']
                if key in seen:
                    continue
                value=_thermal_control(row,dump)
                if value is None:
                    continue
                seen.add(key)
                kind=_field_role(row)
                switches[key]=(kind,value)
                if row['current']!=value:
                    change=(key,kind,value)
                    break
            if change is None:
                break
            key,kind,value=change
            getattr(t,'Set'+kind+'PropertyValue')(key,value)
            if getattr(t,'Get'+kind+'PropertyValue')(key)!=value:
                raise RuntimeError(zone+' 제어 스위치 불일치 · '+key)
            report.row(zone+' 제어 적용',str(change))
            dump=_material_dump(fem,t,report,zone,'enabled')
            candidates=_resolve_dump(dump,report)
        cache[('applied',zone)]=switches
    indexed={r['name']:r for r in dump['fields']}
    for key,(kind,value) in cache.get(('applied',zone),{}).items():
        if key not in indexed or indexed[key].get('current')!=value:
            raise RuntimeError(zone+' 제어 스위치 불일치 · '+key)
    mapping={}
    issues=[]
    labels={'rho':'밀도','cp':'비열','k':'열전도도'}
    for f,rows in candidates.items():
        if not write and ('bound',zone) in cache:
            key=cache[('bound',zone)][f]
            if key in indexed and _field_role(indexed[key])=='scalar':
                hits=_quantity_candidates(indexed[key],dump['units'])
                if hits==[f]:
                    rows=[indexed[key]]
        if len(rows)==1:
            mapping[f]=rows[0]['name']
        else:
            issues.append(labels[f]+(' 후보 중복 '+str([r['name'] for r in rows]) if rows else ' 미식별'))
    if issues:
        counts=collections.Counter(r['kind'] for r in dump['fields'])
        if not dump['fields']:
            issues.append('ItemPropertyTable 항목 0개')
        hints=[r['name'] for r in dump['fields'] if _field_role(r)=='scalar' and
               re.search('DENS|HEAT|THERM|COND|밀도|비열|열전도',r['name'],re.I)]
        raise RuntimeError(zone+' · '+', '.join(issues)+' · NX 필드 '+str(hints[:8])+' · NX 형식 '+str(dict(counts))+' · '+report.thermal_dump)
    if len(set(mapping.values()))!=len(_SI):
        raise RuntimeError(zone+' 열물성 중복 연결 · '+report.thermal_dump)
    report.row(zone+' '+phase,str(mapping))
    unavailable=[labels[f] for f in mapping if _probe(_unit_for,fem,f) is None]
    if unavailable:
        raise RuntimeError(zone+' 필드 식별 완료 · SI 단위 조회 실패 · '+', '.join(unavailable)+' · '+report.thermal_dump)
    measured={}
    for field,key in mapping.items():
        row=indexed[key]
        measured[field]=_thermal_scalar(fem,t,field,spec[field],write,key,row.get('access',row['kind']),builder=write)
    if write:
        cache[('bound',zone)]=mapping
    return measured


def _new_material(fem,spec,report,zone):
    factory=fem.MaterialManager.PhysicalMaterials
    b=factory.CreatePhysicalMaterialBuilder(_enum_group(NXOpen,'PhysicalMaterial','Type').Isotropic)
    try:
        t=b.ItemPropertyTable
        b.ItemName=spec['name']
        _material_values(fem,t,spec,report,zone,True)
        material=b.Commit()
        if material is None:
            raise RuntimeError(zone+' 재질 Commit 실패')
        return material
    finally:
        b.Destroy()


def _link_material(fem,t,k,material):
    if hasattr(t,'SetPhysicalMaterialPropertyValue') and hasattr(fem,'NewMaterialOptions') and _key(_probe(_nx_kind,t,k,False) or '').endswith('PHYSICALMATERIAL'):
        try:
            opt=fem.NewMaterialOptions()
            try:
                opt.MaterialInherited=False
                opt.Material=material
                t.SetPhysicalMaterialPropertyValue(k,opt)
                return
            finally:
                opt.Dispose()
        except (MemoryError,StopRequested):
            raise
        except Exception as exc:
            if _prop_fatal(exc):
                raise
    t.SetMaterialPropertyValue(k,False,material)


def _linked_material(t,k):
    if hasattr(t,'GetPhysicalMaterialPropertyValue') and _key(_probe(_nx_kind,t,k,False) or '').endswith('PHYSICALMATERIAL'):
        try:
            opt=t.GetPhysicalMaterialPropertyValue(k)
            if opt is not None:
                try:
                    return opt.MaterialInherited,opt.Material
                finally:
                    opt.Dispose()
        except (MemoryError,StopRequested):
            raise
        except Exception as exc:
            if _prop_fatal(exc):
                raise
    return t.GetMaterialPropertyValue(k)


def _material_key(t,k):
    kinds=[_key(_probe(_nx_kind,t,k,base) or '') for base in (True,False)]
    return any(kind.endswith(('PHYSICALMATERIAL','PROPERTYTYPEMATERIAL')) or kind=='MATERIAL' for kind in kinds)


def _primary_material_key(t):
    choices=[]
    for k in dict.fromkeys(_fields(t)):
        if not _material_key(t,k):
            continue
        desc=_probe(_prop_get(t,'GetPropertyDescriptorName'),k) or ''
        label=_canon_material(k+' '+desc)
        if any(x in label for x in ('COATING','ADHESIVE','PAINT','INSULATION','FIBER','MATRIX','FILLER')):
            continue
        rank=max(6 if n in ('MATERIAL','PHYSICALMATERIAL','재료') else 4 if 'MATERIAL' in n else 0
                 for n in map(_canon_material,(k,desc)))
        choices.append((rank,k))
    if not choices:
        return None
    maximum=max(v for v,k in choices)
    names=[k for v,k in choices if v==maximum]
    if len(names)!=1:
        raise RuntimeError('재질 연결 후보 동점 · '+str(names))
    return names[0]


def _card_choices(table,optical=False,face='TOP'):
    if table is None:
        return []
    keys=('THERMOOPTIC','OPTIC','RADIATIVEPROPERT','RADIATIONPROPERT','RADIATIVESURFACE','SURFACECOATING') if optical else (
        'SHELLPROPERT','THINSHELL','THERMAL2D','PHYSICALPROPERT','SECTIONPROPERT','PHYSICAL')
    def rank(label):
        return max([len(keys)-i for i,token in enumerate(keys) if token in label]+[0])
    choices=[]
    for k in _fields(table):
        if not _key(_probe(_nx_kind,table,k,False) or '').endswith('NAMEDPROPERTYTABLE'):
            continue
        desc=_probe(_prop_get(table,'GetPropertyDescriptorName'),k) or ''
        name,d=_key(k),_key(desc)
        labels=name+' '+d
        if optical and _surface_side(k+' '+desc) not in ('',face):
            continue
        if not optical and any(x in labels for x in ('SOLIDPROPERT','OPTIC','COATING','INSULATION','RADIATION','RADIATIVE')):
            continue
        nr,dr=rank(name),rank(d)
        if not (nr or dr):
            continue
        old=_probe(_prop_get(table,'GetNamedPropertyTablePropertyValue'),k)
        
        child=_prop_get(old,'PropertyTable')
        found=set()
        if child is not None:
            for field in _probe(_fields,child) or []:
                desc2=str(_probe(_prop_get(child,'GetPropertyDescriptorName'),field) or '')
                found.update(_name_roles(field)|_name_roles(desc2))
                if not optical and _material_key(child,field):
                    found.add('mat')
        fit=len(found.intersection(('alpha','epsilon') if optical else ('mat','t')))
        primary=not any(x in name for x in ('ALTERNATE','ALTERNATIVE','SECONDARY','OPTIONAL','AUXILIARY','BACKUP','DEPRECATED','INACTIVE'))
        choices.append(((primary,bool(optical and _surface_side(k+' '+desc)),fit,old is not None,nr,dr),k,desc))
    return sorted(choices,key=lambda c:(tuple(-int(v) for v in c[0]),_key(c[1]),c[1]))

def _card_slot(table,optical=False,report=None):
    choices=_card_choices(table,optical)
    if not choices:
        return None
    if report is not None and len(choices)>1:
        report.row('광학 카드 선택' if optical else '셸 카드 선택',
                   str((choices[0][1],[(k,desc,r) for r,k,desc in choices])))
    return choices[0][1]


def _surface_side(label):
    n=_canon_material(label).replace('OPTIC','')
    if n.startswith('BACK') or any(v in n for v in ('BOTTOM','BACKSIDE','BACKFACE','NEGATIVENORMAL','NEGATIVEFACE','INNERFACE','INNERSIDE','뒷면','하면','안쪽')):
        return 'BOTTOM'
    if any(v in n for v in ('TOP','FRONTFACE','FRONTSIDE','POSITIVENORMAL','POSITIVEFACE','OUTERSIDE','OUTERFACE','상면','앞면','외면')):
        return 'TOP'
    return ''


def _optical_name(n):
    return any(x in n for x in ('OPTIC','RADIATIVE','RADIATIONPROPERT','SOLARABSOR','IREMISS','INFRAREDEMISS','광학','복사물성'))


def _radiation_key(s):
    return re.sub('^(?:THERMOOPTICALPROPERTIES|THERMOOPTICALPROPERTY|THERMALOPTICALPROPERTIES|THERMOOPTICAL|OPTICALPROPERTIES|2DSHELL|SHELL)','',_canon_material(s))


def _control_menu(t,k,kind,rad,face,write,report=None,zone=None,trial=False):
    choices=list(_probe(_prop_get(t,'GetStringArrayPropertyValueChoices'),k) or ())
    api=next((a for a in ('StringArray','ExtMenu','Integer','String') if kind.endswith(a.upper())),None)
    if api is None and kind.endswith('UNKNOWN'):
        api='ExtMenu'
    if api is None:
        return None
    get=_prop_get(t,'Get'+api+'PropertyValue')
    before=_probe(get,k)
    if before is None:
        return False
    def eligible(x):
        n=_canon_material(x)
        if not rad:
            return ('ADVANCED' in n and 'NON' not in n and 'WAVELENGTH' not in n) or n in ('GRAY','GREY','고급','회색')
        return n in (face,face+'ONLY',face+'SIDE',face+'SIDEONLY',face+'FACE',face+'FACEONLY',face+'SURFACE',
                     'FRONT' if face=='TOP' else 'BACK','상면' if face=='TOP' else '하면','상면만' if face=='TOP' else '하면만')
    if not rad and any(('ADVANCED' in _canon_material(x) or '고급' in str(x)) and eligible(x) for x in choices):
        def eligible(x):
            n=_canon_material(x)
            return ('ADVANCED' in n or '고급' in n) and not any(q in n for q in ('NON','WAVELENGTH'))
    indices=[i for i,x in enumerate(choices) if eligible(x)]
    if api=='Integer' and rad and not choices:
        def exposed():
            return {_surface_side(j) for j in _fields(t) if _surface_side(j) and
                    _probe(_prop_get(t,'GetPropertyDescriptorName'),j) and _link_kind(t,j)}
        if face=='TOP' and 'RADIATIONTYPE' in (_radiation_key(k),_radiation_key(_probe(_prop_get(t,'GetPropertyDescriptorName'),k) or '')):
            if write and before!=1:
                t.SetIntegerPropertyValue(k,1)
            return get(k)==1 and exposed()!={'BOTTOM'}
        initial=exposed()
        if initial=={face}:
            return True
        if not write:
            return False
        # Probe populated menus on the temporary FEM only. Reproduce a unique
        # observation on the same region, orientation, descriptor and initial state.
        records=vars(report).setdefault('radiation_modes',{}) if report is not None else {}
        key=(zone,face,_prop_get(t,'DescriptorNeutralName',''),k,before,tuple(sorted(initial)))
        if not trial and (initial or any(_shell_key(t,x,None,face) for x in ('alpha','epsilon'))):
            found=records.get(key,set())
            if len(found)!=1:
                return False
            chosen=next(iter(found))
            t.SetIntegerPropertyValue(k,chosen)
            if get(k)!=chosen or exposed()!={face}:
                raise RuntimeError('복사면 재현 실패 · '+k)
            return True
        for i in range(5):
            if i==before:
                continue
            try:
                t.SetIntegerPropertyValue(k,i)
                if get(k)==i and exposed()=={face}:
                    indices.append(i)
            except Exception as exc:
                if _prop_fatal(exc):
                    raise
            if get(k)!=before:
                t.SetIntegerPropertyValue(k,before)
            if get(k)!=before or exposed()!=initial:
                raise RuntimeError('복사면 설정 복구 실패 · '+k)
        if len(indices)!=1:
            return False
        if trial:
            records.setdefault(key,set()).add(indices[0])
        t.SetIntegerPropertyValue(k,indices[0])
        if get(k)!=indices[0] or exposed()!={face}:
            raise RuntimeError('복사면 확인 실패 · '+k)
        return True
    def current(v):
        if api=='Integer':
            return 0<=v<len(choices) and eligible(choices[v])
        if api=='StringArray':
            return len(v)==1 and eligible(v[0])
        return eligible(v)
    if current(before):
        return True
    if not choices and rad and api!='Integer' and write:
        # Some NX releases expose the current menu text but no option list.
        parts=list(before) if api=='StringArray' else [before]
        tokens=[]
        if len(parts)==2 and {_canon_material(v) for v in parts} in ({'TOP','BOTTOM'},{'상면','하면'}):
            tokens=[v for v in parts if eligible(v)]
        elif len(parts)==1 and _canon_material(parts[0]) in (
                'TOPANDBOTTOM','TOPBOTTOM','BOTTOMANDTOP','BOTTOMTOP','상면및하면','하면및상면','상면하면','하면상면'):
            tokens=re.findall('Top|상면' if face=='TOP' else 'Bottom|하면',parts[0],re.I)
        if len(tokens)==1:
            getattr(t,'Set'+api+'PropertyValue')(k,tokens if api=='StringArray' else tokens[0])
            if not current(get(k)):
                raise RuntimeError('셸 복사면 선택 확인 실패 · '+k)
            return True
    if len(indices)!=1:
        return False
    i=indices[0]
    if write:
        value=i if api=='Integer' else ([choices[i]] if api=='StringArray' else choices[i])
        getattr(t,'Set'+api+'PropertyValue')(k,value)
    if not current(get(k)):
        raise RuntimeError('셸 복사 설정 확인 실패 · '+k)
    return True


def _link_kind(t,k):
    kind=_key(_probe(_nx_kind,t,k,False) or '')
    if not kind or kind.endswith('UNKNOWN'):
        kind=_key(_probe(_nx_kind,t,k,True) or '')
    return next((s for s in ('NamedPropertyTableArray','ReferenceArray','NamedPropertyTable','Reference')
                 if kind.endswith(s.upper())),None)


def _selector(table):
    candidates=[]
    for key in _fields(table):
        if _link_kind(table,key):
            continue
        desc=_probe(_prop_get(table,'GetPropertyDescriptorName'),key) or ''
        if 'RADIATIONTYPE' not in (_radiation_key(key),_radiation_key(desc)):
            continue
        kinds=[_key(_probe(_nx_kind,table,key,b) or 'UNKNOWN') for b in (False,True)]
        if any(k.endswith(('INTEGER','ENUM')) for k in kinds) or all(k.endswith('UNKNOWN') for k in kinds):
            candidates.append((int(_radiation_key(key)=='RADIATIONTYPE'),key))
    if candidates:
        best=max(rank for rank,k in candidates)
        matches=[k for rank,k in candidates if rank==best]
        if len(matches)>1:
            raise RuntimeError('Radiation Type 후보 중복 · '+str(matches))
        return matches[0]


def _ensure_top(table,key,write,zone):
    before=table.GetIntegerPropertyValue(key)
    if write and before!=1:
        table.SetIntegerPropertyValue(key,1)
    value=table.GetIntegerPropertyValue(key)
    if value!=1:
        raise RuntimeError('%s · %s · Radiation Type 불일치 · 요청 1 / NX %s'%(zone,key,value))


def _verify_semantic_links(plan,state,report):
    # Values, units, material names and optical scalars were just re-read from NX.
    # Compare ownership and effective bindings independently of builder lifetime.
    prior=plan['shell_paths']
    current=state['proof']
    for anchor in sorted(set(prior)|set(current)):
        a=prior.get(anchor)
        b=current.get(anchor)
        zone=(b or a)['zone']
        if a==b:
            continue
        why=[]
        if not a or not b:
            why.append('메시 기준 요소 변경')
        else:
            for key in ('zone','face'):
                if a[key]!=b[key]:
                    why.append(key+' 변경')
            for quantity in ('material','thickness','alpha','epsilon'):
                if a[quantity] and not b[quantity]:
                    why.append(quantity+' 누락')
                elif a[quantity]=='card' and b[quantity]!='card':
                    why.append(quantity+' 광학 연결 누락')
                elif a[quantity]=='collector' and b[quantity]=='mesh':
                    why.append(quantity+' Collector 연결 누락')
            if set(a.get('card_fields',()))-set(b.get('card_fields',())):
                why.append('Collector 광학 카드 연결 누락')
            if a['radiation'] and not b['radiation']:
                why.append('복사면 제어 누락')
            if a['section'] and not set(a['section']).issubset(b['section']):
                why.append('셸 단면 경로 변경')
        data=dict(anchor=anchor,zone=zone,before=a,after=b,issues=why,
                  phase='reopen' if plan.get('properties_reopen') else 'updated')
        report.row('셸 연결 비교',str(data))
        if getattr(report,'thermal_dump',None):
            with open(os.path.join(os.path.dirname(report.thermal_dump),'shell-comparison.jsonl'),'a',encoding='utf-8') as fp:
                fp.write(json.dumps(data,ensure_ascii=False,default=str)+'\n')
        if why:
            raise RuntimeError('%s · 요소 %s · %s'%(zone,anchor,' / '.join(why)))
    # Require all later reads to preserve any controls or links first exposed on update.
    plan['shell_paths']=current


def _shell_controls(t,face,write,report,zone,path,linked=False,thermal=False):
    done=set()
    selected=[]
    blocked=face=='MIXED'
    while True:
        keys=_fields(t)
        rows=[]
        for k in keys:
            desc=str(_probe(_prop_get(t,'GetPropertyDescriptorName'),k) or '')
            kind=_key(_probe(_nx_kind,t,k,False) or '')
            base=_key(_probe(_nx_kind,t,k) or '')
            rows.append((k,desc,kind,base))
        if getattr(report,'thermal_dump',None):
            with open(os.path.join(os.path.dirname(report.thermal_dump),'shell-fields.txt'),'a',encoding='utf-8') as fp:
                fp.write(json.dumps([zone,path,face,write,rows],ensure_ascii=False)+'\n')
        changed=False
        menus=[]
        trial=path.startswith('Probe/')
        collector=not linked and (path.split('/')[0] in ('Collector','Builder') or
                                  (trial and path.split('/')[1] in ('Collector','Builder')))
        selector=_selector(t) if collector and not thermal and face=='TOP' else None
        if selector and selector not in done:
            _ensure_top(t,selector,write,zone)
            selected.append((selector,'TOP'))
            done.add(selector)
            continue
        for k,desc,kind,base in rows:
            if k in done or _link_kind(t,k):
                continue
            a,b=map(_canon_material,(k,desc))
            n=a+b
            rad=any(_radiation_key(v) in ('RADIATION','RADIATIONTYPE','RADIATIONFACE','RADIATIONSIDE','RADIATIONFACES','RADIATIONSIDES',
                          'RADIATIONOPTION','RADIATIONSELECTION','RADIATIONSURFACE','RADIATIONSURFACES','RADIATIONSIDESELECTION',
                          'RADIATIONFACESELECTION','RADIATIONSIDEOPTION','RADIATIONDIRECTION','RADIATIONMENU','RADIATINGFACES',
                          '복사','복사면','복사방향','방사면','방사','라디에이션') for v in (a,b))
            optical=_optical_name(n) or 'RADIATION' in n or '방사' in n or '복사' in n or bool(_name_roles(n)&{'alpha','epsilon'})
            if rad and (selector or (not collector and 'RADIATIONTYPE' in (_radiation_key(a),_radiation_key(b)))):
                continue
            if optical and (blocked or thermal):
                continue
            is_bool=kind.endswith('BOOLEAN') or base.endswith('BOOLEAN')
            side=_surface_side(n)
            if is_bool and side and any(s in n for s in ('RADIATION','RADIATE','복사','방사')) and not any(x in n for x in ('MODEL','DEPEND','INHERIT')):
                value=(side==face)
            elif side and side!=face:
                continue
            elif is_bool and (rad or a in ('ENABLERADIATION','ACTIVATERADIATION','USERADIATION')):
                value=True
            elif rad or ((optical or _optical_name(_canon_material(path))) and any(x in a for x in ('TYPE','MODEL','유형'))):
                menus.append((k,kind if kind and not kind.endswith('UNKNOWN') else base,rad))
                continue
            elif (is_bool or kind.endswith('INTEGER') or base.endswith('INTEGER')) and (optical or 'THERMAL' in n or '열물성' in n or 'THICKNESS' in n):
                if any(x in n for x in ('TEMPERATURE','DEPEND','TABLE','FUNCTION','ANISOTROP','ORTHOTROP','INHERIT','CURVE','RADIATIONMODEL','DIRECTIONAL','OVERRIDE')):
                    continue
                if not (any(x in n for x in ('ENABLE','SWITCH','ONOFF','ACTIVATE')) or
                        (is_bool and (a.startswith('USE') or any(x in n for x in ('INCLUDE','DISABLE','DEFINED','ACTIVE','활성'))))):
                    continue
                value=not any(x in n for x in ('DISABLE','INACTIVE','NOTDEFINED','비활성'))
            else:
                continue
            api='Boolean' if is_bool else 'Integer'
            get=_prop_get(t,'Get'+api+'PropertyValue')
            current=_probe(get,k)
            if current is None:
                if optical:
                    blocked=True
                continue
            if not is_bool:
                if current not in (0,1):
                    continue
                value=int(value)
            if write and current!=value:
                getattr(t,'Set'+api+'PropertyValue')(k,value)
            if get(k)!=value:
                raise RuntimeError('셸 제어값 불일치 · '+k)
            selected.append((k,value))
            done.add(k)
            changed=True
            break
        if changed:
            continue
        for k,kind,rad in menus:
            done.add(k)
            ok=_control_menu(t,k,kind,rad,face,write,report,zone,trial)
            if ok:
                selected.append((k,face if rad else 'OPTICAL'))
                changed=True
                break
            if rad:
                blocked=True
                report.row(zone+' 복사면 미확인',path+'/'+k)
        if not changed:
            return blocked,selected


def _card_get(t,k,kind):
    api={'NamedPropertyTable':'NamedPropertyTablePropertyValue','Reference':'ReferencePropertyValue',
         'NamedPropertyTableArray':'NamedPropertyTableArrayPropertyValue','ReferenceArray':'ReferencePropertyValueArray'}[kind]
    value=getattr(t,'Get'+api)(k)
    if kind.endswith('Array'):
        if value is None or len(value)==0:
            return None
        if len(value)!=1:
            raise ValueError('광학 연결 배열의 면 순서 미확인 · '+k)
        value=value[0]
    if value is not None and _prop_get(value,'PropertyTable') is None:
        raise ValueError('광학 카드 형식 미확인 · '+k)
    return value


def _card_set(t,k,kind,card):
    api={'NamedPropertyTable':'NamedPropertyTablePropertyValue','Reference':'ReferencePropertyValue',
         'NamedPropertyTableArray':'NamedPropertyTableArrayPropertyValue','ReferenceArray':'ReferencePropertyValueArray'}[kind]
    tag=card.Tag
    getattr(t,'Set'+api)(k,[card] if kind.endswith('Array') else card)
    linked=_card_get(t,k,kind)
    if linked is None or linked.Tag!=tag:
        raise RuntimeError('카드 연결 확인 실패 · '+k)
    return linked


def _optical_group(item,k,desc):
    # Preserve a control group. Its child Top/Bottom reference is the card slot.
    if item is None or item is False or _surface_side(k+' '+desc):
        return False
    if not any(v in _canon_material(k+' '+desc) for v in ('THERMOOPTICALPROPERT','THERMALOPTICALPROPERT','광학물성')):
        return False
    child=item.PropertyTable
    for field in _fields(child):
        d=_probe(_prop_get(child,'GetPropertyDescriptorName'),field) or ''
        if _link_kind(child,field):
            if _surface_side(field+' '+d):
                return True
            continue
        for name in (field,d):
            key=_radiation_key(name)
            if key in ('ENABLERADIATION','ACTIVATERADIATION','USERADIATION','RADIATION','RADIATIONTYPE','RADIATIONFACE','RADIATIONSIDE','RADIATIONSIDES','RADIATIONFACES',
                       'RADIATIONOPTION','RADIATIONSELECTION','복사','복사면','복사방향','방사면','방사','라디에이션') or (
                    _surface_side(name) and any(v in key for v in ('RADIAT','복사','방사'))):
                return True
    return False


def _surface_slots(t,face,report,in_group=False):
    candidates=collections.defaultdict(list)
    rad=in_group or any(any(v in _canon_material(k+' '+(_probe(_prop_get(t,'GetPropertyDescriptorName'),k) or ''))
                             for v in ('RADIATION','복사','방사면')) for k in _fields(t))
    for k in _fields(t):
        kind=_link_kind(t,k)
        if not kind:
            continue
        desc=_probe(_prop_get(t,'GetPropertyDescriptorName'),k) or ''
        n=_canon_material(k+' '+desc)
        side=_surface_side(k+' '+desc)
        if side and side!=face:
            continue
        if any(x in n for x in ('SENSOR','LENS','COORDINATESYSTEM','REFLECTIVITYTABLE','TRANSMISSIONMODEL')):
            continue
        if not (_optical_name(n) or (side and (rad or 'RADIATION' in n))):
            continue
        key=_canon_material(k)
        band='solar' if any(v in key for v in ('SOLAR','SHORTWAVE','태양')) else (
            'ir' if any(v in key for v in ('IROPTIC','INFRARED','LONGWAVE','적외선')) else 'both')
        try:
            item=_card_get(t,k,kind)
        except Exception as exc:
            if _prop_fatal(exc):
                raise
            report.row('광학 연결 미확인',one_line(exc))
            item=False
        if _optical_group(item,k,desc):
            yield k,kind,item,desc
            continue
        rank=(item is not False,bool(desc),bool(side),item is not None,'ADVANCED' in n)
        candidates[band].append((rank,k,kind,item,desc))
    for band,items in candidates.items():
        items.sort(key=lambda v:(tuple(-int(i) for i in v[0]),_canon_material(v[1]),v[1]))
        yield items[0][1:]


def _opt_log(report,event,*parts):
    row=[event]+[str(p) for p in parts]
    report.row('광학 '+event,' · '.join(row[1:]))
    folder=vars(report).get('optical_folder')
    if folder:
        with open(os.path.join(folder,'optical-diagnostics.tsv'),'a',encoding='utf-8-sig') as log:
            log.write('\t'.join(json.dumps(p,ensure_ascii=False) for p in row)+'\n')


def _opt_files():
    """Read bounded local NX installation directories only. Never probe project XML."""
    import xml.etree.ElementTree as ET
    catalogs,hints=[],[]
    def local(path):
        try:
            return not (os.path.islink(path) or getattr(os.lstat(path),'st_file_attributes',0)&0x400)
        except OSError:
            return False
    roots=[]
    for var in ('UGII_BASE_DIR','UGII_ROOT_DIR'):
        p=os.environ.get(var,'').strip().strip('"')
        if not os.path.isabs(p) or p.startswith(('\\\\','//')):
            continue
        p=os.path.normpath(p)
        if os.path.basename(p).upper() in ('UGII','NXBIN'):
            p=os.path.dirname(p)
        if p!=os.path.dirname(p) and os.path.isdir(p) and local(p) and p not in roots:
            roots.append(p)
    todo=collections.deque((d,0) for d in roots)
    budget=48*1024**2
    dirs=512
    while todo and dirs>0:
        folder,depth=todo.popleft()
        dirs-=1
        try:
            names=sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            path=os.path.join(folder,name)
            if not local(path):
                continue
            if os.path.isdir(path):
                if depth<7 and len(todo)<512 and (depth or name.upper() in (
                        'NXCAE','NXCAE_EXTRAS','NXCAEEXTRAS','TMG','SIMULATION','UGII')):
                    todo.append((path,depth+1))
                continue
            if not depth or not name.lower().endswith('.xml') or not os.path.isfile(path):
                continue
            if _key(name) in ('OPTICALPROPXML','OPTICALPROPERTIESXML','THERMOOPTICALPROPERTIESXML'):
                catalogs.append(path)
            if budget<=0 or len(hints)>=32 or not any(a in name.upper() for a in ('OPTIC','THERM','PROPERTY','DESCR','MODEL','SPACE','TMG')):
                continue
            try:
                size=os.path.getsize(path)
                if size>min(budget,4194304):
                    continue
                budget-=size
                with open(path,'rb') as src:
                    raw=src.read(4194305)
                if b'<!DOCTYPE' in raw.replace(b'\0',b'').upper() or len(raw)>4194304:
                    continue
                for node in ET.fromstring(raw).iter():
                    typ=cap=''
                    for a,v in node.attrib.items():
                        if len(v)>120 or not v.isprintable() or any(c in v for c in '%/\\<>'):
                            continue
                        if _key(a) in ('DESCRIPTOR','DESCRIPTORTYPE','TYPENAME'):
                            typ=v
                        if _optical_name(_canon_material(v)):
                            cap=v
                    if cap:
                        for v in (typ,cap):
                            if v and v not in hints:
                                hints.append(v)
                    if len(hints)>=32:
                        break
            except (OSError,ValueError,LookupError,ET.ParseError):
                continue
    return catalogs[:8],hints[:32]


def _opt_meta(item,default):
    t=_prop_get(item,'PropertyTable')
    return (_prop_get(item,'DescriptorType') or _prop_get(t,'DescriptorNeutralName') or '',
            _prop_get(item,'LanguageName') or default,_prop_get(item,'SolverName') or default)


def _opt_bands(item,face='TOP'):
    t=_prop_get(item,'PropertyTable')
    return {f for f in ('alpha','epsilon') if _shell_key(t,f,None,face)}


def _band(k):
    name=_canon_material(k)
    if any(w in name for w in ('SOLAR','SHORTWAVE','태양')):
        return 'solar'
    if any(w in name for w in ('IROPTIC','INFRARED','LONGWAVE','적외선')):
        return 'ir'
    return 'both'


_ADVANCED=('Thermo-Optical Properties-Advanced','Thermo-Optical Properties - Advanced')


def _trial_info(fem,report,plan):
    solver,analysis=fem.GetSolverAndAnalysisType()
    types=list(_ADVANCED)
    pairs=[]
    old=set()
    used=set()
    def collect(o):
        d,lang,sol=_opt_meta(o,solver)
        if d and _optical_name(_canon_material(d)):
            types.append(d)
        if lang and sol:
            pairs.append((lang,sol))
        old.add(o.Tag)
        used.add(_prop_get(o,'Label'))
    for name in ('ModelingObjectPropertyTables','PhysicalPropertyTables'):
        for obj in _probe(_items,_prop_get(fem,name)) or []:
            if obj is not None:
                collect(obj)
    # A descriptor may be visible only after enabling the shell's radiation menu.
    seen=set()
    for anchor,(zone,face) in plan.get('property_labels',{}).items():
        if (zone,face) in seen or face=='MIXED':
            continue
        seen.add((zone,face))
        try:
            mesh=_current_mesh(fem,plan,anchor)
            c=mesh.MeshCollector
            with _collector_editor(fem.BaseFEModel.MeshManager,c,report) as editor:
                visited=set()
                def inspect_table(t,path,depth=0):
                    if t is None or t.Tag in visited or depth>4:
                        return
                    visited.add(t.Tag)
                    _shell_controls(t,face,True,report,zone,path)
                    for k,kind,item,desc in _surface_slots(t,face,report,depth>0):
                        if _optical_group(item,k,desc):
                            inspect_table(item.PropertyTable,path+'/'+k,depth+1)
                            continue
                        if desc and _band(k)=='both':
                            types.append(desc)
                        if item is not False and item is not None:
                            collect(item)
                inspect_table(_prop_get(editor,'PropertyTable'),'Probe/Builder')
                inspect_table(_prop_get(c,'ElementPropertyTable'),'Probe/Collector')
                inspect_table(_prop_get(mesh,'ElementPropertyTable'),'Probe/Mesh')
        except Exception as exc:
            if _prop_fatal(exc):
                raise
            _opt_log(report,'SLOT_PROBE',one_line(exc))
    pairs.extend([(solver,solver),(solver+' - '+analysis,solver),(analysis,solver),('THERMAL',solver)])
    return solver,types,list(dict.fromkeys(pairs))[:8],old,used


def _test_band_pair(fem,item,report):
    """On the disposable copy, require two distinct writable, dimensionless quantities."""
    t=item.PropertyTable
    blocked,_=_shell_controls(t,'TOP',True,report,'PROBE','ThermoOptical')
    if blocked:
        return False
    fields={f:_shell_key(t,f,report) for f in ('alpha','epsilon')}
    if not all(fields.values()) or len(set(fields.values()))!=2:
        return False
    for write in (True,False):
        for f,v in (('alpha',.217),('epsilon',.683)):
            k=fields[f]
            row=_inspect_field(t,k)
            _thermal_scalar(fem,t,f,v,write,k,row.get('access',row['kind']))
    return True


def _export_optical(fem,item,report):
    """Export only a newly made, verified card from the temporary file."""
    create=_prop_get(fem,'NewThermoOpticalPropMgr')
    folder=vars(report).get('optical_folder')
    if not callable(create) or not folder:
        return
    path=os.path.join(folder,'optical-seed-'+uuid.uuid4().hex[:12]+'.xml')
    try:
        manager=create()
        try:
            manager.Export(path,[item])
        finally:
            manager.Destroy()
        if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path)>0:
            report.optical_seed=(path,sha(path))
    except Exception as exc:
        if _prop_fatal(exc):
            raise
        _opt_log(report,'SEED_EXPORT',one_line(exc))


def _import_optical(fem,report):
    saved=vars(report).pop('optical_seed',None)
    create=_prop_get(fem,'NewThermoOpticalPropMgr')
    if not saved or not callable(create):
        return None
    path,digest=saved
    if not os.path.isfile(path) or os.path.islink(path) or sha(path)!=digest:
        _opt_log(report,'SEED_CHANGED')
        return None
    group=fem.ModelingObjectPropertyTables
    before={o.Tag for o in _items(group)}
    manager=create()
    try:
        manager.ImportFromXml(path)
    finally:
        manager.Destroy()
    new=[o for o in _items(group) if o.Tag not in before]
    if len(new)!=1 or _opt_meta(new[0],fem.GetSolverAndAnalysisType()[0]) not in report.optical_recipes:
        raise RuntimeError('검증한 단일 광학 카드의 복구 결과 불일치')
    _opt_log(report,'SEED_RESTORED')
    return new[0]


def _trial_optics(fem,report,plan):
    group=fem.ModelingObjectPropertyTables
    solver,types,pairs,old,used=_trial_info(fem,report,plan)
    catalogs,hints=_opt_files()
    recipes=[]
    for path in catalogs:
        if not callable(_prop_get(fem,'NewThermoOpticalPropMgr')):
            break
        prior={c.Tag for c in _items(group)}
        try:
            mgr=fem.NewThermoOpticalPropMgr()
            try:
                mgr.ImportFromXml(path)
            finally:
                mgr.Destroy()
            for item in _items(group):
                if item.Tag in prior:
                    continue
                old.add(item.Tag)
                used.add(_prop_get(item,'Label'))
                meta=_opt_meta(item,solver)
                if not meta[0] or meta in recipes:
                    continue
                if _probe(_test_band_pair,fem,item,report):
                    recipes.append(meta)
                    _opt_log(report,'CATALOG_PAIR',*meta)
                if len(recipes)>=8:
                    break
            if recipes:
                break
        except Exception as exc:
            if _prop_fatal(exc):
                raise
            _opt_log(report,'CATALOG_ERROR',one_line(exc))
    types.extend(hints)
    types.extend(('Thermo-Optical Properties','Thermo Optical Properties','Optical Properties'))
    candidates=recipes+[(d,l,s) for d in list(dict.fromkeys(types))[:32] for l,s in pairs]
    free=1
    for desc,lang,sol in dict.fromkeys(candidates):
        if stopped(report):
            raise StopRequested()
        while free in used:
            free+=1
        for label in (0,free):
            try:
                name='MOP_'+uuid.uuid4().hex[:8]
                item=group.CreateModelingObjectPropertyTable(desc,lang,sol,name,label)
                if item is None or item.Tag in old:
                    continue
                old.add(item.Tag)
                used.add(_prop_get(item,'Label'))
                free+=1
                if not _test_band_pair(fem,item,report):
                    _opt_log(report,'SKIP_INCOMPLETE',desc,lang,sol)
                    break
                actual=_opt_meta(item,solver)
                result=list(dict.fromkeys([(desc,lang,sol),actual]+recipes))
                _opt_log(report,'VERIFIED_PAIR',desc,lang,sol,actual)
                _export_optical(fem,item,report)
                return [r for r in result if all(r)]
            except Exception as exc:
                if _prop_fatal(exc):
                    raise
                _opt_log(report,'PROBE_REJECT',desc,lang,sol,label,one_line(exc))
    return recipes


def _probe_copy(session,slot,ip,master,plan,report,backup):
    # The disposable file is opened as its own NX document. Do not transfer NX object handles.
    import shutil
    opener=_prop_get(session.Parts,'OpenBaseDisplay')
    if not callable(opener) or not _prop_get(slot.doc,'FullPath') or not _prop_get(slot.doc,'Tag'):
        return []
    trial=os.path.join(os.path.dirname(slot.path),'mop_'+uuid.uuid4().hex[:12]+'.fem')
    probe=None
    created=False
    report.stage('임시 FEM · 광학 α·ε 카드 검사')
    try:
        with open(backup,'rb') as src,open(trial,'xb') as dst:
            created=True
            shutil.copyfileobj(src,dst)
        if sha(trial)!=sha(backup):
            raise RuntimeError('광학 검사 사본 불일치')
        previous={d.Tag for d in _open_documents(session)}
        previous.add(slot.doc.Tag)
        doc,status,_=_open_call(session,trial,report,opener)
        rows=load_rows(status,report)
        if doc is None or doc.Tag in previous or _native_path(doc.FullPath)!=_native_path(trial):
            raise RuntimeError('광학 검사 FEM 분리 실패')
        probe=doc
        verify_rows(rows,'광학 사본',report)
        if session.Parts.BaseWork.Tag!=probe.Tag:
            probe.SetFemAsWork()
        if session.Parts.BaseWork.Tag!=probe.Tag:
            raise RuntimeError('임시 FEM 활성화 실패')
        _check_space(probe)
        return _trial_optics(probe,report,plan)
    except Exception as exc:
        if _prop_fatal(exc):
            raise
        _opt_log(report,'PROBE_UNAVAILABLE',one_line(exc))
        return []
    finally:
        if probe is not None:
            close_copy(probe)
        if created and _by_path(session,trial) is None:
            try:
                os.remove(trial)
            except OSError as exc:
                _opt_log(report,'TEMP_FILE',one_line(exc))
        if _result_version(slot.path)!=slot.written:
            raise RuntimeError('광학 카드 검사 중 원본 FEM 변경')
        if probe is not None or _prop_get(session.Parts.BaseWork,'Tag')!=slot.doc.Tag:
            activate_fem(session,plan['sf'],slot.doc,ip,master,report)
            check_solids(slot.doc,plan['bodies'])
            verify_mesh(slot.doc,plan['sf'],plan,report,True)


def _make_optical(fem,zone,key,desc,old,report,face,spec):
    group=_prop_get(fem,'ModelingObjectPropertyTables')
    if group is None:
        return None
    solver,analysis=fem.GetSolverAndAnalysisType()
    existing=_probe(_items,group) or []
    used={_prop_get(c,'Label') for c in existing}
    prior={c.Tag for c in existing}
    free=1
    while free in used:
        free+=1
    if old is not None:
        prior.add(old.Tag)
    band=_band(key)
    split=band!='both'
    need={'solar':{'alpha'},'ir':{'epsilon'},'both':{'alpha','epsilon'}}[band]
    partial=None
    def clone(source):
        if source is None:
            return None
        item=_probe(_prop_get(group,'CopyModelingObjectPropertyTable'),source)
        if item is not None and (item.Tag in prior or item.PropertyTable.Tag==source.PropertyTable.Tag):
            raise RuntimeError('기존 광학 카드 분리 실패 · '+key)
        return item
    def suitable(item):
        nonlocal partial
        if item is None:
            return False
        if item.Tag in prior:
            raise RuntimeError('NX가 기존 광학 카드를 반환했습니다.')
        prior.add(item.Tag)
        table=item.PropertyTable
        blocked,_=_shell_controls(table,face,True,report,zone,'ThermoOptical/'+key)
        if blocked:
            return False
        found=_opt_bands(item,face)
        if need<=found:
            return True
        if found and not split and partial is None:
            partial=item
        _opt_log(report,'INCOMPLETE',zone,key,sorted(found))
        return False
    complete=old is not None and need<=_opt_bands(old,face)
    if complete:
        item=clone(old)
        if suitable(item):
            return item
    recipes=[] if split else list(vars(report).get('optical_recipes',[]))
    templates=[]
    for card in existing:
        if card is None or (old is not None and card.Tag==old.Tag):
            continue
        d,l,s=_opt_meta(card,solver)
        t=_prop_get(card,'PropertyTable')
        names=_canon_material(str(d)+str(_prop_get(t,'DescriptorNeutralName',''))+str(_prop_get(t,'DescriptorSpecificName','')))
        if not ((_optical_name(names) or (d,l,s) in recipes) and need<=_opt_bands(card,face)):
            continue
        if d:
            recipes.append((d,l,s))
        if not any(any(w in _canon_material(k) for w in ('TRANSMISS','TRANSMIT','SPECULAR','WAVELENGTH','BRDF','투과','정반사')) for k in _fields(t)):
            templates.append(card)
    if not split:
        for typ in _ADVANCED:
            for lang in (solver,solver+' - '+analysis,analysis,'THERMAL'):
                recipes.append((typ,lang,solver))
    if old is not None:
        recipes.append(_opt_meta(old,solver))
    for d in (desc,key,'Thermo-Optical Properties','Optical Properties'):
        if d:
            for lang in (solver,analysis,'THERMAL'):
                recipes.append((d,lang,solver))
    factory=_prop_get(group,'CreateModelingObjectPropertyTable')
    if callable(factory):
        tried=set()
        for typ,lang,sol in dict.fromkeys(recipes):
            if typ in tried or (partial is not None and len(tried)>=2):
                continue
            if not all((typ,lang,sol)):
                continue
            for label in (0,free):
                try:
                    label_name='MOD_'+zone+'_OPT'
                    taken={_prop_get(o,'Name','') for o in existing}
                    name=label_name if label_name not in taken and not tried else label_name+'_'+uuid.uuid4().hex[:6]
                    item=factory(typ,lang,sol,name,label)
                except Exception as exc:
                    if _prop_fatal(exc):
                        raise
                    _opt_log(report,'CREATE_REJECT',zone,typ,lang,sol,label,one_line(exc))
                    continue
                if item is None:
                    continue
                if item.Tag in prior:
                    if partial is not None and item.Tag==partial.Tag:
                        break
                    raise RuntimeError('기존 광학 카드 재사용 감지 · '+key)
                if suitable(item):
                    _opt_log(report,'SELECTED',zone,key,typ,lang,sol,label)
                    return item
                tried.add(typ)
                free+=1
                break
    for template in templates:
        item=clone(template)
        if suitable(item):
            return item
    if not split:
        restored=_import_optical(fem,report)
        if restored is not None:
            if not suitable(restored):
                raise RuntimeError('광학 카드 복구 후 두 수치 필드 누락')
            # Never leave disposable probe values on a restored card in the live FEM.
            for f in ('alpha','epsilon'):
                table=restored.PropertyTable
                k=_shell_key(table,f,report,face)
                row=_inspect_field(table,k)
                _thermal_scalar(fem,table,f,spec[f],True,k,row.get('access',row['kind']))
            return restored
    if partial is not None:
        return partial
    if not complete and old is not None:
        item=clone(old)
        if suitable(item):
            return item
    return partial


def _make_section(fem,zone,k,desc,old,report):
    group=fem.PhysicalPropertyTables
    if old is not None:
        item=_probe(_prop_get(group,'CopyPhysicalPropertyTable'),old)
        if item is not None:
            if item.Tag==old.Tag:
                raise RuntimeError(zone+' 복제 후 원본과 동일한 카드')
            return item
    solver,analysis=fem.GetSolverAndAnalysisType()
    used={_prop_get(c,'Label') for c in _probe(_items,group) or []}
    free=7001 if zone=='BOX' else 7002
    while free in used:
        free+=1
    title='MOD_'+zone+'_SHELL_'+uuid.uuid4().hex[:8]
    for d in dict.fromkeys((desc,_prop_get(old,'DescriptorType'),k,'Thin Shell','Shell Property')):
        for lang in dict.fromkeys((_prop_get(old,'LanguageName'),solver,analysis,'THERMAL')):
            if not d or not lang:
                continue
            for label in (0,free):
                item=_probe(group.CreatePhysicalPropertyTable,d,lang,solver,title,label)
                if item is not None:
                    report.row(zone+' 셸 카드 생성',str((k,d,lang,label)))
                    return item
    raise RuntimeError(zone+' 셸 카드 생성 실패 · '+k)


@contextlib.contextmanager
def _collector_editor(manager,c,report):
    make=_prop_get(manager,'CreateCollectorBuilder')
    builder=None
    if callable(make):
        for name in dict.fromkeys([_prop_get(c,'CollectorNeutralType'),'ThinShell','']):
            if name is None:
                continue
            try:
                builder=make(c,name)
            except (MemoryError,StopRequested):
                raise
            except Exception as exc:
                if _prop_fatal(exc):
                    raise
                report.row('Collector 편집 '+str(name),one_line(exc))
            if builder is not None:
                break
    try:
        yield builder
    finally:
        if builder is not None:
            builder.Destroy()


def _current_mesh(fem,plan,label):
    # Live production plans always have an anchor element per mesh.
    if 'property_labels' not in plan:
        return plan['owners'][label][1]
    m=fem.BaseFEModel.FeelementLabelMap
    try:
        e=m.GetElement(label)
        if e is None or getattr(e,'Label',label)!=label or e.Mesh is None:
            raise RuntimeError('물성 대상 요소 재조회 실패 · '+str(label))
        mesh=e.Mesh
        if mesh.MeshCollector is None:
            raise RuntimeError('Collector 재조회 실패 · '+str(label))
        return mesh
    finally:
        m.Dispose()


def _groups(fem,plan,specs,write,report):
    labels=plan.get('property_labels')
    if labels is None:
        labels={idx:(z,'TOP') for idx,(z,_) in plan['owners'].items()}
    else:
        # Never carry a live NX mesh through a commit boundary.
        plan['owners']={}
    if not labels or {z for z,_ in labels.values()}!=set(specs):
        raise RuntimeError('물성 대상 영역 불일치')
    def groups():
        result=collections.defaultdict(list)
        for label,(zone,_) in labels.items():
            result[zone,_current_mesh(fem,plan,label).MeshCollector.Tag].append(label)
        return result
    grouped=groups()
    retained=set()
    for (zone,tag),anchors in sorted(grouped.items(),key=lambda p:p[0][0]):
        if tag in retained and not write:
            raise RuntimeError('본체와 Foot의 Collector가 분리되지 않았습니다.')
        partitions=collections.defaultdict(list)
        for label in anchors:
            # Split by orientation on the optics pass only. The saved thermal FEM
            # remains independent of the availability of NX radiation controls.
            key=labels[label][1] if plan.get('scope')=='Optics' else 'all'
            partitions[key].append(label)
        for batch in partitions.values():
            if tag not in retained:
                retained.add(tag)
                continue
            if not write:
                raise RuntimeError(zone+' · 저장 후 Collector 외면 방향 혼합')
            manager=fem.BaseFEModel.MeshManager
            clone=manager.MeshCollectorClone(_current_mesh(fem,plan,batch[0]).MeshCollector)
            for i,label in enumerate(batch):
                if i:
                    clone=_current_mesh(fem,plan,batch[0]).MeshCollector
                m=_current_mesh(fem,plan,label)
                manager.MoveMeshToNewCollector(m,True,m.MeshCollector,clone)
            fem.BaseFEModel.UpdateFemodel()
    result=groups()
    if len({tag for _,tag in result})!=len(result):
        raise RuntimeError('본체와 Foot의 Collector 중복')
    for (zone,tag),anchors in result.items():
        faces={labels[a][1] for a in anchors}
        yield zone,tag,anchors,next(iter(faces)) if len(faces)==1 else 'MIXED'


def _live_material(fem,tag,name):
    group=fem.MaterialManager.PhysicalMaterials
    for item in _probe(_items,group) or []:
        if item.Tag==tag and item.Name==name:
            return item
    for owner,method in ((_prop_get(NXOpen,'TaggedObjectManager'),'GetTaggedObject'),
        (_prop_get(_prop_get(NXOpen,'Utilities'),'NXObjectManager'),'Get')):
        item=_probe(_prop_get(owner,method),tag)
        if item is not None and _prop_get(item,'Tag')==tag and _prop_get(item,'Name')==name:
            return item
    raise RuntimeError('현재 FEM의 재료 재조회 실패 · '+name)


def _process_collector(fem,plan,zone,tag,anchors,face,spec,mat,write,report,state):
    scope=plan.get('scope','Full')
    thermal=scope=='Thermal'
    physical=write and scope!='Optics'
    meshes=[_current_mesh(fem,plan,label) for label in anchors]
    if any(m.MeshCollector.Tag!=tag for m in meshes):
        raise RuntimeError(zone+' 작업 중 Collector 변경')
    c=meshes[0].MeshCollector
    with _collector_editor(fem.BaseFEModel.MeshManager,c,report) as editor:
        root=editor.PropertyTable if editor is not None else None
        active=False
        tables={}
        cache={}
        group=[]
        def visit(t,path,rows,linked=False,skip=(),in_group=False):
            nonlocal active
            if t is None or any(row['id']==t.Tag for row in rows):
                return
            if t.Tag in tables:
                rows.extend(r for r in tables[t.Tag] if r not in rows)
                return
            start=len(rows)
            blocked,controls=_shell_controls(t,face,write,report,zone,path,linked,thermal)
            fields={'mat':_primary_material_key(t) if not (linked or in_group) else None,
                    't':_shell_key(t,'t',report) if not (linked or in_group) else None}
            for f in ('alpha','epsilon'):
                fields[f]=None if thermal or blocked else _shell_key(t,f,report,face)
            if blocked:
                report.row(zone+' 외면 광학 미확인',path+' · '+face)
            row=dict(id=t.Tag,t=t,path=path,linked=linked,blocked=blocked,controls=controls,fields=fields,reason='CONTROL' if blocked else '')
            rows.append(row)
            tables[t.Tag]=[row]
            if controls or any(fields.values()):
                if state['owners'].setdefault(t.Tag,zone)!=zone:
                    raise RuntimeError('본체와 Foot의 물성 카드 중복 · '+path)
                if path.startswith('Builder'):
                    active=True
            if not linked and not in_group and 'shell' not in skip:
                key=_card_slot(t,False,report)
                if key:
                    item=t.GetNamedPropertyTablePropertyValue(key)
                    if item is not None or not (fields['mat'] and fields['t']):
                        if path.startswith('Builder'):
                            active=True
                        if physical:
                            desc=_probe(_prop_get(t,'GetPropertyDescriptorName'),key) or ''
                            ident=('shell',key,desc,_prop_get(item,'Tag'))
                            if ident not in cache:
                                cache[ident]=_make_section(fem,zone,key,desc,item,report)
                            item=_card_set(t,key,'NamedPropertyTable',cache[ident])
                        if item is None:
                            raise RuntimeError(zone+' 셸 카드 누락 · '+key)
                        row['section']=(key,_prop_get(item,'Label'),_prop_get(item,'DescriptorType'))
                        visit(item.PropertyTable,path+'/'+key,rows)
            if not thermal and not blocked and not linked:
                for k,kind,item,desc in _surface_slots(t,face,report,in_group):
                    if _optical_group(item,k,desc):
                        visit(item.PropertyTable,path+'/'+k,rows,in_group=True)
                        continue
                    slot_id=(zone,tuple(sorted(anchors)),path,k)
                    if not write and slot_id in plan['unassigned_surface']:
                        row['reason']='CREATE'
                        row['blocked']=True
                        continue
                    if path.startswith('Builder'):
                        active=True
                    if item is False:
                        row['reason']='LINK'
                        row['blocked']=True
                        continue
                    if write:
                        ident=('optical',k,desc,_prop_get(item,'Tag'))
                        if ident not in cache:
                            cached=next((v for j,v in cache.items() if j[0]=='optical' and v is not None and
                                         item is not None and item.Tag==v.Tag),None)
                            cache[ident]=cached if cached is not None else _make_optical(fem,zone,k,desc,item,report,face,spec)
                        new=cache[ident]
                        item=_card_set(t,k,kind,new) if new is not None else None
                    if item is None:
                        if write:
                            plan['unassigned_surface'].add(slot_id)
                        row['reason']='CREATE' if write else 'LINK'
                        row['blocked']=True
                        report.row(zone+' 광학 연결 미확인',path+'/'+k)
                    else:
                        if not write and plan.get('properties_reopen'):
                            _opt_log(report,'LINK_READBACK',zone,anchors[0],face,path+'/'+k,
                                     _prop_get(item,'Name',''),str(item.Tag))
                        visit(item.PropertyTable,path+'/'+k,rows,True)
            tables[t.Tag]=rows[start:]
        visit(root,'Builder',group)
        skip=set()
        if root is not None:
            if _card_slot(root):
                skip.add('shell')
            # Optical assignments can be split between the two live tables.
        visit(_prop_get(c,'ElementPropertyTable'),'Collector',group,skip=skip)
        done={}
        checked={}
        def scalar(r,f):
            t=r['t']
            k=r['fields'][f]
            if (r['id'],k) not in done:
                info=_inspect_field(t,k)
                done[r['id'],k]=_thermal_scalar(fem,t,f,spec[f],physical if f=='t' else write,k,info.get('access',info['kind']))
            return done[r['id'],k]
        for anchor,m in zip(anchors,meshes):
            rows=list(group)
            visit(_prop_get(m,'ElementPropertyTable'),'Mesh',rows)
            links=[]
            actual=None
            thickness=None
            for r in rows:
                t=r['t']
                k=r['fields']['mat']
                if k:
                    key=(r['id'],k)
                    if key not in checked:
                        if r['path'].startswith('Mesh') and actual is not None:
                            old=_probe(_linked_material,t,k)
                            if old is not None and old[0]:
                                continue
                        if physical:
                            _link_material(fem,t,k,mat)
                        inherited,item=_linked_material(t,k)
                        if inherited or item is None or item.Name!=spec['name']:
                            raise RuntimeError(zone+' 재료 연결 불일치 · '+r['path']+'/'+k)
                        if physical and _prop_get(mat,'Tag') is not None and item.Tag!=mat.Tag:
                            raise RuntimeError(zone+' 재료 태그 불일치 · '+k)
                        checked[key]=_material_values(fem,item.GetPropTable(),spec,report,zone,False)
                    actual=checked[key]
                    links.append(r['path']+'/'+k)
            if actual is None:
                raise RuntimeError(zone+' Collector 및 메시의 재질 연결 누락')
            for r in rows:
                if r['fields']['t']:
                    thickness=scalar(r,'t')
                    links.append(r['path']+'/'+r['fields']['t'])
            if thickness is None:
                raise RuntimeError(zone+' 셸 두께 필드 없음')
            optical={}
            blocked=any(r['blocked'] for r in rows)
            bands={}
            for f,other in (() if thermal else (('alpha','epsilon'),('epsilon','alpha'))):
                targets=[] if blocked else [r for r in rows if r['fields'][f]]
                if any(r['linked'] for r in rows):
                    explicit=[r for r in targets if r['linked']]
                    targets=explicit or [r for r in targets if not r['fields'][other] and
                                         any(x['linked'] and x['fields'][other] for x in rows)]
                if not targets:
                    state['pending'].add((zone,f))
                    why=('MIXED_NORMALS' if face=='MIXED' else next(r['reason'] for r in rows if r['blocked']) if blocked
                         else 'BAND_MISSING' if any(r['linked'] for r in rows) else 'NO_SURFACE_FIELD')
                    plan['optical_reasons'].setdefault((zone,f),set()).add(why)
                    _opt_log(report,why,zone,anchor,face,f,[r['path'] for r in rows])
                for r in targets:
                    optical[f]=scalar(r,f)
                    bands[f]='card' if r['linked'] else 'mesh' if r['path'].startswith('Mesh') else 'collector'
                    links.append(f+'='+r['path']+'/'+r['fields'][f])
            if write and not thermal and face=='TOP':
                for r in rows:
                    if r['linked'] or r['path'].split('/')[0] not in ('Builder','Collector'):
                        continue
                    selector=_selector(r['t'])
                    if selector:
                        _ensure_top(r['t'],selector,True,zone)
                        if (selector,face) not in r['controls']:
                            r['controls'].append((selector,face))
                        if r['path'].startswith('Builder'):
                            active=True
            controls=sorted((r['path'],key,str(v)) for r in rows for key,v in r['controls'])
            sections=sorted(set(str(r['section'][1]) for r in rows if 'section' in r and r['section'][1] not in (None,0,-1)))
            def origin(field):
                return 'collector' if any(r['fields'][field] and not r['path'].startswith('Mesh') for r in rows) else 'mesh'
            via_collector=[f for f in ('alpha','epsilon') if any(
                r['linked'] and r['fields'][f] and r['path'].split('/')[0] in ('Collector','Builder') for r in rows)]
            proof=dict(zone=zone,face=face,section=sections,material=origin('mat'),thickness=origin('t'),card_fields=via_collector,
                       alpha=bands.get('alpha'),epsilon=bands.get('epsilon'),links=sorted(links),controls=controls,
                       radiation=any(v in ('TOP','BOTTOM') and not path.startswith('Mesh') for path,k,v in controls))
            state['proof'][anchor]=proof
            state['records'].append([zone,anchor,str(tag),str(m.Tag),spec['name'],thickness,
                                     actual['rho'],actual['cp'],actual['k'],face,optical.get('alpha'),
                                     optical.get('epsilon'),sorted(links),controls])
        if write and active and editor is not None:
            if editor.Validate() is False:
                raise RuntimeError(zone+' Collector 검증 실패')
            editor.Commit()
    if write and not thermal and face=='TOP':
        live=_prop_get(_current_mesh(fem,plan,anchors[0]).MeshCollector,'ElementPropertyTable')
        if live is not None:
            seen=set()
            def reassert(table):
                if table.Tag in seen:
                    return
                seen.add(table.Tag)
                selector=_selector(table)
                if selector:
                    _ensure_top(table,selector,True,zone)
                for k,kind,item,desc in _surface_slots(table,face,report):
                    if _optical_group(item,k,desc):
                        reassert(item.PropertyTable)
            reassert(live)


def _assign_shells(fem,plan,specs,write,report):
    groups=list(_groups(fem,plan,specs,write,report))
    if write:
        folder=vars(report).get('optical_folder')
        report.thermal_dump=os.path.join(folder,'thermal-fields.txt') if folder else None
        report.field_choices={}
        plan['optical_reasons']={}
        plan['unassigned_surface']=set()
        plan['properties_reopen']=False
    materials={}
    state=dict(owners={},pending=set(),proof={},records=[])
    for zone,tag,anchors,face in groups:
        spec=specs[zone]
        name=spec['name']
        mat=None
        if write and plan.get('scope')!='Optics':
            if name in materials:
                mat=_live_material(fem,materials[name],name)
            else:
                report.stage(zone+' · 재료 빌더 및 열물성 필드 덤프')
                mat=_new_material(fem,spec,report,zone)
                materials[name]=_prop_get(mat,'Tag')
        report.stage('%s · Collector %s · 요소 %s · %s'%(zone,tag,anchors[0],'물성 적용' if write else '재확인'))
        _process_collector(fem,plan,zone,tag,anchors,face,spec,mat,write,report,state)
        mat=None
    if write:
        plan['shell_paths']=state['proof']
    else:
        _verify_semantic_links(plan,state,report)
    plan['pending_optics']=state['pending']
    if not write and plan.get('scope')!='Thermal':
        plan['unlinked_optics']={(p['zone'],f) for p in state['proof'].values() for f in ('alpha','epsilon')
                                if p[f] and f not in p['card_fields']}
        if plan.get('properties_reopen') and getattr(report,'thermal_dump',None):
            with open(os.path.join(os.path.dirname(report.thermal_dump),'shell-optics-links.tsv'),'w',encoding='utf-8-sig') as fp:
                for label,p in sorted(state['proof'].items()):
                    def source(f):
                        return '6' if f in p['card_fields'] else {'card':'5','collector':'2','mesh':'1'}.get(p[f],'0')
                    mask=int(not p['alpha'])+2*int(not p['epsilon'])
                    fp.write('%s\t%s\t%s\t%s\t%s\t%s\n'%(p['zone'],label,p['face'],mask,source('alpha'),source('epsilon')))
                    for f in ('alpha','epsilon'):
                        if p[f] and f not in p['card_fields']:
                            _opt_log(report,'NO_COLLECTOR_CARD',p['zone'],label,p['face'],f,p['links'])
    if not write and getattr(report,'thermal_dump',None):
        stage='readback' if plan.get('properties_reopen') else 'updated'
        path=os.path.join(os.path.dirname(report.thermal_dump),'material-'+stage+'.tsv')
        with open(path,'w',encoding='utf-8-sig') as fp:
            fp.write('zone\telement\tcollector\tmesh\tmaterial\tthickness_mm\trho\tcp\tk\tface\talpha\tepsilon\tlinks\tcontrols\n')
            for values in state['records']:
                fp.write('\t'.join(json.dumps(v,ensure_ascii=False) for v in values)+'\n')
    report.row('셸 열물성 확인',str(len(state['proof'])))


# PanelLab 0.54's property journal, shaped for the verified module's exterior elements.
# The EXE carries this C# source and needs no separate PanelLab installation.
_PANEL_COAT = 'using System;\nusing System.IO;\nusing System.Text;\nusing System.Globalization;\nusing System.Collections.Generic;\nusing NXOpen;\nusing NXOpen.CAE;\nusing NXOpen.Utilities;\nusing PanelCore;\nusing Enumerable = PanelCore.JournalSeq;\nusing File = System.IO.File;\nusing Path = System.IO.Path;\nusing Session = NXOpen.Session;\npublic class ModuleCoat\n{\n    static string dir;\n    static Dictionary<string,string> cfg=new Dictionary<string,string>();\n    static string Val(string k){return cfg.ContainsKey(k)?cfg[k]:"";}\n    static string FileAt(string k){return Path.Combine(dir,k);}\n    static void Need(bool b,string why){if(!b)throw new Exception(why);}\n    static void Log(string text){File.AppendAllText(FileAt("nx.log"),text+Environment.NewLine,Encoding.UTF8);}\n    static void Stage(string text){Log(text);}\n    static string R(double v){return v.ToString("R",CultureInfo.InvariantCulture);}\n    static string Norm(string s){return new string(s.ToUpperInvariant().Where(k=>Char.IsLetterOrDigit(k)).ToArray()).Replace("³","3").Replace("²","2");}\n    static bool SamePath(string a,string b){return String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase);}\n    public static void Main(string[] args)\n    {\n        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;\n        dir=@"__MODULE_JOB__";\n        cfg.Clear();\n        string phase="start";\n        try\n        {\n            foreach(var line in File.ReadAllLines(FileAt("job.ini"),Encoding.UTF8))\n            {\n                int i=line.IndexOf(\'=\');\n                if(i>0)cfg.Add(line.Substring(0,i),line.Substring(i+1));\n            }\n            phase=Val("Phase");\n            string path=Val("Target");\n            Need(Path.GetExtension(path).ToLowerInvariant()==".fem","대상 FEM 확장자");\n            var s=Session.GetSession();\n            PartLoadStatus load;\n            var f=s.Parts.OpenBaseDisplay(path,out load) as FemPart;\n            if(load!=null)load.Dispose();\n            Need(f!=null && SamePath(f.FullPath,path),"대상 FEM 열기 실패");\n            if(!f.IsFullyLoaded){var q=f.LoadFully();if(q!=null)q.Dispose();}\n            Need(f.IsFullyLoaded,"FEM 일부 로드");\n            Need(SamePath(f.AssociatedCadPart==null?f.FullPathForAssociatedCadPart:f.AssociatedCadPart.FullPath,Val("WorkPart")),"I_PRT 연결 오류");\n            var r=new LaminateRun{fem=f};\n            if(phase=="Catalog")r.ProbeCatalog();\n            else if(phase=="Native")r.ProbeNative();\n            else\n            {\n                bool read=phase=="Check";\n                Need(read||phase=="Apply","지원하지 않는 단계");\n                r.BeginFields(read);\n                string applied="";\n                if(!read)\n                {\n                    r.SeparateGroups();\n                    r.Properties(r.Read(false),true);\n                    applied=r.OpticalStatus();\n                    f.BaseFEModel.UpdateFemodel();\n                }\n                r.Properties(r.Read(false),false);\n                if(!read)Need(applied==r.OpticalStatus(),"갱신 후 광학 필드 구성 변경");\n                string proof=FileAt("optics-set.txt");\n                if(read)Need(File.ReadAllText(proof,Encoding.UTF8)==r.OpticalStatus(),"NX 재열기 후 광학 카드 상태 변경");\n                File.WriteAllText(read?FileAt("optics-read.txt"):proof,r.OpticalStatus(),Encoding.UTF8);\n                if(!read)\n                {\n                    using(PartSaveStatus save=f.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.False))\n                        Need(save==null||save.NumberUnsavedParts==0&&save.NumberUnsavedObjects==0,"FEM 저장 오류");\n                }\n            }\n            File.WriteAllText(FileAt(phase+".ok"),Val("Nonce"),Encoding.UTF8);\n        }\n        catch(Exception e){File.WriteAllText(FileAt(phase+".error"),e.ToString(),Encoding.UTF8);}\n    }\n    sealed class LaminateRun\n    {\n        internal FemPart fem;\n        readonly bool isolated=Val("CoatProfile")=="Isolated";\n        void Load(){}\n        internal Dictionary<Tag,Mesh>[] Read(bool allowShared)\n        {\n            var groups=new[]{new Dictionary<Tag,Mesh>(),new Dictionary<Tag,Mesh>(),new Dictionary<Tag,Mesh>()};\n            meshLabels.Clear();\n            var regions=new Dictionary<Tag,string>();\n            foreach(string row in File.ReadAllLines(FileAt("module-labels.tsv"),Encoding.UTF8))\n            {\n                var a=row.Split(\'\\t\');\n                int label=int.Parse(a[0]);\n                var mesh=CurrentMesh(label);\n                int side=Array.IndexOf(layerNames,a[1]);\n                Need(side>0,"BOX / FOOT");\n                meshLabels.Add(mesh.Tag,label);groups[side].Add(mesh.Tag,mesh);\n                var id=mesh.MeshCollector.Tag;\n                if(!allowShared && regions.ContainsKey(id))Need(regions[id]==a[1],"Collector 영역 혼합");\n                regions[id]=a[1];\n            }\n            Need(groups[1].Count>0,"BOX 메시 누락");\n            return groups;\n        }\n        internal void SeparateGroups()\n        {\n            var groups=Read(true);\n            var destinations=new Dictionary<Tag,Dictionary<string,List<int>>>();\n            for(int side=1;side<=2;side++)foreach(var entry in groups[side])\n            {\n                var id=entry.Value.MeshCollector.Tag;\n                int anchor=meshLabels[entry.Key];\n                string key=layerNames[side];\n                if(!destinations.ContainsKey(id))destinations.Add(id,new Dictionary<string,List<int>>());\n                if(!destinations[id].ContainsKey(key))destinations[id].Add(key,new List<int>());\n                destinations[id][key].Add(anchor);\n            }\n            bool changed=false;\n            var mgr=fem.BaseFEModel.MeshManager;\n            foreach(var section in destinations.Values)\n            {\n                bool first=true;\n                foreach(var labels in section.Values)\n                {\n                    if(first){first=false;continue;}\n                    for(int i=0;i<labels.Count;i++)\n                    {\n                        var m=CurrentMesh(labels[i]);\n                        object dest=i==0?OptCall(mgr,"MeshCollectorClone",m.MeshCollector):CurrentMesh(labels[0]).MeshCollector;\n                        Need(dest!=null,"Collector 복제 실패");\n                        m=CurrentMesh(labels[i]);\n                        OptCall(mgr,"MoveMeshToNewCollector",m,true,m.MeshCollector,dest);\n                    }\n                    changed=true;\n                }\n            }\n            if(changed)fem.BaseFEModel.UpdateFemodel();\n        }\n        readonly Dictionary<Tag,int> meshLabels=new Dictionary<Tag,int>();\n        Mesh CurrentMesh(int label)\n        {\n            using(var map=fem.BaseFEModel.FeelementLabelMap)\n            {\n                var element=map.GetElement(label);\n                Need(element!=null && element.Label==label,"현재 요소 조회 실패 · "+label);\n                var mesh=element.Mesh;\n                Need(mesh!=null && mesh.MeshCollector!=null,"현재 메시 또는 Collector 누락 · "+label);\n                return mesh;\n            }\n        }\n        // Resolve only rows enumerated by the current NX table. No external mapping file.\n        readonly Dictionary<string,string> bindings=new Dictionary<string,string>();\n        readonly Dictionary<Tag,Dictionary<string,string>> snapshots=new Dictionary<Tag,Dictionary<string,string>>();\n        readonly Dictionary<string,bool> dumped=new Dictionary<string,bool>();\n        readonly Dictionary<Tag,string> roots=new Dictionary<Tag,string>();\n        string inventoryFile,matchFile;\n        internal void BeginFields(bool check)\n        {\n            inventoryFile=FileAt(check?"thermal-fields-read.txt":"thermal-fields.txt");\n            matchFile=FileAt(check?"thermal-match-read.tsv":"thermal-match.tsv");\n            decisionFile=FileAt("thermal-choice.tsv");\n            if(!check)File.WriteAllText(FileAt("shell-optics-choices.tsv"),"layer\\tkey\\tchoice"+Environment.NewLine,Encoding.UTF8);\n            if(!check)File.WriteAllText(decisionFile,"quantity\\tdecision\\tscore\\tlayer\\tpath\\ttable\\tkey\\tbaseType\\ttype\\tlinkedDescriptor\\tunit\\n",Encoding.UTF8);\n            File.WriteAllText(inventoryFile,"",Encoding.UTF8);\n            File.WriteAllText(matchFile,"role\\tlayer\\tpath\\ttable\\tkey\\tbaseType\\ttype\\tlinkedDescriptor\\tunit\\n",Encoding.UTF8);\n        }\n        static string Canon(string s)\n        {\n            return new string(s.ToUpperInvariant().Replace("³","3").Replace("²","2").Where(c=>Char.IsLetterOrDigit(c)).ToArray());\n        }\n        static bool HasWord(string s,params string[] stems)\n        {\n            foreach(string v in stems)if(s.Contains(v))return true;\n            return false;\n        }\n        static int AxisRole(string n)\n        {\n            n=n.Replace("CONDUCTIVITY","").Replace("THERMAL","").Replace("열전도율","").Replace("열전도",""); \n            if(n.EndsWith("12")||n.EndsWith("21")||n.EndsWith("13")||n.EndsWith("31")||n.EndsWith("23")||n.EndsWith("32")||n.EndsWith("XY")||n.EndsWith("YZ")||n.EndsWith("ZX")||n.EndsWith("XZ")||n.EndsWith("YX")||n.EndsWith("ZY"))return -1;\n            for(int i=0;i<3;i++)\n            {\n                string a="XYZ"[i].ToString(),d=(i+1).ToString();\n                if(n.EndsWith(a)||n.StartsWith(a)||n.EndsWith(a+"DIRECTION")||n==d+d||n=="K"+d+d||n.EndsWith(d)&&\n                    (n.Length==1||!Char.IsDigit(n[n.Length-2])))return 3+i;\n            }\n            return 8;\n        }\n        static int SemanticRole(string n,string u,bool material)\n        {\n            if(HasWord(n,"LATENT","ENTHALPY","PHASECHANGE","잠열","TEMPERATUREDEPEND","REFERENCE","DERIVATIVE","FACTOR","SCALE","OFFSET","EXPANSION","ELECTRIC","RESISTIVITY","LIMIT","STIFFNESS","DAMPING","GRADIENT","COEFFICIENTOFTHERMAL","TOLERANCE","VOLUMETRIC"))return -1;\n            if(HasWord(n,"EMISSIV","EMITTANCE","방사율")&&!HasWord(n,"SOLAR","VISIBLE","SHORTWAVE"))return 7;\n            if(HasWord(n,"ABSORPT","SOLARABSORB","흡수율")&&!HasWord(n,"INFRARED","LONGWAVE","VISIBLE","IRABSORPT"))return 6;\n            if(!material)return HasWord(n,"THICKNESS","두께")?0:-1;\n            if(HasWord(u,"MASSDENSITY","KILOGRAMPERCUBICMETER","KGM3","GCM3")||\n                (HasWord(n,"DENSITY","밀도")&&!HasWord(n,"AREA","SURFACE","NUMBER","ENERGY","HEAT","RELATIVE"))||n=="RHO")return 1;\n            if(HasWord(u,"SPECIFICHEAT","JKGK","JKGC")||u.Contains("JOULEPERKILOGRAM")&&HasWord(u,"CELSIUS","KELVIN")||\n                HasWord(n,"SPECIFICHEAT","HEATCAPACITY","비열")||n=="CP")return 2;\n            if(HasWord(u,"THERMALCONDUCT","WMK","WMC")||u.Contains("WATTPERMETER")&&HasWord(u,"CELSIUS","KELVIN")||HasWord(n,"CONDUCTIVITY","열전도")||\n               n=="K"||n.Length>=2&&n.Length<=3&&n[0]==\'K\'&&"XYZ123".Contains(n[1].ToString()))return AxisRole(n);\n            return -1;\n        }\n        static int BandQuantity(string n)\n        {\n            if(n=="SOLARABS"||n=="SOLARALPHA"||n=="ALPHASOLAR"||n=="SOLARΑ"||n=="ΑSOLAR")return 6;\n            if(n=="IREMISS"||n=="IREPSILON"||n=="EPSILONIR"||n=="IRΕ"||n=="ΕIR")return 7;\n            return -1;\n        }\n        static string Resolve(string row)\n        {\n            var a=Columns(row);\n            bool material=a[1]=="Material";\n            string n=Canon(a[3]),kind=a[5],unit=Canon(a[7]);\n            string descriptor=Canon(a[6]);\n            if(a[0]=="CORE")\n            {\n                if(!LinkKind(kind) && (CoreControlName(n) || CoreControlName(descriptor)))return "RAD_OFF";\n                if(OpticalSlot(a) || HasWord(n+descriptor,"OPTIC","RADIATION","EMISSIV","ABSORPT","RADIATIVE","광학","방사율","흡수율","복사물성"))return "";\n            }\n            // The Space Systems Thermal shell enum is not a binary enable flag.\n            // Bind to the neutral key from the dump, even when only its descriptor\n            // contains the label. Never promote a mesh override or material field.\n            if(RadiationType(n,descriptor) && !LinkKind(kind))\n            {\n                if((a[0]!="BOX" && a[0]!="FOOT") || !CollectorTable(a[1]))return "";\n                if(a[4]=="Integer" || kind=="Integer" || kind=="Enum" ||\n                    ((a[4]=="" || a[4]=="Unknown") && (kind=="" || kind=="Unknown")))return "SHELL_RAD_TYPE";\n                return "";\n            }\n            if(!material)\n            {\n                if(a[0]!="CORE" && (a[4]=="Boolean" || kind=="Boolean"))\n                {\n                    string toggle=SideToggle(n);\n                    if(toggle=="")toggle=SideToggle(descriptor);\n                    if(toggle!="")return toggle;\n                }\n                if(a[0]!="CORE" && Inward(n+descriptor) && (OpticalSlot(a)||OpticalName(n+descriptor)||HasWord(n+descriptor,"RADIATION","EMISSIV","ABSORPT","방사율","흡수율")))return "";\n                if(OpticalSlot(a))return "12";\n                if(Radiation(n) && a[4]=="Integer")return "";\n                if(a[4]=="Boolean" && (Radiation(n)||Radiation(descriptor)||HasWord(n,"ENABLERADIATION","ACTIVATERADIATION","USERADIATION")||\n                    (a[0]!="CORE" && HasWord(n,"TOPRADIATION","RADIATIONTOP"))))return "S=1";\n            }\n            if(Auxiliary(n)||HasWord(n,"INSULATIONTHICKNESS","COATINGTHICKNESS","PAINTTHICKNESS","ADHESIVETHICKNESS","FILMTHICKNESS","SURFACEDENSITY","AREALDENSITY","AREADENSITY","RELATIVEDENSITY","NUMBERDENSITY"))return "";\n            if(kind=="PhysicalMaterial"||a[4]=="PhysicalMaterial"||kind=="Material")return "10";\n            if(kind=="CoordinateSystem"&&HasWord(n+descriptor,"MATERIAL","THERMAL","재료"))return "9";\n            if(kind=="NamedPropertyTable")\n            {\n                if(String.IsNullOrEmpty(a[6]))return "";\n                string desc=Canon(a[6])+n;\n                if(a[0]=="CORE"?desc.Contains("SHELL")&&!desc.Contains("SOLID"):desc.Contains("SOLID")&&!desc.Contains("SHELL"))return "";\n                if(HasWord(desc,"PHYSICAL","SHELL","SOLID","SECTION"))return "11";\n                return "";\n            }\n            if(a[4]=="Boolean"||a[4]=="Integer")\n            {\n                n+=descriptor;\n                // Integer enumerations are not binary flags unless their own metadata says so.\n                if(HasWord(n,"TEMPERATURE","DEPENDENT","TABLE","NONLINEAR","INTERPOLAT","INHERIT","VARIABLE","CURVE","FUNCTION","ANISOTROP","RADIATIONMODEL"))return "";\n                bool binary=HasWord(n,"DISABLE","ENABLE","ACTIVATE","SWITCH","ONOFF","ACTIVE","활성","DEFINED","INCLUDE")||n.StartsWith("USE");\n                bool group=HasWord(n,"THERMAL","OPTIC","HEATTRANSFER","열물성");\n                if(!group&&SemanticRole(n,"",material)<0)return "";\n                if(!binary && !HasWord(n,"CONTROL","PROPERTY","PROPERTIES","OVERRIDE","APPLY"))return "";\n                if(a[4]=="Integer" && !HasWord(n,"ENABLE","SWITCH","ONOFF","ACTIVATE"))return "";\n                if(HasWord(n,"ORTHOTROP","DIRECTIONAL")&&a[0]!="CORE")return "";\n                return HasWord(n,"DISABLE","INACTIVE","NOTDEFINED")?"S=0":"S=1";\n            }\n            if(!material && (a[1].StartsWith("Catalog/")||OpticalName(Canon(a[1]+a[2]))) &&\n               (a[4]=="Double"||a[4]=="Real"||a[4]=="ScalarFieldWrapper"||a[4]=="FieldWrapper"||a[4]=="FieldExpression"))\n            {\n                int shortRole=BandQuantity(n);\n                if(shortRole<0 && SemanticRole(n,"",false)<0)shortRole=BandQuantity(descriptor);\n                if(shortRole>0)return shortRole.ToString(CultureInfo.InvariantCulture);\n            }\n            if(a[4]=="FieldWrapper"||a[4]=="FieldExpression")\n            {\n                int optical=SemanticRole(n,"",false);\n                if(optical<0)optical=SemanticRole(descriptor,"",false);\n                return optical==6?"6":optical==7?"7":"";\n            }\n            if(HasWord(a[4],"Array","Vector","Matrix","Complex","Table")||\n                !(a[4]=="Double"||a[4].StartsWith("Scalar")||a[4]=="Real"))return "";\n            if(HasWord(n,"LATENT","ENTHALPY","PHASECHANGE","잠열"))return "";\n            int role=SemanticRole(n,unit,material);\n            int alt=SemanticRole(descriptor,"",material);\n            if(role<0 && alt>=0 && !HasWord(n,"OFFSET","LIMIT","TEMPERATURE","REFERENCE","FACTOR","MULTIPLIER","SCALE"))role=alt;\n            if(role==8 && alt>=3 && alt<=5)role=alt;\n            int byName=SemanticRole(n,"",material),byUnit=SemanticRole("",unit,material);\n            if(byName>=0 && byUnit>=0 && byName!=byUnit && !(byName>=3 && byName<=5 && byUnit==8))return "";\n            return role<0?"":role.ToString(CultureInfo.InvariantCulture);\n        }\n        string UnitHint(BasePropertyTable t,string k,ref string b)\n        {\n            try\n            {\n                Unit u=null;\n                if(b=="ScalarFieldWrapper" || b=="FieldWrapper")\n                {\n                    var expression=t.GetScalarFieldWrapperPropertyValue(k).GetExpression();\n                    if(expression!=null){u=expression.Units;b="ScalarFieldWrapper";}\n                }\n                else if(b.StartsWith("Scalar")||b=="Double")\n                {\n                    double v;t.GetBaseScalarWithDataPropertyValue(k,out v,out u);\n                }\n                if(u!=null)return u.Measure+" "+u.TypeName+" "+u.Abbreviation;\n            }\n            catch(NXException e){if(StopNX(e))throw;}\n            catch(Exception ex){if(StopNX(ex))throw; /* NX may expose the unit only after activation. */}\n            return "";\n        }\n        void Inventory(BasePropertyTable t)\n        {\n            var live=new Dictionary<string,string>();\n            var pt=t as NXOpen.CAE.PropertyTable;\n            string origin;\n            if(!roots.TryGetValue(t.Tag,out origin))origin="Material";\n            var lines=new List<string>();\n            for(int i=0;i<t.GetPropertyCount();i++)\n            {\n                string k=t.GetPropertyNameByIndex(i);\n                if(String.IsNullOrWhiteSpace(k)||live.ContainsKey(k))continue;\n                string b="",kind="",desc="";\n                try{b=t.GetBasePropertyType(k).ToString();}\n                catch(NXException e){if(StopNX(e) || pt==null)throw;}\n                if(pt!=null)\n                {\n                    try{kind=pt.GetPropertyType(k).ToString();}\n                    catch(NXException e){if(StopNX(e))throw;}\n                    try{desc=pt.GetPropertyDescriptorName(k)??"";}\n                    catch(NXException e){if(StopNX(e))throw;}\n                }\n                if(kind=="")kind=b;\n                if(b==""||b=="Unknown")b=kind;\n                // Do not fetch inactive optical scalar values merely to guess units.\n                // Solar/IR are dimensionless. Their active setters/readback run after switches.\n                var hint=origin=="Material" && !HasWord(Canon(k+desc),"RADIATION","OPTIC","ABSORPT","EMISSIV","광학","흡수율","방사율")\n                    ?UnitHint(t,k,ref b):"";\n                string row=String.Join("\\t",new[]{activeLayer,origin,t.DescriptorNeutralName,k,b,kind,desc,hint}.Select(v=>Cell(v)).ToArray());\n                live.Add(k,row);\n                if(!dumped.ContainsKey(row)){dumped.Add(row,true);lines.Add(row);}\n            }\n            if(lines.Count!=0)\n            {\n                long start=new FileInfo(inventoryFile).Length;\n                File.AppendAllLines(inventoryFile,lines.ToArray(),Encoding.UTF8);\n                var matched=new List<string>();\n                using(var stream=File.OpenRead(inventoryFile))\n                {\n                    stream.Position=start;\n                    using(var reader=new StreamReader(stream,Encoding.UTF8))\n                    foreach(string expected in lines)\n                    {\n                        string row=reader.ReadLine();\n                        Need(row==expected,"P46-IO · NX 덤프 기록 불일치");\n                        string role=Resolve(row);\n                        bindings[row]=role;\n                        if(role!="")matched.Add(role+"\\t"+row);\n                    }\n                }\n                if(matched.Count!=0)File.AppendAllLines(matchFile,matched.ToArray(),Encoding.UTF8);\n            }\n            snapshots[t.Tag]=live;\n            choices[t.Tag]=new Dictionary<int,string>();\n        }\n        string Role(BasePropertyTable t,string k)\n        {\n            string id,role;\n            if(!snapshots[t.Tag].TryGetValue(k,out id)||!bindings.TryGetValue(id,out role))return "";\n            return role;\n        }\n        // A key can contain embedded line separators. Keep its original spelling for\n        // all NX calls. Percent-encode delimiters and \'%\' for on-disk TSV only.\n        static string Cell(string text)\n        {\n            if(String.IsNullOrEmpty(text))return "";\n            var b=new StringBuilder();\n            foreach(char c in text)\n            {\n                if(c==\'%\'||Char.IsControl(c)||c==\'\\u2028\'||c==\'\\u2029\'||c==\'\\ufeff\'||Char.IsSurrogate(c))\n                    b.Append(c<256?"%":"%u").Append(((int)c).ToString(c<256?"X2":"X4",CultureInfo.InvariantCulture));\n                else b.Append(c);\n            }\n            return b.ToString();\n        }\n        static string Raw(string cell)\n        {\n            if(cell.IndexOf(\'%\')<0)return cell;\n            var b=new StringBuilder();\n            for(int i=0;i<cell.Length;i++)\n            {\n                if(cell[i]!=\'%\'){b.Append(cell[i]);continue;}\n                int size=cell[i+1]==\'u\'?4:2;\n                if(size==4)i++;\n                b.Append((char)int.Parse(cell.Substring(i+1,size),NumberStyles.HexNumber,CultureInfo.InvariantCulture));\n                i+=size;\n            }\n            return b.ToString();\n        }\n        static string[] Columns(string row)\n        {\n            var v=row.Split(\'\\t\');\n            if(v.Length!=8)throw new InvalidDataException("NX 덤프 저장 결과가 손상되었습니다.");\n            for(int i=0;i<v.Length;i++)v[i]=Raw(v[i]);\n            return v;\n        }\n        static readonly string[] labels={"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","흡수율","방사율","열전도","재료 좌표계","재료","단면","광학"};\n        static bool Auxiliary(string n)\n        {\n            return HasWord(n,"MINIMUM","MAXIMUM","LOWERBOUND","UPPERBOUND","LIMIT","REFERENCE","FACTOR","SCALING","SCALE","OFFSET","MULTIPLIER","RATIO","TOLERANCE","DERIVATIVE","GRADIENT","TEMPERATUREDEPEND","ELECTRIC","LATENT","ENTHALPY","PHASECHANGE","RESISTIVITY","EXPANSION","잠열","보정계수");\n        }\n        static int Specificity(string s,int role)\n        {\n            if(s=="")return 0;\n            // These are semantic qualifiers, never keys passed to the NX API.\n            if(HasWord(s,"ALTERNATE","ALTERNATIVE","SECONDARY","AUXILIARY","OPTIONAL","DEFAULT","ESTIMATE","AVERAGE","EFFECTIVE","INITIAL","BACKUP","OTHER","DEPRECATED","DUMMY","TESTONLY"))return 1;\n            if(role==10)\n            {\n                if(s=="MATERIAL"||s=="PHYSICALMATERIAL"||s=="재료")return 6;\n                if(HasWord(s,"MATERIAL")&&!HasWord(s,"COATING","ADHESIVE","PAINT","INSULATION","FIBER","MATRIX","FILLER"))return 4;\n                return 0;\n            }\n            if(role==9)\n            {\n                if(HasWord(s,"MATERIAL","재료")&&HasWord(s,"COORD","CSYS","ORIENTATION","좌표"))return 6;\n                if(HasWord(s,"THERMAL","재료","MATERIAL"))return 4;\n                return 0;\n            }\n            if(role==11||role==12)\n            {\n                if(role==12&&HasWord(s,"THERMOOPTIC","RADIATIVE"))return 6;\n                if(role==11&&HasWord(s,"PHYSICAL","SECTION"))return 6;\n                return 3;\n            }\n            if(SemanticRole(s,"",role>=1 && role<=5||role==8)!=role)return 0;\n            if(role==0)\n            {\n                if(HasWord(s,"SHELL","ELEMENT","MEMBRANE","표피"))return 6;\n                if(s=="THICKNESS"||s=="두께")return 5;\n                return 3;\n            }\n            if(role==1)\n            {\n                if(s=="MASSDENSITY"||s=="질량밀도")return 6;\n                if(s=="DENSITY"||s=="RHO"||s=="밀도")return 5;\n            }\n            if(role==2)\n            {\n                if(s=="SPECIFICHEAT"||s=="SPECIFICHEATCAPACITY"||s=="비열")return 6;\n                if(s=="CP"||s=="HEATCAPACITY")return 5;\n            }\n            if(role==3||role==4||role==5||role==8)\n            {\n                var tail=s.Replace("THERMAL","").Replace("CONDUCTIVITY","").Replace("열전도율","").Replace("열전도","").Replace("DIRECTION","").Replace("AXIS","");\n                if((tail==""||tail.Length<=2)&&s.Contains("THERMAL"))return 6;\n                if(tail.Length<=3)return 5;\n            }\n            if(role==6&&HasWord(s,"SOLAR","SHORTWAVE","태양"))return 6;\n            if(role==7&&HasWord(s,"INFRARED","IREMISS","LONGWAVE","적외선"))return 6;\n            return 3;\n        }\n        static int Score(string[] a,int role)\n        {\n            string n=Canon(a[3]),d=Canon(a[6]),u=Canon(a[7]);\n            int primary=Specificity(n,role);\n            if(BandQuantity(n)==role)primary=5;\n            int desc=d==n?0:Specificity(d,role);\n            int physical=SemanticRole("",u,true);\n            bool compatible=physical==role||physical==8 && role>=3&&role<=5;\n            int rank=Math.Max(primary,desc);\n            // A physical quantity alone is weaker evidence than a named field.\n            return ((role==6||role==7)&&a[0]!="CORE"&&Outward(n+d)?1000:0)+rank*100+(primary==rank&&rank>0?15:0)+(desc>=3&&primary>=3?10:0)\n                +(compatible?8:0)+(a[4]=="ScalarFieldWrapper"?2:0);\n        }\n        readonly Dictionary<string,int> scores=new Dictionary<string,int>();\n        readonly Dictionary<string,bool> logged=new Dictionary<string,bool>();\n        readonly Dictionary<Tag,Dictionary<int,string>> choices=new Dictionary<Tag,Dictionary<int,string>>();\n        string decisionFile;\n        bool HasRole(BasePropertyTable t,string id)\n        {\n            return t!=null && snapshots[t.Tag].Keys.Any(k=>Role(t,k)==id);\n        }\n        string Match(BasePropertyTable t,int role)\n        {\n            if(t==null)return null;\n            var cached=choices[t.Tag];\n            string hit;\n            if(cached.TryGetValue(role,out hit))return hit;\n            string code=role.ToString(CultureInfo.InvariantCulture);\n            int best=-1;\n            var winners=new List<string>();\n            var candidates=new List<string>();\n            foreach(var field in snapshots[t.Tag])\n            {\n                if(Role(t,field.Key)!=code)continue;\n                string id=field.Value;\n                int rank;\n                if(!scores.TryGetValue(id,out rank))scores[id]=rank=Score(Columns(id),role);\n                candidates.Add(field.Key);\n                if(rank<best)continue;\n                if(rank>best){winners.Clear();best=rank;}\n                winners.Add(field.Key);\n            }\n            string winner=winners.Count==1?winners[0]:null;\n            if(candidates.Count>1)\n            {\n                var notes=new List<string>();\n                foreach(string k in candidates)\n                {\n                    var id=snapshots[t.Tag][k];\n                    string state=k==winner?"selected":winners.Contains(k)?"tie":"skipped";\n                    string line=labels[role]+"\\t"+state+"\\t"+scores[id]+"\\t"+id;\n                    if(logged.ContainsKey(line))continue;\n                    logged.Add(line,true);notes.Add(line);\n                }\n                if(notes.Count!=0)File.AppendAllLines(decisionFile,notes.ToArray(),Encoding.UTF8);\n            }\n            if(winners.Count>1 && role!=6 && role!=7)\n                throw new Exception("P46-"+code+" "+activeLayer+" "+labels[role]+" 후보 동점 "+winners.Count+"개 · thermal-choice.tsv");\n            cached[role]=winner;\n            return winner;\n        }\n        void Switches(BasePropertyTable t,bool set)\n        {\n            Inventory(t);\n            var done=new Dictionary<string,bool>();\n            for(;;)\n            {\n                bool changed=false;\n                foreach(string k in snapshots[t.Tag].Keys)\n                {\n                    var role=Role(t,k);\n                    if(done.ContainsKey(k))continue;\n                    if(role=="RAD_OFF")\n                    {\n                        DisableCoreRadiation(t,k,Columns(snapshots[t.Tag][k]),set);\n                        done.Add(k,true);changed=true;break;\n                    }\n                    if(role=="TOP_ON" || role=="BOTTOM_OFF")\n                    {\n                        bool enabled=role=="TOP_ON";\n                        if(set && t.GetBooleanPropertyValue(k)!=enabled)t.SetBooleanPropertyValue(k,enabled);\n                        Need(t.GetBooleanPropertyValue(k)==enabled,"셸 단면 Radiation 설정 불일치 · "+k);\n                        menuTables[t.Tag]=true;\n                        if(enabled)NoteTop(t,k);\n                        done.Add(k,true);changed=true;break;\n                    }\n                    if(!role.StartsWith("S="))continue;\n                    int v=int.Parse(role.Substring(2),CultureInfo.InvariantCulture);\n                    var kind=snapshots[t.Tag][k].Split(\'\\t\')[4];\n                    if(kind=="Boolean")\n                    {\n                        Need(v==0||v==1,"Boolean 제어값 오류 · "+k);\n                        if(set && t.GetBooleanPropertyValue(k)!=(v==1))t.SetBooleanPropertyValue(k,v==1);\n                        Need(t.GetBooleanPropertyValue(k)==(v==1),"제어값 불일치 · "+k);\n                        if(activeLayer!="CORE" && roots.ContainsKey(t.Tag) && CoreControlName(Canon(k)))menuTables[t.Tag]=true;\n                    }\n                    else\n                    {\n                        Need(kind=="Integer","지원하지 않는 제어 형식 · "+kind);\n                        int before=t.GetIntegerPropertyValue(k);\n                        Need(before==0||before==1,"비이진 정수 제어값 보존 · "+k);\n                        if(set && before!=v)t.SetIntegerPropertyValue(k,v);\n                        Need(t.GetIntegerPropertyValue(k)==v,"제어값 불일치 · "+k);\n                    }\n                    done.Add(k,true);\n                    Log("CONTROL "+k+"="+v);\n                    changed=true;break;\n                }\n                // Activate the collector before resolving its side. The numeric\n                // Radiation Type selector has priority over a legacy Radiation menu.\n                if(!changed && activeLayer!="CORE" && t is NXOpen.CAE.PropertyTable)\n                {\n                    string selector=TypeSelector(t);\n                    if(selector!=null && !done.ContainsKey(selector))\n                    {\n                        SetShellTop(t,selector,set);\n                        done.Add(selector,true);\n                        Inventory(t);\n                        continue;\n                    }\n                    foreach(var pair in snapshots[t.Tag])\n                    {\n                        string k=pair.Key;\n                        if(done.ContainsKey(k)||Role(t,k)!="")continue;\n                        if(!OpticalMenu(t,k,Columns(pair.Value),set))continue;\n                        done.Add(k,true);changed=true;break;\n                    }\n                }\n                if(!changed)break;\n                Inventory(t);\n            }\n        }\n        readonly Dictionary<int,Unit> siCache=new Dictionary<int,Unit>();\n        Unit SI(int i)\n        {\n            if(i==6||i==7)return null;\n            if(i>=3)i=3;\n            if(!siCache.ContainsKey(i))siCache[i]=UnitFor(i);\n            return siCache[i];\n        }\n        Unit UnitFor(int i)\n        {\n            if(i==6||i==7)return null;\n            if(i==0)return fem.UnitCollection.GetBase("Length");\n            string[] names=i==1?new[]{"KilogramPerCubicMeter","KilogramPerMeterCubed","kg/m3","kg/m³"}:\n                i==2?new[]{"JoulePerKilogramCelsius","JoulePerKilogramKelvin","JoulePerKilogramDegreeCelsius","J/(kg·K)","J/(kg*K)","J/kg/K","J/(kg*C)"}:\n                new[]{"WattPerMeterCelsius","WattPerMeterKelvin","WattPerMeterDegreeCelsius","W/(m·K)","W/(m*K)","W/m/K","W/(m*C)"};\n            foreach(string name in names)\n            {\n                try{Unit u=fem.UnitCollection.FindObject(name);if(u!=null)return u;}catch(NXException e){if(StopNX(e))throw;}\n                catch(ArgumentException){}\n            }\n            foreach(Unit u in fem.UnitCollection.ToArray())\n                if(names.Any(a=>Norm(a)==Norm(u.TypeName??"")||Norm(a)==Norm(u.Abbreviation??"")))return u;\n            throw new Exception("SI 단위를 찾지 못함 · "+names[0]);\n        }\n        double OpticalExpression(BasePropertyTable t,string key,string kind,double value,bool set)\n        {\n            bool wrap=kind=="FieldWrapper";\n            string access=wrap?"FieldWrapper":t.GetType().GetMethod("GetScalarFieldPropertyValue")!=null?"ScalarField":"BaseScalarField";\n            if(set)\n            {\n                // Create a dimensionless constant rather than editing a field\n                // shared with a different side. Preserve all other properties.\n                object expression=OptCall(fem.FieldManager,"CreateFieldExpression",R(value),null);\n                object data=wrap?OptCall(fem.FieldManager,"CreateFieldWrapper",expression):expression;\n                Need(data!=null,"광학 상수 필드 생성 실패 · "+key);\n                OptCall(t,"Set"+access+"PropertyValue",key,data);\n            }\n            object saved=OptCall(t,"Get"+access+"PropertyValue",key);\n            Need(saved!=null,"광학 상수 필드 누락 · "+key);\n            if(wrap)saved=OptCall(saved,"GetField");\n            Need(saved!=null,"광학 상수 누락 · "+key);\n            string raw=OptCall(saved,"GetFieldExpressionString") as string;\n            double result;\n            Need(double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out result)&&\n                result>=0 && result<=1,"광학 필드 수치 확인 실패 · "+key);\n            return result;\n        }\n        double Scalar(BasePropertyTable t,int i,double value,bool set,bool builder=false)\n        {\n            string key=Match(t,i);\n            if(key==null)throw new Exception("자동 매칭 실패 · "+new[]{"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","태양흡수율","IR 방사율","등방성 열전도"}[i]);\n            Unit want=SI(i),actual=null;\n            string kind=snapshots[t.Tag][key].Split(\'\\t\')[4];\n            double result;\n            // Some NX descriptors expose ScalarFieldWrapper as the generic FieldWrapper.\n            // Resolve its expression only once the selected field is active.\n            if(kind=="FieldWrapper")UnitHint(t,key,ref kind);\n            if((i==6||i==7) && (kind=="FieldWrapper"||kind=="FieldExpression"))\n                result=OpticalExpression(t,key,kind,value,set);\n            else if(kind=="ScalarFieldWrapper")\n            {\n                if(set)\n                {\n                    // Keep NX\'s expression and its dependencies on a new material builder.\n                    // Do not edit a shared expression on a pre-existing section.\n                    Expression current=null;\n                    if(builder)\n                    {\n                        try\n                        {\n                            var wrapper=t.GetScalarFieldWrapperPropertyValue(key);\n                            if(wrapper!=null)current=wrapper.GetExpression();\n                        }\n                        catch(KeyNotFoundException){}\n                        catch(NXException ex){if(StopNX(ex))throw;}\n                    }\n                    if(current!=null)\n                    {\n                        try{fem.Expressions.EditWithUnits(current,want,R(value));}\n                        catch(NXException ex){if(StopNX(ex))throw;current=null;}\n                    }\n                    if(current==null)t.SetScalarFieldWrapperPropertyValue(key,fem.FieldManager.CreateScalarFieldWrapperWithExpression(\n                        fem.Expressions.CreateSystemExpressionWithUnits(R(value),want)));\n                }\n                var expr=t.GetScalarFieldWrapperPropertyValue(key).GetExpression();\n                actual=expr.Units;\n                result=expr.GetValueUsingUnits(Expression.UnitsOption.Expression);\n            }\n            else if(want==null && kind=="Double")\n            {\n                if(set)t.SetDoublePropertyValue(key,value);\n                result=t.GetDoublePropertyValue(key);\n            }\n            else\n            {\n                if(set)t.SetBaseScalarWithDataPropertyValue(key,value,want);\n                t.GetBaseScalarWithDataPropertyValue(key,out result,out actual);\n            }\n            if(want!=null)\n            {\n                Need(actual!=null,"단위 확인 실패 · "+key);\n                result=fem.UnitCollection.Convert(actual,want,result);\n            }\n            Need(Math.Abs(result-value)<=1e-7*Math.Max(1e-8,Math.Abs(value)),"물성 불일치 · "+key);\n            Log(key+"="+R(result));\n            return result;\n        }\n        double[] Thermal(BasePropertyTable t,double[] a,int side,bool set)\n        {\n            Switches(t,set);\n            if(side==0 && Match(t,3)==null && Match(t,4)!=null && Match(t,5)!=null)\n            {\n                var common=Match(t,8);\n                if(common!=null)\n                {\n                    string id=snapshots[t.Tag][common];\n                    choices[t.Tag][3]=common;\n                    File.AppendAllText(matchFile,"3 (X with Y,Z)\\t"+id+Environment.NewLine,Encoding.UTF8);\n                }\n            }\n            bool iso=side!=0 || (Match(t,3)==null && Match(t,8)!=null);\n            if(side==0 && iso)Need(a[3]==a[4] && a[4]==a[5],"코어 Y/Z 필드가 필요합니다.");\n            int[] ids=iso?new[]{1,2,8}:new[]{1,2,3,4,5};\n            foreach(int i in ids)Need(Match(t,i)!=null,"필수 물성 자동 매칭 실패 · "+new[]{"두께","밀도","비열","열전도 X","열전도 Y","열전도 Z","","","등방성 열전도"}[i]+" · thermal-fields.txt");\n            var measured=new double[6];\n            foreach(int i in ids)\n            {\n                double actual=Scalar(t,i,a[i==8?3:i],set,set);\n                if(i==8)measured[3]=measured[4]=measured[5]=actual;\n                else measured[i]=actual;\n            }\n            return measured;\n        }\n        PhysicalMaterial CurrentMaterial(Tag id)\n        {\n            if(!isolated)return NXOpen.Utilities.NXObjectManager.Get(id) as PhysicalMaterial;\n            // On a repeated name, pick only our already-committed material from this FEM.\n            // No global OM lookup or stale builder item from another collector.\n            var items=OptCall(fem.MaterialManager.PhysicalMaterials,"ToArray") as Array;\n            if(items!=null)foreach(var obj in items)\n            {\n                var mat=obj as PhysicalMaterial;\n                if(mat!=null && mat.Tag==id)return mat;\n            }\n            return null;\n        }\n        PhysicalMaterial CreateMaterial(int side,double[] a,string name)\n        {\n            var b=fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder(\n                side==0?PhysicalMaterial.Type.Orthotropic:PhysicalMaterial.Type.Isotropic);\n            try\n            {\n                b.ItemName=name;\n                Thermal(b.ItemPropertyTable,a,side,true);\n                var mat=b.Commit() as PhysicalMaterial;\n                Need(mat!=null,"NX 재료 생성 실패 · "+name);\n                return mat;\n            }\n            finally{b.Destroy();}\n        }\n        // Read(false) has already checked every QUAD\'s outward normal. On both\n        // layers the irradiated side is the positive normal (Top), never Bottom.\n        static bool Inward(string n)\n        {\n            return n.StartsWith("BACK")||HasWord(n,"BOTTOM","BACKSIDE","BACKFACE","NEGATIVEFACE","NEGATIVENORMAL","INNERSIDE","INNERFACE","REARSIDE","INSIDEFACE","뒷면","안쪽","하면");\n        }\n        static bool Outward(string n)\n        {\n            return HasWord(n.Replace("OPTIC",""),"TOP","FRONTSIDE","FRONTFACE","POSITIVEFACE","POSITIVENORMAL","OUTERSIDE","OUTERFACE","앞면","상면","외면")&&!Inward(n);\n        }\n        // Only classify keys obtained from this table\'s live NX inventory.\n        // Radiation at a 3D volume is off. A shell\'s outward side remains active.\n        static bool CoreControlName(string name)\n        {\n            switch(SideKey(name))\n            {\n                case "RADIATION": case "ENABLERADIATION": case "RADIATIONENABLED":\n                case "RADIATIONENABLE": case "ACTIVATERADIATION": case "USERADIATION":\n                case "INCLUDERADIATION": case "RADIATIONONOFF": case "RADIATIONACTIVE":\n                case "RADIATIONSWITCH": case "RADIATIONOPTION": case "RADIATIONSELECTION":\n                case "RADIATIONCHECKBOX": case "RADIATIONFLAG": case "RADIATIONON":\n                case "복사": case "복사활성화": case "복사사용": case "복사포함":\n                case "라디에이션": case "방사": case "방사사용":\n                    return true;\n                default:return false;\n            }\n        }\n        static bool OffValue(string value)\n        {\n            switch(Canon(value??""))\n            {\n                case "OFF":case "NONE":case "NO":case "DISABLED":case "FALSE":\n                case "NORADIATION":case "꺼짐":case "없음":case "아니오":\n                case "미사용":case "사용안함":case "비활성":case "비활성화":return true;\n                default:return false;\n            }\n        }\n        readonly Dictionary<Tag,List<string>> coreControls=new Dictionary<Tag,List<string>>();\n        readonly List<string> corePaths=new List<string>();\n        string appliedCore;\n        int controlledCore;\n        void DisableCoreRadiation(BasePropertyTable t,string key,string[] row,bool set)\n        {\n            string type=row[5];\n            string error="코어 Radiation 해제 확인 실패 · "+key;\n            if(row[4]=="Boolean" || type=="Boolean")\n            {\n                if(set && t.GetBooleanPropertyValue(key))t.SetBooleanPropertyValue(key,false);\n                Need(!t.GetBooleanPropertyValue(key),error);\n            }\n            else if(type=="Integer" || row[4]=="Integer")\n            {\n                var choices=OptionsFor(t,key);\n                int index=-1;\n                for(int i=0;i<choices.Length;i++)if(OffValue(choices[i]))\n                {\n                    Need(index<0,error+" · OFF 후보 중복");index=i;\n                }\n                int actual=t.GetIntegerPropertyValue(key);\n                // Explicit binary enable switch only. Do not guess an enum index.\n                if(choices.Length==0 && (actual==0||actual==1) &&\n                    HasWord(Canon(key),"ENABLERADIATION","USERADIATION","RADIATIONENABLE","RADIATIONONOFF","복사사용"))index=0;\n                Need(index>=0,error+" · OFF 선택 항목 없음");\n                if(set && actual!=index)t.SetIntegerPropertyValue(key,index);\n                Need(t.GetIntegerPropertyValue(key)==index,error);\n            }\n            else\n            {\n                string api=type=="StringArray" || row[4]=="StringArray"?"StringArray":\n                    type=="String"?"String":type=="ExtMenu"?"ExtMenu":null;\n                Need(api!=null,error+" · "+type);\n                var current=MenuRead(t,key,api);\n                if(set && !(current.Length==1 && OffValue(current[0])))\n                {\n                    var off=OptionsFor(t,key).Where(v=>OffValue(v)).ToArray();\n                    Need(off.Length==1,error+" · OFF 선택 항목 확인 필요");\n                    object value=api=="StringArray"?(object)off:off[0];\n                    OptCall(t,"Set"+api+"PropertyValue",key,value);\n                }\n                var saved=MenuRead(t,key,api);\n                Need(saved.Length==1 && OffValue(saved[0]),error);\n            }\n            menuTables[t.Tag]=true;\n            List<string> paths;\n            if(!coreControls.TryGetValue(t.Tag,out paths))coreControls.Add(t.Tag,paths=new List<string>());\n            string path=Cell(row[1])+"/"+Cell(key);\n            if(!paths.Contains(path))paths.Add(path);\n        }\n        void CoreStatus(List<NXOpen.CAE.PropertyTable> tables,BasePropertyTable material,Mesh mesh,bool set)\n        {\n            var keys=new List<string>();\n            foreach(var t in tables)if(coreControls.ContainsKey(t.Tag))keys.AddRange(coreControls[t.Tag]);\n            if(material!=null&&coreControls.ContainsKey(material.Tag))keys.AddRange(coreControls[material.Tag]);\n            keys.Sort(StringComparer.Ordinal);\n            string state=keys.Count==0?"NOT_EXPOSED":"OFF",detail=String.Join(" | ",keys.ToArray());\n            if(keys.Count>0)controlledCore++;\n            corePaths.Add(state+"\\t"+detail);\n            if(!set)File.AppendAllText(diagFile,"CORE\\t"+mesh.MeshCollector.Tag+"\\t"+mesh.Tag+"\\t0\\t"+state+\n                "\\t"+detail+Environment.NewLine,Encoding.UTF8);\n        }\n        void CheckCoreRadiation(bool set,bool reopen)\n        {\n            corePaths.Sort(StringComparer.Ordinal);\n            string proof=String.Join("\\n",corePaths.ToArray());\n            if(set){appliedCore=proof;return;}\n            string path=FileAt("core-radiation.tsv");\n            if(reopen)appliedCore=File.ReadAllText(path,Encoding.UTF8);\n            Need(appliedCore==proof,"코어 Radiation 항목 또는 해제 상태가 변경되었습니다.");\n            if(!reopen)File.WriteAllText(path,proof,Encoding.UTF8);\n        }\n        static bool OpticalName(string n)\n        {\n            return HasWord(n,"OPTIC","RADIATIVE","광학","SOLARABSOR","IREMISS","INFRAREDEMISS","RADIATIONPROPERTY","RADIATIONPROPERTIES","복사물성");\n        }\n        static bool OpticalSlot(string[] a)\n        {\n            if(!LinkKind(a[5]))return false;\n            string name=Canon(a[3]+a[6]);\n            if(HasWord(name,"SENSOR","LENS","COORDINATESYSTEM","TRANSMISSIONMODEL","REFLECTIVITYTABLE"))return false;\n            return OpticalName(name) || HasWord(name,"RADIATIONTOP","RADIATIONBOTTOM","TOPRADIATION","BOTTOMRADIATION") || (HasWord(name,"TOP","BOTTOM","상면","하면") && OpticalName(Canon(a[2])));\n        }\n        // Match the live menu, not a reference such as "Top Optical Property".\n        // The solver may include its group in the neutral name or in the descriptor.\n        static string SideKey(string n)\n        {\n            foreach(string prefix in new[]{"THERMOOPTICALPROPERTIES","THERMOOPTICALPROPERTY",\n                "THERMALOPTICALPROPERTIES","THERMOOPTICAL","OPTICALPROPERTIES","2DSHELL","SHELL","복사광학물성"})\n                if(n.StartsWith(prefix,StringComparison.Ordinal))n=n.Substring(prefix.Length);\n            return n;\n        }\n        static bool CollectorTable(string origin)\n        {\n            return origin=="Collector" || origin=="Builder" ||\n                origin.StartsWith("Collector/",StringComparison.Ordinal) ||\n                origin.StartsWith("Builder/",StringComparison.Ordinal);\n        }\n        static bool RadiationType(string name,string descriptor)\n        {\n            return SideKey(name)=="RADIATIONTYPE" || SideKey(descriptor)=="RADIATIONTYPE";\n        }\n        string TypeSelector(BasePropertyTable t)\n        {\n            string origin;\n            if((activeLayer!="BOX" && activeLayer!="FOOT") ||\n                !roots.TryGetValue(t.Tag,out origin) || !CollectorTable(origin) ||\n                linkedOptics.ContainsKey(t.Tag))return null;\n            string candidate=null;\n            foreach(string key in snapshots[t.Tag].Keys)\n            {\n                if(Role(t,key)!="SHELL_RAD_TYPE")continue;\n                if(SideKey(Canon(key))=="RADIATIONTYPE")return key;\n                Need(candidate==null,"Radiation Type 후보 중복 · "+origin);\n                candidate=key;\n            }\n            return candidate;\n        }\n        const int ShellTopType=1;\n        void SetShellTop(BasePropertyTable t,string key,bool set)\n        {\n            activity=activeLayer+" · "+roots[t.Tag]+" · "+key;\n            int before=t.GetIntegerPropertyValue(key),actual=before;\n            if(set && before!=ShellTopType)\n            {\n                t.SetIntegerPropertyValue(key,ShellTopType);\n                actual=t.GetIntegerPropertyValue(key);\n                RecordOption(t,key,"Radiation Type "+before+" -> "+actual);\n            }\n            Need(actual==ShellTopType,activity+" · Radiation Type 확인 실패 · 기대 1 / 실제 "+actual);\n            NoteTop(t,key+"="+actual.ToString(CultureInfo.InvariantCulture));\n        }\n        static bool Radiation(string n)\n        {\n            switch(SideKey(n))\n            {\n                case "RADIATIONTYPE":\n                case "RADIATION":case "RADIATIONSIDE":case "RADIATIONFACES":case "RADIATIONSIDES":\n                case "RADIATIONOPTION":case "RADIATIONSELECTION":case "RADIATIONFACE":case "RADIATIONSURFACE":\n                case "RADIATIONSURFACES":case "RADIATIONSIDESELECTION":case "RADIATIONFACESELECTION":\n                case "RADIATIONSIDEOPTION":case "RADIATIONDIRECTION":case "RADIATIONMENU":case "RADIATINGFACES":\n                case "복사":case "복사면":case "복사방향":case "방사면":case "방사":case "라디에이션":return true;\n                default:return false;\n            }\n        }\n        // Optional APIs differ between NX table types. Only the key read by Inventory\n        // and a choice actually returned by NX may be sent to a menu setter.\n        static object OptCall(object target,string method,params object[] args)\n        {\n            try\n            {\n                return target.GetType().InvokeMember(method,System.Reflection.BindingFlags.InvokeMethod|\n                    System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.Public,null,target,args);\n            }\n            catch(System.Reflection.TargetInvocationException e){throw e.InnerException??e;}\n        }\n        static string[] OptionsFor(BasePropertyTable t,string key)\n        {\n            try{return OptCall(t,"GetStringArrayPropertyValueChoices",key) as string[]??new string[0];}\n            catch(MissingMethodException){}\n            catch(ArgumentException){}\n            catch(NXException e){if(StopNX(e))throw;}\n            return new string[0];\n        }\n        readonly Dictionary<Tag,bool> menuTables=new Dictionary<Tag,bool>();\n        readonly Dictionary<Tag,bool> unresolved=new Dictionary<Tag,bool>();\n        readonly Dictionary<Tag,bool> linkedOptics=new Dictionary<Tag,bool>();\n        readonly Dictionary<Tag,int> opticalOwners=new Dictionary<Tag,int>();\n        readonly Dictionary<string,Tag> shellCards=new Dictionary<string,Tag>();\n        // These references live for one collector editor only.\n        readonly Dictionary<string,NamedPropertyTable> localCards=new Dictionary<string,NamedPropertyTable>();\n        int independentCards;\n        readonly Dictionary<Tag,Dictionary<string,double>> writtenOptics=new Dictionary<Tag,Dictionary<string,double>>();\n        // Tags are valid only within this FEM session. Do not retain a builder-owned proxy.\n        NamedPropertyTable LiveCard(Tag id)\n        {\n            if(isolated)\n            {\n                var items=OptCall(fem.ModelingObjectPropertyTables,"ToArray") as Array;\n                if(items!=null)foreach(var value in items)\n                {\n                    var found=value as NamedPropertyTable;\n                    if(found!=null && found.Tag==id)return found;\n                }\n                throw new Exception("현재 FEM의 광학 원본 카드 누락 · "+id);\n            }\n            var card=NXOpen.Utilities.NXObjectManager.Get(id) as NamedPropertyTable;\n            Need(card!=null && card.Tag==id,"광학 카드 재조회 실패 · "+id);\n            return card;\n        }\n        readonly List<string> opticalPaths=new List<string>();\n        static bool LinkKind(string kind)\n        {\n            return kind=="NamedPropertyTable"||kind=="NamedPropertyTableArray"||kind=="Reference"||kind=="ReferenceArray";\n        }\n        bool LinkedSide(BasePropertyTable t,string[] row)\n        {\n            if(OpticalSlot(row))return true;\n            if(!LinkKind(row[5]) || activeLayer=="CORE")return false;\n            string name=Canon(row[3]);\n            if(!(name=="TOP"||name=="BOTTOM"||name=="TOPFACE"||name=="BOTTOMFACE"||name=="상면"||name=="하면"))return false;\n            return snapshots[t.Tag].Values.Any(x=>{\n                var a=Columns(x);\n                return Radiation(Canon(a[3]))||Radiation(Canon(a[6]))||HasWord(Canon(a[3]),"ENABLERADIATION","USERADIATION");\n            });\n        }\n        int ActiveSides(BasePropertyTable t)\n        {\n            int sides=0;\n            foreach(string line in snapshots[t.Tag].Values)\n            {\n                var a=Columns(line);\n                if(!LinkedSide(t,a)||String.IsNullOrWhiteSpace(a[6]))continue;\n                string key=Canon(a[3]);\n                if(!Inward(key)&&!Outward(key))key=Canon(a[6]);\n                if(Inward(key))sides|=2;\n                else if(Outward(key))sides|=1;\n            }\n            return sides;\n        }\n        readonly Dictionary<Tag,string> optReason=new Dictionary<Tag,string>();\n        readonly Dictionary<Tag,string> optKey=new Dictionary<Tag,string>();\n        void MarkOptics(BasePropertyTable t,string code,string key)\n        {\n            unresolved[t.Tag]=true;\n            optReason[t.Tag]=code;optKey[t.Tag]=key;\n        }\n        void RecordOption(BasePropertyTable t,string k,string value)\n        {\n            File.AppendAllText(FileAt("shell-optics-choices.tsv"),activeLayer+"\\t"+Cell(k)+"\\t"+Cell(value)+Environment.NewLine,Encoding.UTF8);\n        }\n        bool RadiationIndex(BasePropertyTable t,string k,bool set)\n        {\n            // Do not assume a numerical value for Top. A dormant selector may\n            // expose no list at all. Only probe the staged document, and require\n            // a unique mode with a live outward slot and no live inward slot.\n            int before=t.GetIntegerPropertyValue(k);\n            int initial=ActiveSides(t);\n            var choices=OptionsFor(t,k);\n            var tests=new List<int>();\n            for(int j=0;j<choices.Length;j++)\n            {\n                RecordOption(t,k,choices[j]);\n                if(IsTopChoice(Canon(choices[j]??"")))tests.Add(j);\n            }\n            if(choices.Length>0)\n            {\n                // A descriptor can stay visible after its face was disabled.\n                // Use the named selector and re-read the exact selected value.\n                if(tests.Count!=1){MarkOptics(t,tests.Count>1?"AMBIGUOUS":"CONTROL",k);return false;}\n                if(set && before!=tests[0])t.SetIntegerPropertyValue(k,tests[0]);\n                Need(t.GetIntegerPropertyValue(k)==tests[0],"Radiation TOP 선택 불일치 · "+k);\n                NoteTop(t,k);return true;\n            }\n            if(initial==1)\n            {\n                NoteTop(t,k);\n                RecordOption(t,k,before+" TOP active");\n                return true;\n            }\n            // Only try alternate modes on a populated table in the disposable native\n            // probe. Match its observations to this exact layer and starting state.\n            string probeKey=activeLayer+"\\t"+Cell(t.DescriptorNeutralName)+"\\t"+Cell(k)+"\\t"+before+"\\t"+initial+"\\t";\n            bool trial=roots[t.Tag]=="NativeProbe";\n            if(set && initial!=0 && !trial)\n            {\n                string evidence=FileAt(Path.Combine("optnative","radiation-top.tsv"));\n                int observed=-1;\n                if(File.Exists(evidence) && File.Exists(FileAt(Path.Combine("optnative","Native.ok"))))\n                foreach(string line in File.ReadAllLines(evidence,Encoding.UTF8))\n                {\n                    if(!line.StartsWith(probeKey,StringComparison.Ordinal))continue;\n                    int v;\n                    Need(int.TryParse(line.Substring(probeKey.Length),out v) && v>=0 && v<=4 &&\n                        (observed<0 || observed==v),"Radiation 탐색 결과 불일치 · "+k);\n                    observed=v;\n                }\n                if(observed>=0)\n                {\n                    t.SetIntegerPropertyValue(k,observed);\n                    Inventory(t);\n                    Need(t.GetIntegerPropertyValue(k)==observed && ActiveSides(t)==1,"Radiation TOP 재현 실패 · "+k);\n                    NoteTop(t,k);return true;\n                }\n            }\n            if(!set || !trial && (initial!=0 || HasRole(t,"6") || HasRole(t,"7")))\n            {MarkOptics(t,"CONTROL",k);return false;}\n            for(int candidate=0;candidate<=4;candidate++)tests.Add(candidate);\n            int selected=-1;bool tied=false;\n            foreach(int candidate in tests)\n            {\n                if(candidate==before)continue;\n                bool fatal=false;\n                try\n                {\n                    t.SetIntegerPropertyValue(k,candidate);\n                    if(t.GetIntegerPropertyValue(k)!=candidate)continue;\n                    Inventory(t);\n                    int sides=ActiveSides(t);\n                    RecordOption(t,k,candidate+" activeSides="+sides);\n                    if(sides==1)\n                    {\n                        if(selected>=0)tied=true;\n                        selected=candidate;\n                    }\n                }\n                catch(NXException e){if(StopNX(e)){fatal=true;throw;}}\n                catch(ArgumentException){}\n                finally\n                {\n                    if(!fatal)\n                    {\n                        if(t.GetIntegerPropertyValue(k)!=before)t.SetIntegerPropertyValue(k,before);\n                        Inventory(t);\n                        Need(t.GetIntegerPropertyValue(k)==before && ActiveSides(t)==initial,"복사 설정 복원 실패 · "+k);\n                    }\n                }\n            }\n            if(tied || selected<0){MarkOptics(t,tied?"AMBIGUOUS":"CONTROL",k);return false;}\n            t.SetIntegerPropertyValue(k,selected);\n            Inventory(t);\n            Need(t.GetIntegerPropertyValue(k)==selected && ActiveSides(t)==1,"외면 선택 확인 실패 · "+k);\n            if(trial)File.AppendAllText(FileAt("radiation-top.tsv"),probeKey+selected+Environment.NewLine,Encoding.UTF8);\n            NoteTop(t,k);\n            return true;\n        }\n        // A shell\'s TOP is defined by its own checked normal, including the lower shell.\n        static string SideToggle(string key)\n        {\n            string n=SideKey(key).Replace("ENABLED","").Replace("ENABLE","").Replace("ACTIVATE","")\n                .Replace("INCLUDE","").Replace("ONLY","").Replace("FACE","").Replace("SIDE","");\n            switch(n)\n            {\n                case "RADIATIONTOP":case "TOPRADIATION":case "RADIATIONONTOP":case "RADIATETOP":\n                case "상면복사":case "복사상면":case "상면방사":return "TOP_ON";\n                case "RADIATIONBOTTOM":case "BOTTOMRADIATION":case "RADIATIONONBOTTOM":case "RADIATEBOTTOM":\n                case "하면복사":case "복사하면":case "하면방사":return "BOTTOM_OFF";\n                default:return "";\n            }\n        }\n        readonly Dictionary<Tag,List<string>> topControls=new Dictionary<Tag,List<string>>();\n        readonly List<string> shellRadiation=new List<string>();\n        string appliedTops;\n        void NoteTop(BasePropertyTable t,string key)\n        {\n            menuTables[t.Tag]=true;\n            List<string> paths;\n            if(!topControls.TryGetValue(t.Tag,out paths))topControls.Add(t.Tag,paths=new List<string>());\n            string path=Cell(roots[t.Tag])+"/"+Cell(key);\n            if(!paths.Contains(path))paths.Add(path);\n        }\n        void ShellStatus(List<NXOpen.CAE.PropertyTable> tables)\n        {\n            var paths=new List<string>();\n            // A mesh override does not prove the collector\'s own selection.\n            foreach(var t in tables)if(topControls.ContainsKey(t.Tag) &&\n                (roots[t.Tag].StartsWith("Builder") || roots[t.Tag].StartsWith("Collector")))\n                paths.AddRange(topControls[t.Tag]);\n            paths.Sort(StringComparer.Ordinal);\n            string status=tables.Any(t=>unresolved.ContainsKey(t.Tag))?"UNCONFIRMED":\n                paths.Count==0?"NOT_EXPOSED":"TOP";\n            shellRadiation.Add(activeLayer+"\\t"+status+"\\t"+String.Join(" | ",paths.ToArray()));\n        }\n        void CheckShellRadiation(bool set,bool reopen)\n        {\n            shellRadiation.Sort(StringComparer.Ordinal);\n            string proof=String.Join("\\n",shellRadiation.ToArray());\n            if(set){appliedTops=proof;return;}\n            string path=FileAt("shell-radiation.tsv");\n            if(reopen)appliedTops=File.ReadAllText(path,Encoding.UTF8);\n            Need(proof==appliedTops,"셸 Radiation TOP 선택 항목이 갱신 또는 재열기 후 변경되었습니다.");\n            if(!reopen)File.WriteAllText(path,proof,Encoding.UTF8);\n        }\n        static bool IsTopChoice(string n)\n        {\n            return n=="TOP"||n=="TOPONLY"||n=="TOPSIDE"||n=="TOPSIDEONLY"||n=="TOPFACEONLY"||\n                n=="TOPSURFACE"||n=="FRONT"||n=="상면"||n=="윗면"||n=="상면만"||n=="TOPFACE";\n        }\n        static string[] MenuRead(BasePropertyTable t,string k,string api)\n        {\n            object value=OptCall(t,"Get"+api+"PropertyValue",k);\n            return api=="StringArray"?(value as string[]??new string[0]):new[]{value as string??""};\n        }\n        // Read the actual selection even on NX releases that do not publish choices.\n        // Derive the exterior token only from an explicit Top/Bottom selection.\n        static string TopToken(string[] current)\n        {\n            if(current==null || current.Length==0 || current.Length>2)return null;\n            if(current.Length==2)\n            {\n                for(int i=0;i<2;i++)\n                    if(IsTopChoice(Canon(current[i]??"")) && Canon(current[1-i]??"")=="BOTTOM")return current[i];\n                return null;\n            }\n            string raw=(current[0]??"").Trim(),key=Canon(raw);\n            if(IsTopChoice(key))return raw;\n            if((key=="TOPANDBOTTOM"||key=="TOPBOTTOM") && raw.StartsWith("Top",StringComparison.OrdinalIgnoreCase))\n                return raw.Substring(0,3);\n            if((key=="BOTTOMANDTOP"||key=="BOTTOMTOP") && raw.EndsWith("Top",StringComparison.OrdinalIgnoreCase))\n                return raw.Substring(raw.Length-3);\n            if(key=="상면및하면"||key=="상면하면")return raw.Substring(0,2);\n            return null;\n        }\n        static string[] TryMenu(BasePropertyTable t,string k,string api)\n        {\n            try{return MenuRead(t,k,api);}\n            catch(MissingMethodException){}\n            catch(ArgumentException){}\n            catch(NotSupportedException){}\n            catch(NXException ex){if(StopNX(ex))throw;}\n            return null;\n        }\n        bool DirectTop(BasePropertyTable t,string k,string api,string[] current,bool set)\n        {\n            string token=TopToken(current);\n            if(token==null)return false;\n            if(current.Length!=1 || !IsTopChoice(Canon(current[0])))\n            {\n                Need(set,"저장한 Collector의 Radiation이 Top이 아닙니다 · "+k+" · "+String.Join(" / ",current));\n                // A display string and the exact option token can differ in case\n                // or wording. Prefer the unique token supplied by the live menu.\n                string[] options=OptionsFor(t,k);\n                if(options.Length!=0)\n                {\n                    var matches=options.Where(x=>!String.IsNullOrWhiteSpace(x)&&IsTopChoice(Canon(x))).ToArray();\n                    if(matches.Length!=1)return false;\n                    token=matches[0];\n                }\n                object value=api=="StringArray"?(object)new[]{token}:token;\n                OptCall(t,"Set"+api+"PropertyValue",k,value);\n                string[] check=MenuRead(t,k,api);\n                Need(check.Length==1 && IsTopChoice(Canon(check[0]??"")),"Collector Radiation TOP 재확인 실패 · "+k);\n                RecordOption(t,k,api+" · "+String.Join(" / ",current)+" -> "+check[0]);\n            }\n            NoteTop(t,k);return true;\n        }\n        bool OpticalMenu(BasePropertyTable t,string k,string[] row,bool set)\n        {\n            if(row[1]=="Material"||!(t is NXOpen.CAE.PropertyTable))return false;\n            string key=Canon(k),desc=Canon(row[6]);\n            bool rad=Radiation(key)||Radiation(desc);\n            if(rad)\n            {\n                // Skip integer type fields handled above and identically named\n                // controls on cards, native discovery copies or individual meshes.\n                if(RadiationType(key,desc) && (!CollectorTable(row[1]) || linkedOptics.ContainsKey(t.Tag) ||\n                    Role(t,k)=="SHELL_RAD_TYPE" || row[4]=="Integer" || row[5]=="Integer"))return false;\n                if(TypeSelector(t)!=null)return false;\n            }\n            bool type=HasWord(key,"TYPE","MODEL","유형")&&OpticalName(key+desc+Canon(row[2]));\n            if((!rad&&!type)||Inward(key+desc)||LinkKind(row[5]))return false;\n            string api=row[5]=="ExtMenu"||row[4]=="ExtMenu"?"ExtMenu":\n                row[5]=="StringArray"||row[4]=="StringArray"?"StringArray":\n                row[5]=="String"||row[4]=="String"?"String":null;\n            bool number=api==null && (row[5]=="Integer"||row[4]=="Integer");\n            if(api==null&&!number&&(row[5]=="Unknown"||row[5]=="Menu"))api="ExtMenu";\n            if(api==null && !number)return false;\n            string[] current=api==null?null:TryMenu(t,k,api);\n            if(rad)\n            {\n                activity="Thermo-Optical Properties · Radiation · "+k;\n                if(current!=null && DirectTop(t,k,api,current,set))return true;\n                // Some CAE tables advertise Integer/String but expose the selected\n                // display text only via GetExtMenuPropertyValue.\n                if(api!="ExtMenu" && api!="StringArray")\n                {\n                    string[] text=TryMenu(t,k,"ExtMenu");\n                    if(text!=null && DirectTop(t,k,"ExtMenu",text,set))return true;\n                    if(current==null && text!=null && !number){current=text;api="ExtMenu";}\n                }\n                if(api=="ExtMenu" && current==null)\n                {\n                    api="String";current=TryMenu(t,k,api);\n                    if(current!=null && DirectTop(t,k,api,current,set))return true;\n                }\n                if(number)return RadiationIndex(t,k,set);\n            }\n            if(current==null){if(rad)MarkOptics(t,"CONTROL",k);return false;}\n            var choices=OptionsFor(t,k);\n            var eligible=new List<string>();\n            foreach(string v in choices)\n            {\n                if(String.IsNullOrEmpty(v))continue;\n                string n=Canon(v);\n                RecordOption(t,k,v);\n                if(rad?IsTopChoice(n):\n                    (HasWord(n,"ADVANCED","고급")&&!HasWord(n,"NON","WAVELENGTH")||n=="GRAY"||n=="GREY"||n=="회색"))eligible.Add(v);\n            }\n            if(eligible.Count!=1)\n            {\n                if(rad)MarkOptics(t,eligible.Count>1?"AMBIGUOUS":"CONTROL",k);\n                return false;\n            }\n            string selected=eligible[0];\n            if(set && (rad || Array.IndexOf(current,selected)<0))\n            {\n                object value=api=="StringArray"?(object)new[]{selected}:selected;\n                OptCall(t,"Set"+api+"PropertyValue",k,value);\n            }\n            var final=MenuRead(t,k,api);\n            if(rad)\n            {\n                Need(final.Length==1 && final[0]==selected,"셸 Radiation TOP 단독 선택 실패 · "+k);\n                NoteTop(t,k);\n            }\n            else\n            {\n                Need(Array.IndexOf(final,selected)>=0,"광학 제어값 불일치 · "+k);\n                menuTables[t.Tag]=true;\n            }\n            return true;\n        }\n        // This runs in an independent journal on a disposable FEM. No commits or saves.\n        void NativeSlots(NXOpen.CAE.PropertyTable t,List<string> types,int depth=0)\n        {\n            if(t==null || depth>3)return;\n            roots[t.Tag]="NativeProbe";\n            try{Switches(t,true);}\n            catch(NXException ex){if(StopNX(ex))throw;Inventory(t);}\n            foreach(var field in snapshots[t.Tag].Values)\n            {\n                var row=Columns(field);\n                string type=row[6];\n                if(row[5]=="NamedPropertyTable" && HasWord(Canon(row[3]+type),"THERMOOPTICALPROPERT","THERMALOPTICALPROPERT","광학물성"))\n                {\n                    var nested=t.GetNamedPropertyTablePropertyValue(row[3]);\n                    if(nested!=null && OpticalControlTable(nested,row[3],type))\n                    {\n                        NativeSlots(nested.PropertyTable,types,depth+1);\n                        continue;\n                    }\n                }\n                if(LinkedSide(t,row)&&!Inward(Canon(row[3]))&&!String.IsNullOrWhiteSpace(type)&&!types.Contains(type))types.Add(type);\n            }\n        }\n        internal void ProbeNative()\n        {\n            BeginFields(false);activeLayer="BOX";\n            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);\n            var pairs=new List<string>();\n            var types=new List<string>();\n            var used=new Dictionary<int,bool>();\n            var prior=new Dictionary<Tag,bool>();\n            foreach(object collection in new object[]{fem.ModelingObjectPropertyTables,fem.PhysicalPropertyTables})\n            {\n                Array items=null;\n                try{items=OptCall(collection,"ToArray") as Array;}\n                catch(MissingMethodException){}\n                catch(NXException ex){if(StopNX(ex))throw;Log("Optical inventory "+ex.Message);}\n                if(items==null)continue;\n                foreach(object obj in items)\n                {\n                    var card=obj as NamedPropertyTable;\n                    if(card==null)continue;\n                    prior[card.Tag]=true;\n                    string d=CatalogMetadata(card,"DescriptorType"),lang=CatalogMetadata(card,"LanguageName"),s=CatalogMetadata(card,"SolverName");\n                    string pair=Cell(lang)+"\\t"+Cell(s);\n                    if(!String.IsNullOrWhiteSpace(lang)&&!String.IsNullOrWhiteSpace(s)&&!pairs.Contains(pair))pairs.Add(pair);\n                    if(OpticalName(Canon(d??""))&&!types.Contains(d))types.Add(d);\n                    var p=card.GetType().GetProperty("Label");\n                    if(p!=null)used[Convert.ToInt32(p.GetValue(card,null),CultureInfo.InvariantCulture)]=true;\n                }\n            }\n            string fallback=Cell(solver)+"\\t"+Cell(solver);\n            if(!pairs.Contains(fallback))pairs.Add(fallback);\n            if(!String.IsNullOrWhiteSpace(analysis))\n            {\n                string combined=Cell(solver+" - "+analysis)+"\\t"+Cell(solver);\n                if(!pairs.Contains(combined))pairs.Add(combined);\n            }\n            if(File.Exists(FileAt("module-labels.tsv")))try\n            {\n                Load();var groups=Read(true);\n                for(int i=1;i<=2;i++)foreach(var tag in groups[i].Keys)\n                {\n                    activeLayer=layerNames[i];\n                    var mesh=CurrentMesh(meshLabels[tag]);\n                    var editor=Editor(mesh);\n                    try\n                    {\n                        if(editor!=null)NativeSlots(editor.PropertyTable,types);\n                        NativeSlots(mesh.MeshCollector.ElementPropertyTable,types);\n                        NativeSlots(mesh.ElementPropertyTable,types);\n                    }\n                    finally{if(editor!=null)editor.Destroy();}\n                    break;\n                }\n            }\n            catch(OperationCanceledException){throw;}\n            catch(Exception ex){if(StopNX(ex))throw;Log("Optical slots "+ex.Message);}\n            activeLayer="BOX";\n            // Public UI object types are candidates only. Field keys always come from Inventory.\n            foreach(string name in new[]{"Thermo-Optical Properties - Advanced","Thermo-Optical Properties-Advanced"})\n                if(!types.Contains(name))types.Insert(0,name);\n            if(File.Exists(FileAt("optical-descriptors.txt")))foreach(string line in File.ReadAllLines(FileAt("optical-descriptors.txt"),Encoding.UTF8))\n            {\n                string name=Raw(line);\n                if(!String.IsNullOrWhiteSpace(name)&&!types.Contains(name))types.Add(name);\n            }\n            int label=1;var rows=new List<string>();\n            foreach(string d in types.Take(32))\n            foreach(string pair in pairs.Take(8))\n            {\n                if(rows.Count!=0)break;\n                string[] a=pair.Split(\'\\t\');\n                while(used.ContainsKey(label))label++;\n                foreach(int id in new[]{0,label})try\n                {\n                    var item=fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable(d,Raw(a[0]),Raw(a[1]),\n                        "PLP_"+Guid.NewGuid().ToString("N").Substring(0,8),id);\n                    if(item==null||prior.ContainsKey(item.Tag))continue;\n                    prior[item.Tag]=true;used[label++]=true;\n                    if(!ValidPrototype(item,true))break;\n                    string type=CatalogMetadata(item,"DescriptorType"),lang=CatalogMetadata(item,"LanguageName"),s=CatalogMetadata(item,"SolverName");\n                    if(String.IsNullOrWhiteSpace(type)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(s))break;\n                    string row=Cell(type)+"\\t"+Cell(lang)+"\\t"+Cell(s)+"\\t3";\n                    if(rows.Contains(row))break;\n                    rows.Add(row);\n                    if(rows.Count==1)\n                    {\n                        // Some factories accept the original display type but not the returned neutral identifier.\n                        File.WriteAllText(FileAt("optical-factory.tsv"),Cell(d)+"\\t"+pair+"\\t3"+Environment.NewLine,Encoding.UTF8);\n                        ExportPrototype(item);\n                    }\n                    break;\n                }\n                catch(NXException ex){if(StopNX(ex))throw;Log("Optical probe "+d+" / "+id+" NX "+ex.ErrorCode+" "+ex.Message);}\n                catch(ArgumentException ex){Log("Optical probe "+d+" "+ex.Message);}\n            }\n            File.WriteAllLines(FileAt("optical-types.tsv"),rows.ToArray(),Encoding.UTF8);\n        }\n        // Only executed by the isolated optprobe journal. Imported models are\n        // never saved, and the assignment run receives descriptor metadata only.\n        static string CatalogMetadata(NamedPropertyTable item,string name)\n        {\n            var prop=item.GetType().GetProperty(name);\n            return prop==null?"":(prop.GetValue(item,null) as string??"");\n        }\n        internal void ProbeCatalog()\n        {\n            string catalog=Val("OpticalCatalog");\n            Need(File.Exists(catalog),"NX 광학 카탈로그 없음");\n            BeginFields(false);\n            activeLayer="BOX";\n            var ids=new Dictionary<Tag,bool>();\n            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))\n            {\n                var prior=obj as NamedPropertyTable;\n                if(prior!=null)ids[prior.Tag]=true;\n            }\n            var manager=OptCall(fem,"NewThermoOpticalPropMgr");\n            Need(manager!=null,"NX 광학 관리자 없음");\n            try{OptCall(manager,"ImportFromXml",catalog);}\n            finally{OptCall(manager,"Destroy");}\n            var types=new List<string>();\n            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))\n            {\n                var item=obj as NamedPropertyTable;\n                if(item==null||ids.ContainsKey(item.Tag))continue;\n                try\n                {\n                    string d=CatalogMetadata(item,"DescriptorType"),lang=CatalogMetadata(item,"LanguageName"),\n                        solver=CatalogMetadata(item,"SolverName");\n                    if(String.IsNullOrWhiteSpace(d)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(solver))continue;\n                    string row=Cell(d)+"\\t"+Cell(lang)+"\\t"+Cell(solver)+"\\t3";\n                    if(types.Contains(row))continue;\n                    if(ValidPrototype(item,true))types.Add(row);\n                }\n                catch(NXException ex){if(StopNX(ex))throw;Log("광학 카탈로그 항목 조회 실패 · "+ex.Message);}\n            }\n            File.WriteAllLines(FileAt("optical-types.tsv"),types.ToArray(),Encoding.UTF8);\n        }\n        static string OpticalDescriptor(NamedPropertyTable card)\n        {\n            var prop=card.GetType().GetProperty("DescriptorType");\n            return (prop==null?null:prop.GetValue(card,null) as string)??card.PropertyTable.DescriptorNeutralName??"";\n        }\n        NamedPropertyTable CloneOptical(NamedPropertyTable source)\n        {\n            if(source==null)return null;\n            NamedPropertyTable copy;\n            try{cardAttempts++;copy=OptCall(fem.ModelingObjectPropertyTables,"CopyModelingObjectPropertyTable",source) as NamedPropertyTable;}\n            catch(MissingMethodException){return null;}\n            catch(NXException e){if(StopNX(e))throw;RecordCard("COPY_FAIL",OpticalDescriptor(source),"","",0,e);return null;}\n            if(copy==null)return null;\n            Need(copy!=null && copy.Tag!=source.Tag && copy.PropertyTable.Tag!=source.PropertyTable.Tag,"광학 카드 분리 실패");\n            return copy;\n        }\n        // Model-type descriptors and the keys on a property table are different\n        // namespaces. Keep the native language and solver for every candidate.\n        sealed class CardType\n        {\n            internal string type,language,solver;\n            internal CardType(string d,string l,string s){type=d;language=l;solver=s;}\n        }\n        readonly List<CardType> opticalTypes=new List<CardType>();\n        readonly List<Tag> prototypes=new List<Tag>();\n        readonly Dictionary<int,bool> labelsUsed=new Dictionary<int,bool>();\n        bool examinedCards,seedTried;\n        int cardAttempts,cardError;\n        string cardFailure;\n        static void Candidate(List<CardType> list,string d,string lang,string solver)\n        {\n            if(String.IsNullOrWhiteSpace(d)||String.IsNullOrWhiteSpace(lang)||String.IsNullOrWhiteSpace(solver))return;\n            if(!list.Any(v=>v.type==d && v.language==lang && v.solver==solver))list.Add(new CardType(d,lang,solver));\n        }\n        static bool SafeTemplate(BasePropertyTable t)\n        {\n            // A different coating may carry independent wavelength, transmission\n            // or specular data. Only borrow its descriptor, not those values.\n            for(int i=0;i<t.GetPropertyCount();i++)\n            {\n                string k=Canon(t.GetPropertyNameByIndex(i)??"");\n                if(HasWord(k,"TRANSMISS","TRANSMIT","SPECULAR","WAVELENGTH","BRDF","투과","정반사"))return false;\n            }\n            return true;\n        }\n        bool ValidPrototype(NamedPropertyTable item,bool activate)\n        {\n            if(item==null||item.PropertyTable==null)return false;\n            var table=item.PropertyTable;\n            if(!roots.ContainsKey(table.Tag))roots[table.Tag]="Catalog/"+OpticalDescriptor(item);\n            try\n            {\n                if(activate)Switches(table,true);\n                else if(!snapshots.ContainsKey(table.Tag))Inventory(table);\n                return !unresolved.ContainsKey(table.Tag)&&Match(table,6)!=null&&Match(table,7)!=null;\n            }\n            catch(NXException e){if(StopNX(e))throw;return false;}\n        }\n        void ExportPrototype(NamedPropertyTable item)\n        {\n            // Export just one new, uniquely named optical object. Never transfer\n            // the full factory catalog or user-defined objects between FEMs.\n            string path=FileAt("optical-seed.xml");\n            if(File.Exists(path)||item==null)return;\n            object manager=null;\n            try\n            {\n                string name=CatalogMetadata(item,"Name");\n                if(!name.StartsWith("PLP_",StringComparison.Ordinal))return;\n                manager=OptCall(fem,"NewThermoOpticalPropMgr");\n                if(manager==null)return;\n                OptCall(manager,"Export",path,new NamedPropertyTable[]{item});\n            }\n            catch(Exception e)\n            {\n                if(e is OperationCanceledException||StopNX(e))throw;\n                if(File.Exists(path))File.Delete(path);\n                Log("광학 XML 내보내기 생략 · "+e.Message);\n            }\n            finally{if(manager!=null)OptCall(manager,"Destroy");}\n        }\n        NamedPropertyTable ImportPrototype()\n        {\n            string path=FileAt("optical-seed.xml");\n            if(seedTried||!File.Exists(path))return null;\n            seedTried=true;\n            var keys=new Dictionary<Tag,bool>();\n            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))\n            {\n                var card=obj as NamedPropertyTable;\n                if(card!=null)keys[card.Tag]=true;\n            }\n            var manager=OptCall(fem,"NewThermoOpticalPropMgr");\n            try{OptCall(manager,"ImportFromXml",path);}\n            finally{OptCall(manager,"Destroy");}\n            var fresh=new List<NamedPropertyTable>();\n            foreach(var obj in (Array)OptCall(fem.ModelingObjectPropertyTables,"ToArray"))\n            {\n                var card=obj as NamedPropertyTable;\n                if(card!=null && !keys.ContainsKey(card.Tag))fresh.Add(card);\n            }\n            Need(fresh.Count==1 && ValidPrototype(fresh[0],true),"검증된 광학 카드 한 개를 복원하지 못했습니다.");\n            var restored=fresh[0];\n            Need(opticalTypes.Any(x=>x.type==OpticalDescriptor(restored)&&x.language==CatalogMetadata(restored,"LanguageName")\n                && x.solver==CatalogMetadata(restored,"SolverName")),"복원한 광학 카드 형식 불일치");\n            prototypes.Insert(0,restored.Tag);\n            return restored;\n        }\n        void RecordCard(string action,string d,string language,string solver,int id,NXException e)\n        {\n            if(e!=null)cardError=e.ErrorCode;\n            File.AppendAllText(FileAt("optical-card-attempts.tsv"),\n                activeLayer+"\\t"+action+"\\t"+Cell(d)+"\\t"+Cell(language)+"\\t"+Cell(solver)+"\\t"+id+\n                "\\t"+(e==null?"-":e.ErrorCode.ToString(CultureInfo.InvariantCulture))+"\\t"+Cell(e==null?"":e.Message)+Environment.NewLine,Encoding.UTF8);\n        }\n        int FreeLabel()\n        {\n            int i=1;\n            while(labelsUsed.ContainsKey(i))i++;\n            return i;\n        }\n        void RememberLabel(NamedPropertyTable card)\n        {\n            var info=card.GetType().GetProperty("Label");\n            if(info!=null)labelsUsed[Convert.ToInt32(info.GetValue(card,null),CultureInfo.InvariantCulture)]=true;\n        }\n        void DiscoverCards()\n        {\n            if(examinedCards)return;\n            examinedCards=true;\n            foreach(string file in new[]{FileAt("optical-types.tsv"),FileAt("optical-factory.tsv")})\n            if(File.Exists(file))foreach(string line in File.ReadAllLines(file,Encoding.UTF8))\n            {\n                string[] p=line.Split(\'\\t\');\n                if(p.Length==4&&p[3]=="3")Candidate(opticalTypes,Raw(p[0]),Raw(p[1]),Raw(p[2]));\n            }\n            Array objects=null;\n            try{objects=OptCall(fem.ModelingObjectPropertyTables,"ToArray") as Array;}\n            catch(MissingMethodException){}\n            catch(NXException ex){if(StopNX(ex))throw;}\n            if(objects==null)return;\n            foreach(object obj in objects)\n            {\n                var item=obj as NamedPropertyTable;\n                if(item==null)continue;\n                try\n                {\n                    RememberLabel(item);\n                    string type=OpticalDescriptor(item);\n                    if(!OpticalName(Canon(type+item.PropertyTable.DescriptorNeutralName+item.PropertyTable.DescriptorSpecificName)))continue;\n                    if(!ValidPrototype(item,false))continue;\n                    string lang=CatalogMetadata(item,"LanguageName"),solver=CatalogMetadata(item,"SolverName");\n                    if(lang==""||solver==""){string a;fem.GetSolverAndAnalysisType(out solver,out a);lang=solver;}\n                    Candidate(opticalTypes,type,lang,solver);\n                    if(SafeTemplate(item.PropertyTable))prototypes.Add(item.Tag);\n                }\n                catch(NXException e){if(StopNX(e))throw;Log("광학 형식 조회 실패 · "+e.Message);}\n            }\n        }\n        const string OpticalLabel="Aluminium";\n        bool sameOptics;\n        readonly List<string> opticalNames=new List<string>();\n        NamedPropertyTable CreateOptical(CardType candidate)\n        {\n            string d=candidate.type,l=candidate.language,s=candidate.solver;\n            foreach(int id in new[]{0,FreeLabel()})\n            {\n                cardAttempts++;\n                try\n                {\n                    // Subsequent independent cards may need a temporary unique creation name.\n                    string name=shellCards.Count==0?OpticalLabel:"TMP_"+Guid.NewGuid().ToString("N").Substring(0,10);\n                    if(isolated)\n                        name=independentCards==0?OpticalLabel:OpticalLabel+"_"+activeLayer+"_"+independentCards;\n                    var card=fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable(d,l,s,name,id);\n                    RecordCard(card==null?"EMPTY":"CREATE",d,l,s,id,null);\n                    if(card==null)continue;\n                    RememberLabel(card);\n                    if(isolated)independentCards++;\n                    return card;\n                }\n                catch(NXException ex)\n                {\n                    if(StopNX(ex))throw;\n                    RecordCard("REJECT",d,l,s,id,ex);\n                }\n            }\n            return null;\n        }\n        static Array ReferenceArray(NXOpen.CAE.PropertyTable t,string k)\n        {\n            object[] args={k,null};\n            OptCall(t,"GetReferencePropertyValueArray",args);\n            return args[1] as Array;\n        }\n        static void AssignReferenceArray(NXOpen.CAE.PropertyTable t,string k,NamedPropertyTable item)\n        {\n            var method=t.GetType().GetMethod("SetReferencePropertyValueArray");\n            Need(method!=null,"광학 참조 배열 API 없음");\n            var type=method.GetParameters()[1].ParameterType.GetElementType();\n            Need(type!=null && type.IsInstanceOfType(item),"광학 참조 배열 형식 불일치");\n            Array values=Array.CreateInstance(type,1);values.SetValue(item,0);\n            OptCall(t,"SetReferencePropertyValueArray",k,values);\n        }\n        NamedPropertyTable NewOptical(string desc,string slot,NamedPropertyTable before)\n        {\n            string cache=(sameOptics?"SHELL":activeLayer)+"\\t"+Cell(slot)+"\\t"+Cell(desc)+"\\t"+(before==null?"-":before.Tag.ToString());\n            NamedPropertyTable result;\n            Tag cached;\n            if(isolated && localCards.TryGetValue(cache,out result))return result;\n            if(!isolated && shellCards.TryGetValue(cache,out cached))\n            {\n                result=LiveCard(cached);\n                Need(result.Name==OpticalLabel,"공유 광학 카드 재조회 불일치");\n                return result;\n            }\n            DiscoverCards();\n            string actual=before==null?"":OpticalDescriptor(before);\n            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);\n            bool split=HasWord(Canon(slot),"SOLAR","INFRARED","IROPTIC","SHORTWAVE","LONGWAVE","태양","적외선");\n            bool complete=before!=null && ValidPrototype(before,false);\n            bool preferAdvanced=!split && !complete && (opticalTypes.Count>0||HasWord(Canon(desc),"ADVANCED","고급"));\n            result=preferAdvanced?null:CloneOptical(before);\n            var candidates=new List<CardType>();\n            if(!split)foreach(CardType type in opticalTypes)\n                Candidate(candidates,type.type,type.language,type.solver);\n            if(!split && HasWord(Canon(desc),"ADVANCED","고급"))Candidate(candidates,desc,solver,solver);\n            if(before!=null)\n            {\n                Candidate(candidates,actual,CatalogMetadata(before,"LanguageName"),CatalogMetadata(before,"SolverName"));\n                if(OpticalName(Canon(actual)))Candidate(candidates,actual,solver,solver);\n            }\n            // Legacy slot descriptors are considered only after native types.\n            if(before==null || HasWord(Canon(desc),"ADVANCED","고급"))\n                Candidate(candidates,desc,solver,solver);\n            foreach(CardType candidate in candidates)\n            {\n                if(result!=null)break;\n                result=CreateOptical(candidate);\n            }\n            if(!split && result==null)\n            {\n                foreach(var template in prototypes)\n                {\n                    if(before!=null&&before.Tag==template)continue;\n                    result=CloneOptical(LiveCard(template));\n                    if(result!=null)break;\n                }\n                if(result==null)result=ImportPrototype();\n            }\n            if(result==null&&preferAdvanced)result=CloneOptical(before);\n            if(result==null)\n                cardFailure=before!=null||prototypes.Count>0?"COPY":candidates.Count==0?"DISCOVERY":"CREATE";\n            else if(isolated)localCards.Add(cache,result);\n            else\n            {\n                Tag created=result.Tag;\n                if(result.Name!=OpticalLabel)\n                {\n                    activity="광학 카드 이름 · "+OpticalLabel;\n                    result.SetName(OpticalLabel);\n                    result=LiveCard(created);\n                }\n                Need(result.Name==OpticalLabel,"광학 물성명 설정 실패 · "+OpticalLabel);\n                shellCards[cache]=created;\n            }\n            return result;\n        }\n        NamedPropertyTable ShellLink(NXOpen.CAE.PropertyTable t,string k,string[] row,NamedPropertyTable old,int side)\n        {\n\n            activity="광학 카드 · "+k;\n            string kind=row[5];\n            if(writing)\n            {\n                int owner;\n                if(old==null || !opticalOwners.TryGetValue(old.Tag,out owner) || owner!=side)\n                {\n                    var item=NewOptical(row[6],k,old);\n                    if(item==null && old!=null && (OpticalName(Canon(OpticalDescriptor(old))) ||\n                        Outward(Canon(k)) || old.GetType().GetProperty("DescriptorType")!=null))\n                    {\n                        // Do not modify an existing NX card in place. Its inward\n                        // or third-party consumers may not be visible in this graph.\n                        MarkOptics(t,"CARD",k);\n                        return null;\n                    }\n                    if(item!=null)\n                    {\n                        activity="광학 카드 연결 · "+k;\n                        Tag linkedId=item.Tag;\n                        if(kind=="NamedPropertyTable")t.SetNamedPropertyTablePropertyValue(k,item);\n                        else if(kind=="Reference")OptCall(t,"SetReferencePropertyValue",k,item);\n                        else if(kind=="ReferenceArray")AssignReferenceArray(t,k,item);\n                        else OptCall(t,"SetNamedPropertyTableArrayPropertyValue",k,new NamedPropertyTable[]{item});\n                        old=kind=="NamedPropertyTable"?t.GetNamedPropertyTablePropertyValue(k):\n                            kind=="Reference"?t.GetReferencePropertyValue(k) as NamedPropertyTable:\n                            kind=="ReferenceArray"?ReferenceArray(t,k).GetValue(0) as NamedPropertyTable:\n                            t.GetNamedPropertyTableArrayPropertyValue(k).FirstOrDefault(v=>v!=null);\n                        Need(old!=null && old.Tag==linkedId,"셸 광학 카드 연결 실패 · "+k);\n                    }\n                }\n            }\n            if(old==null)\n            {\n                if(row[6]!="")MarkOptics(t,"CARD",k);\n                return null;\n            }\n            int prior;\n            Need(!opticalOwners.TryGetValue(old.Tag,out prior)||prior==side||sameOptics,"광학값이 다른 셸의 카드 공유 · "+k);\n            // Anonymous split-band fields can be built into a section. Only a linked\n            // NX optical model has a separate object name.\n            if(isolated)\n                opticalNames.Add(activeLayer+"\\tNOT_CHECKED\\t"+Cell(k));\n            else if(old.GetType().Name=="ModelingObjectPropertyTable" || Outward(Canon(k)) || OpticalName(Canon(OpticalDescriptor(old))))\n            {\n                activity="광학 카드 이름 확인 · "+k;\n                string actual=old.Name;\n                Need(actual==OpticalLabel,"광학 물성명 재확인 실패 · "+k+" · "+actual);\n                opticalNames.Add(activeLayer+"\\t"+Cell(actual)+"\\t"+Cell(k));\n            }\n            opticalOwners[old.Tag]=side;\n            linkedOptics[old.PropertyTable.Tag]=true;\n            return old;\n        }\n        bool OpticalControlTable(NamedPropertyTable item,string key,string descriptor)\n        {\n            string label=Canon(key+descriptor);\n            if(Outward(label)||Inward(label)||!HasWord(label,"THERMOOPTICALPROPERT","THERMALOPTICALPROPERT","광학물성"))return false;\n            var child=item.PropertyTable;\n            if(child==null)return false;\n            for(int i=0;i<child.GetPropertyCount();i++)\n            {\n                string k=child.GetPropertyNameByIndex(i);\n                if(String.IsNullOrWhiteSpace(k))continue;\n                if(Radiation(Canon(k))||SideToggle(Canon(k))!="")return true;\n            }\n            return false;\n        }\n        void Graph(List<NXOpen.CAE.PropertyTable> tables,NXOpen.CAE.PropertyTable t,string origin)\n        {\n            if(t==null||tables.Any(v=>v.Tag==t.Tag))return;\n            tables.Add(t);roots[t.Tag]=origin;Switches(t,writing);\n            int side=Array.IndexOf(layerNames,activeLayer);\n            if(writing)Separate(t,side);\n            foreach(var pair in snapshots[t.Tag])\n            {\n                string k=pair.Key;\n                string[] row=Columns(pair.Value);\n                string kind=row[5];\n                if(!LinkKind(kind))continue;\n                bool optical=LinkedSide(t,row);\n                if(side==0 && (optical || HasWord(Canon(k+row[6]),"RADIATION","OPTIC","광학","복사물성")))continue;\n                if(optical && (unresolved.ContainsKey(t.Tag)||Inward(Canon(k+row[6]))))continue;\n                // Some collectors enumerate inactive alternative slots. Only\n                // the active descriptor may receive a new optical reference.\n                if(optical && row[6]=="" && snapshots[t.Tag].Values.Any(line=>{\n                    var other=Columns(line);\n                    return other[6]!="" && LinkedSide(t,other) && !Inward(Canon(other[3]+other[6]));\n                }))continue;\n                NamedPropertyTable entry=null;\n                if(kind=="NamedPropertyTable")entry=t.GetNamedPropertyTablePropertyValue(k);\n                else if(kind=="NamedPropertyTableArray")\n                {\n                    var entries=t.GetNamedPropertyTableArrayPropertyValue(k);\n                    if(entries!=null&&entries.Length>1)\n                    {\n                        // No implied order of sides in an unlabelled array.\n                        if(optical){MarkOptics(t,"AMBIGUOUS",k);continue;}\n                        foreach(var item in entries)if(item!=null)Graph(tables,item.PropertyTable,origin+"/"+k);\n                        continue;\n                    }\n                    if(entries!=null&&entries.Length==1)entry=entries[0];\n                }\n                else if(kind=="ReferenceArray")\n                {\n                    if(!optical)continue;\n                    var entries=ReferenceArray(t,k);\n                    if(entries!=null && entries.Length>1){MarkOptics(t,"AMBIGUOUS",k);continue;}\n                    if(entries!=null && entries.Length==1)\n                    {\n                        entry=entries.GetValue(0) as NamedPropertyTable;\n                        if(entry==null && entries.GetValue(0)!=null){MarkOptics(t,"UNSUPPORTED",k);continue;}\n                    }\n                }\n                else\n                {\n                    var reference=t.GetReferencePropertyValue(k);\n                    entry=reference as NamedPropertyTable;\n                    if(reference!=null&&entry==null){if(optical)MarkOptics(t,"UNSUPPORTED",k);continue;}\n                }\n                // The active exterior link supersedes an empty generic\n                // alternative. Never skip a populated or a split-band override.\n                if(optical && entry==null && side!=0 && !Outward(Canon(k)) &&\n                   !HasWord(Canon(k),"SOLAR","INFRARED","IROPTIC","SHORTWAVE","LONGWAVE","적외선","태양") &&\n                   snapshots[t.Tag].Values.Any(line=>{\n                       var other=Columns(line);\n                       return other[6]!=""&&LinkedSide(t,other)&&Outward(Canon(other[3]));\n                   }))continue;\n                if(optical && (entry==null || !OpticalControlTable(entry,k,row[6])))\n                    entry=ShellLink(t,k,row,entry,side);\n                if(entry!=null)\n                {\n                    if(linkedOptics.ContainsKey(t.Tag))linkedOptics[entry.PropertyTable.Tag]=true;\n                    Graph(tables,entry.PropertyTable,origin+"/"+k);\n                }\n            }\n        }\n        bool writing;\n        void AddPhysical(List<NXOpen.CAE.PropertyTable> tables,int side)\n        {\n            string solver,analysis;fem.GetSolverAndAnalysisType(out solver,out analysis);\n            foreach(var t in tables.ToArray())\n            foreach(string k in snapshots[t.Tag].Keys)\n            {\n                if(Role(t,k)!="11" || k!=Match(t,11))continue;\n                Need(t.GetPropertyType(k).ToString()=="NamedPropertyTable","카드 연결 형식 오류 · "+k);\n                if(t.GetNamedPropertyTablePropertyValue(k)!=null)continue;\n                string desc=t.GetPropertyDescriptorName(k);\n                Need(!String.IsNullOrEmpty(desc),"NX 카드 디스크립터 누락 · "+k);\n                string name="PL_"+side+"_"+Guid.NewGuid().ToString("N").Substring(0,8);\n                NamedPropertyTable item=fem.PhysicalPropertyTables.CreatePhysicalPropertyTable(desc,solver,solver,name,0);\n                Need(item!=null,"NX 카드 생성 실패 · "+desc);\n                t.SetNamedPropertyTablePropertyValue(k,item);\n                Graph(tables,item.PropertyTable,roots[t.Tag]+"/"+k);\n            }\n        }\n        string MaterialKey(NXOpen.CAE.PropertyTable t)\n        {\n            string k=Match(t,10);\n\n            return k;\n        }\n        readonly string[] layerNames={"CORE","BOX","FOOT"};\n        readonly int[] missing=new int[3];\n        readonly List<string> failures=new List<string>();\n        string activeLayer="";\n        void Issue(string message)\n        {\n            string line=activeLayer+" | "+message;\n            if(failures.Contains(line))return;\n            failures.Add(line);\n            File.AppendAllText(FileAt("panel-issues.txt"),line+Environment.NewLine,Encoding.UTF8);\n        }\n        string activity="";\n        static bool InvalidOM(Exception ex)\n        {\n            for(var e=ex;e!=null;e=e.InnerException)\n            {\n                string msg=Canon(e.Message??"");\n                if(msg.Contains("INVALIDOMDATASTRUCTURE") ||\n                   msg.Contains("OM데이터구조") && HasWord(msg,"잘못","유효하지","올바르지"))return true;\n            }\n            return false;\n        }\n        static bool StopNX(Exception ex)\n        {\n            var nx=ex as NXException;\n            return nx!=null&&nx.ErrorCode==906 || InvalidOM(ex);\n        }\n        sealed class CoatAbort:Exception\n        {\n            internal CoatAbort(string message,Exception inner):base(message,inner){}\n        }\n        internal Exception Abort(Exception error,string context)\n        {\n            if(error is CoatAbort || !InvalidOM(error))return error;\n            Exception source=error;\n            while(source.InnerException!=null && !(source is NXException))source=source.InnerException;\n            var nx=source as NXException;\n            string message=context+(activity==""?"":" · "+activity)+" · NX "+\n                (nx==null?"OM":nx.ErrorCode.ToString(CultureInfo.InvariantCulture))+" · "+source.Message;\n            string location=(activeLayer==""?"FEM":activeLayer)+" | "+message;\n            try{Issue(message);}catch(IOException){}catch(UnauthorizedAccessException){}\n            try{File.AppendAllText(FileAt("coat-om.txt"),location+Environment.NewLine+\n                error.ToString()+Environment.NewLine,Encoding.UTF8);}catch(IOException){}catch(UnauthorizedAccessException){}\n            return new CoatAbort(location+" · coat-om.txt",error);\n        }\n        void Probe(string step,System.Action operation)\n        {\n            string prior=activity;\n            activity="";\n            try{operation();}\n            catch(OperationCanceledException){throw;}\n            catch(CoatAbort){throw;}\n            catch(Exception ex)\n            {\n                if(InvalidOM(ex))throw Abort(ex,step);\n                var nx=ex as NXException;\n                if(nx!=null&&nx.ErrorCode==906)throw;\n                Issue(step+" · "+(nx==null?"":"NX "+nx.ErrorCode+" · ")+ex.Message);\n            }\n            finally{activity=prior;}\n        }\n        string diagFile;\n        void DiagnoseOptics(List<NXOpen.CAE.PropertyTable> tables,int mask,Mesh mesh)\n        {\n            string code=mask==0?"OK":mask==3?"NO_SLOT":"PARTIAL",detail="";\n            if(mask!=0)\n            {\n                foreach(var t in tables)\n                {\n                    if(optReason.ContainsKey(t.Tag)){code=optReason[t.Tag];detail=optKey[t.Tag];break;}\n                    if(linkedOptics.ContainsKey(t.Tag)&&mask==3)code="FIELDS";\n                    if((mask&1)!=0 && HasRole(t,"6") && Match(t,6)==null ||\n                       (mask&2)!=0 && HasRole(t,"7") && Match(t,7)==null)\n                    {code="AMBIGUOUS";detail=roots[t.Tag];break;}\n                    foreach(string line in snapshots[t.Tag].Values)\n                    {\n                        string[] row=Columns(line);\n                        string n=Canon(row[3]+row[6]);\n                        if(Inward(n)||Auxiliary(n))continue;\n                        int role=SemanticRole(n,"",false);\n                        if((role==6&&(mask&1)!=0||role==7&&(mask&2)!=0)&&!LinkKind(row[5])&&Role(t,row[3])=="")\n                        {code="UNSUPPORTED";detail=row[3]+" / "+row[4];}\n                        else if(code=="NO_SLOT" && LinkedSide(t,row)){code="CARD";detail=row[3];}\n                    }\n                }\n            }\n            File.AppendAllText(diagFile,activeLayer+"\\t"+mesh.MeshCollector.Tag+"\\t"+mesh.Tag+"\\t"+mask+\n                "\\t"+code+"\\t"+Cell(detail)+Environment.NewLine,Encoding.UTF8);\n        }\n        string opticalFile;\n        void Optics(List<NXOpen.CAE.PropertyTable> tables,int side,double[] a,bool set,Mesh mesh)\n        {\n            // Bulk material optics alone do not establish a radiating shell surface.\n            string[] values={"-","-"};\n            var paths=new List<string>();\n            bool blocked=tables.Any(t=>unresolved.ContainsKey(t.Tag));\n            int mask=0;\n            bool linked=tables.Any(t=>linkedOptics.ContainsKey(t.Tag));\n            bool hasLinkedQuantity=linked && tables.Any(t=>linkedOptics.ContainsKey(t.Tag) &&\n                (Match(t,6)!=null||Match(t,7)!=null));\n            for(int i=6;i<=7;i++)\n            {\n                int field=i;\n                var found=new List<BasePropertyTable>();\n                if(!blocked)foreach(var t in tables)\n                {\n                    if(Match(t,field)==null)continue;\n                    // A linked card takes precedence. A separate, single-quantity\n                    // scalar on the parent can complement a split IR/solar card.\n                    if(linked && !linkedOptics.ContainsKey(t.Tag) &&\n                       (!hasLinkedQuantity || Match(t,field==6?7:6)!=null || tables.Any(v=>linkedOptics.ContainsKey(v.Tag)&&Match(v,field)!=null)))continue;\n                    found.Add(t);\n                }\n                if(found.Count==0){mask|=1<<(field-6);continue;}\n                foreach(var candidate in found)\n                {\n                    var target=candidate;\n                    Probe(field==6?"흡수율":"방사율",delegate{\n                        var id=target.Tag;\n                        string key=Match(target,field);\n                        Dictionary<string,double> done;\n                        if(!writtenOptics.TryGetValue(id,out done))writtenOptics.Add(id,done=new Dictionary<string,double>());\n                        double earlier;\n                        bool shared=done.TryGetValue(key,out earlier);\n                        Need(!shared||earlier==a[field],"공유 광학 필드 값 충돌 · "+key);\n                        values[field-6]=R(Scalar(target,field,a[field],set&&!shared));\n                        if(set)done[key]=a[field];\n                        paths.Add((field==6?"solar=":"IR=")+Cell(roots[target.Tag])+"/"+Cell(Match(target,field)));\n                    });\n                }\n            }\n            // Linking an optical property can change an editor\'s default side.\n            // Material or optical linking can also make Radiation Type visible\n            // for the first time. Re-inventory the two actual collector tables.\n            if(set)foreach(var table in tables)\n            {\n                string origin=roots[table.Tag];\n                if(!CollectorTable(origin) || linkedOptics.ContainsKey(table.Tag))continue;\n                bool previous=topControls.ContainsKey(table.Tag);\n                if(!previous && origin!="Collector" && origin!="Builder")continue;\n                Inventory(table);\n                string selector=TypeSelector(table);\n                if(selector!=null){SetShellTop(table,selector,true);continue;}\n                if(!previous || unresolved.ContainsKey(table.Tag))continue;\n                foreach(var item in snapshots[table.Tag])\n                {\n                    var row=Columns(item.Value);\n                    if(Radiation(Canon(item.Key)) || Radiation(Canon(row[6])))\n                        OpticalMenu(table,item.Key,row,true);\n                }\n            }\n            ShellStatus(tables);\n            missing[side]|=mask;\n            if(!set)DiagnoseOptics(tables,mask,mesh);\n            paths.Sort(StringComparer.Ordinal);\n            string links=String.Join(" | ",paths.ToArray());\n            opticalPaths.Add(activeLayer+"\\t"+mask+"\\t"+links);\n            if(!set)File.AppendAllText(opticalFile,activeLayer+"\\t"+mesh.MeshCollector.Tag+"\\t"+mesh.Tag+"\\tTOP\\t"+\n                values[0]+"\\t"+values[1]+"\\t"+mask+"\\t"+links+Environment.NewLine,Encoding.UTF8);\n        }\n        string priorPaths;\n        void CheckShellPaths(bool set,bool reopen)\n        {\n            opticalPaths.Sort(StringComparer.Ordinal);\n            string current=String.Join("\\n",opticalPaths.ToArray());\n            if(set){priorPaths=current;return;}\n            string evidence=FileAt("shell-optics-links.tsv");\n            if(reopen)priorPaths=File.ReadAllText(evidence,Encoding.UTF8);\n            Need(current==priorPaths,"셸 광학 카드 연결 경로 변경 · 저장 전후 확인 필요");\n            if(!reopen)File.WriteAllText(evidence,current,Encoding.UTF8);\n        }\n        internal string OpticalStatus(){return String.Join(",",missing);}\n        // Resolve the solver-facing section before any element-local overrides.\n        // NX may expose the section only through a collector editor.\n        MeshCollectorBuilder Editor(Mesh mesh)\n        {\n            var c=mesh.MeshCollector as NXOpen.CAE.MeshCollector;\n            if(c==null)return null;\n            try\n            {\n                var mgr=(NXOpen.CAE.MeshManager)fem.BaseFEModel.MeshManager;\n                return mgr.CreateCollectorBuilder(c,c.CollectorNeutralType);\n            }\n            catch(NXException ex)\n            {\n                if(StopNX(ex))throw;\n                Log("Collector editor unavailable, checking element tables · "+ex.Message);\n                return null;\n            }\n        }\n        readonly Dictionary<Tag,int> sectionOwners=new Dictionary<Tag,int>();\n        void Separate(NXOpen.CAE.PropertyTable t,int side)\n        {\n            foreach(var slot in snapshots[t.Tag].Keys)\n                if(Role(t,slot)=="11")SeparateSlot(t,side,slot);\n        }\n        void SeparateSlot(NXOpen.CAE.PropertyTable t,int side,string k)\n        {\n            var existing=t.GetNamedPropertyTablePropertyValue(k);\n            if(existing==null)return;\n            int owner;\n            if(sectionOwners.TryGetValue(existing.Tag,out owner) && owner!=side)\n            {\n                var physical=existing as NXOpen.CAE.PhysicalPropertyTable;\n                Need(physical!=null,"층 간 공유 단면 카드 분리 불가 · "+k);\n                var copy=fem.PhysicalPropertyTables.CopyPhysicalPropertyTable(physical);\n                Need(copy!=null && copy.Tag!=existing.Tag,"층별 단면 카드 복제 실패 · "+k);\n                t.SetNamedPropertyTablePropertyValue(k,copy);\n                existing=t.GetNamedPropertyTablePropertyValue(k);\n                Need(existing!=null && existing.Tag==copy.Tag,"층별 단면 카드 연결 실패 · "+k);\n            }\n            sectionOwners[existing.Tag]=side;\n        }\n        void Link(NXOpen.CAE.PropertyTable t,string k,PhysicalMaterial m)\n        {\n            if(t.GetPropertyType(k).ToString()=="PhysicalMaterial")\n            {\n                try\n                {\n                    using(var opt=fem.NewMaterialOptions())\n                    {\n                        opt.MaterialInherited=false;\n                        opt.Material=m;\n                        t.SetPhysicalMaterialPropertyValue(k,opt);\n                    }\n                    return;\n                }\n                catch(NXException e){if(StopNX(e))throw;Log("Base material setter · "+e.Message);}\n            }\n            t.SetMaterialPropertyValue(k,false,m);\n        }\n        PhysicalMaterial Linked(NXOpen.CAE.PropertyTable t,string k,out bool inherited)\n        {\n            if(t.GetPropertyType(k).ToString()=="PhysicalMaterial")\n            {\n                try\n                {\n                    using(var opt=t.GetPhysicalMaterialPropertyValue(k))\n                    {\n                        if(opt!=null){inherited=opt.MaterialInherited;return opt.Material;}\n                    }\n                }\n                catch(NXException e){if(StopNX(e))throw;Log("Base material getter · "+e.Message);}\n            }\n            PhysicalMaterial material;\n            t.GetMaterialPropertyValue(k,out inherited,out material);\n            return material;\n        }\n        string reportFile;\n        void ApplyGroup(List<Mesh> meshes,int side,string name,double[] a,PhysicalMaterial mat,bool set,int firstLabel)\n        {\n            var first=meshes[0];\n            string collectorSelector=null;\n            bool committed=false;\n            activity="CreateCollectorBuilder";\n            var editor=Editor(first);\n            bool finished=false;\n            int initial=failures.Count;\n            try\n            {\n                bool rename=false;\n                activity="Collector · 물성 필드";\n                var group=new List<NXOpen.CAE.PropertyTable>();\n                if(editor!=null)Graph(group,editor.PropertyTable,"Builder");\n                Graph(group,first.MeshCollector.ElementPropertyTable,"Collector");\n                if(set && (!group.Any(t=>MaterialKey(t)!=null) || side!=0&&!group.Any(t=>Match(t,0)!=null)))\n                    AddPhysical(group,side);\n                bool edit=editor!=null&&group.Any(t=>roots[t.Tag].StartsWith("Builder")&&\n                    (MaterialKey(t)!=null||Match(t,0)!=null||Match(t,9)!=null||HasRole(t,"11")||HasRole(t,"12")||menuTables.ContainsKey(t.Tag)||snapshots[t.Tag].Values.Any(line=>LinkedSide(t,Columns(line)))||Match(t,6)!=null||Match(t,7)!=null));\n                var seen=new Dictionary<Tag,double>();\n                var assigned=new Dictionary<Tag,double[]>();\n                foreach(var mesh in meshes)\n                {\n                    var tables=new List<NXOpen.CAE.PropertyTable>(group);\n                    Graph(tables,mesh.ElementPropertyTable,"Mesh");\n                    if(set && (!tables.Any(t=>MaterialKey(t)!=null) || side!=0&&!tables.Any(t=>Match(t,0)!=null)))\n                        AddPhysical(tables,side);\n                    BasePropertyTable material=null;\n                    string paths="";\n                    double[] measured=null;double thickness=0;\n                    Probe("재료 연결",delegate{\n                        if(set && mat==null)return;\n                        foreach(var t in tables)\n                        {\n                            string k=MaterialKey(t);\n                            if(k==null)continue;\n                            bool local=roots[t.Tag].StartsWith("Mesh");\n                            bool inherited=false;\n                            PhysicalMaterial selected=null;\n                            if(set&&!assigned.ContainsKey(t.Tag))\n                            {\n                                // Preserve genuine inheritance. Explicit per-mesh overrides must be updated too.\n                                if(local&&material!=null)\n                                {\n                                    try{selected=Linked(t,k,out inherited);}\n                                    catch(NXException e){if(StopNX(e))throw;inherited=false;}\n                                    if(inherited)continue;\n                                }\n                                Link(t,k,mat);\n                            }\n                            selected=Linked(t,k,out inherited);\n                            if(local&&inherited&&material!=null)continue;\n                            Need(selected!=null&&!inherited&&selected.Name==name,"재료 연결 불일치 · "+roots[t.Tag]+" / "+k+" · "+name);\n                            material=selected.GetPropTable();\n                            Need(material!=null,"재료 테이블 누락 · "+name);\n                            if(!assigned.ContainsKey(t.Tag))assigned[t.Tag]=Thermal(material,a,side,false);\n                            measured=assigned[t.Tag];\n                            paths+=roots[t.Tag]+"/"+k+" ";\n                        }\n                        Need(material!=null,"Collector 및 메시의 재료 지정 필드 없음 · "+name);\n                    });\n                    if(side!=0)\n                        Probe("두께",delegate{\n                            int n=0;\n                            foreach(var t in tables)if(Match(t,0)!=null)\n                            {\n                                if(!seen.ContainsKey(t.Tag))seen[t.Tag]=Scalar(t,0,a[0],set);\n                                thickness=seen[t.Tag];n++;\n                            }\n                            Need(n!=0,"표피 두께 필드 없음");\n                        });\n                    Need(side!=0,"Unexpected solid layer");\n                    Probe("광학 카드",delegate{Optics(tables,side,a,set,mesh);});\n                    if(!set && measured!=null && failures.Count==initial)\n                        File.AppendAllText(reportFile,activeLayer+"\\t"+mesh.MeshCollector.Tag+"\\t"+mesh.Tag+"\\t"+name+"\\t"+\n                            (side==0?"-":R(thickness))+"\\t"+String.Join("\\t",measured.Skip(1).Take(5).Select(v=>R(v)).ToArray())+\n                            "\\t"+missing[side]+"\\t"+Cell(paths)+Environment.NewLine,Encoding.UTF8);\n                }\n                if(set && side!=0 && editor!=null && failures.Count==initial)\n                {\n                    // A late-appearing builder selector also requires a commit.\n                    foreach(var t in group)\n                    {\n                        if(roots[t.Tag].StartsWith("Builder") && menuTables.ContainsKey(t.Tag))edit=true;\n                        if(roots[t.Tag]=="Collector")collectorSelector=TypeSelector(t);\n                    }\n                }\n                if(set && (edit||rename) && failures.Count==initial)\n                {\n                    activity="Collector.Validate";\n                    Need(editor.Validate(),"Collector Validate 실패 · "+name);\n                    activity="Collector.Commit";\n                    editor.Commit();committed=true;\n                }\n                finished=true;\n            }\n            finally\n            {\n                if(editor!=null)\n                {\n                    if(finished){activity="Collector.Destroy";editor.Destroy();}\n                    else try{editor.Destroy();}catch(Exception cleanup){Log("Collector 정리 · "+cleanup.Message);}\n                }\n            }\n            if(committed && collectorSelector!=null)\n            {\n                // A builder commit can restore a cached side over the live element\n                // table. Reacquire by element label after the editor is destroyed.\n                var live=CurrentMesh(firstLabel).MeshCollector.ElementPropertyTable;\n                Need(live!=null,"셸 Collector ElementPropertyTable 누락");\n                roots[live.Tag]="Collector";\n                Inventory(live);\n                Need(TypeSelector(live)==collectorSelector,"Collector 커밋 후 Radiation Type 필드 변경");\n                SetShellTop(live,collectorSelector,true);\n            }\n        }\n        void CheckNames(bool set,bool reopen)\n        {\n            opticalNames.Sort(StringComparer.Ordinal);\n            if(set)return;\n            string path=FileAt(reopen?"optical-names-readback.tsv":"optical-names-updated.tsv");\n            string data="layer\\tname\\tkey"+Environment.NewLine+String.Join(Environment.NewLine,opticalNames.ToArray());\n            if(reopen)Need(File.ReadAllText(FileAt("optical-names-updated.tsv"),Encoding.UTF8)==data,\n                "저장 후 광학 물성명 또는 연결 변경");\n            File.WriteAllText(path,data,Encoding.UTF8);\n        }\n        internal void Properties(Dictionary<Tag,Mesh>[] layers,bool set)\n        {\n            writing=set;\n            if(set)\n            {\n                File.WriteAllText(FileAt("optical-card-status.tsv"),"layer\\tcode\\tnxError\\tattempts"+Environment.NewLine,Encoding.UTF8);\n                File.WriteAllText(FileAt("optical-card-attempts.tsv"),"layer\\taction\\tdescriptor\\tlanguage\\tsolver\\tlabel\\tnxError\\tmessage"+Environment.NewLine,Encoding.UTF8);\n            }\n            opticalNames.Clear();writtenOptics.Clear();localCards.Clear();independentCards=0;\n            topControls.Clear();shellRadiation.Clear();\n            coreControls.Clear();corePaths.Clear();controlledCore=0;\n            sectionOwners.Clear();opticalOwners.Clear();shellCards.Clear();opticalPaths.Clear();\n            menuTables.Clear();unresolved.Clear();linkedOptics.Clear();\n            bool reopen=inventoryFile==FileAt("thermal-fields-read.txt");\n            optReason.Clear();optKey.Clear();\n            diagFile=FileAt(reopen?"optical-diagnostics.tsv":"optical-diagnostics-updated.tsv");\n            if(!set)File.WriteAllText(diagFile,"layer\\tcollectorTag\\tmeshTag\\tmask\\tcode\\tdetail"+Environment.NewLine,Encoding.UTF8);\n            opticalFile=FileAt(reopen?"shell-optics-readback.tsv":"shell-optics-updated.tsv");\n            if(!set)File.WriteAllText(opticalFile,"layer\\tcollectorTag\\tmeshTag\\tface\\tsolar\\tIR\\tmissingMask\\tlinks"+Environment.NewLine,Encoding.UTF8);\n            reportFile=FileAt(inventoryFile==FileAt("thermal-fields-read.txt")?"material-readback.tsv":"material-updated.tsv");\n            if(!set)File.WriteAllText(reportFile,"layer\\tcollectorTag\\tmeshTag\\tmaterial\\tthickness_mm\\trho\\tcp\\tkx\\tky\\tkz\\topticsMissingMask\\tcheckedLinks"+Environment.NewLine,Encoding.UTF8);\n            failures.Clear();\n            Array.Clear(missing,0,missing.Length);\n            var values=new double[3][];\n            for(int layer=0;layer<3;layer++)\n                values[layer]=Val("Layer"+layer).Split(\',\').Select(r=>double.Parse(r,CultureInfo.InvariantCulture)).ToArray();\n            sameOptics=!isolated && values[1][6]==values[2][6] && values[1][7]==values[2][7];\n            var materials=new Dictionary<string,Tag>(StringComparer.OrdinalIgnoreCase);\n            // Build the complete plan before the first NX mutation. Only labels and\n            // scalar identities survive the material / collector commit boundaries.\n            var plan=new Dictionary<Tag,List<int>>[3];\n            for(int layer=0;layer<3;layer++)\n            {\n                plan[layer]=new Dictionary<Tag,List<int>>();\n                foreach(var entry in layers[layer])\n                {\n                    Tag id=entry.Value.MeshCollector.Tag;\n                    if(!plan[layer].ContainsKey(id))plan[layer].Add(id,new List<int>());\n                    plan[layer][id].Add(meshLabels[entry.Key]);\n                }\n            }\n            Need(!String.Equals(Val("Name0"),Val("Name1"),StringComparison.OrdinalIgnoreCase) &&\n                 !String.Equals(Val("Name0"),Val("Name2"),StringComparison.OrdinalIgnoreCase),"코어와 셸의 재료명을 구분하세요.");\n            if(String.Equals(Val("Name1"),Val("Name2"),StringComparison.OrdinalIgnoreCase))\n                Need(Val("Name1")==Val("Name2") && values[1][1]==values[2][1] && values[1][2]==values[2][2] &&\n                    values[1][3]==values[2][3],"열물성이 다른 상하부 셸은 서로 다른 재료명이 필요합니다.");\n            for(int side=1;side<3;side++)\n            {\n                if(plan[side].Count==0)continue;activeLayer=layerNames[side];activity="";\n                cardFailure="";cardAttempts=0;cardError=0;\n                string name=Val("Name"+side);\n                var a=values[side];\n                Stage("Space Systems Thermal · "+name+(set?" 물성 적용":" 물성 검사"));\n                PhysicalMaterial fresh=null;\n                if(set && !materials.ContainsKey(name))Probe("재료 생성",delegate{\n                    var committed=CreateMaterial(side,a,name);\n                    materials.Add(name,committed.Tag);\n                    if(isolated)fresh=committed;\n                });\n                foreach(var pair in plan[side])\n                {\n                    var labels=pair.Value;\n                    string group="Collector "+pair.Key+" · 요소 "+labels[0];\n                    Stage("Coat · "+activeLayer+" · "+group+(isolated?" · 호환":"")+(set?" · 물성 적용":" · 물성 재확인"));\n                    Probe(group,delegate{\n                        var meshes=new List<Mesh>();\n                        foreach(int label in labels)\n                        {\n                            Mesh current=CurrentMesh(label);\n                            Need(meshes.Count==0 || meshes[0].MeshCollector.Tag==current.MeshCollector.Tag,\n                                "물성 적용 중 Collector 소속 변경 · "+label);\n                            meshes.Add(current);\n                        }\n                        PhysicalMaterial mat=null;\n                        Tag id;\n                        if(set && materials.TryGetValue(name,out id))\n                        {\n                            activity="재료 재조회 · "+name;\n                            mat=fresh??CurrentMaterial(id);\n                            Need(mat!=null && mat.Tag==id && mat.Name==name,"재료 재조회 실패 · "+name);\n                        }\n                        ApplyGroup(meshes,side,name,a,mat,set,labels[0]);\n                    });\n                    fresh=null;\n                    localCards.Clear();\n                }\n                if(set)\n                {\n                    string state=side==0?(controlledCore==layers[0].Count?"OFF":"NOT_EXPOSED"):\n                        missing[side]==0?"OK":cardFailure!=""?cardFailure:"SLOT";\n                    File.AppendAllText(FileAt("optical-card-status.tsv"),activeLayer+"\\t"+state+"\\t"+\n                        (state=="OK"||cardError==0?"-":cardError.ToString(CultureInfo.InvariantCulture))+"\\t"+cardAttempts+Environment.NewLine,Encoding.UTF8);\n                }\n                File.AppendAllText(FileAt("panel-diagnostics.txt"),activeLayer+" | "+(set?"APPLY":"READ")+\n                    " | "+layers[side].Count+" meshes | "+(side==0?"Radiation OFF="+controlledCore+" NOT_EXPOSED="+(layers[0].Count-controlledCore):\n                    "solar="+((missing[side]&1)==0?"checked":"missing")+" | IR="+((missing[side]&2)==0?"checked":"missing"))+" | issues="+\n                    failures.Where(v=>v.StartsWith(activeLayer+" | ")).ToList().Count+Environment.NewLine,Encoding.UTF8);\n            }\n            if(failures.Count!=0)throw new Exception("물성 오류 "+failures.Count+"건 · panel-issues.txt"+Environment.NewLine+\n                String.Join(Environment.NewLine,failures.Take(6).ToArray()));\n            CheckNames(set,reopen);\n\n            CheckShellRadiation(set,reopen);\n            CheckShellPaths(set,reopen);\n        }\n    }\n}\n// NX compiles this journal independently of the desktop EXE. Some journal\n// hosts only reference mscorlib and System.dll. Keep the small set of\n// sequence operations used by the shared geometry code local to this file.\nnamespace PanelCore\n{\ninternal static class JournalSeq\n{\n    public static IEnumerable<int> Range(int start, int count)\n    {\n        if (count < 0) throw new ArgumentOutOfRangeException("count");\n        for (int i = 0; i < count; ++i) yield return start + i;\n    }\n    public static List<T> ToList<T>(this IEnumerable<T> items)\n    {\n        return new List<T>(items);\n    }\n    public static T[] ToArray<T>(this IEnumerable<T> items)\n    {\n        return new List<T>(items).ToArray();\n    }\n    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,U> map)\n    {\n        foreach (T item in items) yield return map(item);\n    }\n    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,int,U> map)\n    {\n        int index = 0;\n        foreach (T item in items) yield return map(item, index++);\n    }\n    public static IEnumerable<U> SelectMany<T,U>(this IEnumerable<T> items, Func<T,IEnumerable<U>> map)\n    {\n        foreach (T item in items)\n            foreach (U value in map(item)) yield return value;\n    }\n    public static IEnumerable<T> Where<T>(this IEnumerable<T> items, Func<T,bool> accept)\n    {\n        foreach (T item in items) if (accept(item)) yield return item;\n    }\n    public static bool All<T>(this IEnumerable<T> items, Func<T,bool> test)\n    {\n        foreach (T item in items) if (!test(item)) return false;\n        return true;\n    }\n    public static bool Any<T>(this IEnumerable<T> items, Func<T,bool> test)\n    {\n        foreach (T item in items) if (test(item)) return true;\n        return false;\n    }\n    public static T FirstOrDefault<T>(this IEnumerable<T> items, Func<T,bool> test)\n    {\n        foreach (T item in items) if (test(item)) return item;\n        return default(T);\n    }\n    public static IEnumerable<T> Skip<T>(this IEnumerable<T> items, int n)\n    {\n        foreach (T item in items) if (n-- <= 0) yield return item;\n    }\n    public static IEnumerable<T> Take<T>(this IEnumerable<T> items, int n)\n    {\n        if (n <= 0) yield break;\n        foreach (T item in items)\n        {\n            yield return item;\n            if (--n == 0) yield break;\n        }\n    }\n    public static IEnumerable<T> Concat<T>(this IEnumerable<T> first, IEnumerable<T> second)\n    {\n        foreach (T item in first) yield return item;\n        foreach (T item in second) yield return item;\n    }\n    public static T First<T>(this IList<T> items) { return items[0]; }\n    public static T Last<T>(this IList<T> items) { return items[items.Count-1]; }\n\n    public static double Sum<T>(this IEnumerable<T> items, Func<T,double> project)\n    {\n        double sum = 0;\n        foreach (T item in items) sum += project(item);\n        return sum;\n    }\n    static double Extreme(IEnumerable<double> items, bool largest)\n    {\n        bool seen = false;\n        double result = 0;\n        foreach (double item in items)\n        {\n            if (!seen || (largest ? item > result : item < result)) result = item;\n            seen = true;\n        }\n        if (!seen) throw new InvalidOperationException("빈 형상 목록");\n        return result;\n    }\n    public static double Min(this IEnumerable<double> items) { return Extreme(items, false); }\n    public static double Max(this IEnumerable<double> items) { return Extreme(items, true); }\n    public static double Min<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Min(); }\n    public static double Max<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Max(); }\n\n    public static List<List<T>> GroupBy<T,K>(this IEnumerable<T> items, Func<T,K> keyOf)\n    {\n        var keys = new Dictionary<K,List<T>>();\n        var groups = new List<List<T>>();\n        foreach (T item in items)\n        {\n            K key = keyOf(item);\n            List<T> group;\n            if (!keys.TryGetValue(key, out group))\n            {\n                group = new List<T>();\n                keys.Add(key, group);\n                groups.Add(group);\n            }\n            group.Add(item);\n        }\n        return groups;\n    }\n    // Preserve source order for ties. Evaluate expensive NX measurements once.\n    static List<T> SortBy<T>(IEnumerable<T> items, Func<T,double> keyOf, bool descending)\n    {\n        var values = new List<T>(items);\n        var keys = values.ConvertAll(x => keyOf(x));\n        var indices = Range(0, values.Count).ToList();\n        indices.Sort(delegate(int i, int j) {\n            int cmp = descending ? keys[j].CompareTo(keys[i]) : keys[i].CompareTo(keys[j]);\n            return cmp == 0 ? i.CompareTo(j) : cmp;\n        });\n        return indices.ConvertAll(i => values[i]);\n    }\n    public static List<T> OrderBy<T>(this IEnumerable<T> items, Func<T,double> keyOf)\n    {\n        return SortBy(items, keyOf, false);\n    }\n    public static List<T> OrderByDescending<T>(this IEnumerable<T> items, Func<T,double> keyOf)\n    {\n        return SortBy(items, keyOf, true);\n    }\n}\n}\n'

def _panel_runner():
    runner=os.environ.get('NX_MODULE_RUNNER','')
    if os.name=='nt' and os.path.isabs(runner) and os.path.basename(runner).lower()=='run_journal.exe' and os.path.isfile(runner):
        return runner
    if os.name!='nt':
        return None
    roots=[]
    for var in ('UGII_BASE_DIR','UGII_ROOT_DIR'):
        base=os.environ.get(var,'').strip().strip('"')
        if not base or not os.path.isabs(base):
            continue
        base=os.path.normpath(base)
        if os.path.basename(base).upper() in ('UGII','NXBIN'):
            roots.append(base)
            base=os.path.dirname(base)
        roots += [os.path.join(base,sub) for sub in ('NXBIN','UGII')]
    for root in roots:
        runner=os.path.join(root,'run_journal.exe')
        if os.path.isfile(runner):
            return runner


def _panel_operation(runner,folder,phase,target,ipath,labels,specs,report,catalog='',hints=(),profile=''):
    import subprocess
    nonce=uuid.uuid4().hex
    cfg=dict(Scope=vars(report).get('module_scope','Full'),Phase=phase,Target=target,WorkPart=ipath,Nonce=nonce,CoatProfile=profile,OpticalCatalog=catalog,
             Name0='',Layer0='0,0,0,0,0,0,0,0')
    for idx,zone in enumerate(('BOX','FOOT'),1):
        spec=specs.get(zone,specs['BOX'])
        cfg['Name'+str(idx)]=spec['name']
        cfg['Layer'+str(idx)]=','.join(repr(float(spec[k])) for k in ('t','rho','cp','k','k','k','alpha','epsilon'))
    def dest(name):
        return os.path.join(folder,name)
    def put(name,data):
        with open(dest(name),'w',encoding='utf-8-sig') as stream:
            stream.write(data)
    if any('\n' in v or '\r' in v for v in cfg.values()):
        raise ValueError('NX 저널 경로 및 입력값 확인')
    put('job.ini',''.join(k+'='+v+'\n' for k,v in cfg.items()))
    put('module-labels.tsv',''.join('%d\t%s\t%s\n'%(k,z,f) for k,(z,f) in sorted(labels.items())))
    if hints:
        put('optical-descriptors.txt',''.join(h+'\n' for h in hints if '%' not in h and h.isprintable()))
    name='module_'+phase+'.cs'
    put(name,_PANEL_COAT.replace('__MODULE_JOB__',folder.replace('"','""')))
    env=dict(os.environ)
    env.pop('NX_IDEALIZE_JOB',None)
    report.stage('PanelLab 0.54 C# · '+('열물성 · ' if cfg['Scope']=='Thermal' else '광학 · ')+{'Catalog':'광학 카탈로그','Native':'NX 광학 카드 검사',
                     'Apply':'BOX · FOOT 셸 물성 적용','Check':'저장 FEM 재열기 및 값 확인'}[phase])
    with open(dest(phase+'.log'),'wb') as fp:
        result=subprocess.run([runner,dest(name)],cwd=folder,env=env,stdin=subprocess.DEVNULL,
                    stdout=fp,stderr=subprocess.STDOUT,timeout=360,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if os.path.isfile(dest(phase+'.error')):
        with open(dest(phase+'.error'),'r',encoding='utf-8-sig',errors='replace') as fp:
            issue=fp.read(900).strip()
            details=dest('panel-issues.txt')
            if os.path.isfile(details):
                with open(details,encoding='utf-8-sig',errors='replace') as log:
                    issue=log.read(450).strip()+' · '+issue
            raise RuntimeError(phase+' · '+issue)
    if result.returncode or not os.path.isfile(dest(phase+'.ok')):
        raise RuntimeError('NX 저널 '+phase+' 종료 '+str(result.returncode)+' · '+dest(phase+'.log'))
    with open(dest(phase+'.ok'),'r',encoding='utf-8-sig') as fp:
        if fp.read()!=nonce:
            raise RuntimeError('NX 저널 완료 확인 불일치 · '+phase)


def _panel_readback(work,labels,specs,thermal=False):
    def rows(name):
        with open(os.path.join(work,name),'r',encoding='utf-8-sig') as fp:
            lines=fp.read().splitlines()
        if len(lines)!=len(labels)+1:
            raise RuntimeError(name+' · 메시 수 불일치')
        return [l.split('\t') for l in lines[1:]]
    def equal(got,want):
        return math.isclose(float(got),want,rel_tol=1.e-6,abs_tol=1.e-9)
    optics={}
    faces=collections.Counter()
    for row in ([] if thermal else rows('shell-optics-readback.tsv')):
        zone,c,m,face,alpha,eps,mask,links=row
        if (zone,c,m) in optics or any(not equal(v,specs[zone][k])
                for k,v in [('alpha',alpha),('epsilon',eps)] if v!='-'):
            raise RuntimeError(zone+' · 저장 FEM의 α 또는 ε 확인 실패')
        faces[zone,face]+=1
        optics[zone,c,m]=(face,alpha,eps,links)
    if not thermal and faces!=collections.Counter(labels.values()):
        raise RuntimeError('저장 후 외면 방향 또는 영역 변경')
    header='zone\tcollector\tmesh\tmaterial\tthickness_mm\trho\tcp\tk\tface\talpha\tepsilon\tlinks\n'
    records=[]
    verified=set()
    for row in rows('material-readback.tsv'):
        zone,c,m,mat,t,rho,cp,kx,ky,kz,mask,path=row
        if (zone,c,m) in verified:
            raise RuntimeError('저장 FEM 메시 중복 · '+zone)
        verified.add((zone,c,m))
        face,alpha,eps,links=('','','',path) if thermal else optics.pop((zone,c,m))
        if mat!=specs[zone]['name'] or not path or any(not equal(v,specs[zone][k])
                for k,v in zip(('t','rho','cp','k','k','k'),(t,rho,cp,kx,ky,kz))):
            raise RuntimeError(zone+' · 저장 FEM의 셸 재질 또는 열물성 확인 실패')
        records.append('\t'.join((zone,c,m,mat,t,rho,cp,kx,face,alpha,eps,links))+'\n')
    if collections.Counter(z for z,c,m in verified)!=collections.Counter(z for z,f in labels.values()):
        raise RuntimeError('저장 FEM 열물성 영역 불일치')
    return header+''.join(records)


def _panel_candidate(runner,folder,base,ipath,backup,labels,specs,report):
    # Each NX process gets a disposable sibling of the FEM. This preserves relative CAD links.
    import shutil
    def trial():
        fd,path=tempfile.mkstemp(prefix='modcoat_',suffix='.fem',dir=base)
        try:
            with os.fdopen(fd,'wb') as dst,open(backup,'rb') as src:
                shutil.copyfileobj(src,dst)
            if sha(path)!=sha(backup):
                raise RuntimeError('임시 FEM 복사 오류')
            return path
        except Exception:
            _drop_panel_copy(path,report)
            raise
    proven={}
    native={}
    thermal=vars(report).get('module_scope')=='Thermal'
    catalogs,hints=([],[]) if thermal else _opt_files()
    for i,catalog in enumerate([] if thermal else list(catalogs)+['']):
        if catalog and proven:
            continue
        phase='Catalog' if catalog else 'Native'
        work=os.path.join(folder,'probe-'+str(i))
        os.mkdir(work)
        target=trial()
        try:
            _panel_operation(runner,work,phase,target,ipath,labels,specs,report,catalog,hints)
            # PanelLab 0.54 runs the native selector probe even after a catalog succeeds.
            # Only use observations produced by a completed, nonce-checked journal.
            if not catalog:
                paths={n:os.path.join(work,n) for n in ('Native.ok','radiation-top.tsv')}
                if all(os.path.isfile(p) and not os.path.islink(p) and 0<os.path.getsize(p)<1024**2
                       for p in paths.values()):
                    native=paths
                if proven:
                    continue
            for name in ('optical-types.tsv','optical-factory.tsv'):
                p=os.path.join(work,name)
                if os.path.isfile(p):
                    with open(p,'r',encoding='utf-8-sig') as fp:
                        rows=[s.split('\t') for s in fp.read().splitlines()]
                    if rows and all(len(a)==4 and all(a) and a[3]=='3' for a in rows):
                        proven[name]=p
            if proven:
                seed=os.path.join(work,'optical-seed.xml')
                if os.path.isfile(seed) and 0<os.path.getsize(seed)<4*1024**2:
                    proven['optical-seed.xml']=seed
        except (StopRequested,MemoryError):
            raise
        except Exception as exc:
            report.row('PanelLab '+phase,one_line(exc))
            if catalog and not os.path.isfile(os.path.join(work,phase+'.error')):
                raise
        finally:
            _drop_panel_copy(target,report)
    for profile in ('','Isolated'):
        work=os.path.join(folder,'panel-isolated' if profile else 'panel')
        os.mkdir(work)
        if native:
            os.mkdir(os.path.join(work,'optnative'))
            for name,p in native.items():
                shutil.copyfile(p,os.path.join(work,'optnative',name))
        for name,p in proven.items():
            shutil.copyfile(p,os.path.join(work,name))
        target=trial()
        keep=False
        try:
            _panel_operation(runner,work,'Apply',target,ipath,labels,specs,report,profile=profile)
            written=_result_version(target)
            current=sha(target)
            if current==sha(backup):
                raise RuntimeError('C# 물성 FEM 저장 미확인')
            _panel_operation(runner,work,'Check',target,ipath,labels,specs,report,profile=profile)
            if _result_version(target)!=written or current!=sha(target):
                raise RuntimeError('재확인 중 FEM이 변경되었습니다.')
            rows=_panel_readback(work,labels,specs,thermal)
            keep=True
            return target,work,rows,current
        except (StopRequested,MemoryError):
            raise
        except Exception as exc:
            if profile or not (_invalid_om(exc) or os.path.isfile(os.path.join(work,'coat-om.txt'))):
                raise
            report.row('PanelLab OM 호환 모드 재시도',one_line(exc))
        finally:
            if not keep:
                _drop_panel_copy(target,report)


def _drop_panel_copy(path,report):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        report.row('임시 FEM 정리',one_line(e))


def _panel_stage(slot,ip,plan,specs,report,backup):
    runner=_panel_runner()
    labels={k:(z,'TOP') for k,(z,_) in plan['property_labels'].items()}
    if not runner or not labels or ip is None:
        raise RuntimeError('NX run_journal.exe 또는 요소 기준 정보 없음')
    if {z for z,_ in labels.values()}!=set(specs):
        raise RuntimeError('물성 대상 영역 불일치')
    return _panel_candidate(runner,report.optical_folder,os.path.dirname(slot.path),
                            ip.FullPath,backup,labels,specs,report)


def _publish_properties(session,slot,ip,master,plan,report,values):
    import shutil
    base=os.path.dirname(os.path.abspath(slot.path))
    scratch=os.path.dirname(vars(report).get('path') or '') or base
    folder=tempfile.mkdtemp(prefix='thermal-',dir=scratch)
    report.row('물성 진단 폴더',folder)
    plan['scope']='Full'
    plan['property_engine']='PanelLab 0.54 C#'
    report.optical_folder=folder
    report.thermal_dump=None
    report.module_scope='Full'
    report.stage('BOX · FOOT 재질, 두께, 열물성 및 광학 카드 일괄 적용')
    specs=_material_specs(values,len(plan['grid'].blocks)>1)
    path=slot.path
    base_label='검증된 메시 FEM'
    backup=path+'.'+uuid.uuid4().hex+'.before-'+plan['scope']+'.bak'
    saved=False
    if _result_version(path)!=slot.written:
        raise RuntimeError('물성 입력 중 FEM이 변경되었습니다.')
    with open(path,'rb') as src,open(backup,'xb') as dst:
        shutil.copyfileobj(src,dst)
    if sha(path)!=sha(backup):
        raise RuntimeError('물성 적용 전 FEM 백업 확인 실패')
    try:
        report.row('물성 진단 폴더',report.optical_folder)
        vars(report).pop('optical_seed',None)
        candidate=_panel_stage(slot,ip,plan,specs,report,backup)
        if candidate:
            target,work,rows,digest=candidate
            try:
                report.stage('PanelLab 저장값 확인 완료 · 최종 FEM의 메시 및 Master 연결 확인')
                slot.close()
                if (_by_path(session,path) is not None or _result_version(path)!=slot.written
                        or sha(path)!=sha(backup) or not _result_version(target) or sha(target)!=digest):
                    raise RuntimeError('검증 중 대상 FEM이 변경되었습니다.')
                os.replace(target,path)
                saved=True
                slot.written=_result_version(path)
                fem=slot.reopen(session,report,session.Parts.OpenBaseDisplay)
                activate_fem(session,plan['sf'],fem,ip,master,report)
                check_solids(fem,plan['bodies'])
                expected=dict(plan['property_labels'])
                verify_mesh(fem,plan['sf'],plan,report,True)
                if (plan['property_labels']!=expected or sha(path)!=digest):
                    raise RuntimeError('최종 FEM 재확인 중 메시 소속 또는 파일 변경')
                list(_groups(fem,plan,specs,False,report))
                with open(os.path.join(report.optical_folder,'material-readback.tsv'),'x',encoding='utf-8-sig') as fp:
                    fp.write(rows)
                for name in ('optical-diagnostics.tsv','shell-optics-readback.tsv','shell-optics-links.tsv','thermal-fields.txt'):
                    p=os.path.join(work,name)
                    if os.path.isfile(p):
                        shutil.copyfile(p,os.path.join(report.optical_folder,name))
                plan['pending_optics']=set()
                plan['optical_reasons']={}
                for row in rows.splitlines()[1:]:
                    a=row.split('\t')
                    for i,field in ((9,'alpha'),(10,'epsilon')):
                        if a[i]=='-':
                            plan['pending_optics'].add((a[0],field))
                            plan['optical_reasons'][a[0],field]={'OPTICS_PENDING'}
                report.row('PanelLab 0.54 C#',work)
            finally:
                _drop_panel_copy(target,report)
    except Exception as exc:
        if _invalid_om(exc):
            report.warn('NX OM 오류 · 해당 Collector 작업을 중단하고 '+base_label+'을 보존합니다.')
        if getattr(report,'thermal_dump',None):
            report.warn('열물성 덤프 · '+report.thermal_dump)
        report.warn('물성 적용 실패 · '+base_label+' 백업 '+backup)
        slot.close()
        if not saved and _result_version(path)==slot.written and sha(path)==sha(backup):
            os.remove(backup)
            report.warnings[-1]='물성 적용 실패 · '+base_label+' 유지 '+path
        elif saved and _by_path(session,path) is None and _result_version(path)==slot.written:
            os.replace(backup,path)
            slot.written=_result_version(path)
            report.warnings[-1]='물성 적용 실패 · '+base_label+' 복원 '+path
        raise
    try:
        os.remove(backup)
    except OSError:
        report.warn('백업 보관 '+backup)



def filenames(src):
    source=os.path.abspath(src)
    base,ext=os.path.splitext(source)
    if ext.lower()!='.prt' or not os.path.isfile(source):
        raise ValueError('저장된 원본 NX 어셈블리(.prt) 한 개를 선택하세요.')
    if base.lower().endswith('_i'):
        raise ValueError('원본 조립품 PRT를 선택하세요. _i.prt는 새로 만듭니다.')
    stem=os.path.join(base+'_i',os.path.basename(base)+'_i')
    return source,stem+'.prt',stem+'.fem'


def _component_key(row):
    return _native_path(row['file'])+'|'+str(row['ordinal'])


def _component_name(row):
    stem=os.path.splitext(os.path.basename(row['file']))[0]
    return stem+('_B%02d'%row['ordinal'] if row.get('multi') else '')


def _output_dir(source):
    root=os.path.splitext(os.path.abspath(source))[0]+'_i'
    os.makedirs(root,exist_ok=True)
    if os.path.islink(root) or getattr(os.lstat(root),'st_file_attributes',0)&0x400:
        raise RuntimeError('결과 폴더가 연결된 경로입니다. '+root)
    return root


def _bundle_plan(master,report):
    """Take names from NX occurrences. The folder index only resolves a known name."""
    src=report.source
    folder=os.path.dirname(src)
    uf=vars(report).get('uf')
    docs=_part_map(report)
    index=(vars(report).get('catalog') or ([],{}))[1]
    members={}
    missing=set(vars(report).get('unresolved',()))
    names={_file_key(src):_native_path(src)}
    roots=_assembly_children(uf,master)
    todo=[(child,folder,True) for child in roots]
    visited=set()
    while todo:
        child,parent,enabled=todo.pop()
        tag=_read(child,'Tag') or id(child)
        if tag in visited:
            continue
        visited.add(tag)
        pulse(report,'복사할 조립품 참조 확인',len(visited),unit='개')
        proto=_component_part(child,docs)
        active=enabled and not _read(child,'IsSuppressed',False)
        file=_text(_read(proto,'FullPath')) or _member_name(uf,child)
        leaf=_file_key(file)
        path=None
        if leaf and os.path.isabs(file) and os.path.isfile(file) and _inside_folder(file,folder):
            path=os.path.abspath(file)
        elif leaf:
            path=_local_reference(file,folder,index,parent)
        if not path:
            missing.add(leaf or _text(_read(child,'DisplayName')) or '(이름 없음)')
            continue
        key=_native_path(path)
        if key==_native_path(src):
            continue
        if not _inside_folder(path,folder) or not path.lower().endswith('.prt'):
            missing.add(leaf)
            continue
        if leaf in names and names[leaf]!=key:
            raise RuntimeError('동명 PRT 충돌 · '+names[leaf]+' / '+path)
        names[leaf]=key
        entry=members.setdefault(key,dict(path=path,count=0))
        if active:
            entry['count']+=1
        if proto is not None:
            try:
                children=_assembly_children(uf,proto,child)
            except Exception as exc:
                report.warn('하위 참조 조회 생략 · '+os.path.basename(path)+' · '+one_line(exc))
                continue
            todo.extend((c,os.path.dirname(path),active) for c in children)
    missing={x for x in missing if _file_key(x) not in names}
    return dict(assembly=bool(roots or missing),members=sorted(members.values(),key=lambda e:e['path'].casefold()),
                missing=sorted(missing))


def _copy_history(folder):
    history={}
    log=os.path.join(folder,'Module.log')
    if _result_version(log):
        with io.open(log,encoding='utf-8-sig',errors='replace') as fp:
            for line in fp:
                if not line.startswith('PRT 사본  '):
                    continue
                try:
                    source,digest=json.loads(line.split('  ',1)[1])
                    if isinstance(source,str) and isinstance(digest,str):
                        history[_native_path(source)]=digest
                except (ValueError,TypeError):
                    pass
    return history


def _transfer_verified(src,destination,digest):
    import shutil
    with open(src,'rb') as inp,open(destination,'xb') as out:
        shutil.copyfileobj(inp,out,1024*1024)
    if not os.path.getsize(destination) or sha(destination)!=digest:
        raise RuntimeError('복사한 파일 검증 실패 · '+src)


def _save_bundle(master,report):
    plan=_bundle_plan(master,report)
    if not plan['assembly']:
        return plan
    folder=_output_dir(report.source)
    history=_copy_history(folder)
    sources=[e['path'] for e in plan['members']]+[report.source]
    staged=[]
    receipts=[]
    names=set()
    # Check all destinations before changing any. Install children first and the master last.
    with tempfile.TemporaryDirectory(dir=folder,prefix='.nxm-copy-') as temp:
        for i,src in enumerate(sources):
            pulse(report,'조립품 PRT 사본 확인',i,len(sources),'개')
            dest=os.path.join(folder,os.path.basename(src))
            leaf=os.path.basename(src).casefold()
            if leaf in names or _native_path(dest)==_native_path(src):
                raise RuntimeError('PRT 사본 이름 충돌 · '+src)
            names.add(leaf)
            original=_result_version(src)
            if not original or not original[2]:
                raise RuntimeError('원본 PRT 확인 실패 · '+src)
            version=_result_version(dest)
            digest=sha(src)
            current=sha(dest) if version else None
            if current!=digest:
                if current and history.get(_native_path(src))!=current:
                    raise RuntimeError('내용이 다른 기존 PRT 보존 · '+dest)
                stage=os.path.join(temp,os.path.basename(src))
                _transfer_verified(src,stage,digest)
                staged.append((stage,dest,version))
            if _result_version(src)!=original:
                raise RuntimeError('복사 중 원본 변경 · '+src)
            receipts.append((src,digest))
        if stopped(report):
            raise StopRequested('PRT 복사 중지')
        installed=[]
        try:
            for stage,dest,version in staged:
                if _result_version(dest)!=version:
                    raise RuntimeError('복사 중 대상 변경 · '+dest)
                backup=stage+'.previous'
                if version:
                    import shutil
                    shutil.copyfile(dest,backup)
                    if _result_version(dest)!=version or sha(backup)!=sha(dest):
                        raise RuntimeError('PRT 백업 검증 실패 · '+dest)
                    os.replace(stage,dest)
                else:
                    os.rename(stage,dest)
                installed.append((dest,backup,version,_result_version(dest)))
        except Exception:
            for dest,backup,version,written in reversed(installed):
                try:
                    if _result_version(dest)==written:
                        if version:
                            os.replace(backup,dest)
                        else:
                            os.remove(dest)
                except OSError as exc:
                    report.warn('사본 복원 확인 필요 · '+dest+' · '+one_line(exc))
            raise
    for src,digest in receipts:
        report.row('PRT 사본',json.dumps([src,digest],ensure_ascii=False))
    for leaf in plan['missing']:
        report.warn('하위 PRT 없음 · 건너뜀 · '+leaf)
    plan.update(folder=folder,master=os.path.join(folder,os.path.basename(report.source)),changed=len(staged))
    note='최상위 ASSY 및 하위 PRT %d종 · 복사·갱신 %d개 · 누락 %d개'%(len(sources)-1,len(staged),len(plan['missing']))
    report.row('조립품 저장',note)
    plan['notice']=note
    return plan


def _component_paths(session,source,rows,selected,report):
    folder=_output_dir(source)
    name=_component_name(selected)
    owners=sorted(set(_component_key(r) for r in rows if _component_name(r).casefold()==name.casefold()))
    if len(owners)>1:
        name+='_%03d'%(owners.index(_component_key(selected))+1)
    used=_nx_names(session,os.path.dirname(source),report)
    # Never introduce an NX document with the same base name as an input.
    for i in range(1,10000):
        stem=name+('' if i==1 else '_%03d'%i)+'_i'
        if stem.casefold() in used or (stem+'.prt').casefold() in vars(report).get('reserved_prts',set()):
            continue
        if any(os.path.exists(os.path.join(folder,stem+ext)) for ext in ('.sim','.afm')):
            continue
        return os.path.join(folder,stem+'.prt'),os.path.join(folder,stem+'.fem')
    raise RuntimeError('사용 가능한 결과 파일 이름이 없습니다.')


def _nx_names(session,folder,report,exclude=None):
    used=set()
    def add(path):
        name=os.path.basename(path).casefold()
        if name.endswith('.fem.incomplete'):
            name=name[:-11]
        stem,ext=os.path.splitext(name)
        if ext in ('.prt','.fem','.sim','.afm'):
            used.add(stem)
    for name in os.listdir(folder):
        if name.casefold()!=exclude:
            add(name)
    for doc in _open_documents(session):
        path=_read(doc,'FullPath') or _read(doc,'Leaf')
        if path and os.path.basename(path).casefold()!=exclude:
            add(path)
    if _read(report,'catalog'):
        for name in report.catalog[1]:
            if name.casefold()!=exclude:
                add(name)
    return used


def _thermal_path(session,base,report):
    folder=os.path.dirname(base)
    used=_nx_names(session,folder,report)
    stem=os.path.splitext(os.path.basename(base))[0]
    for i in range(1,10000):
        key=stem+('_%03d'%i if i>1 else '')
        if key.casefold() not in used:
            return os.path.join(folder,key+'.fem')
    raise RuntimeError('FEM 이름을 확보할 수 없습니다.')


def _name_collision(exc):
    return str(_read(exc,'ErrorCode'))=='1020004' or bool(re.search(
        r'same\s+base\s*name|동일한 기본 이름|같은 기본 이름|file already exists',str(exc),re.I))


def _storage_error(exc):
    return str(_read(exc,'ErrorCode'))=='906' or bool(re.search(
        r'invalid trailer|storage mana?ger block|storage manger block|\bNX\s*906\b',str(exc),re.I))


def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while True:
            buf=f.read(1048576)
            if not buf:
                return h.hexdigest()
            h.update(buf)


def file_unchanged(path,expected):
    actual=sha(path)
    if actual!=expected:
        role='DUMMY' if path.lower().endswith('_i.prt') else '원본'
        raise RuntimeError('%s PRT의 파일 내용이 변경되었습니다. %s · SHA256 %s → %s'%(
            role,path,expected[:12],actual[:12]))


def absent(session,path):
    if os.path.lexists(path) or _by_path(session,path) is not None:
        raise FileExistsError('저장할 경로가 작업 도중 사용되었습니다. '+path)


def _result_version(path):
    if not os.path.lexists(path):
        return None
    st=os.lstat(path)
    if (os.path.islink(path) or getattr(st,'st_file_attributes',0)&0x400
            or not os.path.isfile(path) or st.st_nlink!=1):
        raise RuntimeError('일반 결과 파일만 교체할 수 있습니다. '+path)
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)


class _ResultSlot(object):
    """Give NX an unused native name, with rollback after its document closes."""
    def __init__(self,path,suffix):
        self.path=path
        self.original=_result_version(path)
        self.backup=path+suffix
        self.moved=False
        self.doc=None
        self.written=None
        self.accepted=False

    def prepare(self,session,report):
        path=self.path
        if (_native_path(path) in report.input_paths or
                (self.original and os.path.isfile(path) and os.path.samefile(path,report.source))):
            raise RuntimeError('원본 또는 참조 부품과 결과 경로가 같습니다. '+path)
        if _loaded_design(session,path,report) is not None:
            raise RuntimeError('NX에서 사용 중인 결과 파일을 닫고 다시 실행하세요. '+path)
        if _result_version(path)!=self.original:
            raise RuntimeError('처리 중 결과 파일이 변경되었습니다. '+path)
        if self.original is None:
            return
        
        if os.path.lexists(self.backup):
            raise FileExistsError('백업 경로를 이미 사용 중입니다. '+self.backup)
        try:
            os.rename(path,self.backup)
        except PermissionError as exc:
            raise RuntimeError('결과 파일이 잠겨 있거나 쓰기 권한이 없습니다. '+path) from exc
        self.moved=True
        report.row('교체 전 보관',self.backup)
        if _result_version(self.backup)!=self.original:
            raise RuntimeError('교체 직전에 결과 파일이 변경되었습니다. '+self.backup)

    def bind(self,doc,previous):
        
        if (not _read(doc,'Tag') or doc.Tag in previous or not _read(doc,'FullPath')
                or _native_path(doc.FullPath)!=_native_path(self.path)):
            raise RuntimeError('NX가 요청한 결과 경로의 새 문서를 반환하지 않았습니다. '+self.path)
        self.doc=doc
        return doc

    def create(self,session,report,creator,units):
        self.prepare(session,report)
        previous={p.Tag for p in _open_documents(session)}
        absent(session,self.path)
        doc=self.bind(creator(self.path,units),previous)
        self.written=_result_version(self.path)
        return doc

    def save(self,session):
        
        doc=self.doc
        active=_read(session.Parts,'BaseWork') or _read(session.Parts,'Work')
        if (doc is None or _read(active,'Tag')!=doc.Tag or
                _native_path(doc.FullPath)!=_native_path(self.path)):
            raise RuntimeError('저장 대상과 NX 작업 문서가 다릅니다. '+self.path)
        if _result_version(self.path)!=self.written:
            raise RuntimeError('처리 중 결과 파일이 변경되었습니다. '+self.path)
        try:
            _save_native(doc,self.path)
        finally:
            self.written=_result_version(self.path)

    def close(self):
        if self.doc is not None:
            if _native_path(self.doc.FullPath)!=_native_path(self.path):
                raise RuntimeError('닫을 문서의 경로가 변경되었습니다. '+self.path)
            close_copy(self.doc)
            self.doc=None

    def reopen(self,session,report,opener):
        self.close()
        if _by_path(session,self.path) is not None:
            raise RuntimeError('검증을 위해 결과 문서를 닫을 수 없습니다. '+self.path)
        previous={p.Tag for p in _open_documents(session)}
        obj,status,_=_open_call(session,self.path,report,opener)
        rows=load_rows(status,report)
        doc=self.bind(obj,previous)
        if _read(report,'unresolved'):
            rows=[r for r in rows if not (is_missing(r[1],r[2]) and _file_key(r[0]) in report.unresolved)]
        verify_rows(rows,'결과 파일 재열기',report)
        return doc

    def finish(self,session,report,keep):
        try:
            self.close()
        except Exception as exc:
            report.warn('결과 닫기 실패 · '+one_line(exc))
        if not self.moved:
            
            if (not self.accepted and self.written and self.path.lower().endswith(('.prt','.fem'))
                    and self.doc is None and _by_path(session,self.path) is None):
                try:
                    if _result_version(self.path)==self.written:
                        os.remove(self.path)
                except (OSError,RuntimeError) as exc:
                    report.warn('미완성 DUMMY 정리 실패 · '+one_line(exc))
            return
        try:
            if self.accepted:
                if keep:
                    report.row('이전 결과 보관',self.backup)
                elif _result_version(self.backup)==self.original:
                    os.remove(self.backup)
                return
            
            current=_result_version(self.path)
            if (_by_path(session,self.path) is not None or
                    _result_version(self.backup)!=self.original or
                    (current is not None and current!=self.written)):
                raise RuntimeError('새 경로가 사용 중이거나 파일이 변경되었습니다.')
            os.replace(self.backup,self.path)
            report.row('기존 결과 복원',self.path)
        except (OSError,RuntimeError) as exc:
            report.warn('이전 결과 보관 위치 '+self.backup+' · '+one_line(exc))


def _failed_fem(path):
    
    return path+'.failed-'+str(os.stat(path).st_mtime_ns)+'.txt'


def from_approved(fem,ip,bodies):
    """Associate the FEM with the approved DUMMY directly. No second CAD part."""
    cae=NXOpen.CAE
    with contextlib.ExitStack() as cleanup:
        opts=fem.NewFemCreationOptions()
        cleanup.callback(opts.Dispose)
        sync=fem.NewFemSynchronizeOptions()
        cleanup.callback(sync.Dispose)
        ax=_native_enum(_enum_group(cae,'BaseFemPart','AxisymAbstractionType'),
                        ('None','NoneValue','None_','_None','NotSet'))
        opts.SetAutoGenIdeal(False)
        opts.SetCadData(ip,'')
        set_flags=_read(sync,'SetAllSynchronizeFlags')
        if callable(set_flags):set_flags(False)
        opts.SetGeometryOptions(_enum_group(cae,'FemCreationOptions','UseBodiesOption').SelectedBodies,
                                bodies,sync)
        opts.SetSolverOptions(_SPACE,'Thermal',ax)
        opts.SetDescription([])
        fem.FinalizeCreation(opts)


def confirm_cad(job,report,grid,plan,bodies,info):
    dims=sorted((v[-1]-v[0] for v in grid.levels),reverse=True)
    lines=['CAD 저장 및 형상 확인 완료',job['ip'],'',info,
           'Foot 포함 전체 치수   %.4g × %.4g × %.4g mm'%tuple(dims),
           '솔리드 %d개   ·   체적 %s mm³'%(len(bodies),format(grid.volume(),',.2f')),
           'Foot 공유 모서리 %d개'%len(plan['foot_edges']),
           '2D QUAD4 %s개   ·   절점 %s개   ·   최대 종횡비 %.2f'%(
               format(len(plan['elements']),','),format(len(plan['points']),','),plan['aspect'])]
    lines.extend(report.warnings)
    lines+=['','승인하고 '+os.path.basename(job['fem'])+'을 생성하시겠습니까?',
            '아니요를 누르면 새 PRT만 저장합니다. 다음 실행 시 원본부터 다시 계산합니다.',
            '예상 수량입니다. Thermal 열해석 경계조건을 확인하세요.']
    return message('\n'.join(lines),0x124,TITLE+'  |  CAD 승인')==6


def _inside_folder(path,folder):
    try:
        base=_native_path(folder)
        return os.path.commonpath([base,_native_path(path)])==base
    except (ValueError,OSError):
        return False


@contextlib.contextmanager
def _working_folder(folder,report):
    """NX can resolve a relative native reference against its current directory."""
    previous=os.getcwd()
    try:
        os.chdir(folder)
        report.row('작업 폴더',folder)
        yield
    finally:
        os.chdir(previous)


def _save_run_log(report,result):
    """Keep the trace in the selected assembly directory, even on a failed open."""
    source=report.source
    if not source or result['state']=='cancel':
        return
    content='\n'.join([TITLE+'  '+time.strftime('%Y-%m-%d %H:%M:%S'),
                      '원본  '+source,'참조 폴더  '+report.reference_dir,
                      '상태  '+result['state'],result.get('message',''),'']+report.journal)+'\n\n'
    try:
        path=os.path.join(_output_dir(source),'Module.log')
        _result_version(path)
        reset=getattr(report,'reset_log',False)
        if reset and os.path.isfile(path):
            with io.open(path,encoding='utf-8-sig',errors='replace') as previous:
                reset=previous.read(10)=='NX Module '
        with io.open(path,'w' if reset else 'a',encoding='utf-8-sig',errors='replace') as log:
            log.write(content)
        if result['state']=='error':
            result['message']+='\n오류 기록 · '+path
        return path
    except (OSError,RuntimeError) as exc:
        report.warn('실행 기록을 저장하지 못했습니다. '+one_line(exc))


@contextlib.contextmanager
def _input_references(session,uf,source,report):
    """Hold the input assembly's search path through preview, CAD and FEM."""
    folder=os.path.dirname(source)
    report.uf=uf
    report.session=session
    report.reference_dir=folder
    report.load_missing={}
    report.version_notice=False
    report.unresolved=set()
    report.catalog=_local_parts(folder,report)
    paths,index=report.catalog
    # Copies are transport files. Use absolute result paths, keep the source master first.
    opts=_read(session.Parts,'LoadOptions')
    with contextlib.ExitStack() as stack:
        _,change=stack.enter_context(_temporary_load_options(opts,report))
        _configure_load(opts,change,report)
        modes=['검색 폴더']
        if os.path.dirname(folder)!=folder:modes.append('하위 폴더 검색')
        if _read(_load_enum('LoadMethod'),'FromDirectory') is not None:modes.append('같은 폴더')
        modes.append('현재 입력 폴더')
        if opts is None:modes=['현재 입력 폴더']
        for mode in modes:
            try:
                with contextlib.ExitStack() as attempt:
                    attempt.enter_context(load_method(session,mode,folder,folder,report,paths[1:]))
                    if mode in ('검색 폴더','하위 폴더 검색'):
                        active=opts.GetSearchDirectories()[0]
                        if not active or _native_path(active[0])!=_native_path(folder):
                            raise OptionUnavailable('입력 폴더 우선 등록 실패')
                    stack.enter_context(attempt.pop_all())
                break
            except Exception as exc:
                if isinstance(exc,StopRequested) or _read(exc,'nx_option_restore_error') or mode==modes[-1]:
                    raise
                report.row('검색 폴더 등록 재시도',one_line(exc))
        if mode=='현재 입력 폴더':
            report.row('원본 폴더 사용','NX 설정 유지 · 실제 하위 PRT 연결 경로 검사')
        report.row('NX 참조 폴더 확인',folder+' · PRT %d개'%sum(map(len,index.values())))
        report.reference_mode=mode
        try:
            yield
        finally:
            report.reference_mode=None
            report.catalog=None


def run_module(session,uf,model,src,report):
    source,ipath,final=filenames(src)
    report.stage('입력 ASSY 폴더를 NX 참조 위치로 설정')
    with _working_folder(os.path.dirname(source),report), _input_references(session,uf,source,report):
        
        return _run_design(session,uf,model,source,ipath,final,report)


def _publish_mesh(session,stage,output,report):
    # Both paths share a volume. Keep the old file visible until NX has
    # closed the verified trial and we can atomically publish it.
    kind='I_PRT' if output.path.lower().endswith('.prt') else 'FEM'
    stage.close()
    if (not stage.written or _result_version(stage.path)!=stage.written
            or os.path.getsize(stage.path)==0 or _by_path(session,stage.path) is not None):
        raise RuntimeError('검증한 '+kind+' 닫기 또는 확인 실패')
    if (_native_path(output.path) in report.input_paths
            or _by_path(session,output.path) is not None
            or _result_version(output.path)!=output.original):
        raise RuntimeError(kind+' 사용 중 또는 외부 변경 · '+output.path)
    if stopped(report):
        raise StopRequested(kind+' 교체 전 중지')
    if output.original is None:
        os.rename(stage.path,output.path)
    else:
        os.replace(stage.path,output.path)
    stage.written=None
    output.written=_result_version(output.path)
    output.accepted=True
    report.row('검증된 '+kind+' 저장',output.path)


def _cad_record(grid,source,initial,ipath,old_ip,final):
    return dict(source=source,source_hash=initial,cad_hash=old_ip,ip=ipath,fem=final,
                axes=grid.axes,blocks=grid.blocks,gauges=grid.gauges)


def _restore_record(source,initial,record):
    folder=_output_dir(source)
    ip,final=record['ip'],record['fem']
    if (_native_path(record['source'])!=_native_path(source) or initial!=record['source_hash']
            or not ip.lower().endswith('_i.prt')
            or not re.fullmatch(re.escape(ip[:-4])+r'(?:_thermal(?:_[a-f0-9]+)?)?\.fem',final,re.I)
            or any(_native_path(os.path.dirname(p))!=_native_path(folder) or
                   _native_path(p)==_native_path(source) for p in (ip,final))):
        raise ValueError('입력 또는 결과 위치가 달라졌습니다. 원본을 다시 불러오세요.')
    grid=grid_from_blocks(tuple(map(tuple,record['axes'])),[(k,tuple(a),tuple(b)) for k,a,b in record['blocks']])
    grid.gauges=tuple(record['gauges'])
    return ip,final,grid


def _run_design(session,uf,model,source,ipath,final,report):
    job=dict(input=source,reference_dir=report.reference_dir,ip=ipath,fem=final,size=0.)
    sf=uf.Sf
    viewer=getattr(report,'viewer',None)
    initial=vars(report).get('batch_digest') or sha(source)
    suffix=time.strftime('.%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]+'.bak'
    cad=mesh=None
    cad_dir=None
    prior=False
    report.saved_ip=''
    existing={p.Tag for p in _open_documents(session)}
    original_display=_read(session.Parts,'BaseDisplay')
    original_work=_read(session.Parts,'BaseWork')
    try:
        report.stage('ASSY와 같은 폴더부터 참조 PRT 로드')
        master=vars(report).get("batch_master") or open_design(session,source,report)
        report.source_tags={p.Tag for p in _open_documents(session)}-existing
        if sf.IsIdealizedPart(master.Tag):
            raise ValueError('이미 이상화된 입력입니다. 원본 어셈블리를 선택하세요.')
        request=getattr(report,'resume',None)
        if request:
            record=request['record']
            tabs=True
            ipath,final,expected=_restore_record(source,initial,record)
            cad=_ResultSlot(ipath,suffix)
            cad.accepted=True
            mesh=_ResultSlot(final,suffix)
            old_ip=record['cad_hash']
            file_unchanged(ipath,old_ip)
            report.stage('저장된 I_PRT 열기 및 Master 연결 확인')
            ip=cad.reopen(session,report,session.Parts.OpenDisplay)
            _show_part(session,ip,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            bodies=solids_of(ip)
            grid=read_box(ip,bodies,model,report,expected)
            job['size']=float(request.get('size',0))
            if not math.isfinite(job['size']) or job['size']<0:
                raise ValueError('요소 크기를 확인하세요.')
            if request['action']=='apply':
                plan={}
            else:
                plan=plan_mesh(grid,job['size'] or _upper_size(grid),report)
                plan.update(last_auto=record.get('last_auto',0),preview=vars(report).get('preview'))
            report.saved_ip=ipath
        else:
            if not vars(report).get('batch_rows'):
                _save_bundle(master,report)
            rows=vars(report).get('batch_rows') or box_candidates(uf,master,model,report)
            if vars(report).get('batch_selected') is not None:
                selected=report.batch_selected
            elif viewer:
                viewer.meta['resume']=False
                viewer.before(session,master,uf,rows)
                selected=viewer.choose(rows,job,False)
            else:
                report.stage('Box 선택 및 DUMMY 조건 입력 대기')
                selected=settings_dialog(rows,job)
            file_unchanged(source,initial)
            report.row('선택',selected['label'])
            ipath,final=_component_paths(session,source,rows,selected,report)
            job.update(ip=ipath,fem=final)
            if vars(report).get('batch_selected') is not None:
                # Let NX create the final CAD leaf in an empty folder. An existing
                # same-base FEM must never interfere with FileNew or SaveAs.
                cad_output=_ResultSlot(ipath,suffix)
                cad_dir=tempfile.mkdtemp(dir=os.path.dirname(ipath),prefix='.nxm-cad-')
                ipath=os.path.join(cad_dir,os.path.basename(ipath))
            cad=_ResultSlot(ipath,suffix)
            mesh=_ResultSlot(final,suffix)
            prior=mesh.original is not None or os.path.isfile(final[:-4]+'_thermal.fem')
            if _read(report,'unresolved') and selected['comp'] is None:
                raise RuntimeError('미해결 참조가 있어 실제 배치된 Box만 선택할 수 있습니다.')
            root_solids=[find_occurrence(session,uf,selected['comp'],b) for b in selected['bodies']]
            report.stage('Foot을 제외한 본체의 최외곽선 계산')
            grid,note=Runner(master,uf,model,root_solids,report,
                             job.get('wall_mm',0.),job.get('floor_mm',0.)).rebuild()
            info=note+'\n'+selected['label']
            if _read(report,'unresolved'):
                info+='\n참조 미해결 %d종 제외 · 선택한 Box만 처리'%len(report.unresolved)
            report.row('외곽 재구성',note)
            report.stage('CAD 생성 전 2D QUAD4 접합선 검사')
            target=job['size'] or _upper_size(grid)
            plan_mesh(grid,target,report)
            report.stage('원본 ASSY와 연결된 DUMMY 준비')
            file_unchanged(source,initial)
            ip=_new_linked_dummy(session,sf,master,root_solids,cad,report)
            ref=_verify_master(session,sf,ip,master,source,ipath,report)
            report.stage('직육면체 Split 및 Foot 생성')
            bodies=replace_box(session,ip,solids_of(ip),grid,model,report)
            blank_master(ref,report)
            _same_dummy(grid,read_box(ip,bodies,model,report,grid))
            _verify_master(session,sf,ip,master,source,ipath,report)
            report.stage('DUMMY만 저장 · 원본 및 하위 PRT 저장 안 함')
            file_unchanged(source,initial)
            cad.save(session)
            file_unchanged(source,initial)
            report.stage('DUMMY 다시 열기 및 Master 연결·외곽 치수 확인')
            ip=cad.reopen(session,report,session.Parts.OpenDisplay)
            _show_part(session,ip,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            bodies=solids_of(ip)
            saved=read_box(ip,bodies,model,report,grid)
            _same_dummy(grid,saved)
            grid=saved
            info+="\nSplit · %d개 → %d개 솔리드"%(len(grid.blocks),len(bodies))
            old_ip=sha(ipath)
            file_unchanged(source,initial)
            report.row('DUMMY 확인','Master 연결 유지 · 자체 솔리드 %d개 · '%len(bodies)+ipath)
            if prior:
                info+='\nFEM 생성 시 기존 결과 교체 · '+os.path.basename(mesh.path)
            if vars(report).get('batch_selected') is not None:
                _publish_mesh(session,cad,cad_output,report)
                cad=cad_output
                ipath=cad_output.path
                report.saved_ip=ipath
                return dict(state='cad',ip=ipath,record=_cad_record(grid,source,initial,ipath,old_ip,mesh.path),
                            message=info)
            if viewer:
                viewer.after(ip,uf,bodies,info)
            report.stage('저장된 DUMMY에서 최종 2D 메시 계획 수립')
            plan=plan_mesh(grid,job['size'] or _upper_size(grid),report)
            cad.accepted=True
            report.saved_ip=ipath
            report.stage('CAD 사용자 승인 대기')
            tabs=getattr(report,'tabs',False) is True
            if tabs:
                viewer.meta.update(info=info,ip=ipath,foot=len(grid.blocks)-1,
                                   elements=len(plan['elements']),nodes=len(plan['points']))
                choice=viewer.event('review',True)
                if choice['action'] not in ('approve','cad'):
                    raise StopRequested('취소')
                approved=choice['action']=='approve'
                job['size']=float(choice.get('size',0))
                if approved and job['size']:
                    plan=plan_mesh(grid,job['size'],report)
            else:
                approved=viewer.approve(grid,plan) if viewer else confirm_cad(job,report,grid,plan,bodies,info)
            if not approved:
                return dict(state='cad',ip=ipath,record=_cad_record(grid,source,initial,ipath,old_ip,mesh.path),message='Master 연결을 유지한 DUMMY PRT만 저장했습니다.')
        file_unchanged(source,initial)
        file_unchanged(ipath,old_ip)
        
        if cad.moved and prior:
            cad.accepted=False
        report.stage('승인된 DUMMY에 2D FEM 연결')
        _verify_master(session,sf,ip,master,source,ipath,report)
        if request and request['action']=='apply':
            report.stage('선택한 Thermal FEM 다시 열기 및 메시 확인')
            if not mesh.original or sha(final)!=record.get('fem_hash'):
                raise RuntimeError('저장한 FEM이 변경되었습니다. FEM을 다시 생성하세요.')
            output=mesh
            work=os.path.join(os.path.dirname(final),'nxm_coat_'+uuid.uuid4().hex[:16]+'.fem')
            mesh=_ResultSlot(work,suffix)
            if mesh.original:
                raise FileExistsError(work)
            try:
                _transfer_verified(final,work,record['fem_hash'])
            finally:
                mesh.written=_result_version(work)
            fem=mesh.reopen(session,report,session.Parts.OpenBaseDisplay)
            activate_fem(session,sf,fem,ip,master,report)
            check_solids(fem,bodies)
            plan.update(sf=sf,grid=grid,bodies=bodies,size=record['size'],session=session,tabs=True,
                        mates=record['mates'],actual=tuple(record['actual']),mesh_hash=bytes.fromhex(record['mesh_hash']))
            verify_mesh(fem,sf,plan,report,True)
        else:
            output=mesh
            final=os.path.join(os.path.dirname(final),'nxm_'+uuid.uuid4().hex[:16]+'.fem')
            mesh=_ResultSlot(final,suffix)
            if mesh.original:
                raise FileExistsError(final)
            base=final
            finalized=False
            for attempt in range(2):
                if attempt:
                    final=_thermal_path(session,base,report)
                    mesh=_ResultSlot(final,suffix)
                report.row('새 Thermal FEM',final)
                try:
                    fem=mesh.create(session,report,lambda path,u:_space_new(session,path,u,report),ip.PartUnits)
                    break
                except _TemplateUnavailable as exc:
                    report.row('FileNew · Panel C# 재시도',one_line(exc))
                    if mesh.doc or mesh.moved or os.path.lexists(mesh.path) or _by_path(session,mesh.path):
                        raise
                    fem=_panel_thermal_create(session,mesh,ip,report)
                    finalized=True
                    break
                except Exception as exc:
                    if mesh.moved or attempt or not _name_collision(exc) or _storage_error(exc) or mesh.doc:
                        raise
                    report.row('NX 이름 충돌 · 다른 이름 재시도',one_line(exc))
                    base=os.path.splitext(base)[0]+'_'+uuid.uuid4().hex[:12]+'.fem'
                    _show_part(session,ip,report)
                    _verify_master(session,sf,ip,master,source,ipath,report)
            try:
                if not finalized:
                    from_approved(fem,ip,bodies)
                activate_fem(session,sf,fem,ip,master,report)
                if finalized:_check_space(fem)
            
                mesh.written=_result_version(final)
                sync_solids(fem,bodies)
                report.stage('본체 6면·Foot 밑면 공유 절점 2D QUAD4 생성')
                plan.update(sf=sf,grid=grid,bodies=bodies,size=job['size'],session=session,tabs=tabs)
                write_mesh(fem,plan,report)
                report.stage('2D FEM 저장 전 DUMMY 및 동기화 바디 검사')
                activate_fem(session,sf,fem,ip,master,report)
                check_solids(fem,bodies)
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                report.stage('2D FEM 저장 · DUMMY 및 원본 저장 안 함')
                mesh.save(session)
                report.stage('2D FEM 다시 열기 및 Thermal·Mesh Mating·요소 검사')
                fem=mesh.reopen(session,report,session.Parts.OpenBaseDisplay)
                activate_fem(session,sf,fem,ip,master,report)
                check_solids(fem,bodies)
                verify_mesh(fem,sf,plan,report,True)
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                _publish_mesh(session,mesh,output,report)
                mesh=output
                final=output.path
            except Exception as exc:
                report.row('FEM 검증 실패',one_line(exc))
                raise
        cad.accepted=mesh.accepted=True
        status='2D 메시 저장 완료 · 물성 설정에서 적용하세요.'
        if tabs and not request:
            viewer.meta.update(fem=final,size=plan['size'],elements=plan['actual'][0],
                               nodes=plan['actual'][1],mates=plan['mates'])
            reply=viewer.event('properties',True)
        elif request:
            reply=request
        if tabs:
            if reply.get('action')=='apply':
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                _publish_properties(session,mesh,ip,master,plan,report,reply['values'])
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                if request:
                    if sha(final)!=record['fem_hash']:
                        raise RuntimeError('물성 작업 중 FEM이 변경되었습니다.')
                    _publish_mesh(session,mesh,output,report)
                    mesh=output
                status='PanelLab 0.54 C# · 열물성·두께 및 Top 광학값 재확인 완료'
                if plan.get('pending_optics'):
                    status=plan.get('property_engine','')+' · 열물성·두께 저장 완료 · 일부 광학 물성 미적용'
                    if plan.get('optics_error'):
                        status+=' · '+plan['optics_error']
                    for zone,field in sorted(plan['pending_optics']):
                        reason=','.join(sorted(plan['optical_reasons'].get((zone,field),set())))
                        report.warn('%s 외면 %s=%s 미적용 · %s'%(zone,field,reply['values'][zone][field],reason))
                    report.warn('광학 진단 · '+os.path.join(report.optical_folder,'optical-diagnostics.tsv'))
        last_auto=(request.get('record',{}).get('last_auto',0) if request else 0)
        if not job['size'] and not (request and request['action']=='apply'):
            last_auto=plan['size']
        if request and request['action']=='mesh':
            report.row('QUAD4 시도',str(plan.get('attempts',1))+'회')
        record=_cad_record(grid,source,initial,ipath,old_ip,final)
        record['last_auto']=last_auto
        record.update(size=plan['size'],mates=plan['mates'],actual=plan['actual'],
                      mesh_hash=plan['mesh_hash'].hex(),fem_hash=sha(final))
        return dict(state='ok',ip=ipath,fem=final,record=record,
            message=status+'\n'+os.path.basename(final)+'\n'+('목표 %.8g mm · '%plan['size'])+'Space Systems Thermal · QUAD4 %d개 · 절점 %d개 · Foot 공유 모서리 %d개 · MeshMate %d개\n열해석 경계조건을 확인하세요.'%(
                plan['actual']+(plan['mates'],)))
    finally:
        
        if mesh:
            mesh.finish(session,report,False)
        if cad:
            cad.finish(session,report,False)
        if cad_dir:
            try:
                os.rmdir(cad_dir)
            except OSError as exc:
                report.warn('CAD 임시 폴더 정리 확인 · '+cad_dir+' · '+one_line(exc))
        if not cad or not cad.accepted:
            report.saved_ip=''
        elif prior and not mesh.accepted:
            report.warn('PRT만 갱신했습니다. 이전 FEM에는 새 형상이 반영되지 않았습니다.')
        if original_display is not None:
            try:
                st=session.Parts.SetDisplay(original_display,False,False)
                if isinstance(st,(tuple,list)) and len(st)>1:
                    load_rows(st[-1],report)
                if original_work is not None and session.Parts.BaseWork.Tag!=original_work.Tag:
                    session.Parts.SetWork(original_work)
            except Exception as exc:
                report.warn('기존 표시 파트 복원 실패 · '+one_line(exc))


def _reset_documents(session,owned,src):
    
    
    pending=set(owned)
    while pending:
        active={p.Tag:p for p in _open_documents(session) if p.Tag in pending}
        ordered=sorted(active,key=lambda tag:_native_path(active[tag].FullPath)!=_native_path(src))
        progress=False
        for tag in ordered:
            part=active[tag]
            if _read(part,'IsModified',True):
                continue
            try:
                close_copy(part)
                pending.remove(tag)
                progress=True
            except Exception:
                
                continue
        if not progress:
            break


def _desktop_batch(session,uf,model,src,report,request):
    """One native session per action. Only the master and its occurrences span items."""
    src,ipath,final=filenames(src)
    action=request['action']
    report.desktop_scan=action=='scan'
    report.scan_names={}
    report.scan_members=[]
    report.tabs=True
    report.resume=request if action in ('mesh','apply') else None
    started=time.monotonic()
    completed=0
    with _working_folder(os.path.dirname(src),report),_input_references(session,uf,src,report):
        report.stage('조립품 및 하위 PRT 로드')
        master=report.batch_master=open_design(session,src,report)
        if uf.Sf.IsIdealizedPart(master.Tag):
            raise ValueError('원본 조립품 또는 부품을 선택하세요.')
        original=report.batch_digest=sha(src)
        rows={}
        if action in ('scan','cad'):
            report.stage('원본 및 하위 PRT 솔리드 확인')
            report.batch_rows=box_candidates(uf,master,model,report)
            for row in report.batch_rows:
                rows[(_component_key(row),row['label'])]=row
            if not rows:
                reason=' · '+report.warnings[-1] if report.warnings else ''
                raise ValueError('체결품을 제외한 선택 가능 솔리드가 없습니다.'+reason)
            if action=='scan':
                viewer=report.viewer
                report.desktop_scan=True
                inventory=[dict(key=_component_key(r),name=_component_name(r),label=r['label'],
                                score=r.get('score',0),ids=[]) for r in report.batch_rows]
                viewer.meta.update(candidates=inventory,source_hash=original,parts=report.scan_members)
                viewer.event('inventory')
                viewer.meta.update(candidates=[])
            report.stage('조립품 및 하위 PRT 저장')
            try:
                bundle=_save_bundle(master,report)
            except StopRequested:
                raise
            except Exception as exc:
                # Preserve all possible input names when we cannot finish the copy plan.
                report.reserved_prts=set((report.catalog or ([],{}))[1])
                report.reserved_prts.update(_file_key(r['file']) for r in report.batch_rows)
                report.reserved_prts.add(_file_key(src))
                report.warn('원본으로 계속 진행 · PRT 사본 저장 생략 · '+one_line(exc))
                _save_run_log(report,dict(state='warning',message=report.warnings[-1]))
            else:
                if bundle['assembly']:
                    report.reserved_prts={_file_key(m['path']) for m in bundle['members']}
                    report.reserved_prts.add(_file_key(src))
                    report.reset_log=action=='scan'
                    _save_run_log(report,dict(state='input',message=bundle['notice']))
                    report.reset_log=False
                    report.journal.clear()
                    if action=='scan':
                        viewer.meta.update(bundle=dict(notice=bundle['notice']))
                elif action=='scan':
                    report.reset_log=True
        report.row('원본 로드','%.2f s'%(time.monotonic()-started))
        if action=='scan':
            try:
                viewer.before(session,master,uf,report.batch_rows)
            except StopRequested:
                raise
            except Exception as exc:
                report.warn('원본 3D 미리보기 생략 · '+one_line(exc))
                viewer.meta.update(candidates=inventory,groups=[])
            report.stage('이상화 대상 선택 대기')
            command=viewer.event('select',True)
            if command.get('action')!='start':
                raise StopRequested('취소')
            request=command
            action='cad'
            report.viewer=None
            del viewer
        tasks=request['jobs']
        if not tasks or action not in ('cad','mesh','apply'):
            raise ValueError('작업 목록을 확인하세요.')
        report.monitor.total=len(tasks)
        for i,task in enumerate(tasks):
            if stopped(report):break
            started=time.monotonic()
            report.monitor.done=i
            report.saved_ip=''
            report.preview=report.path+'.'+str(i)+'.quads'
            report.row('대상','%d/%d · %s · %s'%(i+1,len(tasks),action,task['label']))
            try:
                file_unchanged(src,original)
                if action=='cad':
                    report.batch_selected=rows.get((task['key'],task['label']))
                    if not report.batch_selected:
                        raise ValueError('부품 구성이 변경되었습니다. 원본을 다시 불러오세요.')
                else:
                    report.resume=dict(action=action,record=task['record'],size=request.get('size',0),
                                       values=request.get('values'))
                result=_run_design(session,uf,model,src,ipath,final,report)
            except StopRequested:
                break
            except Exception as exc:
                result=dict(state='error',message=report.phase+' · '+failure_message(exc))
                report.row('오류',traceback.format_exc())
            result.update(key=task['key'],elapsed=round(time.monotonic()-started,2))
            report.row('경과 시간','%.2f s'%result['elapsed'])
            _save_run_log(report,result)
            result['warnings']=list(report.warnings)
            put_json(report.path+'.item.'+str(i),result)
            completed+=1
            report.reset_log=False
            report.journal.clear()
            report.warnings.clear()
            report.monitor.done=i+1
            if i+1<len(tasks) and not stopped(report):
                if _by_path(session,src) is None:
                    raise RuntimeError('원본 연결이 끊겼습니다. 원본을 다시 불러오세요.')
                _show_part(session,master,report)
    return dict(state='batch',count=completed,message='일괄 작업 종료')


def _run_inputs(session,uf,model,src,report):
    while True:
        try:
            return run_module(session,uf,model,src,report)
        except ResetRequested:
            _reset_documents(session,report.source_tags,src)
            old=getattr(report,'viewer',None)
            report.saved_ip=''
            report.warnings.clear()
            if old:
                old.clear()
            src=choose_interactive()
            if not src:
                return dict(state='cancel',message='입력을 초기화했습니다.')
            report.restart(src)
            if old:
                
                
                old.input_path(src)
                report.viewer=LiveReview(report,src)
                report.viewer.sequence=old.sequence
                report.viewer.controls=old.controls
                old=None


def main():
    global NXOpen
    path=os.environ.get('NX_IDEALIZE_JOB','')
    if path:
        path=os.path.abspath(path)
    elif '__file__' in globals():
        # The launcher installs its private job beside this extracted journal.
        folder=os.path.dirname(os.path.abspath(__file__))
        fallback=os.path.join(folder,'job.json')
        if (re.fullmatch(r'NXM_[a-fA-F0-9]{14}',os.path.basename(os.path.dirname(folder))) and
                re.fullmatch('[a-fA-F0-9]{12}',os.path.basename(folder)) and os.path.isfile(fallback)):
            path=fallback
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
        report.reset_log=bool(path and request.get('reset_log'))
        if path and request.get('desktop')==530 and request['action']!='scan':
            report.tabs=True
        elif path and request.get('action') in ('mesh','apply'):
            report.tabs=True
            report.resume=request
        elif path and request.get("review")==1:
            report.tabs=request.get('tabs')==1
            report.desktop_scan=request.get('desktop')==530
            report.viewer=LiveReview(report,src)
            report.viewer.input_path(src)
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
        if path and request.get('desktop')==530:
            result=_desktop_batch(session,uf,model if model is not None else uf.Modl,src,report,request)
        else:
            result=_run_inputs(session,uf,model if model is not None else uf.Modl,src,report)
    except StopRequested as exc:
        result=dict(state='cancel',message=one_line(exc))
    except Exception as exc:
        result=dict(state='error',message=(report.phase+'\n' if report else '')+failure_message(exc))
        if report:
            report.row('오류',traceback.format_exc())
    if report and result['state']!='batch':
        if report.saved_ip:
            result['ip']=report.saved_ip
        _save_run_log(report,result)
        result['warnings']=report.warnings
        if path and (report.journal or result['state']=='error' or report.warnings):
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











































































































































































































































































































































































































































































































































































































































































































































