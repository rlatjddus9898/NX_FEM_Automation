using System;
using System.IO;
using System.Drawing;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace PanelCore
{
internal sealed class RemovalDialog : Form
{
    readonly CheckBox recycle;
    public bool Recycle { get { return recycle.Checked; } }

    public RemovalDialog(List<Job> jobs)
    {
        var paths = jobs.Select(j => j.Source).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        Text = "선택 삭제";
        Font = Home.Ft(9);
        ForeColor = Home.Ink;
        BackColor = Color.White;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterParent;
        ShowInTaskbar = MaximizeBox = MinimizeBox = false;
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(610, 367);
        Home.L(this, "선택한 작업 " + jobs.Count + "개를 목록에서 삭제합니다", 22, 13, 560, 34,
               Home.Ft(13,true), Home.Navy);
        Home.L(this, "선택한 작업의 승인 및 실행 이력도 목록에서 사라집니다.", 23, 50, 558, 25,
               Home.Ft(9), Home.Muted);
        var files = new TextBox {
            Name = "paths", Bounds = new Rectangle(24, 85, 562, 112), ReadOnly = true, Multiline = true,
            BackColor = Home.Paper, ForeColor = Home.Ink, WordWrap = false, ScrollBars = ScrollBars.Both,
            BorderStyle = BorderStyle.FixedSingle, Lines = paths
        };
        Controls.Add(files);
        recycle = new CheckBox {
            Name = "recycle", Bounds = new Rectangle(24, 207, 560, 32), Checked = false, Font = Home.Ft(9,true),
            Text = "위에 표시된 입력 파일 " + paths.Length + "개도 Windows 휴지통으로 이동",
            Enabled = Environment.OSVersion.Platform == PlatformID.Win32NT
        };
        Controls.Add(recycle);
        var notice = Home.L(this, "", 25, 242, 560, 54, Home.Ft(9), Home.Teal);
        var cancel = Home.B(this, "취소", 333, 312, 91, delegate { DialogResult = DialogResult.Cancel; });
        cancel.Name = "cancel";
        cancel.TabIndex = 0;
        var accept = Home.B(this, "목록에서 삭제", 434, 312, 151, delegate { DialogResult = DialogResult.OK; },
                            Home.Blue);
        accept.Name = "delete";
        accept.TabIndex = 3;
        CancelButton = cancel;
        AcceptButton = cancel;
        Action refresh = () => {
            accept.Text = Recycle ? "휴지통으로 이동…" : "목록에서 삭제";
            accept.BackColor = Recycle ? Color.Firebrick : Home.Blue;
            notice.ForeColor = Recycle ? Color.Firebrick : Home.Teal;
            notice.Text = Recycle
                ? "원본이 이동되면 연결된 조립품이나 이상화 파트가 열리지 않을 수 있습니다.\r\n별도로 생성한 결과 폴더와 FEM 파일은 유지됩니다."
                : "디스크의 원본, I_PRT 및 FEM 파일은 그대로 유지됩니다.\r\n목록에 다시 추가하려면 PRT 추가 또는 I_PRT 추가를 사용하세요.";
        };
        recycle.CheckedChanged += (o,e) => refresh();
        refresh();
        Shown += (o,e) => cancel.Focus();
    }
}

// All entry points use the captured selection. Hidden or unselected records
// that reference a file prevent that input from being recycled.
internal static class JobRemoval
{
    static bool Same(string a, string b)
    {
        return !String.IsNullOrEmpty(a) &&
            String.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase);
    }
    public static int Apply(DataStore store, List<Job> selection, Action<string> recycle, List<string> errors)
    {
        var targets = store.Jobs.Where(selection.Contains).ToList();
        if (targets.Count == 0) return 0;
        if (recycle == null)
        {
            Commit(store, targets);
            return targets.Count;
        }
        int count = 0;
        foreach (var group in targets.GroupBy(j => j.Source, StringComparer.OrdinalIgnoreCase))
        {
            string path = group.Key;
            try
            {
                if (String.IsNullOrEmpty(path) || !Path.IsPathRooted(path) ||
                    !String.Equals(Path.GetExtension(path), ".prt", StringComparison.OrdinalIgnoreCase))
                    throw new IOException("등록된 PRT 경로가 아닙니다.");
                path = Path.GetFullPath(path);
                if (store.Jobs.Any(j => !targets.Contains(j) && (Same(j.Source,path) || Same(j.Ideal,path))))
                    throw new IOException("선택하지 않은 다른 작업에서 사용 중입니다.");
                var attr = File.GetAttributes(path);
                if ((attr & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0)
                    throw new IOException("폴더와 링크는 이동할 수 없습니다.");
                recycle(path);
                if (File.Exists(path))
                    throw new IOException("파일 이동이 확인되지 않았습니다.");
            }
            catch (OperationCanceledException)
            {
                errors.Add("사용자 취소 · 남은 파일은 이동하지 않았습니다.");
                break;
            }
            catch (Exception ex)
            {
                errors.Add(path + "  ·  " + ex.Message);
                continue;
            }
            // Save immediately after each successful file operation. A failed
            // or cancelled file must never discard the job or its history.
            var done = group.ToList();
            Commit(store, done);
            count += done.Count;
        }
        return count;
    }

    static void Commit(DataStore store, List<Job> jobs)
    {
        var old = store.Jobs;
        store.Jobs = old.Where(j => !jobs.Contains(j)).ToList();
        try { store.Save(); }
        catch { store.Jobs = old; throw; }
    }
}

internal static class WindowsRecycle
{
    const uint AllowUndo = 0x0040, WarnPermanent = 0x4000, RecycleOnDelete = 0x00080000;

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem {}

    [ComImport, Guid("947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileOperation
    {
        void Advise(IntPtr sink, out uint cookie);
        void Unadvise(uint cookie);
        void SetOperationFlags(uint flags);
        void SetProgressMessage([MarshalAs(UnmanagedType.LPWStr)] string text);
        void SetProgressDialog(IntPtr dialog);
        void SetProperties(IntPtr changes);
        void SetOwnerWindow(IntPtr hwnd);
        void ApplyPropertiesToItem(IShellItem item);
        void ApplyPropertiesToItems(IntPtr items);
        void RenameItem(IShellItem item, IntPtr name, IntPtr sink);
        void RenameItems(IntPtr items, IntPtr name);
        void MoveItem(IShellItem item, IShellItem dest, IntPtr name, IntPtr sink);
        void MoveItems(IntPtr items, IShellItem dest);
        void CopyItem(IShellItem item, IShellItem dest, IntPtr name, IntPtr sink);
        void CopyItems(IntPtr items, IShellItem dest);
        void DeleteItem(IShellItem item, IntPtr sink);
        void DeleteItems(IntPtr items);
        void NewItem(IShellItem dest, uint attrs, IntPtr name, IntPtr template, IntPtr sink);
        void PerformOperations();
        void GetAnyOperationsAborted([MarshalAs(UnmanagedType.Bool)] out bool aborted);
    }

    [DllImport("shell32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, PreserveSig=false)]
    static extern void SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid,
                                                   [MarshalAs(UnmanagedType.Interface)] out IShellItem item);
    public static void Move(string path, IntPtr owner)
    {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT || path.StartsWith(@"\\") ||
            new DriveInfo(Path.GetPathRoot(path)).DriveType != DriveType.Fixed)
            throw new IOException("Windows 로컬 고정 드라이브의 PRT만 휴지통으로 이동할 수 있습니다.");
        for (var parent = Directory.GetParent(path); parent != null; parent = parent.Parent)
            if ((parent.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new IOException("연결된 폴더는 지원하지 않습니다.");
        var iid = typeof(IShellItem).GUID;
        IShellItem item = null;
        IFileOperation op = null;
        try
        {
            SHCreateItemFromParsingName(path, IntPtr.Zero, ref iid, out item);
            op = (IFileOperation)Activator.CreateInstance(Type.GetTypeFromCLSID(
                new Guid("3AD05575-8857-4850-9277-11B85BDB8E09"), true));
            op.SetOwnerWindow(owner);
            op.SetOperationFlags(AllowUndo | RecycleOnDelete | WarnPermanent);
            op.DeleteItem(item, IntPtr.Zero);
            op.PerformOperations();
            bool aborted;
            op.GetAnyOperationsAborted(out aborted);
            if (aborted) throw new OperationCanceledException();
        }
        finally
        {
            if (op != null) Marshal.FinalReleaseComObject(op);
            if (item != null) Marshal.FinalReleaseComObject(item);
        }
    }
}
}
