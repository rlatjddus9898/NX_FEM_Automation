using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;

namespace Longeron {
// One entry describes one local part in a ReviewBook. Its number is not a
// PartBatch row number. Match the FEM by the full source path, never basename.
class ComparePart {
 public int Id;
 public string Source,Name,State,Summary,Message;
 public ReviewScene Before,After;
 public bool Same,Preview;
 public RailPart Rail;
 public bool Draft{get{return State=="working";}}
 public override string ToString(){
  string status=Draft?"처리 중":Preview?"입력":Rail!=null?(Rail.Dummy?(Rail.Ready?"더미":"더미 오류"):!Rail.Ready?"바디만 저장":string.IsNullOrWhiteSpace(Rail.Fem)?"이상화":"FEM"):Same?"변경 없음":
                State=="error"?"오류":State=="partial"?"일부 처리":After==null?"입력":"형상 처리";
  return Id.ToString("D3")+"   "+Name+"   ·   "+status;
 }
 public static bool Matches(string path,string other){
  if(string.IsNullOrWhiteSpace(path)||string.IsNullOrWhiteSpace(other))return false;
  try{return Path.IsPathRooted(path)&&Path.IsPathRooted(other)&&
    string.Equals(Path.GetFullPath(path),Path.GetFullPath(other),StringComparison.OrdinalIgnoreCase);}
  catch(ArgumentException){return false;}catch(NotSupportedException){return false;}catch(IOException){return false;}
 }
}

// Read only LF-committed rows. NX can append while the preview is open.
class CompareBook {
 readonly string index;
 long pos;
 bool preview,valid;
 public readonly SortedDictionary<int,ComparePart> Rows=new SortedDictionary<int,ComparePart>();
 public CompareBook(string file){index=file;}
 public ComparePart Read(){
  if(string.IsNullOrEmpty(index)||!File.Exists(index))return null;
  ComparePart last=null;
  using(var stream=new FileStream(index,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)){
   long len=stream.Length;
   G.Require(len<=64L*1024*1024,"비교 목록이 64 MB를 초과합니다.");
   if(pos==len)return null;
   if(len<pos){pos=0;Rows.Clear();valid=false;}
   stream.Position=pos;
   var buf=new byte[65536];var line=new byte[6010];int count=0;
   while(stream.Position<len){
    long start=stream.Position;
    int n=stream.Read(buf,0,(int)Math.Min(buf.Length,len-start));if(n==0)break;
    for(int k=0;k<n;k++){
     if(buf[k]!=10){if(count<line.Length)line[count++]=buf[k];continue;}
     string raw=count<line.Length?Encoding.UTF8.GetString(line,0,count).TrimEnd('\r'):"";
     count=0;
     if(pos==0){
      raw=raw.TrimStart('\ufeff');valid=raw=="NXCM1\t1"||raw=="NXCM1\t0";preview=raw=="NXCM1\t1";
     }else if(valid){
      var item=Decode(raw);
      if(item!=null){
       ComparePart old;
       if(!Rows.TryGetValue(item.Id,out old)||old.Draft){
        if(item.Before!=null||item.After!=null){Rows[item.Id]=item;last=item;}
        else if(old!=null&&!item.Draft){Rows.Remove(item.Id);last=item;}
       }
      }
     }
     pos=start+k+1;
    }
   }
  }
  return last;
 }
 ComparePart Decode(string line){
  string[] f=line.Split('\t');int id,flags;
  if(f.Length!=9||!int.TryParse(f[0],out id)||id<1||id>99999999||!int.TryParse(f[5],out flags)||flags<0)return null;
  var item=new ComparePart{Id=id,Name=f[6],Source=f[8],State=f[1],Preview=preview,Message=f[7]};
  string prefix=Path.Combine(Path.GetDirectoryName(index),id.ToString("D8",G.CI));
  string summary=(preview||item.Draft?"후보    ":"")+"홀 "+f[2]+"개   ·   블렌드 "+f[3]+"그룹   ·   음각 "+f[4]+"개";
  if(!preview&&!item.Draft&&item.Message.StartsWith("단차 후보 "))summary=item.Message;
  var chamfer=System.Text.RegularExpressions.Regex.Match(item.Message,@"모따기 [0-9]+면 제거");
  if(chamfer.Success)summary+="   ·   "+chamfer.Value;
  if((flags&16)!=0)summary+="   ·   표시 경고";
  item.Summary=summary;
  if((flags&1)!=0&&File.Exists(prefix+".a")){
   item.Before=new ReviewScene{Title="입력   ·   "+f[6],MeshFile=prefix+".a",Summary=summary,
    Changes=(flags&8)!=0?prefix+(item.Draft?".d":".c"):null};
  }
  if(!preview&&!item.Draft&&(f[1]=="ok"||f[1]=="unchanged"||f[1]=="partial")){
   item.Same=(flags&4)!=0&&item.Before!=null;
   if(item.Same||((flags&2)!=0&&File.Exists(prefix+".b")))
    item.After=new ReviewScene{Title="출력   ·   "+f[6],MeshFile=prefix+(item.Same?".a":".b"),Summary=summary};
  }
  return item;
 }
 public static List<ComparePart> Final(string file){
  var book=new CompareBook(file);book.Read();
  return book.Rows.Values.Where(p=>!p.Draft).ToList();
 }
}
}
