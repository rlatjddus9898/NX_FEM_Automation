@echo off
setlocal
cd /d "%~dp0"
set "M=%~1"
if not defined M set "M=%UGII_BASE_DIR%\NXBIN\managed"
if not exist "%M%\NXOpen.dll" (
 echo Usage: check-nx.cmd "folder containing installed NXOpen.dll and NXOpen.UF.dll"
 exit /b 1
)
set "FX=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
if not exist "%FX%\vbc.exe" set "FX=%WINDIR%\Microsoft.NET\Framework\v4.0.30319"
if not exist build mkdir build
"%FX%\vbc.exe" /nologo /imports:Microsoft.VisualBasic /codepage:65001 /target:library /out:build\JournalReferenceCheck.dll /reference:System.dll,System.Core.dll,System.Xml.dll /reference:"%M%\NXOpen.dll" /reference:"%M%\NXOpen.UF.dll" /reference:"%M%\NXOpen.Utilities.dll" Bridge.vb
if errorlevel 1 exit /b 1
echo The VB journal compiled against the specified NX assemblies. Runtime behavior still needs testing.
