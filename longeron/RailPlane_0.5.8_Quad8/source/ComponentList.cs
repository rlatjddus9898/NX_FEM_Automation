using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Longeron {
// A preview is optional. Only resolved paths from the NX assembly inventory can be checked.
sealed class ComponentChoice {
 public readonly string Source,Name,Issue;
 public readonly ComparePart Preview;
 internal RailPart Entry;
 public bool Chosen;
 public bool Available{get{return Issue.Length==0;}}
 readonly long length,modified;
 public ComponentChoice(string path,string issue,ComparePart preview){
  Source=path??"";Name=Source.Split('\\','/').Last();Preview=preview;
  Issue=issue??"";
  if(Issue.Length>0)return;
  try{
   var file=new FileInfo(Source);
   if(!file.Exists||file.Length==0){Issue="파일 없음";return;}
   length=file.Length;modified=file.LastWriteTimeUtc.Ticks;
  }catch(IOException){Issue="읽기 실패";}catch(UnauthorizedAccessException){Issue="접근 불가";}
 }
 public void CheckVersion(){
  var file=new FileInfo(Source);
  G.Require(Available&&file.Exists&&file.Length==length&&file.LastWriteTimeUtc.Ticks==modified,
   Name+" 파일이 변경되었거나 없습니다. 목록을 다시 읽으세요.");
 }
 public static List<ComponentChoice> FromReport(string input,bool assembly,IEnumerable<RailPart> parts,IEnumerable<ComparePart> assets){
  var previews=new Dictionary<string,ComparePart>(StringComparer.OrdinalIgnoreCase);
  foreach(var item in assets)if(item.Preview&&item.Before!=null&&Path.IsPathRooted(item.Source))
   previews[Path.GetFullPath(item.Source)]=item;
  var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  var rows=new List<ComponentChoice>();
  foreach(var p in parts){
   if((assembly&&p.Parent==0)||p.OriginalStatus=="중복"||p.OriginalStatus=="순환 참조")continue;
   if(p.OriginalStatus=="참조 미해결"){
    // Keep all NX references for the original-order view. A missing link
    // must never consume a valid file's identity or inherit its preview.
    string reference=new[]{p.ReferencePath,p.Master,p.DisplayName,p.InstanceName,"이름 없음"}
     .First(t=>!string.IsNullOrWhiteSpace(t)).Trim();
    rows.Add(new ComponentChoice(reference,p.OriginalStatus,null){Entry=p});
    continue;
   }
   string path=p.Master??"";
   if(path.Length==0)path=string.IsNullOrWhiteSpace(p.Name)?"이름 없음":p.Name.Trim();
   bool resolved=false;
   try{
    if(Path.IsPathRooted(path)){
     path=Path.GetFullPath(path);resolved=true;
     if((assembly&&ComparePart.Matches(path,input))||!seen.Add(path))continue;
    }
   }catch(ArgumentException){}catch(NotSupportedException){}catch(IOException){}
   string issue=p.OriginalStatus=="미리보기"?"":p.OriginalStatus=="하위 부품만 처리"?"하위 조립품":p.OriginalStatus;
   if(!resolved)issue="참조 미해결";
   if(path.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase))issue="이상화 완료";
   ComparePart item;previews.TryGetValue(path,out item);
   var row=new ComponentChoice(path,issue??"확인 필요",item){Entry=p};
   row.Chosen=!assembly&&row.Available;
   rows.Add(row);
  }
  return rows;
 }
 public static string[] Selected(IEnumerable<ComponentChoice> choices){
  var selected=choices.Where(c=>c.Available&&c.Chosen).ToArray();
  G.Require(selected.Length>0,"왼쪽에서 이상화할 부품을 체크하세요.");
  foreach(var item in selected)item.CheckVersion();
  return selected.Select(item=>item.Source).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
 }
}
}
