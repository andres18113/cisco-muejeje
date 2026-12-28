// Private lab only. Never move the cursor or enqueue global input.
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
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Box rect);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h,ref Point point);
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref Point point);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint id,ref Gui gui);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] internal static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeoutW(IntPtr h,uint msg,
        IntPtr button,IntPtr point,uint flags,uint ms,out UIntPtr result);

    internal static bool Free(uint thread,IntPtr active) {
        var gui = new Gui { Size = Marshal.SizeOf(typeof(Gui)) };
        return thread != 0 && GetGUIThreadInfo(thread,ref gui) && gui.Capture == IntPtr.Zero &&
            (active == IntPtr.Zero || (gui.Menu == IntPtr.Zero &&
            gui.Move == IntPtr.Zero && (gui.Flags & ~1) == 0 && IsWindowEnabled(active)));
    }

    internal static bool Interior(int x,int y,int right,int bottom) {
        return x>0 && y>0 && x<right && y<bottom && x<=32767 && y<=32767;
    }

    static bool SameThread(IntPtr h,int pid,uint thread) {
        int owner;
        return thread != 0 && GetWindowThreadProcessId(h,out owner) == thread && owner == pid && OwnedView.SameProcess(h,pid);
    }

    static bool PointOnName(AutomationElement cell, IntPtr h,int pid,Action guard,
                            WorkspaceScope scope,WorkerDiagnostic diagnostic,out Point screen,out IntPtr packed) {
        packed=IntPtr.Zero;
        screen=new Point();
        guard();
        if (!cell.Current.IsEnabled || DeviceTable.Label(cell,pid,guard)!=scope.RecipientName) return diagnostic.Stop("identity");
        guard();
        if (!DeviceTable.Unselected(cell.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true))) return diagnostic.Stop("selection");
        guard();
        var rect=cell.Current.BoundingRectangle;
        if (rect.IsEmpty || rect.Width<6 || rect.Height<6) return diagnostic.Stop("bounds");
        screen.X=checked((int)Math.Floor(rect.Left+rect.Width/2));
        screen.Y=checked((int)Math.Floor(rect.Top+rect.Height/2));
        guard();
        if (!false.Equals(cell.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true))) return diagnostic.Stop("bounds");
        guard();
        var client=screen;
        Box bounds;
        if (!ScreenToClient(h,ref client) || !GetClientRect(h,out bounds) ||
            !Interior(client.X,client.Y,bounds.Right,bounds.Bottom)) return diagnostic.Stop("bounds");
        packed=new IntPtr((client.Y<<16)|client.X);
        return ClientToScreen(h,ref client) && client.X==screen.X && client.Y==screen.Y;
    }

    internal static void Pair(ClickFacts f,Func<bool> same,Func<bool,bool> send,Func<bool> free) {
        if (f.Bound || !same()) throw new InvalidOperationException();
        f.Stage="delivery";
        f.Bound=true;
        try { f.Down=send(true); }
        finally {
            // No provider access, sleeps or cancellation checks between the two messages.
            if (same()) f.Up=send(false);
        }
        f.CaptureFree=same() && free();
    }

    internal static Action Prepare(ClickFacts f,AutomationElement cell,IntPtr list,int pid,Action guard,WorkspaceScope scope,WorkerDiagnostic diagnostic) {
        f.Stage="thread";
        int owner;
        uint thread=GetWindowThreadProcessId(list,out owner);
        if (owner!=pid || !Free(thread,list)) { diagnostic.Stop("thread");return null; }
        Point a,b;
        IntPtr first,last;
        f.Stage="point";
        if (!PointOnName(cell,list,pid,guard,scope,diagnostic,out a,out first)) {
            diagnostic.Stop("projection"); return null;
        }
        f.Stage="recheck";
        if (!PointOnName(cell,list,pid,guard,scope,diagnostic,out b,out last) ||
            a.X!=b.X || a.Y!=b.Y || first!=last) { diagnostic.Stop("projection");return null; }
        return delegate {
            guard();
            if (!Free(thread,list) || !OwnedView.Ready(list,pid))
                throw new InvalidOperationException();
            scope.RequirePermission();
            Pair(f,()=>SameThread(list,pid,thread),delegate(bool down) {
                UIntPtr ignored;
                // SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT, without a queued retry.
                return SendMessageTimeoutW(list,down ? 0x201u : 0x202u,
                    down ? new IntPtr(1) : IntPtr.Zero,first,0x22,down ? 500u : 3500u,out ignored)!=IntPtr.Zero;
            },delegate {
                var timer=Stopwatch.StartNew();
                do {
                    if (!SameThread(list,pid,thread)) return false;
                    if (Free(thread,IntPtr.Zero)) {
                        Thread.Sleep(60);
                        return SameThread(list,pid,thread) && Free(thread,IntPtr.Zero);
                    }
                    Thread.Sleep(50);
                } while(timer.ElapsedMilliseconds<1000);
                return false;
            });
        };
    }
}
