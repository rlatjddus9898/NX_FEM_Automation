"""Build and check the standalone Windows Forms NX Module launcher."""
import argparse
import ast
import os
import shutil
import struct
import subprocess
from pathlib import Path
from update_reference import HEADER, sha

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'source'/'NX_Module.py'
VERSION='4.6.1'
FILENAME='NX_Module_'+VERSION+'.exe'
ALIAS='NX_Module_37.exe'


def packed_source():
    raw=SOURCE.read_bytes()
    ast.parse(raw,feature_version=(3,8))
    if not raw.startswith(HEADER) or ('NX Module '+VERSION).encode() not in raw:
        raise ValueError('Unexpected NX journal')
    return raw


def journal(data):
    if data.count(HEADER)!=1:
        raise ValueError('Expected one embedded NX journal')
    start=data.index(HEADER)
    size=struct.unpack_from('<I',data,start-4)[0]
    return data[start:start+size]


def verify():
    data=(ROOT/FILENAME).read_bytes()
    if data[:2]!=b'MZ' or (ROOT/ALIAS).read_bytes()!=data or journal(data)!=packed_source():
        raise ValueError('Unexpected EXE or resource')
    expected=''.join(sha(data)+'  '+f+'\n' for f in (FILENAME,ALIAS))
    if (ROOT/'SHA256SUMS').read_text()!=expected:
        raise ValueError('Checksum mismatch')
    print('Verified',FILENAME,sha(data))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['build','verify'])
    args=parser.parse_args()
    if args.action=='build':
        packed_source()
        compiler=os.getenv('CSC') or shutil.which('mcs') or shutil.which('csc')
        if not compiler:
            raise RuntimeError('Set CSC to mcs or .NET Framework csc.exe')
        subprocess.run([compiler,'-target:winexe','-platform:x64','-optimize+','-out:'+FILENAME,
            '-resource:source/NX_Module.py,NX_Module.py','-r:System.Windows.Forms.dll',
            '-r:System.Drawing.dll','-r:System.Web.Extensions.dll','source/Module.cs'],cwd=str(ROOT),check=True)
        data=(ROOT/FILENAME).read_bytes()
        (ROOT/ALIAS).write_bytes(data)
        (ROOT/'SHA256SUMS').write_bytes(''.join(sha(data)+'  '+f+'\n' for f in (FILENAME,ALIAS)).encode())
    verify()
