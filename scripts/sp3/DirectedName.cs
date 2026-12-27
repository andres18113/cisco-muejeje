// Private empty lab only. Never move the cursor or enqueue global input.
public sealed class ClickFacts {
    public string Stage = "not_requested";
    public bool Bound, Down, Up, CaptureFree;
}

public static class DirectedName {
    [StructLayout(LayoutKind.Sequential)] struct Point { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)] struct Box { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct Gui {
        public int Size,Flags;
        public IntPtr Active,Focus,Capture,Menu,Move,Caret;
        public Box Rect;
    }
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point pt);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Box rect);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h,ref Point point);
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref Point point);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint id,ref Gui gui);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] internal static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeoutW(IntPtr h,uint msg,
        IntPtr button,IntPtr point,uint flags,uint ms,out UIntPtr result);

    static bool Free(uint thread,IntPtr active) {
        var gui = new Gui { Size = Marshal.SizeOf(typeof(Gui)) };
        return thread != 0 && GetGUIThreadInfo(thread,ref gui) && gui.Capture == IntPtr.Zero &&
            (active == IntPtr.Zero || (gui.Active == active && gui.Menu == IntPtr.Zero &&
            gui.Move == IntPtr.Zero && (gui.Flags & ~1) == 0 && IsWindowEnabled(active)));
    }

    internal static bool Interior(int x,int y,int right,int bottom) {
        return x>0 && y>0 && x<right && y<bottom && x<=32767 && y<=32767;
    }

    static bool SameThread(IntPtr h,int pid,uint thread) {
        int owner;
        return thread != 0 && GetWindowThreadProcessId(h,out owner) == thread && owner == pid;
    }

    static bool PointOnName(AutomationElement cell, IntPtr h,int pid,Action guard,
                            out Point screen,out IntPtr packed) {
        packed=IntPtr.Zero;
        screen=new Point();
        guard();
        if (!cell.Current.IsEnabled || DeviceTable.Label(cell,pid,guard)!="SP3B") return false;
        guard();
        if (!false.Equals(cell.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true))) return false;
        guard();
        var rect=cell.Current.BoundingRectangle;
        if (rect.IsEmpty || rect.Width<6 || rect.Height<6) return false;
        screen.X=checked((int)Math.Floor(rect.Left+rect.Width/2));
        screen.Y=checked((int)Math.Floor(rect.Top+rect.Height/2));
        guard();
        if (WindowFromPoint(screen)!=h) return false;
        var hit=AutomationElement.FromPoint(new System.Windows.Point(screen.X,screen.Y));
        guard();
        if (!Automation.Compare(cell,hit) || WindowFromPoint(screen)!=h) return false;
        var client=screen;
        Box bounds;
        if (!ScreenToClient(h,ref client) || !GetClientRect(h,out bounds) ||
            !Interior(client.X,client.Y,bounds.Right,bounds.Bottom)) return false;
        packed=new IntPtr((client.Y<<16)|client.X);
        return ClientToScreen(h,ref client) && client.X==screen.X && client.Y==screen.Y;
    }

    internal static void Pair(ClickFacts f,Func<bool> same,Func<bool,bool> send,Func<bool> free) {
        if (f.Bound || !same()) throw new InvalidOperationException();
        f.Bound=true;
        try { f.Down=send(true); }
        finally {
            // No provider access, sleeps or cancellation checks between the two messages.
            if (same()) f.Up=send(false);
        }
        f.CaptureFree=same() && free();
    }

    internal static Action Prepare(ClickFacts f,AutomationElement cell,IntPtr list,int pid,Action guard) {
        f.Stage="thread";
        int owner;
        uint thread=GetWindowThreadProcessId(list,out owner);
        if (owner!=pid || !Free(thread,list)) return null;
        Point a,b;
        IntPtr first,last;
        f.Stage="point";
        if (!PointOnName(cell,list,pid,guard,out a,out first)) return null;
        f.Stage="recheck";
        if (!PointOnName(cell,list,pid,guard,out b,out last) || a.X!=b.X || a.Y!=b.Y || first!=last) return null;
        return delegate {
            guard();
            if (!Free(thread,list) || WindowFromPoint(a)!=list || GetForegroundWindow()!=list)
                throw new InvalidOperationException();
            f.Stage="delivery";
            Pair(f,()=>SameThread(list,pid,thread),delegate(bool down) {
                UIntPtr ignored;
                // SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT, without a queued retry.
                return SendMessageTimeoutW(list,down ? 0x201u : 0x202u,
                    down ? new IntPtr(1) : IntPtr.Zero,first,0x22,500,out ignored)!=IntPtr.Zero;
            },()=>Free(thread,IntPtr.Zero));
        };
    }
}
