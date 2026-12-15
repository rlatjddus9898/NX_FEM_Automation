"""Set NX Module 3.7.8 window captions and Windows file details, preserving layout."""
import hashlib
import struct

# The journal is supplied by the caller. Everything else must match the
# original unsigned e3659ab launcher, including the version-resource layout.
BASE = 'e34a5f6bd1faac6722863b264421ff2aaa1196db176d44db2ad9f81e5809f709'
START, SIZE = 2553920, 207861
VERSION = '3.7.8'
FILENAME = 'NX_Module_' + VERSION + '.exe'


def _field(key, text):
    """One DWORD-aligned String entry in the existing VS_VERSION_INFO."""
    key = (key + '\0').encode('utf-16-le')
    value = (text + '\0').encode('utf-16-le')
    body = key + bytes(-(6 + len(key)) % 4) + value
    size = 6 + len(body)
    return struct.pack('<HHH', size, len(value) // 2, 1) + body + bytes(-size % 4)


def versioned(data):
    if hashlib.sha256(data[:START] + data[START + SIZE:]).hexdigest() != BASE:
        raise ValueError('Expected the original unsigned launcher outside the journal')
    out = bytearray(data)

    def put(at, old, new):
        if len(old) != len(new) or data[at:at + len(old)] != old:
            raise ValueError('Unexpected field or changed length at 0x%x' % at)
        out[at:at+len(old)] = new

    # Two Go read-only strings. The compiled UTF-8 lengths remain 30 and 55.
    put(0x1658bf, b'NX Module 3.7   |   CAD Review',
        ('NX Module ' + VERSION + '  |  CAD Review').encode())
    put(0x16ac6a, 'NX Module 3.7  |  원본 MODULE_ASSY.prt 한 개 선택'.encode(),
        ('NX Module ' + VERSION + ' | 원본 MODULE_ASSY.prt 한 개 선택').encode())

    # RT_VERSION #1 (0409). Do not move the resource, its sibling icons, or manifest.
    base = 0x2bfec0
    fixed = struct.pack('<4H', 7, 3, 0, 8)  # HIWORD/LOWORD version: 3.7.8.0
    put(base + 0x30, struct.pack('<4H', 7, 3, 1, 7) * 2, fixed * 2)

    def strings(version, filename, product):
        return (_field('FileVersion', version) + _field('OriginalFilename', filename)
                + _field('ProductName', product) + _field('ProductVersion', version))

    put(base + 0x104,
        strings('3.7.7.1', 'NX_Module_37.exe', 'NX Module | ASSY 3.7'),
        strings(VERSION + '.0', FILENAME, 'NX Module | v' + VERSION))
    return bytes(out)
