Option Strict On
Imports System
Imports System.IO
Imports System.Text
Imports System.Collections.Generic
Imports System.Globalization
Imports NXOpen
Imports NXOpen.UF
Imports NXOpen.CAE

Module LongeronJournal
    Private sess As Session
    Private uf As UFSession
    Private root As String
    Private ci As CultureInfo = CultureInfo.InvariantCulture

    Private Function Local(ByVal name As String) As String
        Return Path.Combine(root, name)
    End Function
    Private Sub Trace(ByVal msg As String)
        File.AppendAllText(Local("NX.log"), msg & Environment.NewLine, Encoding.UTF8)
    End Sub
    Private Sub AddSearchFolder(ByVal dirs As List(Of String), ByVal flags As List(Of Boolean), ByVal folder As String, ByVal recursive As Boolean)
        If String.IsNullOrEmpty(folder) Then Return
        For i As Integer=0 To dirs.Count-1
            If String.Equals(dirs(i),folder,StringComparison.OrdinalIgnoreCase) Then
                flags(i)=flags(i) OrElse recursive
                Return
            End If
        Next
        dirs.Add(folder)
        flags.Add(recursive)
    End Sub
    ' Scope NX load options to one operation. Never inherit a previous component's folder.
    Private Sub WithReferences(ByVal componentDir As String, ByVal cadFile As String, ByVal operation As System.Action)
        Dim inputDir As String=Environment.GetEnvironmentVariable("LONG_REFERENCE_DIR")
        If String.IsNullOrEmpty(inputDir) Then
            operation()
            Return
        End If
        If Not System.IO.Directory.Exists(inputDir) Then Throw New DirectoryNotFoundException(inputDir)
        Dim opts As NXOpen.LoadOptions=sess.Parts.LoadOptions
        Dim oldDirs() As String=Nothing, oldFlags() As Boolean=Nothing
        opts.GetSearchDirectories(oldDirs,oldFlags)
        If oldDirs Is Nothing Then oldDirs=New String() {}
        If oldFlags Is Nothing Then oldFlags=New Boolean() {}
        If oldDirs.Length<>oldFlags.Length Then Throw New Exception("Invalid NX search directory list.")
        Dim oldMethod As NXOpen.LoadOptions.LoadMethod=opts.ComponentLoadMethod
        Dim oldSubstitution As Boolean=opts.AllowSubstitution
        Dim dirs As New List(Of String)
        Dim flags As New List(Of Boolean)
        AddSearchFolder(dirs,flags,inputDir,False)
        If System.IO.Directory.Exists(componentDir) Then AddSearchFolder(dirs,flags,componentDir,False)
        If Not String.IsNullOrEmpty(cadFile) Then AddSearchFolder(dirs,flags,Path.GetDirectoryName(cadFile),False)
        For i As Integer=0 To oldDirs.Length-1
            AddSearchFolder(dirs,flags,oldDirs(i),oldFlags(i))
        Next
        Try
            opts.AllowSubstitution=False
            opts.SetSearchDirectories(dirs.ToArray(),flags.ToArray())
            opts.ComponentLoadMethod=NXOpen.LoadOptions.LoadMethod.SearchDirectories
            Dim activeDirs() As String=Nothing, activeFlags() As Boolean=Nothing
            opts.GetSearchDirectories(activeDirs,activeFlags)
            If activeDirs Is Nothing OrElse activeDirs.Length=0 OrElse String.IsNullOrEmpty(activeDirs(0)) Then Throw New Exception("Empty NX search directory list.")
            Dim first As String=Path.GetFullPath(activeDirs(0)).TrimEnd(Path.DirectorySeparatorChar)
            If Not String.Equals(first,inputDir.TrimEnd(Path.DirectorySeparatorChar),StringComparison.OrdinalIgnoreCase) OrElse opts.ComponentLoadMethod<>NXOpen.LoadOptions.LoadMethod.SearchDirectories OrElse opts.AllowSubstitution Then
                Throw New Exception("Could not set NX reference directory to " & inputDir)
            End If
            Trace("Reference directory: " & inputDir)
            operation()
        Finally
            Try
                opts.SetSearchDirectories(oldDirs,oldFlags)
            Finally
                Try
                    opts.ComponentLoadMethod=oldMethod
                Finally
                    opts.AllowSubstitution=oldSubstitution
                End Try
            End Try
        End Try
    End Sub
    Private Function PointText(ByVal p As Point3d) As String
        Return p.X.ToString("R", ci) & " " & p.Y.ToString("R", ci) & " " & p.Z.ToString("R", ci)
    End Function
    Private Sub SaveChecked(ByVal part As BasePart)
        Using st As PartSaveStatus = part.Save(BasePart.SaveComponents.False, BasePart.CloseAfterSave.False)
            If st.NumberUnsavedParts > 0 OrElse st.NumberUnsavedObjects > 0 Then Throw New Exception("NX save incomplete: " & part.FullPath)
        End Using
        If Not File.Exists(part.FullPath) Then Throw New Exception("NX save failed: " & part.FullPath)
    End Sub
    Private Sub CheckBody(ByVal b As Body)
        Dim n As Integer, tokens() As Integer = Nothing, faults() As Tag = Nothing
        uf.Modl.AskBodyConsistency(b.Tag, n, tokens, faults)
        If n <> 0 Then Throw New Exception("Body consistency faults: " & n.ToString() & " on " & b.Tag.ToString())
    End Sub
    Private Sub LoadFully(ByVal doc As BasePart)
        If Not doc.IsFullyLoaded Then
            Dim detail As PartLoadStatus=doc.LoadThisPartFully()
            If detail IsNot Nothing Then detail.Dispose()
        End If
        If Not doc.IsFullyLoaded Then Throw New Exception("Incomplete NX load: " & doc.FullPath)
    End Sub
    ' A face can be marked by name or by the non-array string attribute LONGERON_ROLE.
    ' A whole-body protection is valid, but assembly-step authorization is face-local.
    Private Const RoleKey As String="LONGERON_ROLE"
    Private ReadOnly FixedArea As New System.Text.RegularExpressions.Regex("(^|[^A-Z])(KEEP|CONTACT|THERM|BOLT|RIB|WEB|FASTENER|INTERFACE|STIFFENER|COOLING|MOUNTING|VERTICAL[ _-]*FLANGE|REINFORCEMENT)|방열|열전달|접촉|체결|보강|수직[ ]*플랜지|유지",System.Text.RegularExpressions.RegexOptions.IgnoreCase Or System.Text.RegularExpressions.RegexOptions.CultureInvariant)
    Private ReadOnly Relief As New System.Text.RegularExpressions.Regex("(^|[^A-Z])(LIGHT(ENING|[ _-]*WEIGHT(ING)?)?|WEIGHT[ _-]*(REDUCTION|RELIEF|DEPENDENT)|POCKET)([^A-Z]|$)|경량",System.Text.RegularExpressions.RegexOptions.IgnoreCase Or System.Text.RegularExpressions.RegexOptions.CultureInvariant)
    Private ReadOnly AssemblyStep As New System.Text.RegularExpressions.Regex("(^|[^A-Z])(ASM|ASSY|ASSEMBLY)[ _-]*STEP([^A-Z]|$)|조립(용)?[ ]*단차",System.Text.RegularExpressions.RegexOptions.IgnoreCase Or System.Text.RegularExpressions.RegexOptions.CultureInvariant)
    Private Sub RoleWarning(ByVal message As String)
        Trace(message)
        File.AppendAllText(Local("role.warning"),message & Environment.NewLine,Encoding.UTF8)
    End Sub
    Private Function SafeTitle(ByVal value As String) As String
        Return If(value,String.Empty).Replace("|","_").Replace(Convert.ToChar(10)," "c).Replace(Convert.ToChar(13)," "c).Trim()
    End Function
    Private Function Role(ByVal obj As NXObject, ByVal isBody As Boolean) As String
        If Not obj.HasUserAttribute(RoleKey,NXObject.AttributeType.[String],-1) Then Return ""
        Dim value As String=SafeTitle(obj.GetStringUserAttribute(RoleKey,-1))
        If FixedArea.IsMatch(value) OrElse Relief.IsMatch(value) Then Return value
        If AssemblyStep.IsMatch(value) Then Return If(isBody,"","ASM_STEP")
        RoleWarning("알 수 없는 LONGERON_ROLE 값으로 해당 영역을 유지합니다. " & value)
        Return "KEEP"
    End Function
    Private Function FaceTitle(ByVal f As Face,ByVal bodyRole As String) As String
        Return (SafeTitle(f.Name) & " " & Role(f,False) & " " & bodyRole).Trim()
    End Function
    ' Use an unordered set of undirected planar line segments. A removed round hole
    ' does not change the surrounding linear outline. A changed outline cannot match.
    Private Function BoundaryKey(ByVal edges() As Edge) As String
        Dim segments As New List(Of String)
        For Each e As Edge In edges
            If e.SolidEdgeType<>Edge.EdgeType.Linear Then Continue For
            Dim a As Point3d,z As Point3d
            e.GetVertices(a,z)
            Dim u As String=CoordKey(a),v As String=CoordKey(z)
            segments.Add(If(String.CompareOrdinal(u,v)<0,u & "/" & v,v & "/" & u))
        Next
        If segments.Count<3 Then Return ""
        Return FaceKey(segments)
    End Function
    Private Function MasterRoles(ByVal src As Part,ByVal masterPath As String,ByRef fallback As String) As Dictionary(Of Tag,String)
        Dim matched As New Dictionary(Of Tag,String)
        If String.IsNullOrEmpty(masterPath) Then Return matched
        Dim master As Part=Nothing
        Try
            Dim tree As Assemblies.Component=Nothing
            If src.ComponentAssembly IsNot Nothing Then tree=src.ComponentAssembly.RootComponent
            If tree IsNot Nothing Then
                For Each child As Assemblies.Component In tree.GetChildren()
                    Dim prototype As Part=TryCast(child.Prototype,Part)
                    If prototype IsNot Nothing AndAlso SameFile(prototype.FullPath,masterPath) Then
                        master=prototype
                        Exit For
                    End If
                Next
            End If
            If master IsNot Nothing AndAlso Not master.IsFullyLoaded Then
                Dim detail As PartLoadStatus=master.LoadThisPartFully()
                If detail IsNot Nothing Then detail.Dispose()
                If Not master.IsFullyLoaded Then master=Nothing
            End If
        Catch ex As NXException
            Trace("Master role lookup: " & ex.Message)
            master=Nothing
        End Try
        If master Is Nothing Then
            RoleWarning("연결된 원본의 면 속성을 확인할 수 없어 현재 PRT의 면 속성과 형상을 사용합니다.")
            Return matched
        End If
        Dim labels As New Dictionary(Of String,String)
        Dim ambiguous As Boolean=False,reliefOnly As Boolean=True,unmappedLock As Boolean=False
        ' Keep set operations in mscorlib. The NX journal compiler may not load System.Core.
        Dim duplicates As New Dictionary(Of String,Boolean)(StringComparer.Ordinal)
        For Each b As Body In master.Bodies
            If Not b.IsSolidBody OrElse b.IsOccurrence OrElse (b.OwningPart IsNot Nothing AndAlso b.OwningPart.Tag<>master.Tag) Then Continue For
            Dim bodyRole As String=Role(b,True)
            For Each f As Face In b.GetFaces()
                Dim title As String=FaceTitle(f,bodyRole)
                If FixedArea.IsMatch(title) OrElse AssemblyStep.IsMatch(title) Then
                    reliefOnly=False
                ElseIf Not Relief.IsMatch(title) Then
                    Continue For
                End If
                Dim key As String=If(f.SolidFaceType=Face.FaceType.Planar,BoundaryKey(f.GetEdges()),"")
                If key="" OrElse labels.ContainsKey(key) Then
                    ambiguous=True
                    If FixedArea.IsMatch(title) Then unmappedLock=True
                    If key<>"" Then duplicates(key)=True
                Else
                    labels.Add(key,title)
                End If
            Next
        Next
        If labels.Count=0 AndAlso Not ambiguous Then Return matched
        Dim seen As New Dictionary(Of String,Tag)
        For Each b As Body In src.Bodies
            If Not b.IsSolidBody OrElse b.IsOccurrence OrElse (b.OwningPart IsNot Nothing AndAlso b.OwningPart.Tag<>src.Tag) Then Continue For
            For Each f As Face In b.GetFaces()
                Dim key As String=BoundaryKey(f.GetEdges())
                If Not labels.ContainsKey(key) Then Continue For
                If seen.ContainsKey(key) Then
                    duplicates(key)=True
                Else
                    seen.Add(key,f.Tag)
                End If
            Next
        Next
        For Each pair As KeyValuePair(Of String,String) In labels
            If duplicates.ContainsKey(pair.Key) OrElse Not seen.ContainsKey(pair.Key) Then
                ambiguous=True
                If FixedArea.IsMatch(pair.Value) Then unmappedLock=True
            Else
                matched.Add(seen(pair.Key),pair.Value)
            End If
        Next
        If ambiguous Then
            ' Cleanup can change just one relief or assembly-step outline. Do not
            ' convert that soft label to a part-wide lock in explicit flatten mode.
            ' A real unresolved contact, reinforcement or KEEP still blocks edits.
            If Environment.GetEnvironmentVariable("LONG_FLATTEN")="1" AndAlso Not unmappedLock Then
                fallback=""
                RoleWarning("원본의 일부 경량화·조립 단차 면이 변경되었습니다. 대응되는 보호면은 유지하고 나머지는 현재 형상으로 평탄화를 검사합니다.")
                Return matched
            End If
            ' An uncertain relief boundary prevents filling depressions, but is not a
            ' contact constraint. A mixed or fixed role remains a full protection.
            fallback=If(reliefOnly,"LIGHT_WEIGHTING","KEEP")
            RoleWarning("원본의 지정 면을 일대일로 대응할 수 없습니다. " & If(reliefOnly,"단차 통합만 끄고 경량화 전이부 직각화를 검사합니다.","해당 부품의 단차와 경사면을 유지합니다."))
            Return Nothing
        End If
        Trace("Matched master face roles: " & matched.Count.ToString(ci))
        Return matched
    End Function
    Private Sub Extract()
        Dim sourceFile As String = Environment.GetEnvironmentVariable("LONG_SOURCE_PRT")
        If String.IsNullOrEmpty(sourceFile) Then sourceFile = Local("input_copy.prt")
        WithReferences(Nothing,sourceFile,Sub() ReadBoundary(sourceFile,False))
    End Sub
    Private Sub ReadBoundary(ByVal sourceFile As String, ByVal scanning As Boolean,Optional ByVal masterPath As String="")
        Dim status As PartLoadStatus = Nothing
        Trace("Extract from " & sourceFile)
        Dim src As Part = sess.Parts.OpenDisplay(sourceFile,status)
        If status IsNot Nothing Then status.Dispose()
        If Not String.Equals(Path.GetFullPath(src.FullPath),Path.GetFullPath(sourceFile),StringComparison.OrdinalIgnoreCase) Then Throw New Exception("Wrong source part loaded.")
        LoadFully(src)
        If src.PartUnits <> BasePart.Units.Millimeters Then Throw New Exception("Only millimetre parts are supported.")
        Dim stored() As String=SplitSheets(src,New List(Of Body)())
        If stored IsNot Nothing Then
            File.WriteAllLines(Local("shell.map"),stored,Encoding.UTF8)
            Dim hasSolids As Boolean=False
            For Each solid As Body In src.Bodies
                If solid.IsSolidBody AndAlso Not solid.IsOccurrence Then hasSolids=True
            Next
            If Not hasSolids Then Return
        End If
        Dim fallback As String="KEEP"
        Dim inherited As Dictionary(Of Tag,String)=MasterRoles(src,masterPath,fallback)
        Dim chosen As New List(Of Body)
        Using w As New StreamWriter(Local("source.poly"),False,Encoding.UTF8)
            For Each b As Body In src.Bodies
                If Not b.IsSolidBody OrElse b.IsOccurrence Then Continue For
                If b.OwningPart IsNot Nothing AndAlso b.OwningPart.Tag <> src.Tag Then Continue For
                CheckBody(b)
                chosen.Add(b)
                WriteSolidBoundary(w,b,chosen.Count,inherited,fallback)
            Next
        End Using
        If chosen.Count=0 Then Throw New Exception("No solid bodies in work part.")
        Trace("Planar solid extraction: " & chosen.Count.ToString())
        If stored IsNot Nothing OrElse scanning OrElse Environment.GetEnvironmentVariable("LONG_PROMOTE") <> "1" Then Return
        Dim ideal As Part = sess.Parts.NewDisplay(Local("01_promoted.prt"),Part.Units.Millimeters)
        Dim rot As New Matrix3x3()
        rot.Xx=1
        rot.Yy=1
        rot.Zz=1
        Dim comp As Assemblies.Component = ideal.ComponentAssembly.AddComponent(src,"Entire Part","SOURCE",New Point3d(0,0,0),rot,-1,status)
        status.Dispose()
        For Each b As Body In chosen
            Dim occ As NXObject=comp.FindOccurrence(b)
            If occ Is Nothing Then Throw New Exception("Missing body occurrence.")
            Dim feat As Tag
            uf.Modl.CreatePromotion(occ.Tag,feat)
        Next
        SaveChecked(ideal)
        Trace("Promoted " & chosen.Count.ToString())
    End Sub
    Private Sub WriteSolidBoundary(ByVal w As StreamWriter,ByVal b As Body,ByVal number As Integer,ByVal inherited As Dictionary(Of Tag,String),ByVal fallback As String)
        w.WriteLine("B|B" & number.ToString(ci))
        Dim bodyRole As String=Role(b,True)
        For Each f As Face In b.GetFaces()
            If f.SolidFaceType <> Face.FaceType.Planar Then Throw New Exception("Non-planar face " & f.Tag.ToString() & ". Run cleanup first.")
            Dim title As String=FaceTitle(f,bodyRole)
            If inherited Is Nothing Then
                title=(fallback & " " & title).Trim()
            ElseIf inherited.ContainsKey(f.Tag) AndAlso title<>inherited(f.Tag) Then
                title=(title & " " & inherited(f.Tag)).Trim()
            End If
            w.WriteLine("F|" & title)
            For Each e As Edge In f.GetEdges()
                If e.SolidEdgeType <> Edge.EdgeType.Linear Then Throw New Exception("Nonlinear edge " & e.Tag.ToString())
                Dim a As Point3d, z As Point3d
                e.GetVertices(a,z)
                w.WriteLine("E|" & PointText(a) & "|" & PointText(z))
            Next
        Next
    End Sub
    ' Only run in the dedicated batch process. The 3.7 originals are never saved.
    Private Sub ScanAssembly()
        Dim home As String=root
        For Each line As String In File.ReadAllLines(Local("scan.txt"))
            If File.Exists(Path.Combine(home,"job.json.stop")) Then Exit For
            ' A bad row or an inaccessible work directory must not stop later rails.
            Try
                Dim fields() As String=line.Split("|"c)
                Dim id As Integer
                If fields.Length<3 OrElse Not Integer.TryParse(fields(0),NumberStyles.None,ci,id) OrElse id<=0 Then Throw New InvalidDataException("Invalid scan row.")
                root=Path.Combine(home,"work",id.ToString("D5",ci))
                ScanPart(fields(1),fields(2),If(fields.Length>3,fields(3),""))
            Catch ex As Exception
                root=home
                Trace("Scan error: " & line & " • " & ex.Message)
            Finally
                root=home
            End Try
        Next
    End Sub
    Private Sub ScanPart(ByVal partPath As String,ByVal componentDir As String,ByVal masterPath As String)
        ' A previously successful extraction must not validate a failed retry.
        File.Delete(Local("extract.ok"))
        File.Delete(Local("extract.error"))
        Try
            WithReferences(componentDir,partPath,Sub() ReadBoundary(partPath,True,masterPath))
            File.WriteAllText(Local("extract.ok"),"OK")
        Catch ex As Exception
            Trace(ex.ToString())
            File.WriteAllText(Local("extract.error"),ex.Message,Encoding.UTF8)
        Finally
            Try
                Dim active As BasePart=sess.Parts.BaseDisplay
                If active IsNot Nothing AndAlso String.Equals(Path.GetFullPath(active.FullPath),Path.GetFullPath(partPath),StringComparison.OrdinalIgnoreCase) Then
                    active.Close(BasePart.CloseWholeTree.True,BasePart.CloseModified.CloseModified,Nothing)
                End If
            Catch ex As Exception
                Trace("Close: " & ex.Message)
            End Try
        End Try
    End Sub
    Private Function CoordKey(ByVal p As Point3d) As String
        Return Math.Round(p.X*10000.0).ToString("0",ci) & "_" & Math.Round(p.Y*10000.0).ToString("0",ci) & "_" & Math.Round(p.Z*10000.0).ToString("0",ci)
    End Function
    Private Function FaceKey(ByVal nodes As List(Of String)) As String
        nodes.Sort(StringComparer.Ordinal)
        Return String.Join(";",nodes.ToArray())
    End Function
    Private Function SourceNames(Optional ByVal fileName As String="source.poly",Optional ByVal expectedSolids As Integer=0) As Dictionary(Of String,String)
        Dim names As New Dictionary(Of String,String)
        Dim nodes As New List(Of String)
        Dim title As String=""
        Dim count As Integer=0
        For Each line As String In File.ReadLines(Local(fileName))
            Dim a() As String=line.Split("|"c)
            If a(0)="E" Then
                Dim v() As String=a(1).Split(" "c)
                nodes.Add(CoordKey(New Point3d(Double.Parse(v(0),ci),Double.Parse(v(1),ci),Double.Parse(v(2),ci))))
            Else
                If a(0)="B" Then count+=1
                If title.Length>0 AndAlso nodes.Count>0 Then names(FaceKey(nodes))=title
                nodes.Clear()
                title=If(a(0)="F",a(1),"")
            End If
        Next
        If expectedSolids>0 AndAlso count<>expectedSolids Then Throw New InvalidDataException("STEP solid count differs from " & fileName)
        If title.Length>0 AndAlso nodes.Count>0 Then names(FaceKey(nodes))=title
        Return names
    End Function
    Private Sub RestoreNames(ByVal b As Body, ByVal names As Dictionary(Of String,String),Optional ByVal stampRoles As Boolean=False)
        For Each f As Face In b.GetFaces()
            Dim nodes As New List(Of String)
            For Each e As Edge In f.GetEdges()
                Dim a As Point3d, z As Point3d
                e.GetVertices(a,z)
                If Not nodes.Contains(CoordKey(a)) Then nodes.Add(CoordKey(a))
                If Not nodes.Contains(CoordKey(z)) Then nodes.Add(CoordKey(z))
            Next
            Dim keyName As String=FaceKey(nodes)
            If names.ContainsKey(keyName) Then
                Dim title As String=names(keyName)
                Try
                    f.SetName(title)
                Catch ex As NXException
                    Trace("Face name: " & ex.Message)
                End Try
                If stampRoles Then
                    Dim tagValue As String=If(FixedArea.IsMatch(title),"KEEP",If(Relief.IsMatch(title),"LIGHT_WEIGHTING",If(AssemblyStep.IsMatch(title),"ASM_STEP","")))
                    If tagValue<>"" Then f.SetUserAttribute(RoleKey,-1,tagValue,NXOpen.Update.Option.Now)
                End If
            End If
        Next
    End Sub
    Private Sub ImportGeometry(ByVal n As String,ByVal sheet As Boolean)
        Dim imp As Step214Importer=sess.DexManager.CreateStep214Importer()
        Try
            Dim settingsDir As String=Environment.GetEnvironmentVariable("UGII_STEP214_DIR")
            If Not String.IsNullOrEmpty(settingsDir) Then
                Dim def As String=Path.Combine(settingsDir,"step214ug.def")
                If File.Exists(def) Then imp.SettingsFile=def
            End If
            imp.InputFile=Local(n & ".step")
            imp.ImportTo=Step214Importer.ImportToOption.WorkPart
            imp.FileOpenFlag=False
            imp.ObjectTypes.Solids=Not sheet
            imp.ObjectTypes.Surfaces=sheet
            imp.ObjectTypes.Curves=False
            imp.SewSurfaces=False
            imp.Optimize=False
            imp.SimplifyGeometry=False
            imp.ProcessHoldFlag=True
            imp.Commit()
        Finally
            imp.Destroy()
        End Try
    End Sub
    ' Each native sheet face carries its patch row, including the original corner order,
    ' thickness and offsets. NX may reorder faces or reverse edges on STEP translation.
    Private Const ShellId As String="LONGERON_SHELL_23"
    Private Const PatchId As String="LONGERON_PATCH_23"
    Private Const Tol As Double=0.0001

    Private Function Near(ByVal a As Point3d,ByVal b As Point3d) As Boolean
        Return Math.Abs(a.X-b.X)<=Tol AndAlso Math.Abs(a.Y-b.Y)<=Tol AndAlso Math.Abs(a.Z-b.Z)<=Tol
    End Function
    Private Function Corners(ByVal row As String) As Point3d()
        Dim fields() As String=row.Split("|"c)
        If fields.Length<>10 Then Throw New InvalidDataException("Invalid shell patch.")
        Dim p(3) As Point3d
        For j As Integer=0 To 3
            Dim v() As String=fields(j+6).Split(" "c)
            If v.Length<>3 Then Throw New InvalidDataException("Invalid patch point.")
            p(j)=New Point3d(Double.Parse(v(0),ci),Double.Parse(v(1),ci),Double.Parse(v(2),ci))
        Next
        Return p
    End Function
    Private Function SameEdge(ByVal a As Point3d,ByVal b As Point3d,ByVal c As Point3d,ByVal d As Point3d) As Boolean
        Return (Near(a,c) AndAlso Near(b,d)) OrElse (Near(a,d) AndAlso Near(b,c))
    End Function
    Private Function MatchesFace(ByVal points() As Point3d,ByVal ends() As Point3d) As Boolean
        Dim seen(3) As Boolean
        For k As Integer=0 To 3
            Dim found As Boolean=False
            For j As Integer=0 To 3
                If Not seen(j) AndAlso SameEdge(points(k),points((k+1) Mod 4),ends(2*j),ends(2*j+1)) Then
                    seen(j)=True
                    found=True
                    Exit For
                End If
            Next
            If Not found Then Return False
        Next
        Return True
    End Function
    Private Function PatchKey(ByVal points() As Point3d) As String
        Dim keys As New List(Of String)
        For Each p As Point3d In points
            Dim label As String=CoordKey(p)
            If Not keys.Contains(label) Then keys.Add(label)
        Next
        Return FaceKey(keys)
    End Function
    Private Function ShellHash(ByVal rows() As String) As String
        Using sha As System.Security.Cryptography.SHA256=System.Security.Cryptography.SHA256.Create()
            Return Convert.ToBase64String(sha.ComputeHash(Encoding.UTF8.GetBytes(String.Join(Convert.ToChar(10).ToString(),rows))))
        End Using
    End Function
    Private Sub StampFace(ByVal face As Face,ByVal id As Integer,ByVal row As String)
        Const block As Integer=96
        Dim data As String=Convert.ToBase64String(Encoding.UTF8.GetBytes(row))
        Dim n As Integer=(data.Length+block-1) \ block
        face.SetUserAttribute(PatchId,-1,id.ToString(ci) & "|" & n.ToString(ci),NXOpen.Update.Option.Later)
        For k As Integer=0 To n-1
            face.SetUserAttribute(PatchId & "_" & k.ToString(ci),-1,data.Substring(k*block,Math.Min(block,data.Length-k*block)),NXOpen.Update.Option.Later)
        Next
    End Sub
    Private Function UnstampFace(ByVal face As Face,ByVal rows() As String) As Integer
        Dim fields() As String=face.GetStringUserAttribute(PatchId,-1).Split("|"c)
        Dim id As Integer=Integer.Parse(fields(0),ci), n As Integer=Integer.Parse(fields(1),ci)
        If id<1 OrElse id>rows.Length OrElse rows(id-1) IsNot Nothing OrElse n<1 OrElse n>64 Then Throw New InvalidDataException("Invalid or duplicate patch attribute.")
        Dim data As New StringBuilder()
        For k As Integer=0 To n-1
            data.Append(face.GetStringUserAttribute(PatchId & "_" & k.ToString(ci),-1))
        Next
        rows(id-1)=Encoding.UTF8.GetString(Convert.FromBase64String(data.ToString()))
        Return id
    End Function
    Private Function SplitSheets(ByVal cad As Part,ByVal used As List(Of Body),Optional ByVal publishRows() As String=Nothing) As String()
        Dim writing As Boolean=publishRows IsNot Nothing
        Dim marked As Boolean=cad.HasUserAttribute(ShellId,NXObject.AttributeType.[String],-1)
        Dim sheets As New List(Of Face)
        For Each b As Body In cad.Bodies
            If b.IsOccurrence OrElse (b.OwningPart IsNot Nothing AndAlso b.OwningPart.Tag<>cad.Tag) OrElse Not b.IsSheetBody Then Continue For
            If writing OrElse marked Then CheckBody(b)
            used.Add(b)
            sheets.AddRange(b.GetFaces())
        Next
        If Not writing AndAlso Not marked Then
            For Each f As Face In sheets
                If f.HasUserAttribute(PatchId,NXObject.AttributeType.[String],-1) Then Throw New InvalidDataException("Missing Longeron part attribute.")
            Next
            used.Clear()
            Return Nothing
        End If
        If sheets.Count=0 OrElse (writing AndAlso sheets.Count<>publishRows.Length) Then Throw New InvalidDataException("Split face count mismatch.")
        Dim rows(sheets.Count-1) As String
        Dim patches As New List(Of Point3d())
        Dim index As New Dictionary(Of String,Integer)
        If writing Then
            For Each row As String In publishRows
                Dim points() As Point3d=Corners(row)
                patches.Add(points)
                index.Add(PatchKey(points),patches.Count)
            Next
        End If
        For Each f As Face In sheets
            Dim edges() As Edge=f.GetEdges()
            If edges.Length<>4 OrElse f.SolidFaceType<>Face.FaceType.Planar Then Throw New InvalidDataException("Expected four-sided planar sheet faces.")
            Dim ends(7) As Point3d
            For j As Integer=0 To 3
                If edges(j).SolidEdgeType<>Edge.EdgeType.Linear Then Throw New InvalidDataException("Curved split edge.")
                edges(j).GetVertices(ends(2*j),ends(2*j+1))
            Next
            If writing Then
                Dim id As Integer=0
                If Not index.TryGetValue(PatchKey(ends),id) OrElse rows(id-1) IsNot Nothing OrElse Not MatchesFace(patches(id-1),ends) Then
                    ' STEP roundoff can put a coordinate on the other side of a key boundary.
                    id=0
                    For i As Integer=0 To patches.Count-1
                        If rows(i) Is Nothing AndAlso MatchesFace(patches(i),ends) Then
                            id=i+1
                            Exit For
                        End If
                    Next
                End If
                If id=0 Then Throw New InvalidDataException("Imported sheet boundary differs from shell.map.")
                rows(id-1)=publishRows(id-1)
                StampFace(f,id,rows(id-1))
            Else
                Dim id As Integer=UnstampFace(f,rows)
                If Not MatchesFace(Corners(rows(id-1)),ends) Then Throw New InvalidDataException("Changed sheet boundary, patch " & id.ToString(ci))
            End If
        Next
        Dim signature As String=rows.Length.ToString(ci) & "|" & ShellHash(rows)
        If writing Then
            cad.SetUserAttribute(ShellId,-1,signature,NXOpen.Update.Option.Now)
        ElseIf cad.GetStringUserAttribute(ShellId,-1)<>signature Then
            Throw New InvalidDataException("Changed or missing split patch data.")
        End If
        Trace("Verified split sheets: " & sheets.Count.ToString(ci) & " faces")
        Return rows
    End Function
    ' Both inspection parts must contain only visible, independent solids.
    Private Function StandaloneSolids(ByVal doc As Part,ByVal partPath As String,ByVal expected As Integer,ByVal creating As Boolean) As List(Of Body)
        Dim kind As String=Path.GetFileNameWithoutExtension(partPath)
        If Not SameFile(doc.FullPath,partPath) OrElse doc.PartUnits<>BasePart.Units.Millimeters Then Throw New InvalidDataException("Wrong " & kind & " PRT or part units.")
        If doc.ComponentAssembly IsNot Nothing Then
            Dim tree As Assemblies.Component=doc.ComponentAssembly.RootComponent
            If tree IsNot Nothing AndAlso tree.GetChildren().Length>0 Then Throw New InvalidDataException(kind & " PRT contains component references.")
        End If
        Dim solids As New List(Of Body)
        Dim layer As Integer=doc.Layers.WorkLayer
        For Each b As Body In doc.Bodies
            If Not b.IsSolidBody OrElse b.IsSheetBody OrElse b.IsOccurrence OrElse b.OwningPart Is Nothing OrElse b.OwningPart.Tag<>doc.Tag Then
                Throw New InvalidDataException("Expected only local 3D solids in " & kind & " PRT.")
            End If
            CheckBody(b)
            If creating Then
                If b.Layer<>layer Then b.Layer=layer
                If b.IsBlanked Then b.Unblank()
            End If
            If b.IsBlanked OrElse b.Layer<>layer Then Throw New InvalidDataException(kind & " solid is hidden.")
            solids.Add(b)
        Next
        If expected<1 OrElse solids.Count<>expected Then Throw New InvalidDataException(kind & " solid count mismatch. Expected " & expected.ToString(ci) & ", got " & solids.Count.ToString(ci))
        Return solids
    End Function
    Private Function SolidVolume(ByVal solids As List(Of Body),ByVal kind As String) As Double
        Dim tags(solids.Count-1) As Tag
        For i As Integer=0 To solids.Count-1
            tags(i)=solids(i).Tag
        Next
        Dim accuracy(10) As Double,props(46) As Double,stats(12) As Double
        accuracy(0)=0.99999
        ' UF_MODL solid analysis in kg and metres. Convert volume to mm^3.
        uf.Modl.AskMassProps3d(tags,tags.Length,1,4,1.0,1,accuracy,props,stats)
        Dim volume As Double=props(1)*1.0E9
        If Not (volume>0.0) OrElse Double.IsInfinity(volume) Then Throw New InvalidDataException("Invalid " & kind & " solid volume.")
        Return volume
    End Function
    Private Sub Rectify()
        SaveStandalone(False)
    End Sub
    Private Sub SplitBodies()
        SaveStandalone(True)
    End Sub
    Private Sub MarkSplitBodies(ByVal bodies As List(Of Body))
        Dim palette() As Integer={36,70,103,134,186,211,42,156}
        For i As Integer=0 To bodies.Count-1
            Try
                bodies(i).SetName("SPLIT_" & (i+1).ToString("D4",ci))
            Catch ex As NXException
                Trace("Split body name: " & ex.Message)
            End Try
        Next
        ' A STEP face can override the body colour. Update all its faces in
        ' one display operation per colour, even on rails with many cuts.
        For k As Integer=0 To Math.Min(palette.Length,bodies.Count)-1
            Dim group As New List(Of DisplayableObject)
            For i As Integer=k To bodies.Count-1 Step palette.Length
                group.Add(bodies(i))
            Next
            Try
                Using change As DisplayModification=sess.DisplayManager.NewDisplayModification()
                    change.ApplyToAllFaces=True
                    change.NewColor=palette(k)
                    change.Apply(group.ToArray())
                End Using
            Catch ex As NXException
                Trace("Split body display: " & ex.Message)
            End Try
        Next
    End Sub
    Private Function StepSolidCount(ByVal geometry As String) As Integer
        Dim count As Integer=0
        For Each line As String In File.ReadLines(Local(geometry & ".step"))
            Dim pos As Integer=line.IndexOf("=MANIFOLD_SOLID_BREP(",StringComparison.Ordinal)
            If pos>0 AndAlso line(0)="#"c AndAlso pos=line.IndexOf("="c) Then count+=1
        Next
        If count=0 Then Throw New InvalidDataException("No closed solid in " & geometry & ".step")
        Return count
    End Function
    ' STEP contains one closed BREP per planned piece. Never sew them together.
    ' Export the boundaries only from the saved PRT for the host's geometry check.
    Private Sub SaveStandalone(ByVal splitting As Boolean)
        Dim kind As String=If(splitting,"split","rectified")
        Dim geometry As String=If(splitting,"04_split","02_rectified")
        Dim partPath As String=Local(kind & ".prt"),poly As String=Local(kind & ".poly")
        Dim marker As String=Local(If(splitting,"split.ok","rectify.ok"))
        If File.Exists(partPath) OrElse File.Exists(poly) OrElse File.Exists(poly & ".part") OrElse File.Exists(marker) Then Throw New IOException(kind & " output already exists.")
        Dim expected As Integer=StepSolidCount(geometry)
        Dim names As Dictionary(Of String,String)=SourceNames(kind & "_expected.poly",If(splitting,expected,0))
        Dim work As Part=sess.Parts.NewDisplay(partPath,Part.Units.Millimeters)
        Dim volume As Double
        Try
            ImportGeometry(geometry,False)
            Dim bodies As List(Of Body)=StandaloneSolids(work,partPath,expected,True)
            For Each body As Body In bodies
                RestoreNames(body,names,True)
            Next
            If splitting Then MarkSplitBodies(bodies)
            volume=SolidVolume(bodies,kind)
            Try
                If work.ModelingViews.WorkView IsNot Nothing Then work.ModelingViews.WorkView.Fit()
            Catch ex As NXException
                Trace("View fit: " & ex.Message)
            End Try
            SaveChecked(work)
        Finally
            work.Close(BasePart.CloseWholeTree.True,BasePart.CloseModified.CloseModified,Nothing)
        End Try
        Dim status As PartLoadStatus=Nothing
        Dim saved As Part=Nothing
        Try
            saved=sess.Parts.OpenDisplay(partPath,status)
            If status IsNot Nothing AndAlso status.NumberUnloadedParts<>0 Then Throw New InvalidDataException("Incomplete " & kind & " PRT reopen.")
            LoadFully(saved)
            Dim bodies As List(Of Body)=StandaloneSolids(saved,partPath,expected,False)
            Dim reopenedVolume As Double=SolidVolume(bodies,kind)
            If Math.Abs(reopenedVolume-volume)>Math.Max(0.001,volume*1.0E-7) Then Throw New InvalidDataException(kind & " volume changed after reopen.")
            Using w As New StreamWriter(poly & ".part",False,Encoding.UTF8)
                For i As Integer=0 To bodies.Count-1
                    WriteSolidBoundary(w,bodies(i),i+1,Nothing,"")
                Next
            End Using
            Trace("Reopened " & kind & " PRT: " & partPath & " | solids " & bodies.Count.ToString(ci) & " | volume mm3 " & reopenedVolume.ToString("R",ci))
        Finally
            If status IsNot Nothing Then status.Dispose()
            If saved IsNot Nothing Then saved.Close(BasePart.CloseWholeTree.True,BasePart.CloseModified.CloseModified,Nothing)
        End Try
        File.Move(poly & ".part",poly)
    End Sub
    Private Sub Publish()
        Dim pathName As String=Local("idealized.prt")
        If File.Exists(pathName) Then Throw New IOException("Refusing to overwrite idealized.prt.")
        Dim rows() As String=File.ReadAllLines(Local("shell.map"))
        Dim work As Part=sess.Parts.NewDisplay(pathName,Part.Units.Millimeters)
        ' Preserve the simplified, split volume for inspection when one exists.
        ' Only the unblanked reference sheets participate in the associated shell FEM.
        Dim expectedSolids As Integer=0
        If File.Exists(Local("04_split.step")) Then
            expectedSolids=StepSolidCount("04_split")
            ImportGeometry("04_split",False)
            Dim count As Integer=0
            For Each b As Body In work.Bodies
                If Not b.IsSolidBody Then Throw New Exception("Unexpected split solid type.")
                CheckBody(b)
                b.Blank()
                count+=1
            Next
            If count=0 OrElse count<>expectedSolids Then Throw New Exception("STEP import lost split solids.")
            Trace("Hidden split solids: " & count.ToString(ci))
        End If
        ImportGeometry("05_sheets",True)
        SplitSheets(work,New List(Of Body)(),rows)
        SaveChecked(work)
        work.Close(BasePart.CloseWholeTree.True,BasePart.CloseModified.CloseModified,Nothing)
        Dim status As PartLoadStatus=Nothing
        Dim check As Part=sess.Parts.OpenDisplay(pathName,status)
        If status IsNot Nothing Then status.Dispose()
        LoadFully(check)
        If Not SameFile(check.FullPath,pathName) OrElse check.PartUnits<>BasePart.Units.Millimeters Then Throw New Exception("Reopened the wrong idealization.")
        Dim saved() As String=SplitSheets(check,New List(Of Body)())
        If saved Is Nothing OrElse ShellHash(rows)<>ShellHash(saved) Then Throw New Exception("Failed to restore saved split sheets.")
        Dim savedSolids As Integer=0
        For Each b As Body In check.Bodies
            If b.IsSolidBody Then
                CheckBody(b)
                If Not b.IsBlanked Then Throw New Exception("Split solid obscures shell faces.")
                savedSolids+=1
            End If
        Next
        If savedSolids<>expectedSolids Then Throw New Exception("Reopened split solid count mismatch.")
        check.Close(BasePart.CloseWholeTree.True,BasePart.CloseModified.CloseModified,Nothing)
        Trace("Verified idealized PRT: " & pathName)
    End Sub
    Private Sub ImportSteps()
        Dim titles As Dictionary(Of String,String)=SourceNames()
        For Each row As String In File.ReadAllLines(Local("steps.txt"))
            Dim cols() As String=row.Split("|"c)
            Dim n As String=cols(0)
            Dim sheet As Boolean=cols(1)="sheet"
            Dim work As Part=sess.Parts.NewDisplay(Local(n & ".prt"),Part.Units.Millimeters)
            ImportGeometry(n,sheet)
            Dim count As Integer=0
            For Each b As Body In work.Bodies
                If b.IsSolidBody=sheet Then Throw New Exception(n & " unexpected body type")
                CheckBody(b)
                If n="00_source" Then RestoreNames(b,titles)
                count+=1
            Next
            If count=0 OrElse (Not sheet AndAlso count<>Integer.Parse(cols(2),ci)) Then Throw New Exception("Import count mismatch " & n & " " & count.ToString())
            SaveChecked(work)
            Trace(n & " bodies: " & count.ToString())
        Next
    End Sub
    Private Function Canon(ByVal text As String) As String
        Return System.Text.RegularExpressions.Regex.Replace(text.ToLowerInvariant(),"[^a-z0-9]","")
    End Function
    Private Function Key(ByVal t As BasePropertyTable, ParamArray opts() As String) As String
        Dim names As New List(Of String)
        For i As Integer=0 To t.GetPropertyCount()-1
            names.Add(t.GetPropertyNameByIndex(i))
        Next
        For Each wanted As String In opts
            For Each actual As String In names
                If Canon(actual)=Canon(wanted) Then Return actual
            Next
        Next
        Throw New Exception("NX descriptor missing: " & opts(0) & " available: " & String.Join(", ",names.ToArray()))
    End Function
    Private Function FindUnit(ByVal fp As FemPart, ParamArray names() As String) As NXOpen.Unit
        For Each u As NXOpen.Unit In fp.UnitCollection.ToArray()
            For Each label As String In names
                If u.Symbol=label OrElse u.TypeName=label Then Return u
            Next
        Next
        Throw New Exception("Unit not found: " & names(0))
    End Function
    Private Function MakeMaterial(ByVal fp As FemPart, ByVal a() As String) As PhysicalMaterial
        Dim builder As PhysicalMaterialBuilder=fp.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder(PhysicalMaterial.Type.Isotropic)
        Try
            builder.Name=a(1)
            Dim tb As BasePropertyTable=builder.PropertyTable
            tb.SetBaseScalarWithDataPropertyValue(Key(tb,"MassDensity","Density"),Double.Parse(a(2),ci),FindUnit(fp,"kg/m^3","kg/m³","KilogramPerCubicMeter"))
            tb.SetBaseScalarWithDataPropertyValue(Key(tb,"ThermalConductivity"),Double.Parse(a(3),ci),FindUnit(fp,"W/(m*K)","W/(m-K)","W/(m·K)","WattPerMeterKelvin"))
            tb.SetBaseScalarWithDataPropertyValue(Key(tb,"SpecificHeat","SpecificHeatCapacity"),Double.Parse(a(4),ci),FindUnit(fp,"J/(kg*K)","J/(kg-K)","J/(kg·K)","JoulePerKilogramKelvin"))
            tb.SetBaseScalarWithDataPropertyValue(Key(tb,"YoungsModulus","YoungModulus"),Double.Parse(a(5),ci),FindUnit(fp,"MPa","MegaPascal"))
            tb.SetBaseScalarWithDataPropertyValue(Key(tb,"PoissonsRatio","PoissonRatio"),Double.Parse(a(6),ci),Nothing)
            Return DirectCast(builder.Commit(),PhysicalMaterial)
        Finally
            builder.Destroy()
        End Try
    End Function
    Private Function SameFile(ByVal a As String,ByVal b As String) As Boolean
        Return Not String.IsNullOrEmpty(a) AndAlso Not String.IsNullOrEmpty(b) AndAlso String.Equals(Path.GetFullPath(a),Path.GetFullPath(b),StringComparison.OrdinalIgnoreCase)
    End Function
    Private Sub ConfirmCad(ByVal fp As FemPart,ByVal cadFile As String)
        If Not SameFile(fp.FullPathForAssociatedCadPart,cadFile) Then
            Dim part As Part=fp.AssociatedCadPart
            If part Is Nothing OrElse Not SameFile(part.FullPath,cadFile) Then Throw New Exception("FEM is not associated with the requested PRT. " & fp.FullPathForAssociatedCadPart)
        End If
    End Sub
    Private Function Segment(ByVal a As Integer,ByVal b As Integer) As Long
        Return (CLng(Math.Min(a,b)) << 32) Or CLng(Math.Max(a,b))
    End Function

    ' The sheets meet along edges, not on coincident face interiors. With explicit
    ' CQUAD4s the connection is the shared GRID chain itself. Check every interface
    ' against the reopened NX element boundaries, including both sides of rib joints.
    Private Sub VerifyMating(ByVal rows() As String,ByVal positions() As Point3d,ByVal boundary() As Dictionary(Of Long,Boolean))
        Dim first As New Dictionary(Of String,String)
        Dim expected As New Dictionary(Of String,Boolean)(StringComparer.Ordinal)
        For i As Integer=1 To rows.Length
            If boundary(i) Is Nothing Then Throw New InvalidDataException("No elements on patch " & i.ToString(ci))
            Dim p() As Point3d=Corners(rows(i-1))
            For j As Integer=0 To 3
                Dim a As String=CoordKey(p(j)), b As String=CoordKey(p((j+1) Mod 4))
                Dim edgeKey As String=If(String.CompareOrdinal(a,b)<0,a & "/" & b,b & "/" & a)
                Dim side As String=i.ToString(ci) & "|" & j.ToString(ci)
                If first.ContainsKey(edgeKey) Then
                    expected(first(edgeKey) & "|" & side)=True
                Else
                    first.Add(edgeKey,side)
                End If
            Next
        Next
        Dim count As Integer=expected.Count
        For Each line As String In File.ReadLines(Local("mating.txt"))
            Dim f() As String=line.Split("|"c)
            If f.Length<>5 OrElse Not expected.Remove(String.Join("|",f,0,4)) Then Throw New InvalidDataException("Unexpected mating edge.")
            Dim i As Integer=Integer.Parse(f(0),ci), j As Integer=Integer.Parse(f(1),ci)
            Dim peer As Integer=Integer.Parse(f(2),ci), k As Integer=Integer.Parse(f(3),ci)
            Dim p() As Point3d=Corners(rows(i-1)), q() As Point3d=Corners(rows(peer-1))
            Dim a As Point3d=p(j), b As Point3d=p((j+1) Mod 4)
            If i=peer OrElse Not SameEdge(a,b,q(k),q((k+1) Mod 4)) Then Throw New InvalidDataException("Non-coincident mating edges.")
            Dim ids() As String=f(4).Split(" "c)
            If ids.Length<2 Then Throw New InvalidDataException("Missing mating nodes.")
            Dim previous As Integer=0
            For n As Integer=0 To ids.Length-1
                Dim id As Integer=Integer.Parse(ids(n),ci)
                Dim t As Double=CDbl(n)/(ids.Length-1)
                Dim point As New Point3d(a.X+(b.X-a.X)*t,a.Y+(b.Y-a.Y)*t,a.Z+(b.Z-a.Z)*t)
                If id<=0 OrElse id>=positions.Length OrElse Not Near(positions(id),point) Then Throw New InvalidDataException("Mating node position mismatch " & ids(n))
                If n>0 Then
                    Dim partEdge As Long=Segment(previous,id)
                    If Not boundary(i).ContainsKey(partEdge) OrElse Not boundary(peer).ContainsKey(partEdge) Then Throw New InvalidDataException("Missing shared GRID segment " & ids(n-1) & "-" & ids(n))
                End If
                previous=id
            Next
        Next
        If expected.Count<>0 Then Throw New InvalidDataException("Incomplete mating chain list.")
        Trace("Verified shared GRID edge pairs: " & count.ToString(ci))
    End Sub
    ' nx_mesh carries the solver offset in mm. The patch normal is the positive
    ' through-thickness direction; check it against the node ordering read from NX.
    Private Structure ShellData
        Public Inner As Boolean
        Public Low,High As Double
        Public Normal As Point3d
        Public Sub New(ByVal row As String)
            Dim fields() As String=row.Split("|"c)
            Dim a As Double=Double.Parse(fields(2),ci),b As Double=Double.Parse(fields(3),ci)
            Dim n() As String=fields(5).Split(" "c)
            Low=Math.Min(a,b)
            High=Math.Max(a,b)
            Inner=(fields(4)="1")
            Normal=New Point3d(Double.Parse(n(0),ci),Double.Parse(n(1),ci),Double.Parse(n(2),ci))
        End Sub
        Public Sub Validate(ByVal cols() As String,ByVal a As Point3d,ByVal b As Point3d,ByVal d As Point3d)
            Dim t As Double=Double.Parse(cols(3),ci),offset As Double=Double.Parse(cols(4),ci)
            If Not (t>0 AndAlso t>=Low-0.0000001 AndAlso t<=High+0.0000001 AndAlso Math.Abs(offset-If(Inner,t/2.0,0.0))<0.0000001) Then
                Throw New InvalidDataException("Local thickness / shell offset mismatch on element " & cols(1))
            End If
            If Not Inner Then Return
            Dim u As New Point3d(b.X-a.X,b.Y-a.Y,b.Z-a.Z),v As New Point3d(d.X-a.X,d.Y-a.Y,d.Z-a.Z)
            Dim dot As Double=(u.Y*v.Z-u.Z*v.Y)*Normal.X+(u.Z*v.X-u.X*v.Z)*Normal.Y+(u.X*v.Y-u.Y*v.X)*Normal.Z
            If Not (dot>0.0) Then Throw New InvalidDataException("Reversed inner shell offset on element " & cols(1))
        End Sub
    End Structure
    Private Sub VerifySaved(ByVal femFile As String,ByVal cadFile As String,ByVal nodes As Integer,ByVal quads As Integer,ByVal rows() As String)
        Dim st As PartLoadStatus=Nothing
        Dim fp As FemPart=DirectCast(sess.Parts.OpenBaseDisplay(femFile,st),FemPart)
        If st IsNot Nothing Then st.Dispose()
        LoadFully(fp)
        If Not SameFile(fp.FullPath,femFile) Then Throw New Exception("Failed to reopen the saved FEM.")
        ConfirmCad(fp,cadFile)
        Dim fe As IFEModel=DirectCast(fp.BaseFEModel,IFEModel)
        Dim positions(nodes) As Point3d, tags(nodes) As Tag
        Dim section As New ShellData()
        Dim lastPatch As Integer=0
        Dim boundary(rows.Length) As Dictionary(Of Long,Boolean)
        Dim readNodes As Integer=0, readQuads As Integer=0
        Dim locations As New Dictionary(Of String,Boolean)(StringComparer.Ordinal)
        Using nodeMap As FENodeLabelMap=fe.FenodeLabelMap
            Using elementMap As FEElementLabelMap=fe.FeelementLabelMap
                If nodeMap.NumNodes<>nodes OrElse elementMap.NumElements<>quads OrElse quads=0 Then Throw New Exception("Reopened FEM count mismatch")
                For Each line As String In File.ReadLines(Local("nx_mesh.txt"))
                    Dim cols() As String=line.Split("|"c)
                    If cols(0)="N" Then
                        Dim id As Integer=Integer.Parse(cols(1),ci)
                        Dim node As FENode=nodeMap.GetNode(id)
                        readNodes+=1
                        If id<>readNodes OrElse node Is Nothing OrElse node.Label<>id Then Throw New Exception("Reopened node label mismatch")
                        positions(id)=node.Coordinates
                        tags(id)=node.Tag
                        If Not Near(positions(id),New Point3d(Double.Parse(cols(2),ci),Double.Parse(cols(3),ci),Double.Parse(cols(4),ci))) Then Throw New Exception("Reopened node position mismatch " & cols(1))
                        Dim location As String=PointText(positions(id))
                        If locations.ContainsKey(location) Then Throw New Exception("Duplicate GRID position " & cols(1))
                        locations.Add(location,True)
                    ElseIf cols(0)="Q" Then
                        Dim element As FEElement=elementMap.GetElement(Integer.Parse(cols(1),ci))
                        readQuads+=1
                        If element Is Nothing OrElse element.Label<>readQuads OrElse element.Shape<>ElementTypes.Shape.Quad OrElse element.Order<>ElementTypes.Order.Linear Then Throw New Exception("Expected linear QUAD " & cols(1))
                        Dim actual() As FENode=element.GetNodes()
                        If actual.Length<>4 Then Throw New Exception("Non-QUAD connectivity")
                        Dim patch As Integer=Integer.Parse(cols(9),ci)
                        If patch<1 OrElse patch>rows.Length Then Throw New Exception("Invalid patch ID.")
                        If boundary(patch) Is Nothing Then boundary(patch)=New Dictionary(Of Long,Boolean)()
                        Dim labels(3) As Integer
                        For j As Integer=0 To 3
                            labels(j)=Integer.Parse(cols(j+5),ci)
                            If actual(j) Is Nothing OrElse actual(j).Label<>labels(j) OrElse actual(j).Tag<>tags(labels(j)) Then Throw New Exception("Reopened element connectivity mismatch " & cols(1))
                        Next
                        If patch<>lastPatch Then
                            section=New ShellData(rows(patch-1))
                            lastPatch=patch
                        End If
                        section.Validate(cols,positions(labels(0)),positions(labels(1)),positions(labels(3)))
                        ' Interior segments occur twice on the same patch and cancel out.
                        For j As Integer=0 To 3
                            Dim edgeId As Long=Segment(labels(j),labels((j+1) Mod 4))
                            If Not boundary(patch).Remove(edgeId) Then boundary(patch).Add(edgeId,True)
                        Next
                    End If
                Next
            End Using
        End Using
        If readNodes<>nodes OrElse readQuads<>quads Then Throw New Exception("Incomplete mesh record.")
        VerifyMating(rows,positions,boundary)
        Trace("Verified linked FEM " & femFile)
        File.WriteAllText(Local("verified.txt"),nodes.ToString(ci) & "|" & quads.ToString(ci) & "|" & cadFile,Encoding.UTF8)
    End Sub
    Private Sub Fem(ByVal paired As Boolean)
        Dim cadFile As String=Environment.GetEnvironmentVariable("LONG_SOURCE_PRT")
        Dim femFile As String=Local("06_longeron.fem")
        Dim cad As Part=Nothing
        Dim used As New List(Of Body)
        Dim shellRows() As String=Nothing
        If paired Then
            If String.IsNullOrEmpty(cadFile) OrElse Not cadFile.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase) Then Throw New Exception("Missing idealized CAD reference.")
            femFile=Environment.GetEnvironmentVariable("LONG_OUTPUT_FEM")
            If String.IsNullOrEmpty(femFile) OrElse Not femFile.EndsWith(".fem",StringComparison.OrdinalIgnoreCase) OrElse Not SameFile(Path.GetDirectoryName(femFile),root) Then Throw New Exception("Expected a staged FEM in the work folder.")
            If File.Exists(femFile) Then Throw New Exception("Refusing to overwrite existing FEM.")
            Dim st As PartLoadStatus=Nothing
            cad=sess.Parts.OpenDisplay(cadFile,st)
            If st IsNot Nothing Then st.Dispose()
            LoadFully(cad)
            If Not SameFile(cad.FullPath,cadFile) OrElse cad.PartUnits<>BasePart.Units.Millimeters Then Throw New Exception("Invalid idealized CAD reference.")
            shellRows=File.ReadAllLines(Local("shell.map"))
            Dim stored() As String=SplitSheets(cad,used)
            If stored IsNot Nothing Then
                If ShellHash(stored)<>ShellHash(shellRows) Then Throw New InvalidDataException("FEM patch map does not match the saved CAD.")
            Else
                Trace("Legacy PRT: face subdivision in FEM only.")
                For Each body As Body In cad.Bodies
                    If body.IsSolidBody AndAlso Not body.IsOccurrence AndAlso (body.OwningPart Is Nothing OrElse body.OwningPart.Tag=cad.Tag) Then
                        CheckBody(body)
                        used.Add(body)
                    End If
                Next
            End If
            If used.Count=0 OrElse shellRows.Length=0 Then Throw New Exception("No local geometry.")
        End If
        Dim fp As FemPart=DirectCast(sess.Parts.NewBaseDisplay(femFile,BasePart.Units.Millimeters),FemPart)
        Dim solver As String="NX NASTRAN"
        Using options As FemCreationOptions=fp.NewFemCreationOptions()
            options.SetSolverOptions(solver,"Structural",BaseFemPart.AxisymAbstractionType.None)
            options.SetAutoGenIdeal(False)
            options.SetDescription(New String() {"Longeron QUAD shell"})
            If paired Then
                Using sync As FemSynchronizeOptions=fp.NewFemSynchronizeOptions()
                    ' Associate only the split sheets (legacy files use their local solids).
                    options.SetCadData(cad,String.Empty)
                    options.SetGeometryOptions(FemCreationOptions.UseBodiesOption.SelectedBodies,used.ToArray(),sync)
                    fp.FinalizeCreation(options)
                End Using
                ConfirmCad(fp,cadFile)
            Else
                fp.FinalizeCreation(options)
            End If
        End Using
        Dim mgr As NodeElementManager=fp.BaseFEModel.NodeElementMgr
        Dim xyz As New List(Of Point3d), labs As New List(Of Integer)
        Dim groups As New Dictionary(Of Integer,List(Of String()))
        Dim mat As PhysicalMaterial=Nothing
        For Each line As String In File.ReadAllLines(Local("nx_mesh.txt"))
            Dim f() As String=line.Split("|"c)
            Select Case f(0)
                Case "M"
                    mat=MakeMaterial(fp,f)
                Case "N"
                    labs.Add(Integer.Parse(f(1),ci))
                    xyz.Add(New Point3d(Double.Parse(f(2),ci),Double.Parse(f(3),ci),Double.Parse(f(4),ci)))
                Case "Q"
                    Dim group As Integer=Integer.Parse(f(2),ci)
                    If Not groups.ContainsKey(group) Then groups.Add(group,New List(Of String()))
                    If groups(group).Count>0 AndAlso (groups(group)(0)(3)<>f(3) OrElse groups(group)(0)(4)<>f(4)) Then
                        Throw New InvalidDataException("Different thickness or offset within a single shell collector.")
                    End If
                    groups(group).Add(f)
            End Select
        Next
        Dim nodes As New Dictionary(Of Integer,FENode)
        Dim nb As MultipleNodeCreateBuilder=mgr.CreateMultipleNodeCreateBuilder(xyz.Count)
        Try
            nb.AddNodes(xyz.ToArray(),labs.ToArray())
            For Each node As FENode In nb.CommitNodes()
                nodes.Add(node.Label,node)
            Next
        Finally
            nb.Destroy()
        End Try
        If nodes.Count<>xyz.Count Then Throw New Exception("Node count mismatch")
        Dim meshMgr As MeshManager=DirectCast(fp.BaseFEModel.MeshManager,MeshManager)
        Dim total As Integer=0
        For Each group As Integer In groups.Keys
            Dim rows As List(Of String())=groups(group)
            Dim label As String="PSHELL_" & group.ToString()
            Dim shell As PhysicalPropertyTable=fp.PhysicalPropertyTables.CreatePhysicalPropertyTable("PSHELL","NX NASTRAN",solver,label,group)
            Dim tb As NXOpen.CAE.PropertyTable=shell.PropertyTable
            tb.SetScalarWithDataPropertyValue(Key(tb,"element thickness","thickness","T"),Double.Parse(rows(0)(3),ci),FindUnit(fp,"mm","MilliMeter"))
            tb.SetMaterialPropertyValue(Key(tb,"material","MID1","membrane material"),False,mat)
            Dim mc As MeshCollector=Nothing
            Dim cb As MeshCollectorBuilder=meshMgr.CreateCollectorBuilder(Nothing,"Shell")
            Try
                cb.CollectorName=label
                cb.PropertyTable.SetNamedPropertyTablePropertyValue(Key(cb.PropertyTable,"Shell Property","PSHELL","physical property"),shell)
                mc=DirectCast(cb.Commit(),MeshCollector)
            Finally
                cb.Destroy()
            End Try
            Dim eb As MultipleElementCreateBuilder=mgr.CreateMultipleElementCreateBuilder(rows.Count)
            Try
                eb.NewMeshOption=MultipleElementCreateBuilder.NewMeshType.Create
                eb.MeshName="QUAD_" & group.ToString()
                eb.ElementType.ElementDimension=ElementTypeBuilder.ElementType.QuadShell
                eb.ElementType.ElementOrder=ElementTypeBuilder.ElementOrderType.Linear
                eb.ElementType.ElementTypeName="CQUAD4"
                eb.ElementType.DestinationCollector.AutomaticMode=False
                eb.ElementType.DestinationCollector.ElementContainer=mc
                For Each row As String() In rows
                    Dim conn(3) As FENode
                    For k As Integer=0 To 3
                        conn(k)=nodes(Integer.Parse(row(k+5),ci))
                    Next
                    eb.AddElement(conn,Integer.Parse(row(1),ci))
                Next
                Dim created() As FEElement=eb.CommitElements()
                If created.Length<>rows.Count Then Throw New Exception("Element count mismatch")
                total+=created.Length
                Dim offset As Double=Double.Parse(rows(0)(4),ci)
                If Math.Abs(offset)>0.0000001 Then
                    Dim ob As ShellEADBuilder=mgr.CreateShellEadBuilder()
                    Try
                        For Each el As FEElement In created
                            ob.Elements.Selection.Add(el)
                        Next
                        ob.ZoffsetState=ShellEADBuilder.State.Apply
                        ob.ZoffsetExpression.RightHandSide=offset.ToString("R",ci)
                        ob.Commit()
                    Finally
                        ob.Destroy()
                    End Try
                End If
            Finally
                eb.Destroy()
            End Try
        Next
        fp.BaseFEModel.UpdateFemodel()
        SaveChecked(fp)
        Trace("FEM saved: " & nodes.Count.ToString() & " GRID / " & total.ToString() & " CQUAD4")
        If paired Then
            fp.Close(BasePart.CloseWholeTree.False,BasePart.CloseModified.CloseModified,Nothing)
            VerifySaved(femFile,cadFile,nodes.Count,total,shellRows)
        End If
    End Sub
    Public Sub Main()
        root=Environment.GetEnvironmentVariable("LONG_DIR")
        If String.IsNullOrEmpty(root) Then Throw New Exception("Use Longeron.exe to run this journal.")
        sess=Session.GetSession()
        uf=UFSession.GetUFSession()
        Dim action As String=Environment.GetEnvironmentVariable("LONG_MODE")
        Dim mark As Session.UndoMarkId=sess.SetUndoMark(Session.MarkVisibility.Invisible,"Longeron")
        Try
            Trace("Running " & action & " | " & sess.GetEnvironmentVariableValue("UGII_VERSION"))
            Select Case action
                Case "extract"
                    Extract()
                Case "steps"
                    WithReferences(Nothing,Nothing,AddressOf ImportSteps)
                Case "fem"
                    WithReferences(Nothing,Nothing,Sub() Fem(False))
                Case "scan"
                    ScanAssembly()
                Case "rectify"
                    WithReferences(Nothing,Nothing,AddressOf Rectify)
                Case "split"
                    WithReferences(Nothing,Nothing,AddressOf SplitBodies)
                Case "publish"
                    WithReferences(Nothing,Nothing,AddressOf Publish)
                Case "pair"
                    WithReferences(Environment.GetEnvironmentVariable("LONG_COMPONENT_DIR"),Environment.GetEnvironmentVariable("LONG_SOURCE_PRT"),Sub() Fem(True))
                Case Else
                    Throw New Exception("Invalid operation.")
            End Select
            File.WriteAllText(Local(action & ".ok"),"OK")
        Catch ex As Exception
            Trace(ex.ToString())
            Try
                sess.UndoToMark(mark,"Longeron")
            Catch undoEx As Exception
                Trace(undoEx.Message)
            End Try
            Throw
        End Try
    End Sub
End Module
