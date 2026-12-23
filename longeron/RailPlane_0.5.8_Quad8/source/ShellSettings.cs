using System;
using System.Drawing;
using System.Globalization;
using System.Windows.Forms;
using System.IO;
namespace Longeron {
partial class MainWindow {
 CheckBox coatOn;
 TextBox[] materialName=new TextBox[2];
 NumericUpDown[,] thermalValues=new NumericUpDown[2,6];
 Label materialStatus;
 void InstallProperties(){
  var page=new TabPage("물성 설정"){BackColor=paper,AutoScroll=true,Font=F(9)};
  stages.TabPages.Add(page);
  var head=Add(page,new Panel{BackColor=ink},0,0,1080,56);
  TextAt(head,"RailPlane   /   Shell 물성",18,6,245,44,true,13).ForeColor=Color.White;
  TextAt(head,"Space Systems Thermal    ·    mm",264,5,330,46,true,10).ForeColor=Color.FromArgb(130,223,215);
  var reset=Btn(head,"기본값 복원",916,10,146,35,Defaults);
  var body=Add(page,new Panel{BackColor=Color.White},12,68,1056,529);
  coatOn=Flag(body,"FEM 생성 시 셸 물성 적용 및 저장 후 재검증",16,false,22,480);
  coatOn.Font=F(10,true);
  TextAt(body,"두께와 재료값은 예시입니다. 실제 부품의 설계값으로 수정한 뒤 적용하세요.",23,49,810,27).ForeColor=muted;
  string[] names={"재료명","셸 두께","밀도","비열","열전도도","태양 흡수율","적외선 방사율"};
  string[] units={"","mm","kg/m³","J/(kg·K)","W/(m·K)","0 ~ 1","0 ~ 1"};
  TextAt(body,"항목",25,96,190,30,true,10);
  TextAt(body,"단위",222,96,125,30,true,10);
  for(int i=0;i<7;i++){
   TextAt(body,names[i],25,134+40*i,185,31,true,10);
   TextAt(body,units[i],222,134+40*i,125,31).ForeColor=muted;
  }
  for(int j=0;j<2;j++){
   int x=362+j*293;
   TextAt(body,j==0?"최외곽 플랜지  F1 · F2":"수직 보강면",x,96,250,30,true,11).ForeColor=green;
   materialName[j]=Add(body,new TextBox{MaxLength=60,Font=F(10)},x,138,244,28);
   for(int i=0;i<6;i++){
    thermalValues[j,i]=Add(body,new NumericUpDown{DecimalPlaces=i>3?4:3,Minimum=i>3?0:.001m,Maximum=i>3?1:1000000,Increment=i>3?.01m:i==0?.1m:1m,Font=F(10)},x,178+40*i,244,28);
   }
  }
  TextAt(body,"같은 재료명은 밀도·비열·열전도도가 같아야 합니다. 두께와 광학값은 각각 지정할 수 있습니다.",25,418,903,30);
  materialStatus=TextAt(body,"",25,465,465,37,true,10);
  Btn(body,"FEM 설정으로",512,465,164,38,()=>stages.SelectedIndex=1);
  Btn(body,"선택 FEM 재생성 + 물성 적용",690,465,249,38,()=>{coatOn.Checked=true;stages.SelectedIndex=1;StartRows(false);},true);
  coatOn.CheckedChanged+=(a,b)=>{materialStatus.Text=coatOn.Checked?"물성 적용 켜짐 · 메시 생성 후 재검증":"물성 적용 꺼짐 · 메시만 생성";};
  page.Resize+=(a,b)=>{head.Width=Math.Max(974,page.ClientSize.Width);reset.Left=head.Width-166;body.Width=head.Width-24;};
  Defaults();
 }
 void Defaults(){
  coatOn.Checked=false;materialStatus.Text="물성 적용 꺼짐 · 메시만 생성";
  for(int j=0;j<2;j++){
   materialName[j].Text="AL6061";
   decimal[] values={j==0?3m:4m,2700,900,167,.13m,.03m};
   for(int i=0;i<6;i++)thermalValues[j,i].Value=values[i];
  }
 }
 string MaterialConfig(){
  if(!coatOn.Checked)return null;
  string result="Name0=\nLayer0=0,0,0,0,0,0,0,0\n";
  for(int j=0;j<2;j++){
   string name=materialName[j].Text.Trim();
   if(name.Length==0||name.IndexOfAny(new[]{'\r','\n','\t','='})>=0)throw new InvalidDataException("재료명을 확인하세요.");
   if(j==1 && String.Equals(name,materialName[0].Text.Trim(),StringComparison.OrdinalIgnoreCase)){
    for(int i=1;i<=3;i++)if(thermalValues[0,i].Value!=thermalValues[1,i].Value || name!=materialName[0].Text.Trim())
      throw new InvalidDataException("다른 열물성에는 각각 다른 재료명을 입력하세요.");
   }
   result+="Name"+(j+1)+"="+name+"\nLayer"+(j+1)+"=";
   string sep="";
   foreach(int i in new[]{0,1,2,3,3,3,4,5}){result+=sep+thermalValues[j,i].Value.ToString(CultureInfo.InvariantCulture);sep=",";}
   result+="\n";
  }
  return result;
 }
}
}
