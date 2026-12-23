@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" exit /b 2
for %%A in ("%CSC%") do set "FX=%%~dpA"
set "NX=%~1"
if not defined NX set "NX=%UGII_BASE_DIR%\NXBIN\managed"
if not exist "%NX%\NXOpen.dll" set "NX=%ProgramFiles%\Siemens\NX2007\NXBIN\managed"
set "OUT=%TEMP%\RailCheck_%RANDOM%_%RANDOM%.dll"
set "OPTS=/noconfig /nostdlib+ /nologo /t:library /codepage:65001"
if not exist "%NX%\NXOpen.dll" goto mock
echo Compiling with NX references in "%NX%"
"%CSC%" %OPTS% /out:"%OUT%" /reference:"%FX%mscorlib.dll" /reference:"%FX%System.dll" /reference:"%NX%\NXOpen.dll" /reference:"%NX%\NXOpen.UF.dll" RailSplit.cs
goto done
:mock
echo No NX references found. Checking syntax with test doubles only.
"%CSC%" %OPTS% /out:"%OUT%" /reference:"%FX%mscorlib.dll" /reference:"%FX%System.dll" RailSplit.cs NoCoreTypes.cs
:done
if errorlevel 1 exit /b 1
if exist "%OUT%" del /q "%OUT%"
echo Compilation complete. No CAD or FEM file was opened.
