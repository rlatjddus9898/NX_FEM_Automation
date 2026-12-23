using System;
using System.Linq;
using System.IO;
using System.Reflection;
using System.Windows.Forms;
using System.Collections.Generic;
class DropSmoke {
    static object Field(Form form, string field){
        return form.GetType().GetField(field,BindingFlags.NonPublic|BindingFlags.Instance).GetValue(form);
    }
    static IEnumerable<TreeNode> Nodes(TreeNodeCollection list){
        foreach(TreeNode n in list){yield return n;foreach(var child in Nodes(n.Nodes))yield return child;}
    }
    [STAThread] static int Main(string[] args){
        string mode=args[2];bool dropped=false,finished=false,closing=false;
        var timer=new Timer{Interval=100};string last="";
        timer.Tick+=(sender,e)=>{try{
            var form=Application.OpenForms.Cast<Form>().FirstOrDefault(f=>f.GetType().Name=="PanelDesk");
            if(form==null||!form.Visible||closing)return;
            var tree=(TreeView)Field(form,"tree");
            if(!dropped){
                dropped=true;
                Console.WriteLine("START "+form.Text+" STA="+System.Threading.Thread.CurrentThread.GetApartmentState());
                Control surface=mode=="nested"?(Control)Field(form,"before"):tree;
                if(!surface.AllowDrop)throw new Exception("AllowDrop off");
                var files=new List<string>{args[1]+".txt",args[1],args[1]};
                if(mode=="hardware"){
                    foreach(string name in new[]{"m1.prt","M12x40.prt","INSERT.prt","HSCS.prt","CHCS.prt","WASHER.prt","인서트.prt"}){
                        string path=Path.Combine(Path.GetDirectoryName(args[1]),name);
                        File.WriteAllText(path,"hardware");files.Insert(0,path);
                    }
                }
                var data=new DataObject();data.SetData(DataFormats.FileDrop,files.ToArray());
                var evt=new DragEventArgs(data,1,0,0,DragDropEffects.Copy|DragDropEffects.Move,DragDropEffects.None);
                foreach(string name in new[]{"OnDragEnter","OnDragDrop"}){
                    typeof(Control).GetMethod(name,BindingFlags.NonPublic|BindingFlags.Instance).Invoke(surface,new object[]{evt});
                    if(evt.Effect!=DragDropEffects.Copy)throw new Exception("file drop rejected");
                }
                if(((ComboBox)Field(form,"inputs")).Items.Count!=1)throw new Exception("input count");
                Console.WriteLine("DROP "+surface.GetType().Name+" registered=1");
            }
            var rows=Nodes(tree.Nodes).ToArray();
            string state=String.Join(" / ",rows.Select(n=>n.Text));
            if(mode=="hardware"&&rows.Skip(1).Any(n=>!n.Text.Contains("BOX")))throw new Exception("hardware visible "+state);
            if(state!=last){last=state;Console.WriteLine("TREE "+state);}
            bool pending=Field(form,"pending")!=null;
            if(!pending&&Field(form,"nx")!=null)return;
            timer.Stop();closing=true;
            Console.WriteLine("STATUS "+((Label)Field(form,"status")).Text);
            if(!state.Contains("BOX")||state.Contains("UNRELATED"))throw new Exception("assembly inventory");
            if(mode=="failure"){
                if(pending||!state.Contains("확인 필요"))throw new Exception("missing read failure");
            }else{
                if(!pending)throw new Exception("no selection request");
                var select=rows.Where(n=>n.Tag!=null&&n.Tag.GetType().Name=="Item").ToArray();
                if(select.Length!=1)throw new Exception("selectable count "+select.Length);
                if(mode.Contains("version")){
                    var log=Path.Combine(Path.GetDirectoryName(args[1]),"시험 ASSY_i","Module.log");
                    if(!File.ReadAllText(log).Contains("구성품 버전 안내"))throw new Exception("missing version diagnostic");
                    if(mode=="partial-version"&&(!state.Contains("EMPTY.prt")||!state.Contains("참조 안 됨")))throw new Exception("invalid part enabled");
                }
                if(mode=="nested"&&(!state.Contains("SUB")||!state.Contains("EMPTY")||!state.Contains("SUPPRESS")||!state.Contains("× 2")||select[0].Parent==null||!select[0].Parent.Text.Contains("SUB")))throw new Exception("hierarchy");
                if(mode=="hardware"){
                    var flags=BindingFlags.NonPublic|BindingFlags.Instance;
                    form.GetType().GetMethod("HideParts",flags).Invoke(form,new object[]{true});
                    if(Nodes(tree.Nodes).Any(n=>n.Tag!=null))throw new Exception("hide all");
                    form.GetType().GetMethod("Restore",flags).Invoke(form,null);
                    var restored=Nodes(tree.Nodes).ToArray();
                    if(rows.Length!=2||restored.Length!=2||!restored[1].Text.Contains("BOX"))throw new Exception("restore hardware");
                    Console.WriteLine("RESTORE "+restored[1].Text);
                }
                tree.Nodes[0].Checked=true;
                var f=form.GetType().GetMethod("Selected",BindingFlags.Instance|BindingFlags.NonPublic);
                var picked=(System.Collections.IEnumerable)f.Invoke(form,null);
                if(picked.Cast<object>().Count()!=1)throw new Exception("selection");
            }
            finished=true;form.Close();}catch(Exception err){Console.Error.WriteLine(err);Environment.Exit(9);}
        };
        timer.Start();
        var app=Assembly.LoadFrom(args[0]);
        int code=(int)app.EntryPoint.Invoke(null,new object[]{new string[0]});
        if(code!=0||!finished)throw new Exception("incomplete");
        Console.WriteLine("PASS "+mode);
        return 0;
    }
}
