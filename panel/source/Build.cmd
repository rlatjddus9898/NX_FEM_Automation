@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" exit /b 2
if not exist build mkdir build
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference = 'Stop'; $text = [IO.File]::ReadAllText('Nx.cs') + [Environment]::NewLine; foreach($name in 'Geometry.cs','Fixtures.cs') { $text += ([IO.File]::ReadAllText($name) -replace '(?m)^using [^;]+;','') + [Environment]::NewLine }; [IO.File]::WriteAllText('build\Journal.cs',$text,[Text.Encoding]::UTF8)"
if errorlevel 1 exit /b 3
> "build\inputs.rsp" (
  for %%F in (*.cs) do if /i not "%%~nxF"=="Nx.cs" echo "%%~nxF"
)
if errorlevel 1 exit /b 4
"%CSC%" /nologo /codepage:65001 /optimize+ /target:winexe /platform:x64 /out:build\PanelLab.exe /win32icon:Panel.ico /resource:build\Journal.cs,PanelJournal.cs /resource:PanelIdealize.py,PanelIdealize.py /resource:Guide.txt,Guide.txt /reference:System.Core.dll /reference:System.Xml.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll @build\inputs.rsp
exit /b %ERRORLEVEL%
