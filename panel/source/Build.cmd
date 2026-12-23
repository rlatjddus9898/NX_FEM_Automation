@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" exit /b 2
powershell.exe -NoProfile -NonInteractive -Command "if ((Get-FileHash NX_Assy_37.py).Hash -ne '48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03') {exit 5}"
if errorlevel 1 exit /b 5
if not exist build mkdir build
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference = 'Stop'; $text = [IO.File]::ReadAllText('Nx.cs') + [Environment]::NewLine + ([IO.File]::ReadAllText('Geometry.cs') -replace '(?m)^using [^;]+;',''); [IO.File]::WriteAllText('build\Journal.cs',$text,[Text.Encoding]::UTF8)"
if errorlevel 1 exit /b 3
dir /b /a:-d *.cs | findstr /i /l /v /x "Nx.cs" > "build\checks.rsp"
if errorlevel 1 exit /b 4
findstr /i /v /r /c:"^Fixtures\.cs$" /c:"Tests\.cs$" "build\checks.rsp" > "build\inputs.rsp"
if errorlevel 1 exit /b 4
set "COMMON=/nologo /codepage:65001 /optimize+ /platform:x64 /win32icon:Panel.ico /resource:build\Journal.cs,PanelJournal.cs /resource:NX_Assy_37.py,NX_Assy_37.py /resource:CommonPolicy.py,CommonPolicy.py /resource:PanelPolicy.py,PanelPolicy.py /resource:PanelInventory.py,PanelInventory.py /resource:Example37.txt,Example37.txt /reference:System.Runtime.Serialization.dll /resource:PanelNullShell.vb,PanelNullShell.vb /resource:PanelAssembly.vb,PanelAssembly.vb /resource:PanelCoat.txt,PanelCoat.txt /resource:Guide.txt,Guide.txt /reference:System.Core.dll /reference:System.Xml.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll"
"%CSC%" %COMMON% /target:winexe /out:build\Panel_0.99.4.exe @build\inputs.rsp
if errorlevel 1 exit /b 1
copy /b /y "build\Panel_0.99.4.exe" "build\Panel.exe" >nul
if errorlevel 1 exit /b 1
if /i not "%~1"=="test" exit /b 0
"%CSC%" %COMMON% /target:exe /define:PANEL_TESTS /out:build\PanelLabChecks.exe @build\checks.rsp
exit /b %ERRORLEVEL%
