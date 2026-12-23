using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace PanelCore
{
// The native caret is a preview focus, not necessarily a user selection.
// A root picked automatically after a scan must not join the first Ctrl-click.
sealed class TreeSelection37<T> where T : class
{
    T anchor;
    internal void Reset() { anchor = null; }
    internal void Focus(T row) { anchor = row; }
    internal void BeginKeyRange(IList<T> visible, T caret)
    {
        if (anchor == null || !visible.Contains(anchor)) anchor = caret;
    }
    internal HashSet<T> Click(IList<T> visible, IEnumerable<T> current, T row,
                              bool control, bool shift, bool checkbox)
    {
        var result = new HashSet<T>(current);
        if (shift)
        {
            if (!control) result.Clear();
            int first = anchor == null ? -1 : visible.IndexOf(anchor);
            int last = visible.IndexOf(row);
            if (last < 0) return result;
            if (first < 0)
            {
                first = last;
                anchor = row;
            }
            for (int i = Math.Min(first,last); i <= Math.Max(first,last); i++) result.Add(visible[i]);
        }
        else if (control || checkbox)
        {
            // Native checkboxes stay additive. Only a Ctrl-click on a row
            // promotes a previous plain click into the first checked item.
            if (control && !checkbox && result.Count == 0 && anchor != null && visible.Contains(anchor))
                result.Add(anchor);
            if (!result.Remove(row)) result.Add(row);
            anchor = result.Contains(row) ? row : null;
        }
        else
        {
            result.Clear();
            anchor = row;
        }
        return result;
    }
}

static class TreeCaption37
{
    // A native TreeView scrolls in whole items, not within a tall item.
    // Widen unusually long rows until they fit at the minimum window height.
    internal static string[] Fit(string title, string detail, int width, Func<string,int> measure)
    {
        width = Math.Max(1,width);
        var lines = Wrap(title,detail,width,measure);
        while (lines.Length > 4)
        {
            width = width < Int32.MaxValue/2 ? width*2 : Int32.MaxValue;
            lines = Wrap(title,detail,width,measure);
        }
        return lines;
    }
    // Explicit measured breaks also handle identifiers with no spaces.
    // Never split a surrogate pair or a letter and its combining marks.
    internal static string[] Wrap(string title, string detail, int width, Func<string,int> measure)
    {
        string label = title + detail;
        if (measure(label) <= width) return new[] { label };
        var lines = new List<string>();
        foreach (string text in new[] { title, detail })
        {
            if (text.Length == 0) continue;
            int[] start = StringInfo.ParseCombiningCharacters(text);
            for (int i = 0; i < start.Length;)
            {
                int left = i + 1, right = start.Length;
                while (left < right)
                {
                    int mid = left + (right - left + 1) / 2;
                    int end = mid == start.Length ? text.Length : start[mid];
                    if (measure(text.Substring(start[i], end - start[i])) <= width) left = mid;
                    else right = mid - 1;
                }
                int last = left;
                if (last < start.Length)
                    for (int j = left; j > i + (left-i)/2; --j)
                        if (" _-".IndexOf(text[start[j-1]]) >= 0) { last = j; break; }
                int stop = last == start.Length ? text.Length : start[last];
                lines.Add(text.Substring(start[i], stop - start[i]));
                i = last;
            }
        }
        return lines.ToArray();
    }
}

// Win32 TreeView selects a single caret and can toggle the checkbox before
// NodeMouseClick. Consume the gesture once, before either native side effect.
// Expand handles, tooltips, wheel, label double-click and navigation stay native.
sealed class InputTree37 : TreeView
{
    // Preserve the common control's native caret, expansion handles,
    // checkboxes, keyboard navigation, and vertical/horizontal scrolling.
    // TVIF_INTEGRAL reserves extra row height only for wrapped captions.
    [StructLayout(LayoutKind.Sequential)]
    struct NativeItem
    {
        internal uint mask;
        internal IntPtr item;
        internal uint state, stateMask;
        internal IntPtr text;
        internal int maxText, image, selectedImage, children;
        internal IntPtr parameter;
        internal int integral;
        internal uint stateEx;
        internal IntPtr hwnd;
        internal int expandedImage, reserved;
    }
    [DllImport("user32.dll", EntryPoint="SendMessageW", ExactSpelling=true)]
    static extern IntPtr SendItem(IntPtr handle, int message, IntPtr unused, ref NativeItem value);

    sealed class Caption
    {
        internal string Title, Detail;
        internal string[] Lines;
    }
    readonly ConditionalWeakTable<TreeNode,Caption> captions = new ConditionalWeakTable<TreeNode,Caption>();
    const TextFormatFlags TextFlags = TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine |
                                      TextFormatFlags.NoPadding | TextFormatFlags.VerticalCenter;
    internal InputTree37()
    {
        if (Environment.OSVersion.Platform == PlatformID.Win32NT)
            DrawMode = TreeViewDrawMode.OwnerDrawText;
    }
    internal void SetCaption(TreeNode node, string title, string detail)
    {
        var value = new Caption { Title = title, Detail = detail };
        captions.Remove(node);
        captions.Add(node,value);
        node.Text = title + detail;
        if (IsHandleCreated) LayoutCaption(node,value);
    }
    void LayoutCaption(TreeNode node, Caption value)
    {
        if (DrawMode != TreeViewDrawMode.OwnerDrawText) return;
        var font = node.NodeFont ?? Font;
        int width = Width - SystemInformation.VerticalScrollBarWidth - (node.Level + 1) * Indent
                    - Math.Max(ItemHeight,SystemInformation.SmallIconSize.Width) - 12;
        // At unusual depths leave space for a readable label and let the
        // horizontal scrollbar reveal the indented node.
        width = Math.Max(width, Math.Max(112, font.Height * 6));
        Func<string,int> measure = s => TextRenderer.MeasureText(s,font,Size.Empty,TextFlags).Width;
        var lines = TreeCaption37.Fit(value.Title,value.Detail,width,measure);
        const int SetItemW = 0x1100 + 63;
        const uint Integral = 0x0080;
        var item = new NativeItem { mask = Integral, item = node.Handle, integral = lines.Length };
        if (SendItem(Handle,SetItemW,IntPtr.Zero,ref item) == IntPtr.Zero)
            lines = new[] { value.Title + value.Detail };
        value.Lines = lines;
        // Retain the part name prefix for native type-to-select. Reserve the
        // widest line's hit rectangle even when that line contains metadata.
        // The full name and occurrence remain in the tooltip and row model.
        string first = lines[0];
        int extra = lines.Length == 1 ? 0 : lines.Max(measure) - measure(first);
        if (extra > 0) first += new String(' ',1 + extra / Math.Max(1,measure(" ")));
        node.Text = first;
    }
    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        if (DrawMode != TreeViewDrawMode.OwnerDrawText) return;
        var pending = new Stack<TreeNode>();
        foreach (TreeNode root in Nodes) pending.Push(root);
        while (pending.Count > 0)
        {
            var node = pending.Pop();
            Caption caption;
            if (captions.TryGetValue(node,out caption)) LayoutCaption(node,caption);
            foreach (TreeNode child in node.Nodes) pending.Push(child);
        }
    }
    protected override void OnDrawNode(DrawTreeNodeEventArgs e)
    {
        Caption caption;
        if (e.Node == null || !captions.TryGetValue(e.Node,out caption) || caption.Lines == null)
        {
            e.DrawDefault = true;
            return;
        }
        var node = e.Node;
        var font = node.NodeFont ?? Font;
        bool selected = (e.State & TreeNodeStates.Selected) != 0;
        Color fg = !Enabled ? SystemColors.GrayText : selected && Focused ? SystemColors.HighlightText :
                   node.ForeColor.IsEmpty ? ForeColor : node.ForeColor;
        Color bg = selected && Focused ? SystemColors.Highlight :
                   selected ? SystemColors.ControlLight : node.BackColor.IsEmpty ? BackColor : node.BackColor;
        var area = node.Bounds;
        area.Width = Math.Max(0,ClientSize.Width - area.X);
        area.Height = ItemHeight;
        using (var brush = new SolidBrush(bg))
        {
            foreach (string line in caption.Lines)
            {
                e.Graphics.FillRectangle(brush,area);
                TextRenderer.DrawText(e.Graphics,line,font,area,fg,TextFlags);
                area.Y += ItemHeight;
            }
        }
    }
    internal Func<TreeNode,Keys,bool,bool> SelectRow;
    internal Func<Keys,bool> Command;
    protected override void WndProc(ref Message m)
    {
        const int LeftDown = 0x0201;
        if (m.Msg == LeftDown && Enabled && SelectRow != null)
        {
            var hit = HitTest(new Point(unchecked((int)m.LParam.ToInt64())));
            var part = hit.Location;
            if (hit.Node != null && (part & (TreeViewHitTestLocations.Label |
                 TreeViewHitTestLocations.Image | TreeViewHitTestLocations.RightOfLabel |
                 TreeViewHitTestLocations.StateImage)) != 0)
            {
                Focus();
                if (SelectRow(hit.Node, ModifierKeys, (part & TreeViewHitTestLocations.StateImage) != 0))
                    return;
            }
        }
        base.WndProc(ref m);
    }
    protected override bool ProcessCmdKey(ref Message msg, Keys keys)
    {
        if (Focused && Enabled && Command != null && Command(keys)) return true;
        return base.ProcessCmdKey(ref msg,keys);
    }
}
}
