param([string]$Desk, [string]$Root)
$ErrorActionPreference = 'Stop'
$WarningPreference = 'SilentlyContinue'
$ErrorView = 'CategoryView'
$record = [ordered]@{
    Stage='input'; Desktop=$false; Owner=$false; Root=$false; Grid=$false
    Pair=$false; Point=$false; Bound=$false; Down=$false; Up=$false; CaptureFree=$false
}
$outputFile = $null
try {
    if ($Root -notmatch '^[A-Za-z]:[\\/]' -or -not [IO.Directory]::Exists($Root)) { exit 2 }
    $base = [IO.Path]::GetFullPath($Root)
    if ([IO.File]::GetAttributes($base) -band [IO.FileAttributes]::ReparsePoint) { exit 2 }
    $outputFile = [IO.File]::Open([IO.Path]::Combine($base,'ui.json'), [IO.FileMode]::CreateNew,
        [IO.FileAccess]::Write, [IO.FileShare]::None)
    if ($Desk -cnotmatch '\ASP3D[0-9a-fA-F]{32}\z') { throw 'input' }
    $path = [IO.Path]::Combine($base,'ready.json')
    $info = [IO.FileInfo]::new($path)
    if (!$info.Exists -or $info.Length -gt 512 -or ($info.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'input'
    }
    $ready = [IO.File]::ReadAllText($path) | ConvertFrom-Json
    if ($ready -isnot [pscustomobject] -or (($ready.PSObject.Properties.Name | Sort-Object) -join ',') -cne 'hwnd,parent,pid,tid') {
        throw 'input'
    }
    foreach ($key in 'hwnd','pid','tid') {
        $n = $ready.$key
        if (($n -isnot [int] -and $n -isnot [long]) -or $n -le 0 -or $n -gt [int]::MaxValue) { throw 'input' }
    }
    $record.Stage = 'compile'
    Add-Type -ReferencedAssemblies @('UIAutomationClient','UIAutomationTypes','WindowsBase') -TypeDefinition @'
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Automation;

public sealed class PrivateQtProbe {
    public string Stage = "desktop";
    public bool Desktop, Owner, Root, Grid, Pair, Point, Bound, Down, Up, CaptureFree;

    [StructLayout(LayoutKind.Sequential)] struct XY { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] struct Box { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct Gui {
        public int Size, Flags;
        public IntPtr Active, Focus, Capture, Menu, Move, Caret;
        public Box Rect;
    }

    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint id);
    [DllImport("user32.dll", EntryPoint="GetUserObjectInformationW", ExactSpelling=true, CharSet=CharSet.Unicode)]
    static extern bool ReadName(IntPtr h, int index, StringBuilder value, uint size, out uint needed);
    [DllImport("user32.dll", EntryPoint="GetUserObjectInformationW", ExactSpelling=true)]
    static extern bool ReadInput(IntPtr h, int index, out int value, uint size, out uint needed);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr GetThreadDpiAwarenessContext();
    [DllImport("user32.dll")] static extern bool AreDpiAwarenessContextsEqual(IntPtr a, IntPtr b);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint id, ref Gui gui);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out Box bounds);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref XY point);
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h, ref XY point);
    [DllImport("user32.dll", ExactSpelling=true)] static extern IntPtr SendMessageTimeoutW(
        IntPtr h, uint msg, IntPtr button, IntPtr point, uint flags, uint ms, out UIntPtr result);

    readonly string desk;
    readonly int pid;
    readonly uint tid;
    readonly IntPtr window;
    readonly IntPtr pmv2 = new IntPtr(-4);
    Process owner;

    PrivateQtProbe(string name, int process, uint thread, int handle) {
        desk = name; pid = process; tid = thread; window = new IntPtr(handle);
    }
    static void Check(bool valid) {
        if (!valid) throw new InvalidOperationException();
    }
    bool Private(uint thread) {
        var h = GetThreadDesktop(thread);
        var name = new StringBuilder(64);
        int input;
        uint bytes;
        return h != IntPtr.Zero && ReadName(h,2,name,128,out bytes) && name.ToString() == desk
            && ReadInput(h,6,out input,4,out bytes) && bytes == 4 && input == 0;
    }
    bool BoundToOwner() {
        int actual;
        return !owner.HasExited && Private(GetCurrentThreadId()) && Private(tid)
            && GetWindowThreadProcessId(window, out actual) == tid && actual == pid;
    }
    void Guard() {
        Check(BoundToOwner() && IsWindowVisible(window) && IsWindowEnabled(window)
            && AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(),pmv2));
    }
    bool Free() {
        var state = new Gui { Size = Marshal.SizeOf(typeof(Gui)) };
        return GetGUIThreadInfo(tid,ref state) && state.Capture == IntPtr.Zero
            && state.Menu == IntPtr.Zero && state.Move == IntPtr.Zero && (state.Flags & ~1) == 0;
    }
    void PublicElement(AutomationElement item) {
        Guard();
        Check(item != null && item.Current.ProcessId == pid &&
            false.Equals(item.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true)) &&
            false.Equals(item.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true)) &&
            true.Equals(item.GetCurrentPropertyValue(AutomationElement.IsEnabledProperty,true)));
    }
    AutomationElement Cell(AutomationElement root, GridPattern grid, int row, int col, out string label) {
        Guard();
        var item = grid.GetItem(row,col);
        PublicElement(item);
        var pos = ((GridItemPattern)item.GetCurrentPattern(GridItemPattern.Pattern)).Current;
        Check(pos.Row == row && pos.Column == col && Automation.Compare(pos.ContainingGrid,root));
        PublicElement(item);
        label = item.GetCurrentPropertyValue(AutomationElement.NameProperty,true) as string;
        return item;
    }
    void FindTable(AutomationElement node,int depth,ref int count,ref AutomationElement table) {
        Guard();
        Check(depth<5 && ++count<48 && node.Current.ProcessId==pid);
        if (!false.Equals(node.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true))) return;
        object pattern;
        if (node.TryGetCurrentPattern(GridPattern.Pattern,out pattern)) {
            Check(table==null);
            table=node;
            return;
        }
        var type=node.Current.ControlType;
        if (type!=ControlType.Window && type!=ControlType.Pane && type!=ControlType.Custom &&
            type!=ControlType.Group && type!=ControlType.Table) return;
        Guard();
        var walker=TreeWalker.RawViewWalker;
        var child=walker.GetFirstChild(node);
        while (child!=null) {
            FindTable(child,depth+1,ref count,ref table);
            Guard();
            child=walker.GetNextSibling(child);
        }
    }
    AutomationElement Recipient() {
        Guard();
        Stage="from_handle"; var root = AutomationElement.FromHandle(window);
        Stage="root_owner"; Check(root != null && root.Current.ProcessId==pid);
        Stage="root_password"; Check(false.Equals(root.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true)));
        Stage="root_visible"; Check(false.Equals(root.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true)));
        Stage="root_enabled"; Check(true.Equals(root.GetCurrentPropertyValue(AutomationElement.IsEnabledProperty,true)));
        Stage="root_handle"; Check(root.Current.NativeWindowHandle==window.ToInt32());
        Stage="root_grid";
        AutomationElement table=null;
        int count=0;
        FindTable(root,0,ref count,ref table);
        Stage=count==1?"no_children":"no_table"; Check(table!=null);
        Stage="table_public"; root=table;
        PublicElement(root);
        Root = true;
        Stage = "grid";
        var grid = (GridPattern)root.GetCurrentPattern(GridPattern.Pattern);
        Check(grid.Current.RowCount == 2 && grid.Current.ColumnCount == 2);
        Grid = true;
        Stage = "pair";
        AutomationElement target = null;
        int first = 0;
        for (int i=0; i<2; ++i) {
            string name, model;
            var cell = Cell(root,grid,i,0,out name);
            Cell(root,grid,i,1,out model);
            Check(model == "PC-PT");
            if (name == "SP3A") ++first;
            else if (name == "SP3B") target = cell;
        }
        Check(first == 1 && target != null && grid.Current.RowCount == 2 && grid.Current.ColumnCount == 2);
        Pair = true;
        return target;
    }
    IntPtr Center(AutomationElement cell, out XY screen) {
        PublicElement(cell);
        var rect = cell.Current.BoundingRectangle;
        Check(!rect.IsEmpty && rect.Width >= 6 && rect.Height >= 6);
        screen = new XY {
            X = checked((int)Math.Floor(rect.Left + rect.Width/2)),
            Y = checked((int)Math.Floor(rect.Top + rect.Height/2))
        };
        Guard();
        var client = screen;
        Box bounds;
        Check(ScreenToClient(window,ref client));
        Check(GetClientRect(window,out bounds));
        Check(client.X > 0 && client.X < bounds.Right && client.X <= 32767 &&
            client.Y > 0 && client.Y < bounds.Bottom && client.Y <= 32767);
        var packed = new IntPtr((client.Y << 16) | client.X);
        Check(ClientToScreen(window,ref client) && client.X == screen.X && client.Y == screen.Y);
        return packed;
    }
    bool Send(bool down, IntPtr point) {
        UIntPtr ignored;
        return SendMessageTimeoutW(window,down ? 0x201u : 0x202u,down ? new IntPtr(1) : IntPtr.Zero,
            point,0x22,500,out ignored) != IntPtr.Zero;
    }
    void Visit() {
        Stage = "root";
        var first = Recipient();
        Stage = "point";
        XY a, b;
        var packed = Center(first,out a);
        Point = true;
        Stage = "root";
        var current = Recipient();
        Stage = "recheck";
        Check(Automation.Compare(first,current) && Center(current,out b) == packed && a.X == b.X && a.Y == b.Y);
        Stage = "capture";
        Check(Free());
        Guard();
        Stage = "delivery";
        Bound = true;
        try { Down = Send(true,packed); }
        finally {
            if (BoundToOwner()) Up = Send(false,packed);
        }
        CaptureFree = BoundToOwner() && Free();
        Check(Down && Up);
        Stage = "release";
        Check(CaptureFree);
        Stage = "complete";
    }
    void Run() {
        Check(Thread.CurrentThread.GetApartmentState() == ApartmentState.MTA && Private(GetCurrentThreadId()));
        Stage = "owner";
        using (owner = Process.GetProcessById(pid))
        using (var self = Process.GetCurrentProcess()) {
            Check(owner.Handle != IntPtr.Zero && owner.SessionId == self.SessionId &&
                String.Equals(Path.GetFileName(owner.MainModule.FileName),"python.exe",StringComparison.OrdinalIgnoreCase));
            Stage = "desktop";
            Check(Private(tid));
            Desktop = true;
            Stage = "owner";
            Check(BoundToOwner());
            Owner = true;
            Stage = "dpi";
            var previous = SetThreadDpiAwarenessContext(pmv2);
            Check(previous != IntPtr.Zero);
            try { Visit(); }
            finally {
                if (SetThreadDpiAwarenessContext(previous) == IntPtr.Zero) Stage = "restore";
            }
        }
    }
    public static PrivateQtProbe Observe(string name,int process,uint thread,int handle) {
        var probe = new PrivateQtProbe(name,process,thread,handle);
        try { probe.Run(); } catch (Exception) { }
        return probe;
    }
}
'@
    $record.Stage = 'observer'
    $record = [PrivateQtProbe]::Observe($Desk,$ready.pid,$ready.tid,$ready.hwnd)
} catch {
    # Preserve the fixed stage, never provider messages or arbitrary text.
}
if ($null -eq $outputFile) { exit 2 }
try {
    $json = $record | ConvertTo-Json -Compress -Depth 2
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    $outputFile.Write($bytes,0,$bytes.Length)
    $outputFile.Flush($true)
} catch { exit 2 }
finally { $outputFile.Dispose() }
if ($record.Stage -ne 'complete') { exit 1 }
exit 0
