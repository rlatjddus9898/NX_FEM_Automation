class ToolTest{
 public static void Main(string[] args){
  var raw=new List<RF>();
  foreach(string row in File.ReadAllLines(args[0])){
   string[] c=row.Split(' ');double[] v=new double[c.Length];
   for(int j=0;j<c.Length;j++)v[j]=Double.Parse(c[j],CultureInfo.InvariantCulture);
   var f=new RF{N=new RV(v[0],v[1],v[2]),Area=v[3]};
   for(int i=4;i<v.Length;i+=3)f.P.Add(new RV(v[i],v[i+1],v[i+2]));
   f.D=f.N.Dot(f.P[0]);raw.Add(f);
  }
  if(args.Length==1){foreach(var f in RailPlan.Tools(raw))Console.WriteLine(f.N+" "+RailPlan.F(f.D));}
  else{var plan=RailPlan.Analyze(raw);Console.WriteLine(plan.Targets(raw,1,1));}
 }
}
