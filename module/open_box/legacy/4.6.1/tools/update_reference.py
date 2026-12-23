"""Reproduce NX Module's reference-folder update from the original unsigned EXE."""
import argparse
import hashlib
import struct
from pathlib import Path

ORIGINAL = '056d4d40f86ab0eb383b8efe7473cc79a3a875a50d4acf8c2b348fd48744cd4c'
JOURNAL = 'af77a392a730bb7da06b1cc457291e8c11bc52e5b85139f4d058d2e25bcac723'
HEADER = b'# -*- coding: utf-8 -*-\n# NX_ASSY_37_ENTRYPOINT\n'

# Both the original and the resumed _i.prt are siblings. Never close a part
# that was already open in the user's NX session, including during retries.
OPEN_DESIGN = """def open_design(session,path,report):
    parts=session.Parts
    folder=os.path.dirname(os.path.abspath(path))
    prior=_by_path(session,path)
    if _read(prior,'IsModified',False):
        raise RuntimeError('저장하지 않은 변경이 있는 파트입니다. '+path)
    problem=None
    for mode in ('검색 폴더','기존 NX 설정','저장 당시 경로'):
        part=None
        try:
            with load_method(session,mode,folder,'',report):
                if prior is not None:
                    part=_show_part(session,prior,report)
                    verify_rows(load_rows(parts.EnsurePartsLoadedFully([part],True),report),mode,report)
                    return part
                with _temporary_load_options(parts.LoadOptions,report) as (_,change):
                    change('ComponentsToLoad',NXOpen.LoadOptions.LoadComponents.All)
                    change('PartLoadOption',NXOpen.LoadOptions.LoadOption.FullyLoad)
                    part,status=parts.OpenDisplay(path)
                    verify_rows(load_rows(status,report),mode,report)
                    part=ensure_copy(session,path)
                    verify_rows(load_rows(parts.EnsurePartsLoadedFully([part],True),report),mode,report)
                    if not part.IsFullyLoaded:
                        raise RuntimeError('어셈블리가 부분 로드 상태입니다.')
                    return part
        except (MissingPart,OptionUnavailable) as exc:
            if _read(exc,'nx_option_restore_error'):
                raise
            if prior is None and part is not None:
                close_copy(part)
            problem=problem if isinstance(problem,MissingPart) else exc
    raise RuntimeError('어셈블리 참조 로드 실패 · '+str(problem))


"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def journal(data):
    if data.count(HEADER) != 1:
        raise ValueError('Expected one embedded Python journal')
    start = data.index(HEADER)
    end = data.index(b'\0', start)
    return data[start:end]


def build(data):
    if sha(data) != ORIGINAL:
        raise ValueError('Expected the unmodified NX_Module_37.exe from e3659ab')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    optional = pe + 24
    if data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H', data, optional)[0] != 0x20b:
        raise ValueError('Expected PE32+')
    if any(struct.unpack_from('<II', data, optional + 112 + 8*4)):
        raise ValueError('Signed executables are not supported')
    source = journal(data)
    if sha(source) != JOURNAL:
        raise ValueError('Unexpected journal')
    begin = source.index(b'def open_design(')
    end = source.index(b'def instance(', begin)
    replacement = OPEN_DESIGN.encode('utf-8')
    space = end - begin - len(replacement)
    if space < 0:
        raise ValueError('Journal is too large by %d bytes' % -space)
    updated = source[:begin] + replacement + b'\n' * space + source[end:]
    compile(updated, 'NX_Module_37.py', 'exec')
    return data.replace(source, updated, 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path, help='A new file, never overwritten')
    args = parser.parse_args()
    exe = build(args.original.read_bytes())
    with args.output.open('xb') as f:
        f.write(exe)
    print('EXE SHA256', sha(exe))
    print('Journal SHA256', sha(journal(exe)))
