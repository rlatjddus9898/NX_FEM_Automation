Option Strict On
Imports System
Imports System.IO
Imports System.Reflection
Imports System.Windows.Forms
Imports System.Globalization
<Assembly: AssemblyVersion("5.3.5.0")>
<Assembly: AssemblyFileVersion("5.3.5.0")>
<Assembly: AssemblyTitle("NX Module 5.3.5")>
<Assembly: AssemblyProduct("NX Module")>
Module Entry
    Private Function Desktop(resource As String) As Assembly
        Using s As Stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource)
            Using b As New MemoryStream()
                s.CopyTo(b)
                Return Assembly.Load(b.ToArray())
            End Using
        End Using
    End Function

    <STAThread>
    Public Function Main(args As String()) As Integer
        Try
            If args.Length = 3 AndAlso args(0) = "--plan" Then
                Using f As New BinaryReader(File.OpenRead(args(1)))
                    Using w As New BinaryWriter(New FileStream(args(2), FileMode.CreateNew, FileAccess.Write))
                        Kernel.Process(f,w)
                    End Using
                End Using
                Return 0
            End If
            Dim ui As Assembly = Assembly.GetExecutingAssembly()
            Environment.SetEnvironmentVariable("NX_MODULE_ENGINE", ui.Location)
            If ui.GetManifestResourceInfo("NX_Module.py") Is Nothing Then Throw New InvalidDataException("journal")
            Dim form As Type = Desktop("PanelDesk.dll").GetType("PanelDesk", True)
            Dim calculate As Action(Of BinaryReader, BinaryWriter) = AddressOf Kernel.Process
            Return CInt(form.GetMethod("Run").Invoke(Nothing, New Object(){ui,args,calculate}))
        Catch ex As Exception
            Dim detail As String = ex.GetBaseException().ToString()
            If args.Length > 0 AndAlso args(0).StartsWith("--", StringComparison.Ordinal) Then
                Console.Error.WriteLine(detail)
            Else
                MessageBox.Show(detail,"NX Module 5.3.5", MessageBoxButtons.OK, MessageBoxIcon.Error)
            End If
            Return 1
        End Try
    End Function
End Module
