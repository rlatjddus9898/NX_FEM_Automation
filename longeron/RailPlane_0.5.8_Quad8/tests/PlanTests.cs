class TestPlan {
 static List<RF> Rows(string path){
  var rows=new List<RF>();
  foreach(string row in File.ReadAllLines(path)){
   string[] cells=row.Split(' ');double[] vals=new double[cells.Length];
   for(int j=0;j<vals.Length;j++)vals[j]=Double.Parse(cells[j],CultureInfo.InvariantCulture);
   RV n=new RV(vals[0],vals[1],vals[2]);var f=new RF{N=n,Area=vals[3]};
   for(int i=4;i<vals.Length;i+=3)f.P.Add(new RV(vals[i],vals[i+1],vals[i+2]));
   f.D=n.Dot(f.P[0]);rows.Add(f);
  }
  return rows;
 }
 public static void Main(string[] args){
  var f=Rows(args[0]);var plan=RailPlan.Analyze(f);
  Console.WriteLine(plan.Targets(args.Length>1?Rows(args[1]):f,1,1));
 }
}
