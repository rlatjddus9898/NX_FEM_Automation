Option Strict On
Option Infer On
Imports System
Imports System.IO
Imports System.Collections.Generic

' Coordinates are in the oriented component frame, in mm.
Module Kernel
    Const Eps As Double = 0.0001
    Const Limit As Integer = 500000
    Private Class Block
        Public Lo, Hi As Double()
        Public Region As Integer
        Public Sub New(p As Double(), q As Double(), zone As Integer)
            Lo=p : Hi=q : Region=zone
        End Sub
    End Class
    Private Class Surface
        Inherits Block
        Public Axis, Sign As Integer
        Public Thickness As Double
        Public Sub New(b As Block, k As Integer, direction As Integer, gauge As Double)
            MyBase.New(DirectCast(b.Lo.Clone(),Double()),DirectCast(b.Hi.Clone(),Double()),b.Region)
            Axis=k : Sign=direction : Thickness=gauge
            If direction<0 Then
                Hi(k)=Lo(k)
            Else
                Lo(k)=Hi(k)
            End If
        End Sub
    End Class
    Private Function ReadVal(r As BinaryReader) As Double
        Dim x=r.ReadDouble()
        If Double.IsNaN(x) OrElse Double.IsInfinity(x) Then Throw New InvalidDataException("Invalid coordinate")
        Return x
    End Function
    Private Function Vector(r As BinaryReader) As Double()
        Return {ReadVal(r),ReadVal(r),ReadVal(r)}
    End Function
    Private Sub WriteVec(w As BinaryWriter,p As Double())
        For Each x In p
            w.Write(x)
        Next
    End Sub
    Private Function Merge(v As List(Of Double)) As Double()
        v.Sort()
        Dim output As New List(Of Double)
        For Each x In v
            If output.Count=0 OrElse x-output(output.Count-1)>Eps Then output.Add(x)
        Next
        If output.Count<2 Then Throw New InvalidDataException("Empty dimension")
        Return output.ToArray()
    End Function
    Private Function Axes(Of T As Block)(boxes As List(Of T)) As Double()()
        Dim result(2)() As Double
        For k=0 To 2
            Dim v As New List(Of Double)
            For Each b In boxes
                v.Add(b.Lo(k)) : v.Add(b.Hi(k))
            Next
            result(k)=Merge(v)
        Next
        Return result
    End Function
    Private Sub Split(w As BinaryWriter,boxes As List(Of Block))
        Dim levels=Axes(boxes)
        For Each b In boxes
            Dim cuts(2)() As Double
            For k=0 To 2
                Dim v As New List(Of Double) From {b.Lo(k),b.Hi(k)}
                If b.Region=0 Then
                    For Each x In levels(k)
                        If b.Lo(k)+Eps<x AndAlso x<b.Hi(k)-Eps Then v.Add(x)
                    Next
                End If
                cuts(k)=Merge(v)
            Next
            Dim count=CLng(cuts(0).Length-1)*(cuts(1).Length-1)*(cuts(2).Length-1)
            If count>350000 Then Throw New InvalidDataException("Split limit")
            w.Write(CInt(count))
            For i=0 To cuts(0).Length-2
                For j=0 To cuts(1).Length-2
                    For k=0 To cuts(2).Length-2
                        WriteVec(w,{cuts(0)(i),cuts(1)(j),cuts(2)(k)})
                        WriteVec(w,{cuts(0)(i+1),cuts(1)(j+1),cuts(2)(k+1)})
                    Next
                Next
            Next
        Next
    End Sub
    Private Function Skin(boxes As List(Of Block),t As Double,f As Double) As List(Of Surface)
        Dim faces As New List(Of Surface)
        For k=0 To 2
            For Each direction In New Integer(){-1,1}
                faces.Add(New Surface(boxes(0),k,direction,t))
            Next
        Next
        For i=1 To boxes.Count-1
            Dim b=boxes(i)
            faces.Add(New Surface(b,2,-1,If(f=0,b.Hi(2)-b.Lo(2),f)))
        Next
        Return faces
    End Function
    Private Function Closest(v As Double(),x As Double) As Integer
        Dim best=0
        For i=1 To v.Length-1
            If Math.Abs(v(i)-x)<Math.Abs(v(best)-x) Then best=i
        Next
        Return best
    End Function
    Private Class Tile
        Public Face As Surface
        Public Cell As Integer()
    End Class
    Private Class Mesh
        Private levels, widths As Double()()
        Private steps As Integer()()
        Private basis As Double()()
        Private tiles As New List(Of Tile)
        Private nodes As New Dictionary(Of Tuple(Of Long,Long,Long),Integer)
        Private points As New List(Of Double())
        Private quads As New List(Of Integer())
        Private regions As New List(Of Integer)
        Private gauges As New List(Of Double)
        Public Sub New(faces As List(Of Surface),frame As Double()(),target As Double)
            basis=frame
            levels=Axes(faces)
            ReDim widths(2),steps(2)
            For k=0 To 2
                Dim n=levels(k).Length-1
                widths(k)=New Double(n-1){}
                steps(k)=New Integer(n-1){}
                For i=0 To n-1
                    Dim dx=levels(k)(i+1)-levels(k)(i)
                    widths(k)(i)=dx
                    steps(k)(i)=Math.Max(1,CInt(Math.Ceiling(dx/target-1.0E-9)))
                Next
            Next
            Dim used As New HashSet(Of Tuple(Of Integer,Integer,Integer,Integer))
            Dim pairs As New SortedSet(Of Tuple(Of Integer,Integer,Integer,Integer))
            For Each face In faces
                Dim a=face.Axis,u=(a+1) Mod 3,v=(a+2) Mod 3
                Dim low(2), high(2) As Integer
                For k=0 To 2
                    low(k)=Closest(levels(k),face.Lo(k))
                    high(k)=If(k=a,low(k),Closest(levels(k),face.Hi(k))-1)
                    If high(k)<low(k) Then Throw New InvalidDataException("Zero area")
                Next
                For i=low(0) To high(0)
                    For j=low(1) To high(1)
                        For k=low(2) To high(2)
                            Dim c As Integer()={i,j,k}
                            If Not used.Add(Tuple.Create(a,i,j,k)) Then Throw New InvalidDataException("Duplicate surface")
                            tiles.Add(New Tile With {.Face=face,.Cell=c})
                            If tiles.Count>Limit Then Throw New InvalidDataException("QUAD4 limit")
                            pairs.Add(Tuple.Create(u,c(u),v,c(v)))
                        Next
                    Next
                Next
            Next
            ' Every shared edge uses one interval count, including T junctions.
            For iteration=1 To 16
                Dim changed=False
                For Each p In pairs
                    Dim u=p.Item1,i=p.Item2,v=p.Item3,j=p.Item4
                    Dim thin=Math.Min(widths(u)(i)/steps(u)(i),widths(v)(j)/steps(v)(j))
                    For Each k In New Integer(){u,v}
                        Dim index=If(k=u,i,j)
                        Dim n=CInt(Math.Ceiling(widths(k)(index)/(5*thin)-1.0E-8))
                        If n>steps(k)(index) Then
                            steps(k)(index)=n
                            changed=True
                        End If
                    Next
                Next
                If Not changed Then Exit For
            Next
        End Sub
        Private Function Node(c As Integer(),u As Integer,v As Integer,i As Integer,j As Integer) As Integer
            Dim key(2) As Long
            Dim pos(2) As Double
            For k=0 To 2
                Dim ix=c(k),offset=If(k=u,i,If(k=v,j,0))
                If offset>0 AndAlso offset=steps(k)(ix) Then
                    ix+=1 : offset=0
                End If
                key(k)=(CLng(ix) << 32) Or CLng(offset)
                pos(k)=levels(k)(ix)+If(offset=0,0.0,widths(k)(ix)*offset/steps(k)(ix))
            Next
            Dim id As Integer,addr=Tuple.Create(key(0),key(1),key(2))
            If nodes.TryGetValue(addr,id) Then Return id
            id=points.Count
            nodes.Add(addr,id)
            Dim world(2) As Double
            For k=0 To 2
                world(k)=basis(0)(k)*pos(0)+basis(1)(k)*pos(1)+basis(2)(k)*pos(2)
            Next
            points.Add(world)
            Return id
        End Function
        Public Function Estimate() As Integer
            Dim count As Long=0
            For Each t In tiles
                Dim u=(t.Face.Axis+1) Mod 3,v=(t.Face.Axis+2) Mod 3
                count+=CLng(steps(u)(t.Cell(u)))*steps(v)(t.Cell(v))
                If count>Limit Then Throw New InvalidDataException("QUAD4 > 500000")
            Next
            Return CInt(count)
        End Function
        Public Sub Generate(w As BinaryWriter)
            Dim area=0.0,aspect=1.0,jac=Double.PositiveInfinity
            For Each t In tiles
                Dim c=t.Cell,u=(t.Face.Axis+1) Mod 3,v=(t.Face.Axis+2) Mod 3
                Dim nu=steps(u)(c(u)),nv=steps(v)(c(v))
                If CLng(nu)*nv+quads.Count>Limit Then Throw New InvalidDataException("QUAD4 > 500000")
                Dim dx=widths(u)(c(u))/nu,dy=widths(v)(c(v))/nv
                area+=widths(u)(c(u))*widths(v)(c(v))
                aspect=Math.Max(aspect,Math.Max(dx/dy,dy/dx))
                jac=Math.Min(jac,dx*dy/4)
                Dim row(nu) As Integer
                For i=0 To nu
                    row(i)=Node(c,u,v,i,0)
                Next
                For j=0 To nv-1
                    Dim upper(nu) As Integer
                    For i=0 To nu
                        upper(i)=Node(c,u,v,i,j+1)
                    Next
                    For i=0 To nu-1
                        Dim q As Integer()={row(i),row(i+1),upper(i+1),upper(i)}
                        If t.Face.Sign<0 Then Array.Reverse(q)
                        quads.Add(q) : regions.Add(t.Face.Region) : gauges.Add(t.Face.Thickness)
                    Next
                    row=upper
                Next
            Next
            If aspect>5.00001 OrElse jac<=0 OrElse quads.Count=0 Then Throw New InvalidDataException("QUAD4 aspect")
            w.Write(area) : w.Write(aspect) : w.Write(jac)
            w.Write(points.Count) : w.Write(quads.Count)
            For Each pt In points
                WriteVec(w,pt)
            Next
            For i=0 To quads.Count-1
                For Each index In quads(i)
                    w.Write(index)
                Next
                w.Write(regions(i)) : w.Write(gauges(i))
            Next
        End Sub
    End Class
    Public Sub Process(r As BinaryReader,w As BinaryWriter)
        If r.ReadInt32()<>500 Then Throw New InvalidDataException("Plan version")
        Dim mode=r.ReadInt32()
        If mode=4 Then
            w.Write(500)
            Outline.Project(r,w)
            Return
        End If
        Dim n=r.ReadInt32()
        If n<1 OrElse n>350000 Then Throw New InvalidDataException("Blocks")
        Dim target=ReadVal(r),t=ReadVal(r),f=ReadVal(r)
        Dim frame As Double()()={Vector(r),Vector(r),Vector(r)}
        Dim boxes As New List(Of Block)
        For i=0 To n-1
            Dim b As New Block(Vector(r),Vector(r),If(i=0,0,1))
            For k=0 To 2
                If b.Hi(k)-b.Lo(k)<=Eps Then Throw New InvalidDataException("Block dimension")
            Next
            boxes.Add(b)
        Next
        If r.BaseStream.Position<>r.BaseStream.Length Then Throw New InvalidDataException("Input length")
        w.Write(500)
        If mode=1 Then
            Split(w,boxes)
        ElseIf mode=2 Then
            For Each s In Skin(boxes,t,f)
                w.Write(s.Axis) : w.Write(s.Sign)
                WriteVec(w,s.Lo) : WriteVec(w,s.Hi)
                w.Write(s.Thickness) : w.Write(s.Region)
            Next
        ElseIf (mode=3 OrElse mode=5) AndAlso target>0 Then
            Dim m As New Mesh(Skin(boxes,t,f),frame,target)
            If mode=5 Then
                Dim count=m.Estimate()
                w.Write(count)
                If count>120000 Then Return
            End If
            m.Generate(w)
        Else
            Throw New InvalidDataException("Plan mode")
        End If
    End Sub
End Module
