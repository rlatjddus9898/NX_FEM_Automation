Option Strict On
Option Explicit On
Option Infer On

Imports System
Imports System.Collections.Generic
Imports System.Globalization
Imports System.Text
Imports NXOpen
Imports NXOpen.CAE
Imports File = System.IO.File
Imports Path = System.IO.Path

' Panel 0.9 / NX Open VB.NET journal. Only the isolated working copy is saved.
Public Module PanelNullShell
    Private Const JobDirectory As String = "__PANEL_RUN_DIRECTORY__"
    Private stepName As String = "Surface Coat"

    Private Function FileAt(name As String) As String
        Return Path.Combine(JobDirectory, name)
    End Function

    Private Sub Stage(message As String)
        stepName = message
        ' Progress is optional. Keep the operation, its log and save checks independent.
        Try
            File.WriteAllText(FileAt("nullcoat.stage"), message, Encoding.UTF8)
        Catch ex As System.IO.IOException
        Catch ex As System.UnauthorizedAccessException
        End Try
        File.AppendAllText(FileAt("nullcoat.log"), message & Environment.NewLine, Encoding.UTF8)
    End Sub

    Public Sub Main()
        Try
            System.Threading.Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture
            File.Delete(FileAt("nullcoat.ok"))
            File.Delete(FileAt("nullcoat.error"))
            File.Delete(FileAt("null-shell-updated.tsv"))
            Stage("VB.NET · Null Shell 자유면 계획 읽기")
            Dim plan As New Dictionary(Of String, Boolean)(StringComparer.Ordinal)
            For Each line In File.ReadAllLines(FileAt("null-plan.tsv"), Encoding.UTF8)
                Dim key As String = line.Trim()
                Require(key.Length > 0 AndAlso Not plan.ContainsKey(key), "빈 항목 또는 중복된 자유면 계획")
                plan.Add(key, True)
            Next
            Require(plan.Count > 0, "자유면 계획이 없습니다.")
            Dim pathText = File.ReadAllText(FileAt("nullcoat.input"), Encoding.UTF8).Trim()
            Require(Path.IsPathRooted(pathText) AndAlso File.Exists(pathText) AndAlso
                    pathText.EndsWith(".fem", StringComparison.OrdinalIgnoreCase), "작업 FEM 경로가 올바르지 않습니다.")
            Dim staged = Path.GetFullPath(pathText)
            Require(String.Equals(staged, Path.GetFullPath(FileAt(Path.GetFileName(staged))),
                                  StringComparison.OrdinalIgnoreCase), "작업 폴더 밖의 FEM에는 적용할 수 없습니다.")
            Stage("VB.NET · 작업 FEM 열기")
            Dim nx = Session.GetSession()
            Dim workFemPart = OpenStaged(nx, staged)
            Require(workFemPart IsNot Nothing AndAlso
                    String.Equals(Path.GetFullPath(workFemPart.FullPath), staged, StringComparison.OrdinalIgnoreCase),
                    "NX가 연 파일이 요청한 작업 FEM과 다릅니다.")
            Dim flags = File.ReadAllLines(FileAt("nullcoat.ini"), Encoding.UTF8)
            Dim onlyCoat = Array.IndexOf(flags, "NullOnly=True") >= 0
            Dim readback = Array.IndexOf(flags, "NullReadback=True") >= 0
            Require(Not readback OrElse onlyCoat, "재조회 모드 오류")
            File.Delete(FileAt("null-shell-readback.tsv"))
            File.Delete(FileAt("null-quads.csv"))
            If Not onlyCoat OrElse Not InspectExisting(workFemPart, plan, readback) Then
                Require(Not readback, "재열기 후 코어에 연결된 Null Shell이 없습니다.")
                Apply(nx, workFemPart, plan)
            End If
            Dim proof As String = "type	faces	meshes	collectors" & Environment.NewLine &
                "2D Null Shell	" & plan.Count.ToString(CultureInfo.InvariantCulture) & "	1	1"
            File.WriteAllText(FileAt(If(readback, "null-shell-readback.tsv", "null-shell-updated.tsv")), proof, Encoding.UTF8)
            Stage(If(readback, "VB.NET · 저장된 Null Shell 재조회 · ", "VB.NET · Null Shell 저장 완료 · ") & plan.Count.ToString(CultureInfo.InvariantCulture) & "개")
            File.WriteAllText(FileAt("nullcoat.ok"), "OK", Encoding.UTF8)
        Catch ex As Exception
            Dim native = TryCast(ex, NXException)
            Dim detail = stepName & " · "
            If native IsNot Nothing Then detail &= "NX " & native.ErrorCode.ToString(CultureInfo.InvariantCulture) & " · "
            File.WriteAllText(FileAt("nullcoat.error"), detail & ex.Message, Encoding.UTF8)
            File.AppendAllText(FileAt("nullcoat.log"), ex.ToString() & Environment.NewLine, Encoding.UTF8)
        End Try
    End Sub

    ' The FEM copy lives below .fem.layers. Search the actual I_PRT location
    ' first, even when it is not a sibling of that copy.
    Private Function OpenStaged(nx As Session, staged As String) As FemPart
        Dim fields As New Dictionary(Of String, String)(StringComparer.OrdinalIgnoreCase)
        For Each line In File.ReadAllLines(FileAt("nullcoat.ini"), Encoding.UTF8)
            Dim pos = line.IndexOf("="c)
            If pos > 0 Then fields(line.Substring(0, pos)) = line.Substring(pos + 1)
        Next
        Dim model = Path.GetFullPath(fields("WorkPart"))
        Require(File.Exists(model) AndAlso String.Equals(Path.GetFullPath(fields("Source")), staged,
                StringComparison.OrdinalIgnoreCase), "I_PRT 또는 작업 사본 경로 오류")
        Dim opts = nx.Parts.LoadOptions
        Dim saved As String() = Nothing
        Dim savedDeep As Boolean() = Nothing
        opts.GetSearchDirectories(saved, savedDeep)
        If saved Is Nothing Then saved = New String() {}
        If savedDeep Is Nothing Then savedDeep = New Boolean() {}
        Require(saved.Length = savedDeep.Length, "NX 검색 폴더 설정 확인 실패")
        Dim priorMethod = opts.ComponentLoadMethod
        Dim allow = opts.AllowSubstitution
        Dim paths As New List(Of String)()
        Dim deep As New List(Of Boolean)()
        Dim used As New Dictionary(Of String, Boolean)(StringComparer.OrdinalIgnoreCase)
        For Each folder In New String() {Path.GetDirectoryName(model), fields("ReferenceDir"), fields("OriginalDir"), JobDirectory}
            If String.IsNullOrEmpty(folder) OrElse Not System.IO.Directory.Exists(folder) Then Continue For
            Dim absolute = Path.GetFullPath(folder)
            If used.ContainsKey(absolute) Then Continue For
            paths.Add(absolute)
            deep.Add(False)
            used.Add(absolute, True)
        Next
        For i As Integer = 0 To saved.Length - 1
            If String.IsNullOrEmpty(saved(i)) OrElse used.ContainsKey(saved(i)) Then Continue For
            paths.Add(saved(i))
            deep.Add(savedDeep(i))
        Next
        Dim status As PartLoadStatus = Nothing
        Try
            opts.AllowSubstitution = False
            opts.SetSearchDirectories(paths.ToArray(), deep.ToArray())
            opts.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
            Dim fem = TryCast(nx.Parts.OpenBaseDisplay(staged, status), FemPart)
            Require(fem IsNot Nothing, "작업 FEM을 열 수 없습니다.")
            Dim cad = fem.AssociatedCadPart
            Dim linked = If(cad Is Nothing, fem.FullPathForAssociatedCadPart, cad.FullPath)
            Require(Not String.IsNullOrEmpty(linked) AndAlso String.Equals(Path.GetFullPath(linked), model,
                    StringComparison.OrdinalIgnoreCase), "Null Shell 대상 FEM의 I_PRT 참조가 다릅니다.")
            Return fem
        Finally
            If status IsNot Nothing Then status.Dispose()
            opts.SetSearchDirectories(saved, savedDeep)
            opts.ComponentLoadMethod = priorMethod
            opts.AllowSubstitution = allow
        End Try
    End Function

    Private Sub Apply(nx As Session, workFemPart As FemPart, plan As Dictionary(Of String, Boolean))
        Stage("VB.NET · HEXA8 코어 메시 범위 확인")
        Dim sources As New Dictionary(Of Tag, NXOpen.CAE.Mesh)()
        Dim owners As New Dictionary(Of Integer, Tag)()
        Using map = workFemPart.BaseFEModel.FeelementLabelMap
            Dim label As Integer = 0
            For i As Integer = 1 To map.NumElements
                label = map.AskNextElementLabel(label)
                Dim elem = map.GetElement(label)
                If Not elem.Shape.ToString().Equals("Hex") Then Continue For
                Require(elem.Label = label AndAlso elem.GetNodes().Length = 8 AndAlso elem.Mesh IsNot Nothing,
                        "코어 HEXA8 연결 또는 메시 확인 실패")
                owners.Add(label, elem.Mesh.Tag)
                sources(elem.Mesh.Tag) = elem.Mesh
            Next
        End Using
        Require(sources.Count > 0, "3D 코어 메시가 없습니다.")
        Dim srcMeshes As NXOpen.CAE.Mesh() = New List(Of NXOpen.CAE.Mesh)(sources.Values).ToArray()
        Dim manager = DirectCast(workFemPart.BaseFEModel.MeshManager, NXOpen.CAE.MeshManager)
        Stage("코어 메시 및 컬렉터 목록 확인")
        Dim previous As New Dictionary(Of Tag, Boolean)()
        For Each collector In manager.GetMeshCollectors()
            previous(collector.Tag) = True
        Next
        Dim original As New Dictionary(Of Tag, Boolean)()
        For Each item In manager.GetMeshes()
            original(item.Tag) = True
            previous(item.MeshCollector.Tag) = True
        Next
        For Each src In srcMeshes
            Require(original.ContainsKey(src.Tag), "작업 FEM의 코어 메시가 아닙니다.")
        Next
        CheckFaces(workFemPart, plan, Nothing)
        Stage("Surface Coat · CreateSurfaceCoatBuilder")
        Const title As String = "Panel core Null Shell"
        Dim mark = nx.SetUndoMark(Session.MarkVisibility.Invisible, title)
        Try
            Dim meshId, collectorId As Tag
            Dim builder = manager.CreateSurfaceCoatBuilder(Nothing)
            Try
                builder.ElementType.ElementDimension = ElementTypeBuilder.ElementType.Shell
                Stage("Surface Coat · QUAD4 Thin Shell")
                Try
                    builder.ElementType.ElementTypeName = "QUAD4 Thin Shell"
                    Require(IsThinQuad(builder.ElementType.ElementTypeName), "QUAD4 Thin Shell 선택 실패")
                Catch problem As Exception
                    Dim native = TryCast(problem, NXException)
                    If native IsNot Nothing AndAlso native.ErrorCode = 906 Then Throw
                    Dim offered = builder.ElementType.GetElementTypeNames()
                    If offered Is Nothing Then Throw
                    Stage("요소명 확인 · " & problem.Message & " · NX 목록 " & String.Join(" / ", offered))
                    Dim exact As String = Nothing
                    For Each candidate In offered
                        If Not IsThinQuad(candidate) Then Continue For
                        If exact Is Nothing OrElse candidate.Contains("4") Then exact = candidate
                    Next
                    If exact Is Nothing OrElse exact = "QUAD4 Thin Shell" Then Throw
                    builder.ElementType.ElementTypeName = exact
                    Require(IsThinQuad(builder.ElementType.ElementTypeName), "호환 QUAD Thin Shell 선택 실패")
                End Try
                Stage("Surface Coat · " & builder.ElementType.ElementTypeName & " · ElementFreeFace")
                builder.ElementType.DestinationCollector.AutomaticMode = True
                builder.SelectionMethodType = SurfaceCoatBuilder.SelectionMethod.ElementFreeFace
                builder.ExportToSolver = True
                Dim smart = workFemPart.SmartSelectionMgr
                Stage("CreateRelatedElemMethod · 코어 메시 " & sources.Count.ToString())
                Using related = smart.CreateRelatedElemMethod(srcMeshes, False)
                    Dim elems = related.GetElements()
                    Require(elems IsNot Nothing AndAlso elems.Length = owners.Count, "코어 요소 수 불일치")
                    Dim labels As New Dictionary(Of Integer, Tag)(owners)
                    For Each elem In elems
                        Dim sourceId As Tag
                        Require(labels.TryGetValue(elem.Label, sourceId) AndAlso elem.Mesh.Tag = sourceId,
                                "중복되거나 잘못 선택된 코어 요소입니다.")
                        labels.Remove(elem.Label)
                    Next
                    Stage("CreateFreeElemFaceMethodFromElems · HEXA8 " & elems.Length.ToString())
                    Using free = smart.CreateFreeElemFaceMethodFromElems(elems, False)
                        Dim faces = free.GetFeElemFaces()
                        Require(faces IsNot Nothing AndAlso faces.Length > 0, "자유 요소면이 없습니다.")
                        Stage("ElementFace.Selection.Add · NX " & faces.Length.ToString() & " / 목표 " & plan.Count.ToString())
                        Require(faces.Length >= plan.Count, "NX에서 선택한 자유 요소면 누락")
                        Dim objs(plan.Count - 1) As NXOpen.TaggedObject
                        If faces.Length = plan.Count Then
                            ' Fast path: do not dereference transient face IDs before CommitMesh.
                            Array.Copy(faces, objs, faces.Length)
                        Else
                            ' Coincident, separately numbered mating faces can appear as extra free faces.
                            SelectBoundary(faces, owners, plan, objs)
                        End If
                        builder.ElementFace.Selection.Add(objs)
                        Stage("Surface Coat · DoUpdate")
                        Dim errors As Integer = nx.UpdateManager.DoUpdate(mark)
                        Require(errors = 0, "DoUpdate 오류 " & errors.ToString() & "건")
                        Stage("Surface Coat · CommitMesh")
                        Dim output As NXOpen.CAE.Mesh = builder.CommitMesh()
                        Require(output IsNot Nothing AndAlso output.MeshCollector IsNot Nothing, "Surface Coat 생성 실패")
                        meshId = output.Tag
                        collectorId = output.MeshCollector.Tag
                    End Using
                End Using
            Finally
                builder.Destroy()
            End Try
            Require(Not original.ContainsKey(meshId), "NX가 기존 메시를 반환했습니다.")
            If previous.ContainsKey(collectorId) Then
                Stage("자동 컬렉터 재사용 · 새 코팅만 별도 ThinShell로 이동")
                collectorId = SeparateCoat(workFemPart, meshId, collectorId, previous)
            End If
            Stage("ThinShell · 새 컬렉터 type = 1 적용")
            EditCollector(workFemPart, meshId, collectorId, True)
            Stage("Null Shell · 새 편집기에서 type = 1 확인")
            EditCollector(workFemPart, meshId, collectorId, False)
            Stage("Null Shell · 코어 공유 절점 및 QUAD4 개수 확인")
            CheckFaces(workFemPart, plan, meshId)
            DisplayCoat(workFemPart, meshId, collectorId)
            Stage("VB.NET · Null Shell 작업 FEM 저장")
            Using status = workFemPart.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False)
                Require(status Is Nothing OrElse (status.NumberUnsavedParts = 0 AndAlso status.NumberUnsavedObjects = 0),
                        "FEM 저장 실패")
            End Using
        Catch
            Try
                nx.UndoToMark(mark, title)
            Catch rollback As Exception
                File.AppendAllText(FileAt("nullcoat.log"), rollback.ToString() & Environment.NewLine, Encoding.UTF8)
            End Try
            Throw
        Finally
            nx.DeleteUndoMark(mark, title)
        End Try
    End Sub

    Private Function IsThinQuad(value As String) As Boolean
        If String.IsNullOrEmpty(value) Then Return False
        Dim id = value.Replace(" ", "").Replace("_", "").ToUpperInvariant()
        Return id = "QUAD4THINSHELL" OrElse id = "QUADTHINSHELL"
    End Function

    Private Sub SelectBoundary(faces As NXOpen.CAE.FEElemFace(), owners As Dictionary(Of Integer, Tag),
                               plan As Dictionary(Of String, Boolean), objs As NXOpen.TaggedObject())
        Dim pending As New Dictionary(Of String, Boolean)(plan)
        Dim n As Integer = 0
        For Each face In faces
            Dim ids As Integer() = Nothing
            Dim owner = face.GetElementsAndFaceIds(ids)
            Dim sourceId As Tag
            Require(owner IsNot Nothing AndAlso ids IsNot Nothing AndAlso owner.Length = 1 AndAlso
                    ids.Length = 1 AndAlso owner(0) IsNot Nothing AndAlso
                    owners.TryGetValue(owner(0).Label, sourceId) AndAlso owner(0).Mesh.Tag = sourceId,
                    "코어 자유면의 소유 요소가 일치하지 않습니다.")
            Dim key = FaceKey(owner(0).GetCornerNodesOnFace(ids(0)))
            If Not plan.ContainsKey(key) Then Continue For
            Require(pending.Remove(key), "코어 자유면 중복")
            objs(n) = face
            n += 1
        Next
        Require(pending.Count = 0, "계획된 자유면이 누락되었습니다.")
    End Sub

    Private Function SeparateCoat(part As FemPart, meshId As Tag, sourceId As Tag,
                                  previous As Dictionary(Of Tag, Boolean)) As Tag
        Dim manager = DirectCast(part.BaseFEModel.MeshManager, NXOpen.CAE.MeshManager)
        Dim create = manager.CreateCollectorBuilder(Nothing, "ThinShell")
        Dim destId As Tag
        Try
            Dim created = TryCast(create.Commit(), NXOpen.CAE.MeshCollector)
            Require(created IsNot Nothing AndAlso Not previous.ContainsKey(created.Tag), "전용 컬렉터 생성 실패")
            destId = created.Tag
        Finally
            create.Destroy()
        End Try
        Dim target As NXOpen.CAE.MeshCollector = Nothing
        For Each item In manager.GetMeshCollectors()
            If item.Tag = destId Then target = DirectCast(item, NXOpen.CAE.MeshCollector)
        Next
        Require(target IsNot Nothing, "전용 컬렉터 누락")
        Dim coat = ByTag(part, meshId, sourceId)
        manager.MoveMeshToNewCollector(coat, True, DirectCast(coat.MeshCollector, NXOpen.CAE.MeshCollector), target)
        ByTag(part, meshId, destId)
        Return destId
    End Function

    Private Function ByTag(part As FemPart, meshId As Tag, collectorId As Tag) As NXOpen.CAE.Mesh
        Dim manager = DirectCast(part.BaseFEModel.MeshManager, NXOpen.CAE.MeshManager)
        For Each item In manager.GetMeshes()
            If item.Tag <> meshId Then Continue For
            Require(item.MeshCollector.Tag = collectorId, "Null Shell 컬렉터 연결 변경")
            Return item
        Next
        Throw New InvalidOperationException("Surface Coat 메시를 다시 찾지 못했습니다.")
    End Function

    Private Function DisplayCoat(part As FemPart, meshId As Tag, collectorId As Tag) As Boolean
        Stage("VB.NET · Core_Null_Shell 표시")
        Dim manager = DirectCast(part.BaseFEModel.MeshManager, NXOpen.CAE.MeshManager)
        Dim holder = DirectCast(ByTag(part, meshId, collectorId).MeshCollector, NXOpen.CAE.MeshCollector)
        Dim changed As Boolean = False
        If holder.Name <> "Core_Null_Shell" Then
            manager.SetMeshCollectorName(holder, "Core_Null_Shell")
            changed = True
        End If
        Dim coat = ByTag(part, meshId, collectorId)
        If coat.Name <> "Core_Surface_Coat" Then
            coat.SetName("Core_Surface_Coat")
            changed = True
        End If
        coat = ByTag(part, meshId, collectorId)
        If coat.IsBlanked Then
            coat.Unblank()
            changed = True
        End If
        Return changed
    End Function

    ' Recognize a shell only by its actual core connectivity and collector type.
    ' Offset sheets have different labels, even when the faces look identical.
    Private Function InspectExisting(part As FemPart, plan As Dictionary(Of String, Boolean), readback As Boolean) As Boolean
        Stage("VB.NET · 코어 공유 절점 및 기존 QUAD4 검사")
        Dim meshId As Nullable(Of Tag) = Nothing
        Dim collectorId As Tag
        Dim quads As New List(Of String)()
        Dim core As New Dictionary(Of Integer, Boolean)()
        Using map = part.BaseFEModel.FeelementLabelMap
            Dim label As Integer = 0
            For i As Integer = 1 To map.NumElements
                label = map.AskNextElementLabel(label)
                Dim elem = map.GetElement(label)
                Dim nodes = elem.GetNodes()
                If elem.Shape.ToString() = "Hex" Then
                    Require(nodes.Length = 8, "HEXA8 코어가 아닙니다.")
                    For Each node In nodes
                        core(node.Label) = True
                    Next
                    Continue For
                End If
                If elem.Shape.ToString() <> "Quad" OrElse nodes.Length <> 4 Then Continue For
                If Not plan.ContainsKey(FaceKey(nodes)) Then Continue For
                If Not meshId.HasValue Then
                    meshId = elem.Mesh.Tag
                    collectorId = elem.Mesh.MeshCollector.Tag
                End If
                Require(meshId.Value = elem.Mesh.Tag, "코어 자유면에 여러 메시가 겹쳐 있습니다.")
                Dim ids As Integer() = {label, nodes(0).Label, nodes(1).Label, nodes(2).Label, nodes(3).Label}
                quads.Add(String.Join(",", ids))
            Next
        End Using
        For Each row In plan.Keys
            For Each token In row.Split(","c)
                Require(core.ContainsKey(Integer.Parse(token, CultureInfo.InvariantCulture)), "코어 절점과 자유면 계획 불일치")
            Next
        Next
        If Not meshId.HasValue Then Return False
        Require(quads.Count = plan.Count, "기존 코어 셸의 누락 또는 중복 · " & quads.Count.ToString() & "/" & plan.Count.ToString())
        CheckFaces(part, plan, meshId)
        Stage("기존 Surface Coat · ThinShell type 읽기")
        Dim coat = ByTag(part, meshId.Value, collectorId)
        Dim ownCoat As Boolean = Not readback AndAlso coat.Name = "Core_Surface_Coat" AndAlso
            DirectCast(coat.MeshCollector, NXOpen.CAE.MeshCollector).Name = "Core_Null_Shell"
        Dim converted = EditCollector(part, meshId.Value, collectorId, False, ownCoat) = 0
        If converted Then
            Stage("기존 전용 Surface Coat · type 0 → 1")
            EditCollector(part, meshId.Value, collectorId, True)
            EditCollector(part, meshId.Value, collectorId, False)
        End If
        coat = ByTag(part, meshId.Value, collectorId)
        Require(coat.ExportMeshProperty, "Null Shell 솔버 내보내기가 꺼져 있습니다.")
        If readback Then
            Require(coat.Name = "Core_Surface_Coat" AndAlso
                    DirectCast(coat.MeshCollector, NXOpen.CAE.MeshCollector).Name = "Core_Null_Shell",
                    "재열기 후 Null Shell 이름 확인 실패")
            File.WriteAllLines(FileAt("null-quads.csv"), quads.ToArray(), Encoding.UTF8)
        ElseIf DisplayCoat(part, meshId.Value, collectorId) OrElse converted Then
            Stage("VB.NET · 기존 Null Shell 표시 상태 저장")
            Using status = part.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False)
                Require(status Is Nothing OrElse (status.NumberUnsavedParts = 0 AndAlso status.NumberUnsavedObjects = 0),
                        "기존 셸 저장 실패")
            End Using
        Else
            Stage("VB.NET · 이미 생성된 Null Shell 유지")
        End If
        Return True
    End Function

    Private Function EditCollector(part As FemPart, meshId As Tag, collectorId As Tag, write As Boolean,
                                   Optional acceptThin As Boolean = False) As Integer
        Dim manager = DirectCast(part.BaseFEModel.MeshManager, NXOpen.CAE.MeshManager)
        Dim target As NXOpen.CAE.MeshCollector = Nothing
        For Each item In manager.GetMeshes()
            If item.MeshCollector.Tag = collectorId Then
                Require(item.Tag = meshId, "새 컬렉터를 다른 메시와 공유합니다.")
                target = DirectCast(item.MeshCollector, NXOpen.CAE.MeshCollector)
            End If
        Next
        Require(target IsNot Nothing, "생성한 컬렉터를 다시 찾지 못했습니다.")
        Dim cb = manager.CreateCollectorBuilder(target, "ThinShell")
        Try
            Dim bpt = cb.PropertyTable
            If write Then
                Stage("MeshCollectorBuilder · PropertyTable.type = 1")
                bpt.SetIntegerPropertyValue("type", 1)
                Stage("MeshCollectorBuilder · Commit")
                cb.Commit()
                Return 1
            Else
                Dim actual = bpt.GetIntegerPropertyValue("type")
                Require(actual = 1 OrElse (acceptThin AndAlso actual = 0), "Null Shell type = 1 확인 실패 · 실제 " & actual.ToString())
                Return actual
            End If
        Finally
            cb.Destroy()
        End Try
    End Function

    Private Function FaceKey(nodes As FENode()) As String
        Require(nodes.Length = 4, "사각형 요소면만 처리합니다.")
        Dim ids As Integer() = {nodes(0).Label, nodes(1).Label, nodes(2).Label, nodes(3).Label}
        Array.Sort(ids)
        Require(ids(0) < ids(1) AndAlso ids(1) < ids(2) AndAlso ids(2) < ids(3), "중복된 사각형 절점")
        Return String.Join(",", ids)
    End Function

    ' 생성 전에는 중복 코팅을 차단하고 생성 후에는 코어와 공유하는 절점을 대조합니다.
    Private Sub CheckFaces(part As FemPart, expected As Dictionary(Of String, Boolean), meshId As Nullable(Of Tag))
        Dim pending As New Dictionary(Of String, Boolean)(expected)
        Using map = part.BaseFEModel.FeelementLabelMap
            Dim label As Integer = 0
            For i As Integer = 1 To map.NumElements
                label = map.AskNextElementLabel(label)
                Dim elem = map.GetElement(label)
                If meshId.HasValue AndAlso elem.Mesh.Tag <> meshId.Value Then Continue For
                If Not meshId.HasValue AndAlso Not elem.Shape.ToString().Equals("Quad") Then Continue For
                Require(elem.Shape.ToString().Equals("Quad"), "생성된 요소 형식이 다릅니다.")
                Dim key = FaceKey(elem.GetNodes())
                If meshId.HasValue Then
                    Require(pending.Remove(key), "중복되거나 코어와 분리된 요소가 있습니다.")
                Else
                    Require(Not pending.ContainsKey(key), "이미 코팅된 코어 면이 있습니다.")
                End If
            Next
        End Using
        Require(Not meshId.HasValue OrElse pending.Count = 0, "코어 자유면에 누락된 요소가 있습니다.")
    End Sub

    Private Sub Require(ok As Boolean, reason As String)
        If Not ok Then Throw New InvalidOperationException(reason)
    End Sub
End Module
