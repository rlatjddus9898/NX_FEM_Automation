@echo off
setlocal
cd /d "%~dp0"
where vbc.exe >nul 2>&1 || (echo Use a Visual Studio Developer Command Prompt with VB and .NET Framework 4.8. & exit /b 1)
python -B verify_resources.py || exit /b 1
set "fx=%ProgramFiles(x86)%\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.8"
if not exist "%fx%\mscorlib.dll" (echo Install the .NET Framework 4.8 Developer Pack. & exit /b 1)
csc.exe /nologo /noconfig /nostdlib /codepage:65001 /target:library /out:PanelDesk.dll /reference:"%fx%\mscorlib.dll" /reference:"%fx%\System.dll" /reference:"%fx%\System.Core.dll" /reference:"%fx%\System.Drawing.dll" /reference:"%fx%\System.Windows.Forms.dll" /reference:"%fx%\System.Web.Extensions.dll" source\PanelDesk.cs source\View37.cs source\Preview.cs || exit /b 1
vbc.exe /nologo /noconfig /sdkpath:"%fx%" /resource:PanelDesk.dll,PanelDesk.dll /target:winexe /platform:x64 /optimize+ /optioninfer+ /vbruntime* /resource:source\NX_Module.py,NX_Module.py /reference:System.dll,System.Core.dll,System.Windows.Forms.dll,System.Drawing.dll /out:NX_Module_5.3.5.exe source\Entry.vb source\Kernel.vb source\Outline.vb || exit /b 1
start "" /wait NX_Module_5.3.5.exe --self-test || exit /b 1
start "" /wait NX_Module_5.3.5.exe --panel-test || exit /b 1
start "" /wait NX_Module_5.3.5.exe --startup-test || exit /b 1
