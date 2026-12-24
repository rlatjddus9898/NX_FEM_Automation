#!/bin/sh
# Build dist/AssyIdealizer.exe and its ZIP on Linux with Mono. On Windows use source\Build.cmd.
# Always compile against the real .NET Framework 4.8 API. Mono's own libraries accept calls
# (such as String.Trim(char)) that do not exist on Windows and crash the program at startup.
set -e
cd "$(dirname "$0")"
FX="${NET48_REF:-$HOME/.cache/net48ref/build/.NETFramework/v4.8}"
if [ ! -f "$FX/mscorlib.dll" ]; then
    mkdir -p "$HOME/.cache/net48ref"
    curl -fsSL -o "$HOME/.cache/net48ref/ref.zip" https://api.nuget.org/v3-flatcontainer/microsoft.netframework.referenceassemblies.net48/1.0.3/microsoft.netframework.referenceassemblies.net48.1.0.3.nupkg
    unzip -qo "$HOME/.cache/net48ref/ref.zip" -d "$HOME/.cache/net48ref"
fi
set --
for name in mscorlib System System.Core System.Drawing System.Windows.Forms System.Web.Extensions; do
    set -- "$@" "-r:$FX/$name.dll"
done
mcs -langversion:5 -noconfig -nostdlib "$@" -optimize+ -platform:anycpu -target:winexe \
    -resource:../longeron/source/NX_Assy_37.py,NX_Assy_37.py -resource:source/journals/PartFem.cs,PartFem.cs \
    -resource:../panel/source/PanelAssembly.vb,PanelAssembly.vb -resource:source/journals/Coupling.py,Coupling.py \
    -resource:source/journals/SimCommon.py,SimCommon.py -resource:source/journals/Heat.py,Heat.py -resource:source/journals/Contact.py,Contact.py -resource:source/journals/SaveTest.py,SaveTest.py -resource:source/journals/ScanSteps.py,ScanSteps.py -resource:source/journals/CadView.py,CadView.py -resource:source/journals/EarlyStart.py,EarlyStart.py -resource:source/journals/PassingHoles.py,PassingHoles.py -resource:source/journals/Idealize.py,Idealize.py \
    -resource:../Thermo-coupling/journal/nx_create_couplings.py,nx_create_couplings.py -resource:../Thermo-coupling/journal/nx_boltscan.py,nx_boltscan.py \
    -resource:../Thermo-coupling/config/create_couplings.json,create_couplings.json -resource:../Thermo-coupling/config/bolt_scan.json,bolt_scan.json \
    -out:dist/AssyIdealizer.exe source/*.cs
rm -f dist/AssyIdealizer.zip
(cd dist && python3 -m zipfile -c AssyIdealizer.zip AssyIdealizer.exe)
