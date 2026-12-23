@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
 echo .NET Framework 4.x compiler not found.
 exit /b 1
)
if not exist build mkdir build
"%CSC%" /nologo /codepage:65001 /optimize+ /platform:anycpu /target:winexe /r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll /resource:..\..\longeron\source\NX_Assy_37.py,NX_Assy_37.py /resource:journals\PartFem.cs,PartFem.cs /resource:..\..\panel\source\PanelAssembly.vb,PanelAssembly.vb /out:build\AssyIdealizer.exe *.cs
if errorlevel 1 exit /b 1
echo Built build\AssyIdealizer.exe
