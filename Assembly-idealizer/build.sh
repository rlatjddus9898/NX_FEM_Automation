#!/bin/sh
# Build dist/AssyIdealizer.exe on Linux with Mono. On Windows use source\Build.cmd.
set -e
cd "$(dirname "$0")"
mcs -langversion:5 -optimize+ -platform:anycpu -target:winexe \
    -r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll \
    -resource:../longeron/source/NX_Assy_37.py,NX_Assy_37.py -out:dist/AssyIdealizer.exe source/*.cs
