using System;
using System.IO;
class TestFields {
 public static int Main(string[] args){
  string d=Environment.GetEnvironmentVariable("RP_FEM_WORK"),r=Environment.GetEnvironmentVariable("RP_RESULT"),ini=Path.Combine(d,"job.ini");
  RailCoat.Main(args);
  if(Environment.GetEnvironmentVariable("MODE")=="noOptics")return File.ReadAllText(r).Contains("광학값 누락")?0:1;
  if(!File.ReadAllText(r).StartsWith("OK"))return 1;
  File.WriteAllText(ini,File.ReadAllText(ini).Replace("Phase=Apply","Phase=Check"));
  RailCoat.Main(args);
  if(!File.ReadAllText(r).StartsWith("OK"))return 2;
  string read=File.ReadAllText(Path.Combine(d,"material-readback.tsv"));
  if(!read.Contains("FLANGE")||!read.Contains("RIB")||!read.Contains("AL6061\t3\t")||!read.Contains("AL6061\t4\t"))return 3;
  return 0;
 }
}
