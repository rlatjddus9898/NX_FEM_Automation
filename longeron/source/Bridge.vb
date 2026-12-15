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
    Private Sub Extract()
        Dim sourceFile As String = Environment.GetEnvironmentVariable("LONG_SOURCE_PRT")
        If String.IsNullOrEmpty(sourceFile) Then sourceFile = Local("input_copy.prt")
        WithReferences(Nothing,sourceFile,Sub() ReadBoundary(sourceFile,False))
    End Sub
    Private Sub ReadBoundary(ByVal sourceFile As String, ByVal scanning As Boolean)
        Dim status As PartLoadStatus = Nothing
        Trace("Extract from " & sourceFile)
        Dim src As Part = sess.Parts.OpenDisplay(sourceFile,status)
        If status IsNot Nothing Then status.Dispose()
        If Not String.Equals(Path.GetFullPath(src.FullPath),Path.GetFullPath(sourceFile),StringComparison.OrdinalIgnoreCase) Then Throw New Exception("Wrong source part loaded.")
        LoadFully(src)
        If src.PartUnits <> BasePart.Units.Millimeters Then Throw New Exception("Only millimetre parts are supported.")
        Dim chosen As New List(Of Body)
        Using w As New StreamWriter(Local("source.poly"),False,Encoding.UTF8)
            For Each b As Body In src.Bodies
                If Not b.IsSolidBody OrElse b.IsOccurrence Then Continue For
                If b.OwningPart IsNot Nothing AndAlso b.OwningPart.Tag <> src.Tag Then Continue For
                CheckBody(b)
                chosen.Add(b)
                w.WriteLine("B|B" & chosen.Count.ToString())
                For Each f As Face In b.GetFaces()
                    If f.SolidFaceType <> Face.FaceType.Planar Then Throw New Exception("Non-planar face " & f.Tag.ToString() & ". Run cleanup first.")
                    Dim title As String = f.Name.Replace("|","_").Replace(ChrW(10)," "c).Replace(ChrW(13)," "c)
                    w.WriteLine("F|" & title)
                    For Each e As Edge In f.GetEdges()
                        If e.SolidEdgeType <> Edge.EdgeType.Linear Then Throw New Exception("Nonlinear edge " & e.Tag.ToString())
                        Dim a As Point3d, z As Point3d
                        e.GetVertices(a,z)
                        w.WriteLine("E|" & PointText(a) & "|" & PointText(z))
                    Next
                Next
            Next
        End Using
        If chosen.Count=0 Then Throw New Exception("No solid bodies in work part.")
        Trace("Planar solid extraction: " & chosen.Count.ToString())
        If scanning OrElse Environment.GetEnvironmentVariable("LONG_PROMOTE") <> "1" Then Return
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
    ' Only run in the dedicated batch process. The 3.7 originals are never saved.
    Private Sub ScanAssembly()
        Dim home As String=root
        For Each line As String In File.ReadAllLines(Local("scan.txt"))
            If File.Exists(Path.Combine(home,"job.json.stop")) Then Exit For
            Dim fields() As String=line.Split("|"c)
            Dim partPath As String=fields(1)
            root=Path.Combine(home,"work",Integer.Parse(fields(0),ci).ToString("D5",ci))
            Try
                WithReferences(fields(2),partPath,Sub() ReadBoundary(partPath,True))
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
                root=home
            End Try
        Next
    End Sub
    Private Function CoordKey(ByVal p As Point3d) As String
        Return Math.Round(p.X*10000.0).ToString("0",ci) & "_" & Math.Round(p.Y*10000.0).ToString("0",ci) & "_" & Math.Round(p.Z*10000.0).ToString("0",ci)
    End Function
    Private Function FaceKey(ByVal nodes As List(Of String)) As String
        nodes.Sort(StringComparer.Ordinal)
        Return String.Join(";",nodes.ToArray())
    End Function
    Private Function SourceNames() As Dictionary(Of String,String)
        Dim names As New Dictionary(Of String,String)
        Dim nodes As New List(Of String)
        Dim title As String=""
        For Each line As String In File.ReadAllLines(Local("source.poly"))
            Dim a() As String=line.Split("|"c)
            If a(0)="E" Then
                Dim v() As String=a(1).Split(" "c)
                nodes.Add(CoordKey(New Point3d(Double.Parse(v(0),ci),Double.Parse(v(1),ci),Double.Parse(v(2),ci))))
            Else
                If title.Length>0 AndAlso nodes.Count>0 Then names(FaceKey(nodes))=title
                nodes.Clear()
                title=If(a(0)="F",a(1),"")
            End If
        Next
        If title.Length>0 AndAlso nodes.Count>0 Then names(FaceKey(nodes))=title
        Return names
    End Function
    Private Sub RestoreNames(ByVal b As Body, ByVal names As Dictionary(Of String,String))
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
                Try
                    f.SetName(names(keyName))
                Catch ex As NXException
                    Trace("Face name: " & ex.Message)
                End Try
            End If
        Next
    End Sub
    Private Sub ImportSteps()
        Dim titles As Dictionary(Of String,String)=SourceNames()
        For Each row As String In File.ReadAllLines(Local("steps.txt"))
            Dim cols() As String=row.Split("|"c)
            Dim n As String=cols(0)
            Dim sheet As Boolean=cols(1)="sheet"
            Dim work As Part=sess.Parts.NewDisplay(Local(n & ".prt"),Part.Units.Millimeters)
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
            If part Is Nothing OrElse Not SameFile(part.FullPath,cadFile) Then Throw New Exception("FEM is not associated with the requested 3.7 PRT. " & fp.FullPathForAssociatedCadPart)
        End If
    End Sub
    Private Sub VerifySaved(ByVal femFile As String,ByVal cadFile As String,ByVal nodes As Integer,ByVal quads As Integer)
        Dim st As PartLoadStatus=Nothing
        Dim fp As FemPart=DirectCast(sess.Parts.OpenBaseDisplay(femFile,st),FemPart)
        If st IsNot Nothing Then st.Dispose()
        LoadFully(fp)
        If Not SameFile(fp.FullPath,femFile) Then Throw New Exception("Failed to reopen the saved FEM.")
        ConfirmCad(fp,cadFile)
        Dim fe As IFEModel=DirectCast(fp.BaseFEModel,IFEModel)
        Using nodeMap As FENodeLabelMap=fe.FenodeLabelMap
            Using elementMap As FEElementLabelMap=fe.FeelementLabelMap
                If nodeMap.NumNodes<>nodes OrElse elementMap.NumElements<>quads OrElse quads=0 Then Throw New Exception("Reopened FEM count mismatch")
                For Each line As String In File.ReadLines(Local("nx_mesh.txt"))
                    Dim cols() As String=line.Split("|"c)
                    If cols(0)="N" Then
                        Dim nodeAt As Point3d=nodeMap.GetNode(Integer.Parse(cols(1),ci)).Coordinates
                        If Math.Abs(nodeAt.X-Double.Parse(cols(2),ci))>0.0001 OrElse Math.Abs(nodeAt.Y-Double.Parse(cols(3),ci))>0.0001 OrElse Math.Abs(nodeAt.Z-Double.Parse(cols(4),ci))>0.0001 Then Throw New Exception("Reopened node position mismatch " & cols(1))
                    ElseIf cols(0)="Q" Then
                        Dim element As FEElement=elementMap.GetElement(Integer.Parse(cols(1),ci))
                        Dim actual() As FENode=element.GetNodes()
                        If actual.Length<>4 Then Throw New Exception("Non-QUAD connectivity")
                        For j As Integer=0 To 3
                            If actual(j) Is Nothing OrElse actual(j).Label<>Integer.Parse(cols(j+5),ci) Then Throw New Exception("Reopened element connectivity mismatch " & cols(1))
                        Next
                    End If
                Next
            End Using
        End Using
        Trace("Verified linked FEM " & femFile)
        File.WriteAllText(Local("verified.txt"),nodes.ToString(ci) & "|" & quads.ToString(ci) & "|" & cadFile,Encoding.UTF8)
    End Sub
    Private Sub Fem(ByVal paired As Boolean)
        Dim cadFile As String=Environment.GetEnvironmentVariable("LONG_SOURCE_PRT")
        Dim femFile As String=Local("06_longeron.fem")
        Dim cad As Part=Nothing
        Dim used As New List(Of Body)
        If paired Then
            If String.IsNullOrEmpty(cadFile) OrElse Not cadFile.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase) Then Throw New Exception("Missing 3.7 CAD reference")
            femFile=Path.ChangeExtension(cadFile,".fem")
            If File.Exists(femFile) Then Throw New Exception("Refusing to overwrite existing FEM.")
            Dim st As PartLoadStatus=Nothing
            cad=sess.Parts.OpenDisplay(cadFile,st)
            If st IsNot Nothing Then st.Dispose()
            LoadFully(cad)
            If Not SameFile(cad.FullPath,cadFile) OrElse cad.PartUnits<>BasePart.Units.Millimeters Then Throw New Exception("Invalid 3.7 CAD reference.")
            For Each body As Body In cad.Bodies
                If body.IsSolidBody AndAlso Not body.IsOccurrence AndAlso (body.OwningPart Is Nothing OrElse body.OwningPart.Tag=cad.Tag) Then
                    CheckBody(body)
                    used.Add(body)
                End If
            Next
            If used.Count=0 Then Throw New Exception("No promoted local solids.")
        End If
        Dim fp As FemPart=DirectCast(sess.Parts.NewBaseDisplay(femFile,BasePart.Units.Millimeters),FemPart)
        Dim solver As String="NX NASTRAN"
        Using options As FemCreationOptions=fp.NewFemCreationOptions()
            options.SetSolverOptions(solver,"Structural",BaseFemPart.AxisymAbstractionType.None)
            options.SetAutoGenIdeal(False)
            options.SetDescription(New String() {"Longeron QUAD shell"})
            If paired Then
                Using sync As FemSynchronizeOptions=fp.NewFemSynchronizeOptions()
                    ' 3.7 has already promoted and cleaned the part. Do not create a second idealization.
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
            VerifySaved(femFile,cadFile,nodes.Count,total)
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
