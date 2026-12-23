from pathlib import Path
import os,importlib.util,tempfile,sys,math
root=Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location('journal',root/name)
    j=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(j)
    return j
j=load('source/NX_Module.py')
with tempfile.TemporaryDirectory() as d:
    exe=root/'NX_Module_5.3.5.exe'
    if os.name!='nt':
        f=Path(d)/'run'
        f.write_text('#!/bin/sh\nexec mono "'+str(exe)+'" "$@"\n')
        f.chmod(0o700)
        exe=f
    suites=[[],[(-12,2,0,0,14,5)], [(-12,2,0,0,14,5),(-8,43,0,0,54,4),(100,6,0,115,18,6),(100,45,0,115,59,6)],[(5,-15,0,30,0,6),(40,60,0,65,76,8)]]
    for index,pads in enumerate(suites):
        axes=((.6,.8,0),(-.8,.6,0),(0,0,1)) if index%2 else ((1,0,0),(0,1,0),(0,0,1))
        g=j.grid_from_blocks(axes,[('BOX',(0,0,0),(100,60,30))]+[('FOOT',p[:3],p[3:]) for p in pads])
        g.gauges=(1.,0.)
        for size in (200,7.25,2.1):
            def run():
                return j._split_paths(g),j._skin(g),j.plan_mesh(g,size,None)
            os.environ.pop('NX_MODULE_ENGINE',None)
            paths,skin,ref=run()
            os.environ['NX_MODULE_ENGINE']=str(exe)
            actual,plates,mesh=run()
            assert paths==actual and skin==plates
            for key in ref:
                assert mesh[key]==ref[key],(key,index,size)
            print('PASS',index,size,len(paths),len(plates),len(mesh['points']),len(mesh['elements']),len(mesh['foot_edges']))
