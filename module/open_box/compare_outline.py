from pathlib import Path
import os,sys,tempfile
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'checks'))
import test_silhouette as t
j=t.nx
with tempfile.TemporaryDirectory() as d:
    exe=root/'NX_Module_5.3.5.exe'
    if os.name!='nt':
        f=Path(d)/'run'
        f.write_text('#!/bin/sh\nexec mono "'+str(exe)+'" "$@"\n')
        f.chmod(0o700)
        exe=f
    for count in (0,1,2,4):
        blocks=t.BASE+t.FEET[:count]
        os.environ.pop('NX_MODULE_ENGINE',None)
        ref,_=t.run_fixture(blocks,solid=True)
        os.environ['NX_MODULE_ENGINE']=str(exe)
        grid,_=t.run_fixture(blocks,solid=True)
        assert ref.blocks==grid.blocks
        assert grid.axes==ref.axes
        print('PASS silhouette',count,len(grid.blocks)-1)
