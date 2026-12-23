"""Check direct .NET type references in both layers of the release executable.
Usage: python verify_desktop.py PATH_TO_EXE PATH_TO_NET48_REFERENCE_DIRECTORY
Build-time only. Requires dnfile.
"""
from pathlib import Path
import sys
import dnfile

def check(exe,framework):
    app=dnfile.dnPE(str(exe))
    payload=next(x.data for x in app.net.resources if str(x.name)=='PanelDesk.dll')
    ui=dnfile.dnPE(data=payload)
    types={}
    errors=[]
    total=0
    for layer,pe in [('EXE',app),('PanelDesk.dll',ui)]:
        checked=0
        for ref in pe.net.mdtables.TypeRef:
            scope=ref.ResolutionScope.row
            if not isinstance(scope,dnfile.mdtable.AssemblyRefRow):
                continue # Nested types use their enclosing TypeRef.
            dll=str(scope.Name)+'.dll'
            if dll not in types:
                lib=dnfile.dnPE(str(framework/dll),clr_lazy_load=True)
                types[dll]={(str(row.TypeNamespace),str(row.TypeName)) for row in lib.net.mdtables.TypeDef}
            key=(str(ref.TypeNamespace),str(ref.TypeName))
            if key not in types[dll]:
                errors.append('%s missing %s.%s in %s'%(layer,key[0],key[1],dll))
            if key[1]=='Queue`1' and layer=='PanelDesk.dll':
                errors.append('UI Queue<T> reference detected')
            checked+=1
        if not checked:raise ValueError(layer+' No assembly references')
        total+=checked
        print('%s: %d direct framework TypeRefs'%(layer,checked))
    for message in errors:print(message)
    if errors:raise SystemExit(1)
    print('PASS: %d direct references matched .NET Framework 4.8, no UI Queue<T>'%total)
    print('Assemblies: '+', '.join(sorted(types)))
if __name__=='__main__':check(Path(sys.argv[1]),Path(sys.argv[2]))
