"""Package the NX Module journal in the known unsigned Windows launcher."""
import argparse
import ast
import io
from pathlib import Path
import tokenize

from update_reference import HEADER, ORIGINAL, journal, sha
from version_label import FILENAME, SIZE, START, TITLE, VERSION, versioned

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'source' / 'NX_Module.py'
ALIAS = "NX_Module_37.exe"
PREVIOUS = 'a4a73d8aaaf80a519d50a814a88c0218f6e1752d70056382ea9d1da6f276db88'


def packed_source():
    # Go stores the journal as a fixed-size UTF-8 string. Compact leading indentation and remove standalone
    # comments only, preserving the header, string literals and line numbers.
    data = SOURCE.read_bytes().replace(b'\r\n', b'\n')
    if not data.startswith(HEADER) or b'\0' in data:
        raise ValueError("Missing journal header or unexpected null byte")
    if (('NX Module ' + VERSION).encode() not in data or b'QUAD4' not in data
            or b'def configure_hexa(' in data or b'CHEXA(8)' in data):
        raise ValueError("Expected the current 2D QUAD4 journal")
    lines = data.split(b'\n')
    protected = set()
    for token in tokenize.tokenize(io.BytesIO(data).readline):
        line, index = token.start
        if token.type == tokenize.STRING:
            protected.update(range(line + 1, token.end[0] + 1))
        if (token.type == tokenize.COMMENT and line > 2 and
                not token.line[:index].strip()):
            lines[line - 1] = b''
    # Preserve line numbers for NX diagnostics, and every byte inside strings.
    if sum(map(len, lines)) + len(lines) - 1 > SIZE:
        for i, raw in enumerate(lines, 1):
            if i not in protected:
                body = raw.lstrip(b' ')
                n = len(raw) - len(body)
                lines[i-1] = b' ' * (n//4*2 + n%4) + body
    code = b'\n'.join(lines)
    if len(code) > SIZE:
        raise ValueError('Journal exceeds launcher capacity by %d bytes' % (len(code) - SIZE))
    code += b'\n' * (SIZE - len(code))
    if ast.dump(ast.parse(code)) != ast.dump(ast.parse(data)):
        raise ValueError("Embedded journal differs from source")
    compile(code, SOURCE.name, 'exec')
    return code


def build(base):
    if sha(base) not in (ORIGINAL, PREVIOUS):
        raise ValueError("Use the original e3659ab or 3eb1ec75 NX_Module_37.exe")
    if journal(base) != base[START:START+SIZE]:
        raise ValueError('Unexpected journal location')
    return versioned(base[:START] + packed_source() + base[START+SIZE:])


def verify():
    data = (ROOT / FILENAME).read_bytes()
    launcher = data[:START] + data[START + SIZE:]
    if ((ROOT / ALIAS).read_bytes() != data or journal(data) != packed_source()
            or FILENAME.encode('utf-16le') not in launcher or TITLE.encode() not in launcher
            or b'HEXA8' in launcher or launcher.count('CAD 체적'.encode()) != 2
            or any(label.encode() not in launcher for label in ('본체 셸t','Foot 셸t','셸t 0 = 본체 1mm / Foot 실측'))):
        raise ValueError('Release, alias, version or journal mismatch')
    expected = ''.join(sha(data) + '  ' + name + '\n' for name in (FILENAME, ALIAS))
    if (ROOT / 'SHA256SUMS').read_text() != expected:
        raise ValueError('Invalid release hashes')
    print('Verified', FILENAME, sha(data))
    print('Embedded journal', sha(journal(data)))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action', choices=['build', 'verify'])
    cli.add_argument('--base', type=Path, help='Unmodified legacy launcher outside the release outputs')
    args = cli.parse_args()
    if args.action == 'build':
        outputs = [ROOT / FILENAME, ROOT / ALIAS]
        if not args.base or any(args.base.resolve() == f.resolve() for f in outputs):
            cli.error('Provide a separate launcher using --base')
        data = build(args.base.read_bytes())
        for output in outputs:
            output.write_bytes(data)
        (ROOT / 'SHA256SUMS').write_bytes(''.join(sha(data) + '  ' + f.name + '\n' for f in outputs).encode())
    verify()
