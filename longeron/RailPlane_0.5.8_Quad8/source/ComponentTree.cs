using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
// The catalog always retains NX occurrence order. Packing is a display
// operation. Both views point to the same versioned prototype for CAD.
sealed class ComponentBranch {
 internal string Source,Label,Detail,Key;
 internal string GroupKey,Suffix="";
 internal bool Suppressed;
 internal string[] Members;
 internal ComponentChoice Choice;
 internal ComparePart Preview;
 internal List<ComponentBranch> Children=new List<ComponentBranch>();
 internal bool Repeat,Unavailable;
 internal ComponentBranch(string source,string key,ComponentChoice choice=null){
  Source=source;Key=key;Label=source.Split('\\','/').Last();
  Choice=choice;Preview=choice==null?null:choice.Preview;
  Detail=source;
 }
 internal bool Eligible{get{return Choice!=null&&Choice.Available;}}
 // GroupBy preserves the first occurrence and only sees visible siblings.
 // The original branch, including its exact NX label, is never modified.
 internal IEnumerable<ComponentBranch> VisibleChildren(HashSet<string> hidden,bool pack){
  var visible=Children.Where(c=>!hidden.Contains(c.Key));
  if(!pack)return visible;
  return visible.GroupBy(c=>c.GroupKey??"id|"+c.Key,StringComparer.OrdinalIgnoreCase)
   .Select(g=>g.First().AsGroup(g));
 }
 ComponentBranch AsGroup(IEnumerable<ComponentBranch> entries){
  var items=entries.ToArray();
  if(items.Length<2)return this;
  var row=(ComponentBranch)MemberwiseClone();
  row.Members=items.Select(c=>c.Key).ToArray();
  string count=items.Length.ToString(G.CI);
  row.Label+=" X "+count;
  row.Detail+=Environment.NewLine+"이 조립품에 "+count+"개 배치"+(Eligible?" · 파일당 한 번 처리":"");
  int suppressed=items.Count(c=>c.Suppressed);
  row.Suppressed=suppressed==items.Length;
  if(suppressed>0&&!row.Suppressed)row.Detail+=Environment.NewLine+"억제 "+suppressed+"개";
  return row;
 }
 // Visit the prototype graph once even for repeated subassemblies.
 internal IEnumerable<ComponentBranch> Walk(HashSet<string> hidden){
  var seen=new HashSet<ComponentBranch>();
  var expanded=new HashSet<List<ComponentBranch>>();
  var pending=new Stack<ComponentBranch>();pending.Push(this);
  while(pending.Count>0){
   var next=pending.Pop();
   if(hidden.Contains(next.Key)||!seen.Add(next))continue;
   yield return next;
   if(next.Children.Count==0||!expanded.Add(next.Children))continue;
   for(int i=next.Children.Count-1;i>=0;i--)pending.Push(next.Children[i]);
  }
 }
}
partial class Job {
 // Keep the original FileInfo timestamps on input switches. Recreating
 // ComponentChoice here would accidentally accept an externally edited PRT.
 internal ComponentBranch CatalogTree;
 internal List<ComponentChoice> CatalogChoices;
 internal void BuildCatalogTree(string input,List<ComparePart> assets){
  var rows=ComponentChoice.FromReport(input,CatalogAssembly,Parts,assets);
  var byPart=rows.ToDictionary(x=>x.Entry);
  var sourceRoot=Parts.First(p=>p.Parent==0&&ComparePart.Matches(p.Master,input));
  var ordered=Parts.OrderBy(p=>p.Id).ToList();
  var branches=new Dictionary<int,ComponentBranch>();
  foreach(var p in ordered){
   ComponentChoice choice;byPart.TryGetValue(p,out choice);
   string display=(p.DisplayName??"").Trim(),instance=(p.InstanceName??"").Trim();
   string reference=(p.ReferencePath??"").Trim();
   string title=display!=""?display:instance;
   string path=p==sourceRoot?input:choice!=null?choice.Source:!string.IsNullOrWhiteSpace(p.Master)?p.Master:
    reference!=""?reference:title!=""?title:"이름 없음";
   var node=new ComponentBranch(path,p.Id.ToString(G.CI),choice);
   branches.Add(p.Id,node);
   if(title!="")node.Label=title;
   if(instance!=""&&instance!=node.Label)node.Detail+=Environment.NewLine+"인스턴스  "+instance;
   if(p==sourceRoot){
    node.Preview=assets.FirstOrDefault(v=>ComparePart.Matches(v.Source,input));
    continue;
   }
   if(p.OriginalStatus=="중복"){
    ComponentBranch first;
    if(p.First>0&&p.First<p.Id&&branches.TryGetValue(p.First,out first)&&
       ComparePart.Matches(first.Source,path)&&!ComparePart.Matches(path,input)){
     node.Choice=first.Choice;node.Preview=first.Preview;node.Repeat=true;
    }
   }
   // A missing link is never resolved by matching the name of a real file.
   // Keep the whole recorded path if available, otherwise the NX reference
   // name. Anonymous or cyclic references remain individual rows.
   if(p.OriginalStatus=="참조 미해결"){
    string missing=reference!=""?reference:!string.IsNullOrWhiteSpace(p.Master)?p.Master.Trim():title;
    if(missing!="")node.GroupKey="missing|"+missing.Replace('\\','/');
   }else if(node.Choice!=null&&Path.IsPathRooted(node.Choice.Source)){
    node.GroupKey="file|"+node.Choice.Source;
   }
   node.Suppressed=p.Suppressed;
   string issue=node.Choice!=null?node.Choice.Issue:p.OriginalStatus;
   if(!string.IsNullOrWhiteSpace(issue))node.Suffix="  ·  "+issue;
   else if(node.Preview==null)node.Suffix="  ·  표시 없음";
   node.Unavailable=!node.Eligible&&issue!="하위 조립품";
   if(!string.IsNullOrWhiteSpace(p.Info))node.Detail+=Environment.NewLine+p.Info;
  }
  // Disambiguate namesakes without changing the NX display name used above.
  foreach(var names in branches.Values.Where(b=>b.GroupKey!=null).GroupBy(b=>b.Label,StringComparer.OrdinalIgnoreCase)){
   if(!names.Select(b=>b.GroupKey).Distinct(StringComparer.OrdinalIgnoreCase).Skip(1).Any())continue;
   foreach(var b in names){
    string[] path=b.Source.Split('\\','/');
    if(path.Length>1)b.Suffix="  ·  "+path[path.Length-2]+b.Suffix;
   }
  }
  var root=branches[sourceRoot.Id];
  foreach(var p in ordered){
   if(p==sourceRoot)continue;
   ComponentBranch parent;
   if(p.Parent>=p.Id||!branches.TryGetValue(p.Parent,out parent))parent=root;
   parent.Children.Add(branches[p.Id]);
  }
  // The journal normally scans a repeated subassembly once. Copy its link
  // only after insertion, retaining any occurrence-specific children.
  foreach(var p in ordered){
   var node=branches[p.Id];
   if(node.Repeat&&node.Children.Count==0)node.Children=branches[p.First].Children;
  }
  CatalogChoices=rows;CatalogTree=root;
 }
}

// The native Windows control toggles a checkbox before NodeMouseClick.
// Consume modified and checkbox clicks once, leaving expanders and scrolling native.
sealed class ComponentTree:TreeView {
 internal Func<TreeNode,Keys,bool,bool> SelectRow;
 internal Func<Keys,bool> Command;
 protected override void WndProc(ref Message m){
  const int LeftDown=0x201;
  if(m.Msg==LeftDown&&Enabled&&SelectRow!=null){
   var hit=HitTest(new Point(unchecked((int)m.LParam.ToInt64())));
   if(hit.Node!=null&&(hit.Location&(TreeViewHitTestLocations.Label|TreeViewHitTestLocations.Image|
           TreeViewHitTestLocations.RightOfLabel|TreeViewHitTestLocations.StateImage))!=0){
    Focus();
    if(SelectRow(hit.Node,ModifierKeys,(hit.Location&TreeViewHitTestLocations.StateImage)!=0))return;
   }
  }
  base.WndProc(ref m);
 }
 protected override bool ProcessCmdKey(ref Message msg,Keys keys){
  if(Focused&&Enabled&&Command!=null&&Command(keys))return true;
  return base.ProcessCmdKey(ref msg,keys);
 }
}
}
