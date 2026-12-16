"""Build or verify Longeron locally. Does not upload, access NX, or fetch dependencies."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT/'dist'
ALIAS = 'Longeron.exe'
KIT = 'Longeron_TestKit.zip'
VERSION = '2.9'
SMALL = f'Longeron_{VERSION}_Windows.zip'
EXE = f'Longeron_{VERSION}.exe'
JOURNAL = 'NX_Assy_37.py'
JOURNAL_SHA = '48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03'
OUTPUTS = (EXE, ALIAS, SMALL, KIT)
EXAMPLES = ('source.poly','00_source.step','02_rectified.step','03_replaced.step',
            '04_split.step','05_sheets.step','06_longeron.bdf','sections.csv',
            'interfaces.csv','mating.txt','nx_mesh.txt','shell_regions.csv','shell_planes.csv','thickness.csv','kept_steps.csv','rectification.csv','stations.csv','split_planes.csv','original_faces.csv','changes.csv','quality.csv')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inputs():
    # Package only distribution sources, scripts, curated test records and documentation.
    patterns = ['README.txt','README.md','source/*.cs','source/*.cmd','source/Bridge.vb',
                'source/Longeron.ico','source/Selection.py','source/BlendRecovery.py','source/StepPolicy.py','source/'+JOURNAL,'checks/*.txt','checks/*.csv',
                'checks/*.png','checks/solid_2.5/*.step','checks/solid_2.5/*.poly','checks/solid_2.6/*.step','checks/solid_2.7/*.step','checks/solid_2.8/*.step','checks/ui.log','checks/scripts/*.py','checks/scripts/*.cs',
                'checks/preview/00000001.[abc]','checks/preview/review.nxcmp','docs/*.txt','tools/build.py']
    result = {}
    for pattern in patterns:
        for p in sorted(ROOT.glob(pattern)):
            if p.is_symlink() or ROOT not in p.resolve().parents:
                raise ValueError(f'Unexpected path {p}')
            name = p.relative_to(ROOT).as_posix()
            data = p.read_bytes()
            if p.suffix == '.cmd':
                data = data.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
            result[name] = data
    if sha(result['source/'+JOURNAL]) != JOURNAL_SHA:
        raise ValueError('Original NX 3.7 journal changed. Check line endings.')
    ast.parse(result['source/'+JOURNAL].decode('utf8'),feature_version=(3,8))
    ast.parse(result['source/StepPolicy.py'].decode('utf8'),feature_version=(3,8))
    ast.parse(result['source/Selection.py'].decode('utf8'),feature_version=(3,8))
    ast.parse(result['source/BlendRecovery.py'].decode('utf8'),feature_version=(3,8))
    if re.search(rb'(?i)\bHashSet\s*\(\s*Of\b|\bSystem\.Linq\b',result['source/Bridge.vb']):
        raise ValueError('NX journal may not have a reference to System.Core')
    return result


def source_hash(files):
    sums={n:sha(v) for n,v in files.items() if n.startswith('source/')}
    return sha(json.dumps(sums,sort_keys=True).encode())


def check(value, what):
    if not value:
        raise ValueError(what)


def command(cwd, *args, env=None):
    proc = subprocess.run(args,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL,timeout=180)
    text = proc.stdout.decode('utf-8','replace')
    if proc.returncode:
        raise RuntimeError(f'{args[0]} failed\n{text[-2600:]}')
    return text


def compile_app(files, tmp):
    src = tmp/'src'
    src.mkdir()
    for name, data in files.items():
        if name.startswith('source/'):
            (src/Path(name).name).write_bytes(data)
    exe = tmp/EXE
    if os.name == 'nt':
        report = command(src,'cmd.exe','/d','/c','Build.cmd','test')
        shutil.copyfile(src/'build'/EXE, exe)
        compiler = 'Windows .NET Framework csc'
    else:
        refs='System.dll,System.Core.dll,System.Xml.dll,System.Windows.Forms.dll,System.Drawing.dll,System.Web.Extensions.dll'
        cs = ['src/'+p.name for p in sorted(src.glob('*.cs')) if not p.name.endswith('Tests.cs')]
        if os.environ.get('LONGERON_CSC'):
            csc = Path(os.environ['LONGERON_CSC']).resolve()
            api = Path(os.environ['LONGERON_FX']).resolve()
            base = ['mono',str(csc),'/noconfig','/nostdlib+','/nologo','/codepage:65001',
                    '/lib:'+str(api),'/r:mscorlib.dll,'+refs,'/deterministic+']
            compiler = 'Roslyn '+command(tmp,'mono',str(csc),'/version').strip()+' on Mono'
        elif os.environ.get('LONGERON_FX'):
            api = Path(os.environ['LONGERON_FX']).resolve()
            base = ['mcs','-langversion:5','-noconfig','-nostdlib']
            base.extend('-r:'+str(api/name) for name in ('mscorlib.dll',*refs.split(',')))
            compiler = 'Mono mcs (explicit .NET Framework reference assemblies)'
        else:
            base = ['mcs','-langversion:5','-r:'+refs]
            compiler = 'Mono mcs'
        command(tmp,*base,'-target:winexe','-win32icon:src/Longeron.ico','-platform:anycpu',
                '-optimize+','-out:'+EXE,'-resource:src/Bridge.vb,Bridge.vb',
                '-resource:src/'+JOURNAL+','+JOURNAL,'-resource:src/Selection.py,Selection.py','-resource:src/BlendRecovery.py,BlendRecovery.py','-resource:src/StepPolicy.py,StepPolicy.py',*cs)
        command(tmp,*base,'-target:exe','-main:Longeron.Tests','-out:Tests.exe',*cs,*('src/'+p.name for p in sorted(src.glob('*Tests.cs'))))
        report = command(tmp,'mono','Tests.exe')
    passed = re.search(r'PASS: (\d+) checks',report)
    check(passed and int(passed[1])>=266,'Incomplete core test run')
    env = dict(os.environ,LONGERON_TEST_EXE=str(exe))
    tests = command(ROOT,sys.executable,'checks/scripts/test_idealize.py',env=env)
    check('Ran 11 tests' in tests and 'OK' in tests,'3.7 checks failed')
    for script in ('test_blend_recovery.py','test_level.py','test_policy.py'):
        outcome=command(ROOT,sys.executable,'-B','checks/scripts/'+script,env=env)
        check('OK' in outcome and 'Ran 0 tests' not in outcome,script+' failed')
    results = {}
    for angle in ('90','120'):
        launch=[] if os.name=='nt' else ['mono']
        command(tmp,*launch,str(exe),'--demo',angle,'--out',angle)
        dest, = (tmp/angle).glob('Longeron_*')
        for name in EXAMPLES:
            results['examples/'+angle+'/'+name]=(dest/name).read_bytes()
    return exe.read_bytes(), compiler, int(passed[1]), results


def sums(hashes):
    return ''.join(hashes[n]+'  '+n+'\n' for n in OUTPUTS).encode()


def verify(files, dest):
    manifest = json.loads((dest/'build.json').read_text(encoding='utf-8'))
    check(manifest['version']==VERSION,'Release version mismatch')
    check(source_hash(files)==manifest['source_sha256'],'Source mismatch')
    hashes={n:sha((dest/n).read_bytes()) for n in OUTPUTS}
    check(hashes==manifest['artifacts'] and (dest/'SHA256SUMS').read_bytes()==sums(hashes),'Checksum mismatch')
    exe=(dest/EXE).read_bytes()
    check((dest/ALIAS).read_bytes()==exe,'Compatibility EXE mismatch')
    offset=int.from_bytes(exe[60:64],'little')
    check(exe[:2]==b'MZ' and exe[offset:offset+4]==b'PE\0\0','Windows PE header')
    major,minor,patch=(list(map(int,VERSION.split('.')))+[0])[:3]
    version=(major<<16)|minor
    # VS_FIXEDFILEINFO signature, structure version, file version and product version.
    check(struct.pack('<6I',0xFEEF04BD,0x10000,version,patch<<16,version,patch<<16) in exe,'Windows version mismatch')
    for resource in (JOURNAL,'Bridge.vb','Selection.py','BlendRecovery.py','StepPolicy.py'):
        check(files['source/'+resource] in exe,resource+' resource mismatch')
    with ZipFile(dest/SMALL) as z:
        check(z.namelist()==[EXE] and z.read(EXE)==exe,'Single EXE package mismatch')
    with ZipFile(dest/KIT) as z:
        expected = set(files)|{EXE,'SHA256.txt'}|{'examples/'+a+'/'+n for a in ('90','120') for n in EXAMPLES}
        check(set(z.namelist())==expected and len(z.namelist())==len(expected) and not z.testzip(),'Test kit inventory')
        check(z.read(EXE)==exe and z.read('SHA256.txt')==(hashes[EXE]+'  '+EXE+'\r\n').encode(),'Test kit EXE mismatch')
        for name,data in files.items():
            check(z.read(name)==data,'Test kit mismatch: '+name)
        for name in expected:
            check(z.getinfo(name).file_size>0, 'Empty member: '+name)
    print('PASS: sources, embedded journals, Windows EXE, both ZIPs, examples, SHA-256')


def build(files):
    DIST.mkdir(exist_ok=True)
    check(not DIST.is_symlink(),'Unexpected dist path')
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory(dir=DIST,prefix='.longeron-stage-') as scratch:
        stage=Path(scratch)
        exe,compiler,count,examples=compile_app(files,Path(work))
        (stage/EXE).write_bytes(exe)
        (stage/ALIAS).write_bytes(exe)
        with ZipFile(stage/SMALL,'w',ZIP_DEFLATED) as z:
            z.writestr(EXE,exe)
        with ZipFile(stage/KIT,'w',ZIP_DEFLATED) as z:
            z.writestr(EXE,exe)
            z.writestr('SHA256.txt',sha(exe)+'  '+EXE+'\r\n')
            for name,data in {**files,**examples}.items():
                z.writestr(name,data)
        hashes={n:sha((stage/n).read_bytes()) for n in OUTPUTS}
        info=dict(version=VERSION,source_sha256=source_hash(files),artifacts=hashes,compiler=compiler,
                  journal_sha256=JOURNAL_SHA,independent_tests=count,journal_tests=11,
                  demo_degrees=[90,120],nx2007='not run')
        (stage/'SHA256SUMS').write_bytes(sums(hashes))
        (stage/'build.json').write_bytes((json.dumps(info,indent=2)+'\n').encode())
        check(inputs()==files,'Files changed during build')
        verify(files,stage)
        for name in (*OUTPUTS,'SHA256SUMS','build.json'):
            os.replace(stage/name,DIST/name)
        print(f'PASS: {count} core checks, 11 journal checks, 2 demonstration models')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('build','verify'))
    args=parser.parse_args()
    files=inputs()
    if args.action=='build':
        build(files)
    verify(files,DIST)
