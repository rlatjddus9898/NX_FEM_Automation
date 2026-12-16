@echo off
setlocal
cd /d "%~dp0"
set "FX=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
if not exist "%FX%\csc.exe" set "FX=%WINDIR%\Microsoft.NET\Framework\v4.0.30319"
if not exist "%FX%\csc.exe" (
 echo Microsoft .NET Framework 4.8 compiler required.
 exit /b 1
)
if not exist build mkdir build
if not exist build exit /b 1
> "build\inputs.rsp" (
 for /f "delims=" %%F in ('dir /b /a-d *.cs ^| findstr /v /i /l /e "Tests.cs"') do echo "%%~nxF"
)
if errorlevel 1 exit /b 1
set "FLAGS=/nologo /codepage:65001 /reference:System.dll,System.Core.dll,System.Xml.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll /optimize+ /platform:anycpu"
"%FX%\csc.exe" %FLAGS% /target:winexe /win32icon:Longeron.ico /resource:Bridge.vb,Bridge.vb /resource:Selection.py,Selection.py /resource:BlendRecovery.py,BlendRecovery.py /resource:StepPolicy.py,StepPolicy.py /resource:NX_Assy_37.py,NX_Assy_37.py /out:build\Longeron_2.9.exe @build\inputs.rsp
if errorlevel 1 exit /b 1
copy /B /Y "build\Longeron_2.9.exe" "build\Longeron.exe" >nul
if errorlevel 1 exit /b 1
if /i "%~1"=="test" (
 "%FX%\csc.exe" %FLAGS% /target:exe /main:Longeron.Tests /out:build\Tests.exe @build\inputs.rsp *Tests.cs
 if errorlevel 1 exit /b 1
 pushd build
 Tests.exe
 if errorlevel 1 exit /b 1
 popd
)
echo Build complete.
