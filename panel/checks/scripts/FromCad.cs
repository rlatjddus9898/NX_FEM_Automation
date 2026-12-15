using System;using System.IO;using System.Linq;using System.Collections.Generic;using PanelCore;
class Check {
 static void Main(string[] args){
 for(int i=1;i<=10;i++){
 var name="TC"+i.ToString("00");if(!File.Exists("CadTests/"+name+".planes"))continue;
 var a=File.ReadAllLines("CadTests/"+name+".planes").Select(t=>t.Split(' ')).Select(t=>new Patch{p=P.Parse(t[1]),n=P.Parse(t[0]),vertices=t.Skip(3).Select(P.Parse).ToList(),area=double.Parse(t[2])}).ToList();
 var f=Axis.Detect(a);var d=Design.Read("CadTests/"+name+".boundary");var s=Settings.Load(args[0]+"/"+name+"/settings.txt");Console.Write(name+" H="+f.h+" S="+d.zones.Count+" ");
 if(Math.Abs(f.h-(i==9?28:30))>.00001||Math.Abs(f.z.Dot(d.f.z))<.9999)throw new Exception("방향");
 var n=Net.Build(d,s,Console.WriteLine);Console.WriteLine("area "+n.area+" jac "+n.minJac+" AR "+n.maxHex);
 }
 }
}
