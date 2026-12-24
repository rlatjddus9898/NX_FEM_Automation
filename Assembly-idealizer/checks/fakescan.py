"""Replaces nx_boltscan.py in the folder of a run: finding bolts and contacts needs real CAD geometry.

MOCK_SCAN names a folder with the CSV files that the scan would have written, or is "fail".
"""
import os
from pathlib import Path


def replace(folder):
    source = os.environ.get('MOCK_SCAN', '')
    if source == 'fail':
        text = 'module = None\ndef load_config(part, log): pass\ndef load_thermal_parts(part, log): pass\ndef main():\n    raise RuntimeError("scan failed")\n'
    else:
        # The functions that ScanSteps.py and CadView.py follow, called in the order of the real scan.
        text = '''import glob, os, shutil, time
METHODS, LAST_RUN = [("A", "", {}), ("B", "", {})], {}
def wait(): time.sleep(float(os.environ.get("MOCK_SCAN_DELAY") or os.environ.get("MOCK_DELAY", 0))/2)
def load_config(part, log): pass
def load_thermal_parts(part, log): pass
def walk_components(part): wait()
def planar_faces_of(item, config, stats): wait()
def cached_hole_walls(part, bolt, *rest): wait()
def detect_joints(bolts, parts):
    for bolt in bolts:
        for part in parts: cached_hole_walls(part, bolt)
def run_methods(bolts, parts):
    for method in METHODS: detect_joints(bolts, parts)
def contact_patch(first, second, *rest): wait()
def near_contacts(parts): contact_patch(parts[1], parts[0])
def design_contacts(parts):
    contact_patch(parts[0], parts[1])
    near_contacts(parts)
def main():
    parts = [dict(name=n, category="part") for n in ("plate", "board")]
    bolts = [dict(name="M3_%d" % n, category="bolt") for n in (1, 2)]
    LAST_RUN["items"] = parts + bolts
    walk_components(None)
    if os.environ.get("MOCK_SCAN_LOST") and "scan.1" in __file__: os._exit(3)
    for part in parts: planar_faces_of(part, {}, {})
    run_methods(bolts, parts)
    detect_joints(bolts, parts)
    design_contacts(parts)
    here = os.path.dirname(os.path.abspath(__file__))
    for f in glob.glob(os.path.join(SOURCE, "*.csv")) if SOURCE else ():
        shutil.copyfile(f, os.path.join(here, os.path.basename(f)))
    if not SOURCE:
        with open(os.path.join(here, "nx_bolt_scan_joints.csv"), "w") as file:
            file.write("status,confidence,pair,primary,secondary,value,why,kind,size,bolt_count\\n")
'''.replace('METHODS,', 'SOURCE = %r\nMETHODS,' % source, 1)
    (Path(folder)/'nx_boltscan.py').write_text(text, encoding='utf-8')
