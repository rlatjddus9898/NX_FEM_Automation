# -*- coding: utf-8 -*-
# NX_ASSY_37_ENTRYPOINT
"""NX Module 4.6.1 | Solid rectangular box and single-block mounting feet | Windows / NX 2007.
One assembly -> Master-linked DUMMY PRT -> Space Systems Thermal 2D QUAD4 FEM.
Run NX_Module_4.6.1.exe or use Tools > Journal > Play on this file in NX.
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
        value = session.Parts.SetDisplay(part,False,False)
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
    f.title = 'NX Module 4.6.1  |  원본 조립품 PRT 선택'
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
TITLE = 'NX Module 4.6.1'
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
        self.reference_dir=os.path.dirname(self.source)
        self.catalog=self.reference_mode=None
        self.load_missing={}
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
    seen={_read(c,'Tag') for c in children}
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
    return load_rows(load(),report)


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
            part,status=opener(path)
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
            created=part is not None
            duplicates=[r for r in rows if _already_open(r[1],str(r[2]))]
            if part is None and (duplicates or any(is_missing(r[1],r[2]) for r in rows)):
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
    missing=set(required)-{_file_key(p) for p in matches|external}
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
            status=ensure([part],True)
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
                raise MissingPart('참조 PRT를 열지 못했습니다. '+local)
            if not created:
                ensure=_read(parts,'EnsurePartsLoadedFully')
                more=load_rows(ensure([proto],False),report) if callable(ensure) else _self_load(proto,report)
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
                result=open_components(component_only,targets)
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
    if not _read(part,'IsFullyLoaded',False) or not report.load_missing:
        return False
    bound=set()
    missing=set()
    verified=set()
    for c,proto in _reference_tree(part,report):
        actual=_text(_read(proto,'FullPath'))
        if not actual or not _read(proto,'IsFullyLoaded',False) or _read(proto,'Bodies') is None:
            key=_file_key(_member_name(report.uf,c) or _read(c,'DisplayName'))
            if not key:
                return False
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
    missing.update((set(report.load_missing)|set(required))-bound)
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


def open_design(session,path,report):
    parts=session.Parts
    folder=_read(report,'reference_dir') or os.path.dirname(os.path.abspath(path))
    paths,index=_read(report,'catalog') or _local_parts(folder,report)
    problem=None
    modes=['검색 폴더','기존 NX 설정','저장 당시 경로']
    same=_read(_enum_group(NXOpen,'LoadOptions','LoadMethod'),'FromDirectory') is not None
    if same:
        modes.insert(1,'같은 폴더')
    if len(paths)>1:
        modes.insert(1,'하위 폴더 검색')
    active=_read(report,'reference_mode')
    if active:
        # Use NX's full assembly loader before attempting structure-only
        # recovery. FromDirectory uses the directory of this assembly.
        modes=[active]
        if same and active!='같은 폴더':
            modes.append('같은 폴더')
        if active=='검색 폴더' and len(paths)>1:
            modes.append('하위 폴더 검색')
        modes.append('현재 입력 폴더')
    required={}
    owned=set()
    for i,mode in enumerate(modes):
        part=None
        try:
            report.row('조립품 열기','%d/%d · %s · %s'%(i+1,len(modes),mode,path))
            with load_method(session,mode,folder,'',report,paths[1:]):
                with _temporary_load_options(parts.LoadOptions,report) as (_,change):
                    options=parts.LoadOptions
                    for key in ('AllowSubstitution','AbortOnFailure'):
                        if _read(options,key) is not None:
                            change(key,False)
                    components=_enum_group(NXOpen,'LoadOptions','LoadComponents')
                    change('ComponentsToLoad',components.All)
                    if _read(options,'PartLoadOption') is not None:
                        change('PartLoadOption',_enum_group(NXOpen,'LoadOptions','LoadOption').FullyLoad)
                    elif _read(options,'UsePartialLoading') is not None:
                        change('UsePartialLoading',False)
                    rows=[]
                    none=_parent_mode(components)
                    structure=((mode=='현재 입력 폴더' if active else mode in ('검색 폴더','하위 폴더 검색'))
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
    def visit(part,comp,labels):
        pulse(report,'조립 위치별 Box 후보 확인',len(rows),unit='개')
        if not part.IsFullyLoaded:
            raise RuntimeError('완전 로드가 필요한 구성품입니다. '+labels[-1])
        bodylist=[]
        if _read(part,'Bodies') is None:
            report.warn('바디 목록 확인 불가 · '+labels[-1])
        elif comp is not None or not _read(report,'unresolved'):
            bodylist=solids_of(part)
        for i,body in enumerate(bodylist):
            if _read(report,'unresolved') and (comp.Tag,body.Tag) not in report.verified:
                continue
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
        children=_assembly_children(uf,part,comp)
        for i,child in enumerate(children):
            if child.IsSuppressed:
                continue
            proto=_component_part(child,docs)
            name=child.DisplayName
            if not _read(proto,'FullPath') or (_read(report,'unresolved') and not _read(proto,'IsFullyLoaded',False)):
                report.row('표시 제외',name)
                continue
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


def _projected_box(mesh,seed,report,wall_mm,floor_mm,tol,body,factor,extra):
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


def _split_paths(grid):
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
        result=session.Parts.SetDisplay(fem,False,False)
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


def _metric_template():
    folders=[]
    for key in ('UGII_BASE_DIR','UGII_ROOT_DIR','UGII_TEMPLATE_DIR'):
        for raw in os.getenv(key,'').split(';'):
            root=os.path.expandvars(raw.strip().strip('"'))
            if not os.path.isabs(root):
                continue
            if key=='UGII_ROOT_DIR':
                root=os.path.dirname(os.path.normpath(root))
            folders.append(root if key=='UGII_TEMPLATE_DIR' else os.path.join(root,'simulation','templates'))
    folders.append(r'C:\Program Files\Siemens\NX2007\simulation\templates')
    for folder in folders:
        path=os.path.join(folder,_METRIC)
        if os.path.isfile(path):
            return path
    raise RuntimeError('Thermal FEM 템플릿 누락 · '+_METRIC+' · '+' / '.join(folders))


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
    source=_metric_template()
    if _native_path(source)==_native_path(path):
        raise RuntimeError('템플릿과 FEM 저장 경로가 같습니다.')
    for native,key in ((False,_METRIC),(False,source),(True,_METRIC),(True,source),(False,None)):
        palette=key is None
        if palette:
            key=_palette(source)
            if not key:
                break
        new=session.Parts.FileNew()
        try:
            report.row('Thermal FileNew',key)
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
            if not fem or _native_path(fem.FullPath)!=_native_path(path) or unit_factor(fem)!=1.:
                raise RuntimeError('Thermal FEM 경로 또는 단위 불일치')
            return fem
        except Exception as exc:
            report.row('FileNew',one_line(exc))
            if (os.path.exists(path) or _by_path(session,path) or _storage_error(exc) or _name_collision(exc) or
                    not re.search('template|템플',str(exc),re.I)):
                raise
            last=exc
        finally:
            new.Destroy()
    raise RuntimeError('Thermal 템플릿 선택 실패 · '+source+' · '+one_line(last))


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
    def trial(size,keep=False):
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
                if size<=minimum or keep and size!=upper:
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
    # Freeze both selections before the first CommitMesh. Once a region
    # is meshed, NX may omit its faces in subsequent polygon queries.
    # Undo invalidates handles, so never reuse a selection across trials.
    if plan.get('tabs'):
        groups={'BOX':[],'FOOT':[]}
        for face in faces:
            groups[plan['face_groups'][face.Tag]].append(face)
        if not groups['BOX'] or (len(plan['grid'].blocks)>1 and not groups['FOOT']):
            raise _SkinError('메시 생성 전 본체 또는 Foot 선택 누락')
        report.row('생성 전 선택','본체 %d면 · Foot 밑면 %d면'%(
            len(groups['BOX']),len(groups['FOOT'])))
    else:
        groups={'외곽':faces}
    for key,subset in groups.items():
        if subset:
            _commit_skin(fem,subset,size,report,key)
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
    try:
        label=0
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
            if e.Shape!=_enum_group(NXOpen.CAE,'ElementTypes','Shape').Quad or len(ns)!=4:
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
                    raise RuntimeError('본체와 Foot이 동일한 메시를 사용합니다.')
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
    plan['actual']=counts
    report.row('Space Systems Thermal','QUAD4 %d · 절점 %d · 공통 모서리 %d'%counts)


# Thermal shell cards. Values on the UI wire are always SI except thickness in mm.
_FIELDS={
 't':'THICKNESS SHELLTHICKNESS ELEMENTTHICKNESS WALLTHICKNESS THICKSHELL MEMBRANETHICKNESS',
 'rho':'MASSDENSITY DENSITY RHO',
 'cp':'SPECIFICHEAT SPECIFICHEATCAPACITY SPECIFICHEATATCONSTANTPRESSURE CP SPHEAT',
 'k':'THERMALCONDUCTIVITY CONDUCTIVITY K',
 'alpha':'SOLARABSORPTIVITY SOLARABSORPTANCE SOLARABSORPTION SOLARABSORPTIONCOEFFICIENT ABSORPTIVITY ABSORPTANCE SOLARALPHA',
 'epsilon':'IREMISSIVITY INFRAREDEMISSIVITY EMISSIVITY THERMALEMISSIVITY HEMISPHERICALEMISSIVITY INFRAREDEMITTANCE'}
_SI={'rho':'KilogramPerCubicMeter KilogramPerMeterCubed kg/m3',
     'cp':'JoulePerKilogramCelsius JoulePerKilogramKelvin J/(kg*K) J/kg/K J/(kg*C)',
     'k':'WattPerMeterCelsius WattPerMeterKelvin W/(m*K) W/m/K W/(m*C)'}


def _material_specs(values,has_foot):
    specs={}
    for zone in (('BOX','FOOT') if has_foot else ('BOX',)):
        data=values[zone]
        name=str(data.get('name') or '').strip()
        if not name or len(name)>50 or any(c in name for c in '\r\n\t'):
            raise ValueError(zone+' 재질 이름 확인')
        spec={'name':'MOD_'+zone+'_'+name}
        for key in _FIELDS:
            v=float(data[key])
            if not math.isfinite(v) or (not 0<=v<=1 if key in ('alpha','epsilon') else v<=0):
                raise ValueError(zone+' 입력 범위 오류 · '+key)
            spec[key]=v
        specs[zone]=spec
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
        except Exception:
            pass
    for u in _items(fem.UnitCollection):
        if any(_key(_read(u,attr,'')) in [_key(n) for n in names] for attr in ('TypeName','Abbreviation')):
            return u
    raise RuntimeError('열물성 SI 단위 없음 · '+names[0])


def _fields(t):
    return [t.GetPropertyNameByIndex(i) for i in range(t.GetPropertyCount())]


def _thermal_scalar(fem,t,field,value,write):
    key=next((k for k in _fields(t) if _key(k) in _FIELDS[field].split()),None)
    if not key:
        raise RuntimeError('열물성 항목 없음 · '+field+' · '+str(_fields(t)))
    unit=_unit_for(fem,field)
    kind=_key(t.GetBasePropertyType(key))
    if kind.endswith('SCALARFIELDWRAPPER'):
        if write:
            expr=fem.Expressions.CreateSystemExpressionWithUnits(format(value,'.16g'),unit)
            t.SetScalarFieldWrapperPropertyValue(key,fem.FieldManager.CreateScalarFieldWrapperWithExpression(expr))
        expr=t.GetScalarFieldWrapperPropertyValue(key).GetExpression()
        actual=expr.Units
        result=expr.GetValueUsingUnits(_enum_group(NXOpen,'Expression','UnitsOption').Expression)
    elif unit is None and kind.endswith('DOUBLE'):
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


def _new_material(fem,spec):
    factory=fem.MaterialManager.PhysicalMaterials
    b=factory.CreatePhysicalMaterialBuilder(_enum_group(NXOpen,'PhysicalMaterial','Type').Isotropic)
    try:
        b.ItemName=spec['name']
        for field in _SI:
            _thermal_scalar(fem,b.ItemPropertyTable,field,spec[field],True)
        return b.Commit()
    finally:
        b.Destroy()


def _shell_tables(fem,mesh,zone,write,report):
    tables={}
    def visit(t):
        if t is None or t.Tag in tables:
            return
        tables[t.Tag]=t
        report.row(zone+' 물성 필드',str(_fields(t)))
        for k in _fields(t):
            if _key(t.GetPropertyType(k)).endswith('NAMEDPROPERTYTABLE'):
                child=t.GetNamedPropertyTablePropertyValue(k)
                if child is not None:
                    visit(child.PropertyTable)
    visit(mesh.MeshCollector.ElementPropertyTable)
    visit(mesh.ElementPropertyTable)
    def locate(field):
        for t in tables.values():
            for k in _fields(t):
                if field=='mat':
                    if _key(t.GetPropertyType(k)).endswith('PHYSICALMATERIAL'):
                        return t,k
                elif _key(k) in _FIELDS[field].split():
                    return t,k
        return None
    def create(optical):
        solver=fem.GetSolverAndAnalysisType()[0]
        keys=('OPTIC',) if optical else ('PHYSICAL','SHELLPROPERTY')
        for t in list(tables.values()):
            for k in _fields(t):
                if not any(a in _key(k) for a in keys) or not _key(t.GetPropertyType(k)).endswith('NAMEDPROPERTYTABLE'):
                    continue
                if t.GetNamedPropertyTablePropertyValue(k) is not None:
                    continue
                choices=['Thermo-Optical Properties','Thermo Optical Properties','Optical Properties'] if optical else ['Shell Property','Shell']
                factory=(fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable if optical
                         else fem.PhysicalPropertyTables.CreatePhysicalPropertyTable)
                for desc in [t.GetPropertyDescriptorName(k),k]+choices:
                    if not desc:
                        continue
                    try:
                        item=factory(desc,solver,solver,'MOD_'+zone+'_'+uuid.uuid4().hex[:8],0)
                    except Exception as exc:
                        report.row('물성 카드 '+desc,one_line(exc))
                        continue
                    if item is not None:
                        t.SetNamedPropertyTablePropertyValue(k,item)
                        visit(item.PropertyTable)
                        return
    if write and (not locate('mat') or not locate('t')):
        create(False)
    if write and (not locate('alpha') or not locate('epsilon')):
        create(True)
    result={field:locate(field) for field in ('mat','t','alpha','epsilon')}
    missing=[k for k,v in result.items() if v is None]
    if missing:
        raise RuntimeError(zone+' NX 물성 카드 없음 · '+str(missing))
    return result


def _assign_shells(fem,plan,specs,write,report):
    manager=fem.BaseFEModel.MeshManager
    meshes=list(plan['owners'].values())
    if {zone for zone,m in meshes}!=set(specs):
        raise RuntimeError('물성 대상 영역 불일치')
    box={m.MeshCollector.Tag for zone,m in meshes if zone=='BOX'}
    clones={}
    for zone,m in meshes:
        c=m.MeshCollector
        if zone=='FOOT' and c.Tag in box:
            if not write:
                raise RuntimeError('본체와 Foot의 Collector가 분리되지 않았습니다.')
            if c.Tag not in clones:
                clones[c.Tag]=manager.MeshCollectorClone(c)
            manager.MoveMeshToNewCollector(m,True,c,clones[c.Tag])
    if clones:
        fem.BaseFEModel.UpdateFemodel()
    cards={}
    owners={}
    for zone,m in meshes:
        report.stage(zone+' · 2D 열물성 '+('설정' if write else '재확인'))
        collector=m.MeshCollector
        if owners.setdefault(collector.Tag,zone)!=zone:
            raise RuntimeError('본체와 Foot의 Collector 중복')
        fields=_shell_tables(fem,m,zone,write,report)
        for t,k in fields.values():
            if owners.setdefault(t.Tag,zone)!=zone:
                raise RuntimeError('본체와 Foot의 물성 카드 중복 · '+k)
        cards[m.Tag]=fields
    materials={}
    for zone,m in meshes:
        spec=specs[zone]
        fields=cards[m.Tag]
        t,k=fields['mat']
        if write:
            if zone not in materials:
                materials[zone]=_new_material(fem,spec)
            opt=fem.NewMaterialOptions()
            try:
                opt.MaterialInherited=False
                opt.Material=materials[zone]
                t.SetPhysicalMaterialPropertyValue(k,opt)
            finally:
                opt.Dispose()
        opt=t.GetPhysicalMaterialPropertyValue(k)
        try:
            if opt.MaterialInherited or opt.Material is None or opt.Material.Name!=spec['name']:
                raise RuntimeError(zone+' 재질 연결 확인 실패')
            for field in _SI:
                _thermal_scalar(fem,opt.Material.GetPropTable(),field,spec[field],False)
        finally:
            opt.Dispose()
        for field in ('t','alpha','epsilon'):
            _thermal_scalar(fem,fields[field][0],field,spec[field],write)
    report.row('물성 확인',str(specs))


def _publish_properties(session,slot,ip,master,plan,report,values):
    import shutil
    specs=_material_specs(values,len(plan['grid'].blocks)>1)
    path=slot.path
    backup=path+'.'+uuid.uuid4().hex+'.before-properties.bak'
    saved=False
    if _result_version(path)!=slot.written:
        raise RuntimeError('물성 입력 중 FEM이 변경되었습니다.')
    with open(path,'rb') as src,open(backup,'xb') as dst:
        shutil.copyfileobj(src,dst)
    if sha(path)!=sha(backup):
        raise RuntimeError('물성 적용 전 FEM 백업 확인 실패')
    try:
        fem=slot.doc
        _assign_shells(fem,plan,specs,True,report)
        fem.BaseFEModel.UpdateFemodel()
        verify_mesh(fem,plan['sf'],plan,report,True)
        _assign_shells(fem,plan,specs,False,report)
        report.stage('물성 적용 FEM 저장')
        saved=True
        slot.save(session)
        fem=slot.reopen(session,report,session.Parts.OpenBaseDisplay)
        activate_fem(session,plan['sf'],fem,ip,master,report)
        check_solids(fem,plan['bodies'])
        verify_mesh(fem,plan['sf'],plan,report,True)
        _assign_shells(fem,plan,specs,False,report)
    except Exception:
        report.warn('물성 적용 실패 · 검증된 메시 백업 '+backup)
        slot.close()
        if saved and _by_path(session,path) is None and _result_version(path)==slot.written:
            os.replace(backup,path)
            report.warnings[-1]='물성 적용 실패 · 기존 메시 복원 '+path
        raise
    try:
        os.remove(backup)
    except OSError:
        report.warn('백업 보관 '+backup)


# ---------- Transaction boundaries ----------
def filenames(src):
    source=os.path.abspath(src)
    base,ext=os.path.splitext(source)
    if ext.lower()!='.prt' or not os.path.isfile(source):
        raise ValueError('저장된 원본 NX 어셈블리(.prt) 한 개를 선택하세요.')
    if base.lower().endswith('_i'):
        raise ValueError('원본 조립품 PRT를 선택하세요. _i.prt는 새로 만듭니다.')
    return source,base+'_i.prt',base+'_i_thermal.fem'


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
        # The backup does not end in .prt, so it cannot be seen as a child.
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
        # A failed NX call must never enroll an existing user document in cleanup.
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
        # Save only this new document, never SaveAs a linked assembly tree.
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
        obj,status=opener(self.path)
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
            # A failed first build must not leave an unverified PRT for the next run.
            if (not self.accepted and self.written and self.path.lower().endswith('.prt')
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
            # Never overwrite a third-party file that appeared after staging.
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
    # Keep failed FEM validation visible even when this is a first build.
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
        opts.SetSolverOptions(_SPACE,'Thermal',ax)
        opts.SetAutoGenIdeal(False)
        opts.SetCadData(ip,'')
        opts.SetGeometryOptions(_enum_group(cae,'FemCreationOptions','UseBodiesOption').SelectedBodies,
                                bodies,sync)
        opts.SetDescription(['NX Module DUMMY 2D QUAD4'])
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
    stem=os.path.splitext(source)[0]+'_NX_Module'
    content='\n'.join([TITLE+'  '+time.strftime('%Y-%m-%d %H:%M:%S'),
                      '원본  '+source,'작업 폴더  '+report.reference_dir,
                      '상태  '+result['state'],result.get('message',''),'']+report.journal)+'\n'
    # Never truncate an existing log or another session's output.
    stamp=time.strftime('%Y%m%d_%H%M%S')
    for i in range(100):
        path=stem+'_'+stamp+('' if not i else '_%02d'%i)+'.log'
        try:
            with io.open(path,'x',encoding='utf-8-sig',errors='replace') as log:
                log.write(content)
            report.row('실행 기록',path)
            if result['state']=='error':
                result['message']+='\n원본 폴더 오류 기록 · '+os.path.basename(path)
            return path
        except FileExistsError:
            continue
        except OSError as exc:
            # A read-only folder should never obscure the original error.
            report.warn('입력 폴더에 실행 기록을 저장하지 못했습니다. '+one_line(exc))
            return
    report.warn('동일 시각의 실행 기록이 많아 새 로그를 저장하지 못했습니다.')


@contextlib.contextmanager
def _input_references(session,uf,source,report):
    """Hold the input assembly's search path through preview, CAD and FEM."""
    folder=os.path.dirname(source)
    report.uf=uf
    report.session=session
    report.reference_dir=folder
    report.load_missing={}
    report.unresolved=set()
    report.catalog=_local_parts(folder,report)
    paths,index=report.catalog
    opts=_read(session.Parts,'LoadOptions')
    if opts is None:
        raise OptionUnavailable('NX 참조 폴더 설정을 읽을 수 없습니다. '+folder)
    with contextlib.ExitStack() as stack:
        # Restore the user's options on every exit (including Reset).
        _,change=stack.enter_context(_temporary_load_options(opts,report))
        for key in ('AllowSubstitution','AbortOnFailure'):
            if _read(opts,key) is not None:
                change(key,False)
        if _read(opts,'PartLoadOption') is not None:
            change('PartLoadOption',_enum_group(NXOpen,'LoadOptions','LoadOption').FullyLoad)
        elif _read(opts,'UsePartialLoading') is not None:
            change('UsePartialLoading',False)
        components=_enum_group(NXOpen,'LoadOptions','LoadComponents')
        change('ComponentsToLoad',components.All)
        modes=['검색 폴더']
        if os.path.dirname(folder)!=folder:
            modes.append('하위 폴더 검색')
        if _read(_enum_group(NXOpen,'LoadOptions','LoadMethod'),'FromDirectory') is not None:
            modes.append('같은 폴더')
        for mode in modes:
            try:
                stack.enter_context(load_method(session,mode,folder,folder,report,paths[1:]))
                break
            except OptionUnavailable as exc:
                if _read(exc,'nx_option_restore_error') or mode==modes[-1]:
                    raise
                report.row('검색 폴더 등록 재시도',one_line(exc))
        if mode!='같은 폴더':
            active=opts.GetSearchDirectories()[0]
            if not active or _native_path(active[0])!=_native_path(folder):
                raise RuntimeError('NX 첫 번째 검색 위치에 입력 폴더를 등록하지 못했습니다. '+folder)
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
        # A legacy _i.fem can also reserve the DUMMY stem before FileNew.
        folder=os.path.dirname(source)
        occupied=_nx_names(session,folder,report,os.path.basename(ipath).casefold())
        if os.path.splitext(os.path.basename(ipath))[0].casefold() in occupied:
            used=_nx_names(session,folder,report)
            for n in range(2,10000):
                stem=os.path.splitext(source)[0]+'_%03d_i'%n
                if os.path.basename(stem).casefold() not in used:
                    ipath,final=stem+'.prt',stem+'_thermal.fem'
                    report.row('기존 기본 이름 보존',ipath)
                    break
            else:
                raise RuntimeError('DUMMY 이름을 확보할 수 없습니다.')
        return _run_design(session,uf,model,source,ipath,final,report)


