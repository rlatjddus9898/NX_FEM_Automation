using System;
using System.IO;
namespace Longeron {
static class ResultPaths {
 static readonly string Scratch=Path.Combine(Path.GetTempPath(),"RailPlane","RP058_"+Guid.NewGuid().ToString("N"));
 public static string SessionDir{get{return Scratch;}}
 public static string NewWork(){
  string path=Path.Combine(Scratch,Guid.NewGuid().ToString("N"));
  Directory.CreateDirectory(path);return path;
 }
 public static void Clear(){
  try{if(Directory.Exists(Scratch))Directory.Delete(Scratch,true);}catch(IOException){}catch(UnauthorizedAccessException){}
 }
 public static string Root(string input){
  var path=Path.GetFullPath(input);
  return Path.Combine(Path.GetDirectoryName(path),Path.GetFileNameWithoutExtension(path)+"_i");
 }
 public static string ForRun(string input,int mode){
  if(mode==Settings.Preview)return Scratch;
  if(mode==Settings.FemOnly)return Path.GetDirectoryName(Path.GetFullPath(input));
  return Root(input);
 }
 public static bool IsRail(string file){
  var name=Path.GetFileNameWithoutExtension(file).ToUpperInvariant();
  return !name.EndsWith("_I",StringComparison.Ordinal) &&
     (name.Contains("LONGERON")||name.Contains("RAIL")||name.Contains("론저론")||name.Contains("론져론"));
 }
}
}
