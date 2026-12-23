using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace PanelCore
{
// Immutable local geometry. All offsets and explosion distances here are
// display copies, never input to a CAE operation.
internal sealed class PanelDisplay
{
    internal readonly SweepSurface Core;
    readonly Frame axes;
    readonly int[] attachment,side;
    readonly SweepSurface.Face[] sheets;
    internal PanelDisplay(SweepSurface core,Frame plane)
    {
        Core=core;
        var m=FaceLayers.DisplaySheets(core,plane);
        axes=m.axes;
        attachment=m.links.Select(x=>x[1]).ToArray();
        side=m.links.Select(x=>x[0]).ToArray();
        sheets=m.cells.Select((q,i)=>new SweepSurface.Face(q[0],q[1],q[2],q[3],15,m.layers[i])).ToArray();
    }
    internal static SweepSurface VerifiedCore(Job j)
    {
        j.CheckMesh();
        string folder=j.Folder;
        var row=File.ReadAllText(Path.Combine(folder,"sweep-result.txt")).Trim();
        if(File.ReadAllText(Path.Combine(folder,"sweep-verified.txt")).Trim()!="CAE|High|CommitMesh|"+row)
            throw new InvalidDataException("3D FEM 검증 기록 불일치");
        return SweepResult.Read(folder).Surface;
    }
    internal static PanelDisplay Read(Job j)
    {
        var core=VerifiedCore(j);
        return new PanelDisplay(core,Flow.IsVerifiedPanel(j.Ideal)?Design.Read(j.Ideal+".panel-boundary").f:null);
    }
    // Mode 0 separates the skins for inspection, 1 uses the requested
    // offset, 2/3/4 isolate upper/core/lower at the requested coordinates.
    internal SweepSurface View(int mode,double offset)
    {
        if(mode==3)
            return new SweepSurface(Core.Vertices,Core.Faces.Select(f=>new SweepSurface.Face(
                f.A,f.B,f.C,f.D,f.Edges,3)).ToArray(),axes,Core.HexCount,Core.NodeCount,Core.Caption);
        if(!(offset>0 && offset<1e8))throw new InvalidDataException("오프셋을 확인하세요.");
        int which=mode==2?1:mode==4?2:0;
        double gap=offset+(mode==0?Core.Radius*.42:0);
        int n=Core.Vertices.Length;
        var points=new List<P>(n+attachment.Length);
        var faces=new List<SweepSurface.Face>(Core.Faces.Length+sheets.Length);
        if(which==0)
        {
            points.AddRange(Core.Vertices);
            foreach(var f in Core.Faces)
                faces.Add(new SweepSurface.Face(f.A,f.B,f.C,f.D,f.Edges,3));
        }
        var map=new int[attachment.Length];
        for(int i=0;i<attachment.Length;i++)
        {
            if(which!=0 && which!=side[i])continue;
            map[i]=points.Count;
            points.Add(Core.Vertices[attachment[i]]+axes.z*(side[i]==1?gap:-gap));
        }
        int count=0;
        foreach(var f in sheets)
        {
            if(which!=0 && which!=f.Tint)continue;
            faces.Add(new SweepSurface.Face(map[f.A-n],map[f.B-n],map[f.C-n],map[f.D-n],15,f.Tint));
            count++;
        }
        return new SweepSurface(points.ToArray(),faces.ToArray(),axes,which==0?Core.HexCount:0,points.Count,
            (which==0?Core.HexCount.ToString("N0")+" HEXA8  ·  ":"")+count.ToString("N0")+" QUAD4");
    }
}

internal static class AssemblyDisplay
{
    // Direct child placement in the parent's coordinates. A missing pose
    // must not put an arbitrary sibling at the origin or affect mapping.
    internal static Dictionary<int,Frame> ReadFrames(string ledger)
    {
        var poses=new Dictionary<int,Frame>();
        try
        {
            string path=Path.Combine(Path.GetDirectoryName(ledger),"assembly-display.tsv");
            if(File.Exists(path))
            foreach(string line in File.ReadLines(path))
            {
                string[] row=line.Split('\t');
                int id;
                if(row.Length!=13 || !int.TryParse(row[0],out id) || id<=1)continue;
                if(poses.ContainsKey(id)){poses[id]=null;continue;}
                try
                {
                    var v=row.Skip(1).Select(x=>double.Parse(x,NumberStyles.Float,CultureInfo.InvariantCulture)).ToArray();
                    if(!v.All(x=>Math.Abs(x)<=1e8))continue;
                    Func<int,P> pt=i=>new P(v[i],v[i+1],v[i+2]);
                    Frame frame=new Frame{o=pt(0),x=pt(3),y=pt(6),z=pt(9),h=1};
                    frame.Validate();
                    poses.Add(id,frame);
                }
                catch(Exception){continue;}
            }
        }
        catch(IOException){poses.Clear();}
        catch(UnauthorizedAccessException){poses.Clear();}
        return poses;
    }
    internal static Frame Compose(Frame parent,Frame child)
    {
        if(parent==null || child==null)return null;
        Func<P,P> rotate=p=>parent.x*p.x+parent.y*p.y+parent.z*p.z;
        return new Frame{o=parent.World(child.o),x=rotate(child.x),y=rotate(child.y),z=rotate(child.z),h=1};
    }
    internal static SweepSurface Part(AssemblyPlan plan,AssemblyMember member)
    {
        if(member.Current!=null && member.Fem!="")
            return PanelDisplay.VerifiedCore(member.Current);
        var saved=plan.Owner.StoredParts.FirstOrDefault(x=>String.Equals(x.Source,member.Source,StringComparison.OrdinalIgnoreCase));
        if(saved!=null && Flow.IsVerifiedPanel(saved.Output))
            return SweepSurface.FromDesign(Design.Read(saved.Output+".panel-boundary"));
        var row=new PartRow37{Source=member.Source};
        var record=plan.Owner.SourceViews.Resolve(row,null);
        if(record!=null)
        {
            var scene=new Scene37(record,true,null,false);
            if(scene.Before!=null)
            {
                var prt=SweepSurface.FromReview(scene.Before);
                return new SweepSurface(prt.Vertices,prt.Faces,prt.Plane,0,0,"원본 PRT");
            }
        }
        return null;
    }
    internal static SweepSurface Whole(AssemblyPlan group,Func<AssemblyMember,SweepSurface> load,Func<bool> stop)
    {
        int placements=0,cells=0,meshed=0;
        var pts=new List<P>();
        var faces=new List<SweepSurface.Face>();
        var mapped=group.Mapped.ToList();
        var members=mapped.Count>0?mapped:group.Members.Where(x=>x.Count>0 && !ComponentName.HardwareOnly(x.Name)).ToList();
        foreach(var part in members)
        {
            if(stop())throw new OperationCanceledException();
            if(part.Poses.Count==0)continue;
            SweepSurface surface;
            try{surface=load(part);}
            catch(Exception){continue;}
            if(surface==null)continue;
            foreach(var placement in part.Poses)
            {
                if(stop())throw new OperationCanceledException();
                if((long)pts.Count+surface.Vertices.Length>3000000 || (long)faces.Count+surface.Faces.Length>1500000)
                    throw new InvalidDataException("조립품이 큽니다. 선택 부품으로 확인하세요.");
                int first=pts.Count;
                foreach(P p in surface.Vertices)pts.Add(placement.World(p));
                foreach(var f in surface.Faces)
                    faces.Add(new SweepSurface.Face(first+f.A,first+f.B,first+f.C,first+f.D,f.Edges,surface.HexCount>0?0:4));
                cells+=surface.HexCount;
                if(surface.HexCount>0)meshed++;
                placements++;
            }
        }
        if(placements==0)return null;
        string text="배치 "+placements+"/"+members.Sum(m=>m.Count)+"  ·  메시 "+meshed+"  ·  형상 "+(placements-meshed);
        return new SweepSurface(pts.ToArray(),faces.ToArray(),new Frame(),cells,pts.Count,text);
    }
}
}