def _run_design(session,uf,model,source,ipath,final,report):
    job=dict(input=source,reference_dir=report.reference_dir,ip=ipath,fem=final,size=0.)
    sf=uf.Sf
    viewer=getattr(report,'viewer',None)
    initial=sha(source)
    suffix=time.strftime('.%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]+'.bak'
    cad=_ResultSlot(ipath,suffix)
    folder=os.path.dirname(final)
    old_stem=os.path.splitext(os.path.basename(ipath))[0].casefold()
    prior=any(re.fullmatch(re.escape(old_stem)+r'(?:_thermal(?:_\d+)?|_thermal_[a-f0-9]{12})?\.fem',n.casefold())
              for n in os.listdir(folder))
    mesh=_ResultSlot(_thermal_path(session,final,report),suffix)
    job['fem']=mesh.path
    report.saved_ip=''
    existing={p.Tag for p in _open_documents(session)}
    original_display=_read(session.Parts,'BaseDisplay')
    original_work=_read(session.Parts,'BaseWork')
    try:
        report.stage('ASSY와 같은 폴더부터 참조 PRT 로드')
        master=open_design(session,source,report)
        report.source_tags={p.Tag for p in _open_documents(session)}-existing
        if sf.IsIdealizedPart(master.Tag):
            raise ValueError('이미 이상화된 입력입니다. 원본 어셈블리를 선택하세요.')
        rows=box_candidates(uf,master,model,report)
        if viewer:
            viewer.meta['resume']=False
            viewer.before(session,master,uf,rows)
            selected=viewer.choose(rows,job,False)
        else:
            report.stage('Box 선택 및 DUMMY 조건 입력 대기')
            selected=settings_dialog(rows,job)
        file_unchanged(source,initial)
        report.row('선택',selected['label'])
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
            info+='\n기존 FEM 보존 · 새 FEM '+os.path.basename(mesh.path)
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
            return dict(state='cad',ip=ipath,message='Master 연결을 유지한 DUMMY PRT만 저장했습니다.')
        file_unchanged(source,initial)
        file_unchanged(ipath,old_ip)
        # If an approved rebuild of an existing pair fails, restore both.
        if cad.moved and prior:
            cad.accepted=False
        report.stage('승인된 DUMMY에 2D FEM 연결')
        _verify_master(session,sf,ip,master,source,ipath,report)
        base=final
        for attempt in range(2):
            final=_thermal_path(session,base,report)
            mesh=_ResultSlot(final,suffix)
            report.row('새 Thermal FEM',final)
            try:
                if mesh.original is not None:
                    raise FileExistsError('File already exists')
                fem=mesh.create(session,report,lambda path,u:_space_new(session,path,u,report),ip.PartUnits)
                break
            except Exception as exc:
                if attempt or not _name_collision(exc) or _storage_error(exc) or mesh.doc:
                    raise
                report.row('NX 이름 충돌 · 다른 이름 재시도',one_line(exc))
                base=os.path.splitext(base)[0]+'_'+uuid.uuid4().hex[:12]+'.fem'
                _show_part(session,ip,report)
                _verify_master(session,sf,ip,master,source,ipath,report)
        try:
            from_approved(fem,ip,bodies)
            activate_fem(session,sf,fem,ip,master,report)
            # FinalizeCreation may materialize the new FEM before the mesh save.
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
        except Exception as exc:
            if not mesh.moved and mesh.written and os.path.isfile(final):
                try:
                    with io.open(_failed_fem(final),'x',encoding='utf-8-sig') as note:
                        note.write('NX Module 4.6.1 · FEM 검증 실패\n'+one_line(exc))
                except OSError as problem:
                    report.row('실패 기록',one_line(problem))
            raise
        cad.accepted=mesh.accepted=True
        status='물성 미적용'
        if tabs:
            viewer.meta.update(fem=final,size=plan['size'],elements=plan['actual'][0],
                               nodes=plan['actual'][1],mates=plan['mates'])
            reply=viewer.event('properties',True)
            if reply.get('action')=='apply':
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                _publish_properties(session,mesh,ip,master,plan,report,reply['values'])
                file_unchanged(source,initial)
                file_unchanged(ipath,old_ip)
                status='물성 저장 및 재검증 완료'
        return dict(state='ok',ip=ipath,fem=final,
            message=status+'\n'+os.path.basename(final)+'\n'+('목표 %.8g mm · '%plan['size'])+'Space Systems Thermal · QUAD4 %d개 · 절점 %d개 · Foot 공유 모서리 %d개 · MeshMate %d개\n열해석 경계조건을 확인하세요.'%(
                plan['actual']+(plan['mates'],)))
    finally:
        # Only exact new output paths are owned. Inputs stay in their session.
        mesh.finish(session,report,True)
        cad.finish(session,report,prior)
        if not cad.accepted:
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
    # Only originals opened by our own assembly loader. Never close a
    # pre-existing document or an unrelated part opened during the wait.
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
                # NX can keep a component until its parent has been closed.
                continue
        if not progress:
            break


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
                # A new input has new paths, a new book and a new set of
                # candidates. Only the message counters and defaults persist.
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
            report.tabs=request.get('tabs')==1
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
        result=_run_inputs(session,uf,model if model is not None else uf.Modl,src,report)
    except StopRequested as exc:
        result=dict(state='cancel',message=one_line(exc))
    except Exception as exc:
        result=dict(state='error',message=(report.phase+'\n' if report else '')+failure_message(exc))
        if report:
            report.row('오류',traceback.format_exc())
    if report:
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
