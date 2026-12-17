"""Set NX Module 4.0.3 window captions and Windows file details, preserving layout."""
import hashlib
import struct

# The journal is supplied by the caller. Everything else must match the
# original unsigned e3659ab launcher, including the version-resource layout.
BASE = 'e34a5f6bd1faac6722863b264421ff2aaa1196db176d44db2ad9f81e5809f709'
START, SIZE = 2553920, 207861
VERSION = '4.0.3'
FILENAME = 'NX_Module_' + VERSION + '.exe'
TITLE = 'NX Module ' + VERSION + ' | 2D QUAD4 FEM'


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
    put(0x1658bf, b'NX Module 3.7   |   CAD Review', TITLE.encode())
    put(0x16ac6a, 'NX Module 3.7  |  원본 MODULE_ASSY.prt 한 개 선택'.encode(),
        ('NX Module ' + VERSION + '  |  2D QUAD4 FEM  ·  원본 PRT 선택').encode())

    # Keep the launcher layout. Reuse its two zero-default fields for optional
    # housing dimensions. Field names on the wire remain step_mm and pocket_mm.
    for offset, old, new in (
        (0x15e02f, '3.7', VERSION.rsplit('.', 1)[0]),
        (0x15e341, 'HEXA8', 'QUAD4'),
        (0x165e9d, 'NX ASSY 3.7 (*.nxcmp)\0*.nxcmp\0\0', 'NX Module   (*.nxcmp)\0*.nxcmp\0\0'),
        (0x1696bf, 'NX ASSY 3.7 비교 자료를 선택하세요.', 'NX Module 비교 자료를 선택하세요.'),
        (0x16aa4f, '표시한 Box를 기준으로 FEM을 생성할까요?', '표시한 형상에 2D QUAD4를 생성할까요?'),
        # Both format strings take count, node count, aspect and CAD volume.
        (0x16bb80, 'HEXA8 %d개  ·  절점 %d개  ·  최대 종횡비 %.2f\n체적 %.3f mm³',
         'QUAD4 %d개 · 절점 %d개 · 최대 종횡비 %.2f\nCAD 체적 %.3f mm³'),
        (0x16c12f, 'HEXA8  %d개     /     절점  %d개     /     최대 종횡비  %.2f     /     체적  %.2f mm³',
         '2D QUAD4  %d개    /    절점  %d개    /    최대 종횡비  %.2f    /   CAD 체적  %.2f mm³'),
        (0x160f9f, '홀 최대 지름', '홀 입력 무시'),
        (0x160a7f, '블렌드 반경', '블렌드 무시'),
        (0x15fc9c, '음각 깊이', '음각 무시'),
        (0x15fca9, '단차 높이', '벽체 두께'),
        (0x15fcb6, '포켓 깊이', '바닥 두께'),
        (0x1687a0, '0인 항목은 제거하지 않습니다.', '벽·바닥 두께 0은 자동 추정'),
        (0x160abf, '이상화 시작', '외곽 만들기'),
        (0x160acf, '이상화 결과', 'DUMMY 형상'),
        (0x16c0d4, 'PRT만 저장했습니다. 같은 원본을 다시 열면 FEM 단계부터 이어집니다.',
         '새 PRT만 저장했습니다. 다음 실행 시 다시 계산합니다.'),
        (0x16c260, '오른쪽은 이상화 PRT의 솔리드입니다. 두 화면에서 외곽과 내부 공간을 확인하세요.',
         'Foot 기준은 가장자리 볼트홀 Ø5 mm 이상입니다. 본체와 접합부를 확인하세요.'),
    ):
        put(offset, old.encode(), new.encode().ljust(len(old.encode())))

    # RT_VERSION #1 (0409). Do not move the resource, its sibling icons, or manifest.
    base = 0x2bfec0
    major, minor, patch = map(int, VERSION.split('.'))
    fixed = struct.pack('<4H', minor, major, 0, patch)
    put(base + 0x30, struct.pack('<4H', 7, 3, 1, 7) * 2, fixed * 2)

    def strings(version, filename, product):
        return (_field('FileVersion', version) + _field('OriginalFilename', filename)
                + _field('ProductName', product) + _field('ProductVersion', version))

    put(base + 0x104,
        strings('3.7.7.1', 'NX_Module_37.exe', 'NX Module | ASSY 3.7'),
        strings(VERSION + '.0', FILENAME, 'NX Module | v' + VERSION))
    return bytes(out)
