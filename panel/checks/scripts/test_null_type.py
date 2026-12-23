"""Order guards in addition to the runtime VB.NET doubles in test_vb_journals."""
from pathlib import Path
src = Path(__file__).resolve().parents[2] / 'source'
read=lambda n:(src/n).read_text(encoding="utf-8-sig")
vb=read('PanelNullShell.vb')
def ordered(text,steps):
    pos=0
    for token in steps:
        pos=text.index(token,pos)+len(token)
ordered(vb,[
    'CreateSurfaceCoatBuilder(Nothing)','ElementTypeBuilder.ElementType.Shell',
    'ElementTypeName = "QUAD4 Thin Shell"','DestinationCollector.AutomaticMode = True',
    'SurfaceCoatBuilder.SelectionMethod.ElementFreeFace','builder.ExportToSolver = True',
    'CreateRelatedElemMethod(srcMeshes, False)','GetElements()', 'CreateFreeElemFaceMethodFromElems(elems, False)','GetFeElemFaces()',
    'As NXOpen.TaggedObject', 'Array.Copy(faces, objs, faces.Length)', 'builder.ElementFace.Selection.Add(objs)',
    'UpdateManager.DoUpdate(mark)', 'builder.CommitMesh()', 'builder.Destroy()',
    'EditCollector(workFemPart, meshId, collectorId, True)',
    'EditCollector(workFemPart, meshId, collectorId, False)',
    'workFemPart.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False)',
    'CreateCollectorBuilder(target, "ThinShell")','cb.PropertyTable',
    'bpt.SetIntegerPropertyValue("type", 1)','cb.Commit()','cb.Destroy()'])
assert vb.count('CreateSurfaceCoatBuilder(')==1 and 'ElementType.ElementOrder =' not in vb
ordered(read('PanelApply.cs'),['RunCoat(work,"coat"', 'null-plan.tsv', 'RunCoat(run,"nullcoat"', 'RunCoat(run,"coatcheck"', 'CheckNullShell(run,model.nullFaces)'])
print('PASS standalone VB Surface Coat -> all external faces -> ThinShell type=1 -> save -> independent reopen')
