using System;
using System.IO;
using System.Reflection;
using System.Text;
using System.Linq;
class PanelParity {
 static string Temporary(string dir){
   string doc=File.ReadAllText(Path.Combine(dir,"NX_Assy_37.py")).Replace("\r\n","\n");
   int a=doc.IndexOf("def _idealized_document(");
   return doc.Substring(a,doc.IndexOf("def _verify_master",a)-a);
 }
 static string ExcludeLookup(string journal){
   int a=journal.IndexOf("    // Read only actual displayed");
   if(a<0)a=journal.IndexOf("    static string InstalledSpaceTemplate()");
   int b=journal.IndexOf("    sealed class HexGrid",a);
   return journal.Remove(a,b-a);
 }
 static void Main(string[] args){
   string home=Path.Combine(Path.GetTempPath(),"RPParity_"+Guid.NewGuid().ToString("N"));
   Directory.CreateDirectory(home);
   try{
    var panel=Assembly.LoadFrom(args[0]);
    var rail=Assembly.LoadFrom(args[1]);
    var install=panel.GetType("PanelCore.Flow").GetMethod("InstallJournal");
    var src=rail.GetType("Longeron.Job").GetMethod("PanelSource",BindingFlags.NonPublic|BindingFlags.Static);
    install.Invoke(null,new object[]{home,"assy",false});
    string original=File.ReadAllText((string)install.Invoke(null,new object[]{home,"fem",true}));
    string generated=(string)src.Invoke(null,new object[]{home});
    string expected=original.Replace("SearchSweep(fem,geometry);","// RailPlane creates QUAD4 in the next NX process.").Replace("3D Swept Mesh FEM 저장과 닫기","Mesh Mating FEM 저장과 닫기");
    if(!ExcludeLookup(generated).Equals(ExcludeLookup(expected),StringComparison.Ordinal))throw new Exception("journal mismatch");
    Console.WriteLine("PASS generated journal matches Panel outside template selection, 3D sweep call and status");
    if(!generated.Contains("GetTemplates")||!generated.Contains("nx.ErrorCode==3815003"))throw new Exception("catalog missing");
    Console.WriteLine("PASS journal includes catalog lookup and NX 3815003 handling");
    string sub=Directory.CreateDirectory(Path.Combine(home,"rail")).FullName;
    using(var bytes=rail.GetManifestResourceStream("NX_Assy_37.py"))
    using(var file=File.Create(Path.Combine(sub,"NX_Assy_37.py")))bytes.CopyTo(file);
    if(Temporary(home)!=Temporary(sub))throw new Exception("function mismatch");
    Console.WriteLine("PASS identical temporary FEM function from installed ASSY journal");
   }finally{Directory.Delete(home,true);}
 }
}
