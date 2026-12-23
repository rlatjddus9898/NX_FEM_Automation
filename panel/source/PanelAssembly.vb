Option Strict On
Option Explicit On
Option Infer On
Imports System
Imports System.Collections.Generic
Imports System.Globalization
Imports System.Text
Imports NXOpen
Imports NXOpen.CAE
Imports Component = NXOpen.Assemblies.Component
Imports File = System.IO.File
Imports Path = System.IO.Path

Public Module PanelAssembly
    Private Const Work As String = "__PANEL_RUN_DIRECTORY__"
    Private Const ActionName As String = "__ACTION__"
    Private stageName As String = "Assembly FEM"
    Private ReadOnly eq As StringComparer = StringComparer.OrdinalIgnoreCase
    Private ReadOnly optionalFiles As New Dictionary(Of String, Boolean)(eq)
    Private rootDir As String
    Private Class Entry
        Public PartName As String
        Public FemName As String
        Public Count As Integer
        Public Document As FemPart
        Public ReadOnly Places As New List(Of Component)()
    End Class
    Private Function At(name As String) As String
        Return Path.Combine(Work,name)
    End Function
    Private Sub Need(ok As Boolean, reason As String)
        If Not ok Then Throw New InvalidOperationException(reason)
    End Sub
    Private Sub CheckStop()
        If File.Exists(At(ActionName & ".stop")) Then Throw New OperationCanceledException("작업 중지")
    End Sub
    Private Sub Stage(value As String)
        CheckStop()
        stageName=value
        Try
            File.WriteAllText(At(ActionName & ".stage"),value,Encoding.UTF8)
        Catch ex As System.IO.IOException
        Catch ex As System.UnauthorizedAccessException
        End Try
        File.AppendAllText(At(ActionName & ".log"),value & Environment.NewLine,Encoding.UTF8)
    End Sub
    Private Function Local(leaf As String) As String
        Need(leaf.Length>0 AndAlso leaf=Path.GetFileName(leaf),"조립품 참조 이름 오류")
        Return Path.Combine(rootDir,leaf)
    End Function
    Private Function Same(a As String,b As String) As Boolean
        Return Not String.IsNullOrEmpty(a) AndAlso Not String.IsNullOrEmpty(b) AndAlso eq.Equals(Path.GetFullPath(a),Path.GetFullPath(b))
    End Function
    Private Function OptionalPart(name As String) As Boolean
        Dim leaf=Path.GetFileName(name)
        If String.IsNullOrEmpty(leaf) Then Return False
        If leaf.EndsWith(".prt",StringComparison.OrdinalIgnoreCase) Then leaf=Path.GetFileNameWithoutExtension(leaf)
        Return optionalFiles.ContainsKey(leaf)
    End Function
    Private Function LoadPart(nx As Session, filename As String, display As Boolean) As BasePart
        Dim info As PartLoadStatus=Nothing
        Try
            Dim result As BasePart
            If display Then
                result=nx.Parts.OpenBaseDisplay(filename,info)
            Else
                result=nx.Parts.OpenBase(filename,info)
            End If
            Need(result IsNot Nothing AndAlso Same(result.FullPath,filename),"열린 파일 경로 오류 · " & filename)
            If info IsNot Nothing Then
                For i As Integer=0 To info.NumberUnloadedParts-1
                    Dim missing=info.GetPartName(i)
                    Dim code=info.GetStatus(i)
                    If OptionalPart(missing) AndAlso (code=641044 OrElse code=0) Then Continue For
                    Throw New InvalidOperationException("NX " & code.ToString() & " · " & missing & " · " & info.GetStatusDescription(i))
                Next
            End If
            Return result
        Finally
            If info IsNot Nothing Then info.Dispose()
        End Try
    End Function
    Private Function Thermal(doc As BaseFemPart) As String
        Need(doc IsNot Nothing AndAlso doc.PartUnits=BasePart.Units.Millimeters,"mm FEM이 아닙니다.")
        Dim solver As String=Nothing, analysis As String=Nothing
        doc.GetSolverAndAnalysisType(solver,analysis)
        Dim key=If(solver,"").Replace(" ","").Replace("_","").ToUpperInvariant()
        Need((key="NXSPACESYSTEMSTHERMAL" OrElse key="SIMCENTER3DSPACESYSTEMSTHERMAL" OrElse
              key="SIMCENTERSPACESYSTEMSTHERMAL" OrElse key="SPACESYSTEMSTHERMAL") AndAlso
              eq.Equals(If(analysis,"").Trim(),"Thermal"),"Space Systems Thermal / Thermal 불일치 · " & solver & " / " & analysis)
        Return solver
    End Function
    Private Sub ValidateFem(row As Entry, fem As FemPart)
        Need(fem IsNot Nothing AndAlso Same(fem.FullPath,Local(row.FemName)),"부품 FEM 연결 오류 · " & row.FemName)
        Thermal(fem)
        Dim cad=fem.AssociatedCadPart
        Dim linked=If(cad Is Nothing,fem.FullPathForAssociatedCadPart,cad.FullPath)
        Dim ideal=Local(Path.GetFileNameWithoutExtension(row.PartName) & "_i.prt")
        Need(Same(linked,ideal) OrElse Same(linked,Local(row.PartName)),"FEM의 원본 PRT가 다릅니다. " & row.FemName & " · " & linked)
    End Sub
    Private Sub FindPlaces(parent As Component, wanted As Dictionary(Of String,Entry),depth As Integer)
        Need(depth<512,"조립 계층 순환 확인 필요")
        For Each child As Component In parent.GetChildren()
            CheckStop()
            If child.IsSuppressed Then Continue For
            Dim part As Part=Nothing
            Try
                part=TryCast(child.Prototype,Part)
            Catch ex As NXException
                If Not OptionalPart(child.DisplayName) Then Throw
            End Try
            If part Is Nothing OrElse String.IsNullOrWhiteSpace(part.FullPath) Then
                Need(OptionalPart(child.DisplayName),"부품 로드 실패 · " & child.DisplayName)
                Continue For
            End If
            Dim leaf As String=Path.GetFileName(part.FullPath)
            If OptionalPart(leaf) AndAlso Not File.Exists(Local(leaf)) Then Continue For
            Need(Same(part.FullPath,Local(leaf)),"다른 폴더의 부품이 열렸습니다. " & part.FullPath)
            Dim found As Entry=Nothing
            If wanted.TryGetValue(leaf,found) Then found.Places.Add(child)
            FindPlaces(child,wanted,depth+1)
        Next
    End Sub
    Private Function NewDocument(nx As Session, target As String, cad As Part, solver As String) As AssyFemPart
        Need(Not File.Exists(target) AndAlso target.EndsWith(".afm",StringComparison.OrdinalIgnoreCase),"AFM 경로 오류")
        Stage("새 Assembly FEM · " & solver & " / Thermal")
        Dim doc=TryCast(nx.Parts.NewBaseDisplay(target,BasePart.Units.Millimeters),AssyFemPart)
        Need(doc IsNot Nothing AndAlso Same(doc.FullPath,target),"NX가 .afm 파트를 만들지 못했습니다.")
        Stage("Assembly FEM · CAD 조립품 연결 및 Thermal 지정")
        doc.FinalizeCreation(cad,solver,"Thermal",BaseFemPart.AxisymAbstractionType.None,New String() {},False,Nothing)
        Thermal(doc)
        Return doc
    End Function
    Private Sub Process(nx As Session, cfg As Dictionary(Of String,String))
        Dim master=cfg("AssemblyMaster")
        rootDir=Path.GetDirectoryName(master)
        Dim verify=ActionName="afmcheck"
        Dim target=If(verify,cfg("Source"),cfg("Output"))
        Dim wanted As New Dictionary(Of String,Entry)(eq)
        Dim rows As New List(Of Entry)()
        For Each line In File.ReadAllLines(At("missing.txt"),Encoding.UTF8)
            Dim stem=Path.GetFileName(line.Trim())
            If stem.EndsWith(".prt",StringComparison.OrdinalIgnoreCase) Then stem=Path.GetFileNameWithoutExtension(stem)
            If stem.Length>0 Then optionalFiles(stem)=True
        Next
        For Each line In File.ReadAllLines(At("assembly.tsv"),Encoding.UTF8)
            Dim p=line.Split(Convert.ToChar(9))
            Need(p.Length=3,"매핑 목록 오류")
            Dim row As New Entry With {.PartName=p(0),.FemName=p(1),.Count=Integer.Parse(p(2),CultureInfo.InvariantCulture)}
            Need(row.Count>0 AndAlso File.Exists(Local(row.PartName)) AndAlso File.Exists(Local(row.FemName)),"매핑 파일 없음 · " & line)
            wanted.Add(row.PartName,row)
            rows.Add(row)
        Next
        Need(rows.Count>0,"매핑할 FEM이 없습니다.")
        Stage("조립품 열기 · " & Path.GetFileName(master))
        Dim cad=TryCast(LoadPart(nx,master,True),Part)
        Need(cad IsNot Nothing AndAlso cad.ComponentAssembly.RootComponent IsNot Nothing,"조립품이 아닙니다.")
        Dim doc As AssyFemPart=Nothing
        If verify Then
            Stage("저장된 AFM 재열기")
            doc=TryCast(LoadPart(nx,target,True),AssyFemPart)
        Else
            For Each row In rows
                Stage("기존 FEM 확인 · " & row.FemName)
                row.Document=TryCast(LoadPart(nx,Local(row.FemName),False),FemPart)
                ValidateFem(row,row.Document)
            Next
            doc=NewDocument(nx,target,cad,Thermal(rows(0).Document))
        End If
        Dim selected=Thermal(doc)
        Need(doc.MasterCadPart IsNot Nothing AndAlso Same(doc.MasterCadPart.FullPath,master),"AFM의 CAD 조립품 연결 오류")
        Dim model=TryCast(doc.BaseFEModel,AssyFEModel)
        Need(model IsNot Nothing,"조립 유한요소 모델이 없습니다.")
        FindPlaces(doc.MasterCadPart.ComponentAssembly.RootComponent,wanted,0)
        Dim total As Integer=0
        For Each row In rows
            Need(row.Places.Count=row.Count,row.PartName & " · 조립품 배치 수 불일치 · 예상 " & row.Count.ToString() & " / 실제 " & row.Places.Count.ToString())
            total+=row.Count
        Next
        If Not verify Then
            Dim mark=nx.SetUndoMark(Session.MarkVisibility.Invisible,"Map Existing FEM")
            For Each row In rows
                Stage("Map Existing · " & row.FemName & " × " & row.Count.ToString())
                For Each place In row.Places
                    CheckStop()
                    Dim mapped=model.MapFemToAssemblyComponent(row.Document,place,True)
                    Need(mapped IsNot Nothing,"Map Existing 실패 · " & row.FemName)
                Next
            Next
            Stage("Assembly FEM 업데이트")
            Need(nx.UpdateManager.DoUpdate(mark)=0,"NX Update 오류")
        End If
        Stage("조립품 배치와 연결된 FEM 확인")
        model=DirectCast(doc.BaseFEModel,AssyFEModel)
        Dim proof As New List(Of String)()
        Need(model.GetChildren().Length=total,"AFM 하위 FEM 배치 수 불일치")
        For Each row In rows
            Dim count As Integer=0
            For Each place In row.Places
                CheckStop()
                Dim occ=model.GetMappedFemOccForAssemblyComponent(place)
                Need(occ IsNot Nothing,"매핑 누락 · " & row.PartName)
                Dim original=model.GetAssemblyComponentForMappedFemOcc(occ)
                Need(original IsNot Nothing AndAlso original.Tag.Equals(place.Tag),"배치 역참조 오류 · " & row.PartName)
                Dim linked=occ.GetComponent()
                Need(linked IsNot Nothing,"FEM 구성요소 없음 · " & row.FemName)
                ValidateFem(row,TryCast(linked.Prototype,FemPart))
                count+=1
            Next
            proof.Add(row.PartName & Convert.ToChar(9) & row.FemName & Convert.ToChar(9) & count.ToString(CultureInfo.InvariantCulture))
        Next
        If Not verify Then
            Stage("Assembly FEM 저장")
            Using status=doc.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.False)
                Need(status Is Nothing OrElse (status.NumberUnsavedParts=0 AndAlso status.NumberUnsavedObjects=0),"저장하지 못한 AFM 객체가 있습니다.")
            End Using
        End If
        Need(File.Exists(target),"AFM 파일이 없습니다.")
        File.WriteAllLines(At(ActionName & ".mapped"),proof.ToArray(),Encoding.UTF8)
        Stage("Thermal 확인 · " & selected & " · 배치 " & total.ToString() & "개")
    End Sub
    Private Sub Run(nx As Session, cfg As Dictionary(Of String,String))
        Dim opts=nx.Parts.LoadOptions
        Dim folders As String()=Nothing, deep As Boolean()=Nothing
        opts.GetSearchDirectories(folders,deep)
        Dim method=opts.ComponentLoadMethod, load=opts.PartLoadOption, all=opts.ComponentsToLoad
        Dim abort=opts.AbortOnFailure, replace=opts.AllowSubstitution
        Try
            opts.AbortOnFailure=False
            opts.AllowSubstitution=False
            opts.SetSearchDirectories(New String(){cfg("ReferenceDir")},New Boolean(){False})
            opts.ComponentLoadMethod=LoadOptions.LoadMethod.SearchDirectories
            opts.ComponentsToLoad=LoadOptions.LoadComponents.All
            opts.PartLoadOption=LoadOptions.LoadOption.FullyLoad
            Process(nx,cfg)
        Finally
            opts.SetSearchDirectories(If(folders,New String(){}),If(deep,New Boolean(){}))
            opts.ComponentLoadMethod=method
            opts.PartLoadOption=load
            opts.ComponentsToLoad=all
            opts.AllowSubstitution=replace
            opts.AbortOnFailure=abort
        End Try
    End Sub
    Public Sub Main()
        Try
            Dim cfg As New Dictionary(Of String,String)(eq)
            For Each line In File.ReadAllLines(At(ActionName & ".ini"),Encoding.UTF8)
                Dim i=line.IndexOf("="c)
                If i>0 Then cfg(line.Substring(0,i))=line.Substring(i+1)
            Next
            Run(Session.GetSession(),cfg)
            File.WriteAllText(At(ActionName & ".ok"),"OK",Encoding.UTF8)
        Catch ex As Exception
            Dim native=TryCast(ex,NXException)
            Dim detail=stageName & " · " & If(native Is Nothing,"","NX " & native.ErrorCode.ToString() & " · ") & ex.Message
            File.WriteAllText(At(ActionName & ".error"),detail,Encoding.UTF8)
            File.AppendAllText(At(ActionName & ".log"),ex.ToString() & Environment.NewLine,Encoding.UTF8)
        End Try
    End Sub
End Module
