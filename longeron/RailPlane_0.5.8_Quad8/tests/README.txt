These are offline tests only. For the EXE use source/Build.cmd.
CheckSplit.cmd checks the assembled RailSplit.cs journal against installed NX assemblies or fallback types. It does not call NX.
With .NET Framework csc and Python 3 + CadQuery from the extracted root:
python tests\skin.py
copy /b source\journal\RailPlan.inc+tests\PlanTests.cs TestPlan.cs
%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe /codepage:65001 /out:plan.exe TestPlan.cs
python tests\cad.py
copy /b source\journal\RailPlan.inc+tests\AllTools.cs Tools.cs
%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe /codepage:65001 /out:Tools.exe Tools.cs
python tests\all.py
cad.py covers transverse stations as a regression suite, all.py exercises all unique planars with CadQuery cuts and checks post-cut targeting.
Other C# sources under tests are independent test doubles and probes for the native journals, derived from the Panel 0.99.2 harnesses. RailCoat.cs has a test-only Tag alias. Use source/journal/*.inc for production.

Quad8 optional comparison with your Panel 0.99.2 EXE. Use full paths.
%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe /out:parity.exe tests\PanelParity.cs
parity.exe "C:\apps\Panel_0.99.2.exe" "C:\apps\RailPlane_0.5.8_Quad8.exe"
python tests\test_panel_temp.py
The parity test calls only the embedded journal installers, without starting NX.

PanelParity excludes the modified template lookup block, 3D sweep call and status.

python tests/chamfer.py  (requires CadQuery, tests geometry with OCCT and edit dispatch with doubles)
python tests/route.py    (adapter routing, no NX)
python tests/outer.py    (short datum, flange selection, two-pass dispatch and transverse ribs)
Simulation/Stages.py.txt records split-only and fem-only checks with a simulated launcher. These are offline tests only.
