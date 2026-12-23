using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;
class CheckResource {
    static int Main(string[] args) {
        var p=Path.GetFullPath(args[0]);
        var a=Assembly.LoadFile(p);
        using(var s=a.GetManifestResourceStream("NX_Module.py")) {
            using(var f=File.Create(args[1])) s.CopyTo(f);
        }
        var v=FileVersionInfo.GetVersionInfo(p);
        Console.WriteLine(v.FileVersion+" / "+v.FileMajorPart+"."+v.FileMinorPart+"."+v.FileBuildPart+"."+v.FilePrivatePart);
        return 0;
    }
}
