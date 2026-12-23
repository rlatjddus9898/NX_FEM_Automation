from pathlib import Path
import tempfile,subprocess
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    journal=root/'PanelThermal.cs'
    journal.write_text(Path('source/PanelThermal.cs').read_text().replace('__JOB__',d))
    exe=str(root/'Test.exe')
    subprocess.run(['mcs','-main:Harness','-out:'+exe,'checks/TemplateShim.cs',str(journal)],check=True)
    subprocess.run(['mono',exe,d],check=True)
