Option Strict On
Option Infer On
Imports System
Imports System.IO
Imports System.Collections.Generic

Module Outline
    Private Const N As Integer = 512
    Private Function LowerBound(v As Double(), x As Double) As Integer
        Dim a=0,b=v.Length
        While a<b
            Dim m=(a+b)\2
            If v(m)<x Then
                a=m+1
            Else
                b=m
            End If
        End While
        Return a
    End Function

    Private Function Snap(v As Double(), x As Double, pitch As Double) As Double
        Dim j=LowerBound(v,x)
        If j=v.Length OrElse (j>0 AndAlso x-v(j-1)<=v(j)-x) Then j-=1
        Return If(Math.Abs(v(j)-x)<=pitch*0.55,v(j),x)
    End Function

    Private Sub TraceBars(w As BinaryWriter, edge As Double(), side As Integer, face As Double, origin As Double, pitch As Double, knots As Double(), tol As Double)
        Dim values(N-1) As Double
        For i=0 To N-1
            values(i)=Math.Max(face,side*edge(i))
        Next
        Dim sorted=DirectCast(values.Clone(),Double())
        Array.Sort(sorted)
        Dim root=sorted(N\100)
        Dim bars As New List(Of Integer())
        Dim first=0
        While first<N
            If values(first)<=root+tol Then
                first+=1
                Continue While
            End If
            Dim last=first,peak=root
            While last<N AndAlso values(last)>root+tol
                peak=Math.Max(peak,values(last))
                last+=1
            End While
            Dim cutoff=root+Math.Max(tol,0.37*(peak-root))
            For j=first To last-1
                If values(j)<=cutoff Then Continue For
                If bars.Count>0 AndAlso j-bars(bars.Count-1)(1)<=1 Then
                    bars(bars.Count-1)(1)=j+1
                Else
                    bars.Add({j,j+1})
                End If
            Next
            first=last
        End While
        Dim spans As New List(Of Double())
        Dim widths As New List(Of Double)
        For Each pair In bars
            If pair(1)-pair(0)<4 Then Continue For
            Dim lo=Snap(knots,origin+pair(0)*pitch,pitch),hi=Snap(knots,origin+pair(1)*pitch,pitch)
            If hi-lo<=tol Then Continue For
            Dim tip=values(pair(0))
            For j=pair(0)+1 To pair(1)-1
                tip=Math.Max(tip,values(j))
            Next
            spans.Add({lo,hi,tip})
            widths.Add(hi-lo)
        Next
        widths.Sort()
        Dim minimum=If(widths.Count>0,0.16*widths(widths.Count\2),0.0)
        spans.RemoveAll(Function(bar) bar(1)-bar(0)<minimum)
        w.Write(root) : w.Write(spans.Count)
        For Each bar In spans
            For Each x In bar
                w.Write(x)
            Next
        Next
    End Sub

    Public Sub Project(r As BinaryReader,w As BinaryWriter)
        Dim count=r.ReadInt32(),tol=r.ReadDouble()
        If count<=0 OrElse count>10000000 Then Throw New InvalidDataException("Triangle count")
        Dim basis(2,2),lower(2),upper(2),wall(1,1) As Double
        For a=0 To 2
            For k=0 To 2
                basis(a,k)=r.ReadDouble()
            Next
            lower(a)=r.ReadDouble() : upper(a)=r.ReadDouble()
            If a<2 Then
                wall(a,0)=r.ReadDouble() : wall(a,1)=r.ReadDouble()
            End If
        Next
        Dim pitch(1) As Double
        Dim grid(1)(),left(1)(),right(1)() As Double
        Dim knots(1) As HashSet(Of Double)
        For b=0 To 1
            grid(b)=New Double(N-1){} : left(b)=New Double(N-1){} : right(b)=New Double(N-1){}
            knots(b)=New HashSet(Of Double)
            pitch(b)=(upper(b)-lower(b))/N
            For i=0 To N-1
                grid(b)(i)=lower(b)+(i+0.5)*pitch(b)
                left(b)(i)=upper(1-b)
                right(b)(i)=lower(1-b)
            Next
        Next
        Dim p(2,1) As Double
        For tri=1 To count
            For i=0 To 2
                Dim x=CDbl(r.ReadSingle()),y=CDbl(r.ReadSingle()),z=CDbl(r.ReadSingle())
                For b=0 To 1
                    p(i,b)=x*basis(b,0)+y*basis(b,1)+z*basis(b,2)
                    knots(b).Add(p(i,b))
                Next
            Next
            For b=0 To 1
                Dim a=1-b
                For i=0 To 2
                    Dim l=i,h=(i+1) Mod 3
                    If p(l,b)>p(h,b) Then
                        l=h : h=i
                    End If
                    Dim j=LowerBound(grid(b),p(l,b)),last=LowerBound(grid(b),p(h,b))
                    If j=last Then Continue For
                    Dim slope=(p(h,a)-p(l,a))/(p(h,b)-p(l,b))
                    For k=j To last-1
                        Dim pos=p(l,a)+(grid(b)(k)-p(l,b))*slope
                        left(b)(k)=Math.Min(left(b)(k),pos)
                        right(b)(k)=Math.Max(right(b)(k),pos)
                    Next
                Next
            Next
        Next
        If r.BaseStream.Position<>r.BaseStream.Length Then Throw New InvalidDataException("Projection buffer")
        For b=0 To 1
            Dim coords(knots(b).Count-1) As Double
            knots(b).CopyTo(coords) : Array.Sort(coords)
            TraceBars(w,left(b),-1,-wall(1-b,0),lower(b),pitch(b),coords,tol)
            TraceBars(w,right(b),1,wall(1-b,1),lower(b),pitch(b),coords,tol)
        Next
    End Sub
End Module
