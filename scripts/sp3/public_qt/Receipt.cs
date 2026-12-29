// Compiled with the existing directed Qt worker on the owned non-input desktop.
// The public MCP request never supplies this child protocol or native handles.
internal sealed partial class WorkspaceScope {
    static void RequireBatch(bool ok) {
        if(!ok) throw new InvalidOperationException();
    }

    // Delimiters are outside all accepted fields. No body, credential, script,
    // path or control identifier travels in the batch.
    internal static WorkspaceScope ForBatch(string raw,int pid,long ticks,long document,long log,Func<bool> proceed) {
        RequireBatch(raw!=null && raw.Length<=16384);
        var fields=raw.Split('|');
        RequireBatch(fields.Length==4 && System.Text.RegularExpressions.Regex.IsMatch(fields[0],@"\A[0-9a-f]{32}\z"));
        var devices=new Dictionary<string,string>(StringComparer.Ordinal);
        int pcs=0,servers=0;
        foreach(string row in fields[2].Split(';')) {
            var pair=row.Split('=');
            RequireBatch(pair.Length==2 && devices.Count<32 &&
                System.Text.RegularExpressions.Regex.IsMatch(pair[0],@"\A[A-Z0-9][A-Z0-9-]{0,95}\z") &&
                System.Text.RegularExpressions.Regex.IsMatch(pair[1],@"\A(?:PC-PT|Server-PT|IE-2000|1941|2911|2960-24TT|3560-24PS)\z"));
            devices.Add(pair[0],pair[1]);
            if(pair[1]=="PC-PT") pcs++;
            if(pair[1]=="Server-PT") servers++;
        }
        string model;
        RequireBatch(pcs>=2 && servers==1 && devices.TryGetValue(fields[1],out model) && model=="PC-PT");
        var messages=fields[3].Split(';');
        RequireBatch(messages.Length>=1 && messages.Length<=32);
        var expected=new string[messages.Length][];
        for(int i=0;i<messages.Length;i++) {
            var pair=messages[i].Split('=');
            RequireBatch(pair.Length==2 &&
                System.Text.RegularExpressions.Regex.IsMatch(pair[0],@"\Auser[0-9]{2}@[a-z0-9][a-z0-9.-]{0,252}\z") &&
                System.Text.RegularExpressions.Regex.IsMatch(pair[1],@"\A(?:Connectivity Test\.?|SP3 Mail [0-9]{6})\z"));
            expected[i]=pair;
        }
        // Bind the challenge to this invocation and every expected value,
        // including repeated messages. The exact digest is checked by the parent.
        using(var hash=System.Security.Cryptography.SHA256.Create()) {
            string bound=String.Format(System.Globalization.CultureInfo.InvariantCulture,
                "{0}|{1}|{2}|{3}|{4}",pid,ticks,document,log,raw);
            var digest=hash.ComputeHash(System.Text.Encoding.ASCII.GetBytes(bound));
            string profile="B"+BitConverter.ToString(digest).Replace("-","").ToLowerInvariant();
            return new WorkspaceScope(fields[1],null,profile,proceed,devices) { Batch=expected };
        }
    }
}

public sealed partial class ClickResult {
    public WindowFacts Window { get { return Diagnostic.Window; } }
}

public static class PublicReceipt {
    public static ClickResult Run(int pid,long ticks,long document,long log) {
        var result=new ClickResult();
        var diagnostic=result.Diagnostic;
        diagnostic.Window=new WindowFacts { SelectionRejected=()=>diagnostic.Stop("selection") };
        try {
            diagnostic.Step("profile");
            string path=Environment.GetEnvironmentVariable("SP3_CANCEL_PATH");
            var scope=WorkspaceScope.ForBatch(Environment.GetEnvironmentVariable("SP3_BATCH"),pid,ticks,document,log,
                ()=>Configured.Active(path,diagnostic,System.IO.File.GetAttributes));
            diagnostic.Profile=scope.Profile;
            Configured.BindAndAuthorize(pid,ticks,document,log,scope,diagnostic,false);
            Recipient.Click(pid,ticks,document,log,scope,result);
        } catch(Exception error) { diagnostic.Capture(error); }
        return result;
    }
}

// The wheel path exists only in this compilation. Observe the actual full rows
// after every notch. Never infer a row count from a wheel setting or a delay.
internal sealed class VisibleRows {
    internal int First=-1,Last=-1;
    internal uint Selection;
    internal bool SelectionKnown=true;
    internal System.Windows.Rect Area,Client;
    internal System.Windows.Rect[] Positions;
    internal bool Valid(int count) { return First>=0 && First<=Last && Last<count; }
    internal bool Includes(int row) { return First<=row && row<=Last; }
}

public static partial class ListProbe {
    static bool SameSelection(WindowFacts facts,VisibleRows rows,uint prior) {
        if(rows.SelectionKnown && rows.Selection==prior && (prior & (1u<<facts.Row))==0) return true;
        if(facts.SelectionRejected!=null) facts.SelectionRejected();
        return false;
    }

    internal static bool AdvanceRows(WindowFacts facts,int count,Func<VisibleRows> observe,
                                     Func<VisibleRows,int,Func<bool>> prepare,Action settle) {
        Require(count>0 && count<=32 && facts.Row>=0 && facts.Row<count &&
                facts.Clipped==1 && (facts.Reveal=="none" || facts.Reveal=="maximize") &&
                facts.Steps==0 && facts.Changed==0 && facts.First==-1 && facts.Last==-1);
        var before=observe();
        while(facts.Steps<count && before.Valid(count)) {
            facts.First=before.First;facts.Last=before.Last;
            if(!SameSelection(facts,before,before.Selection)) return false;
            // Horizontal clipping and ambiguous geometry cannot justify a wheel.
            if(before.Includes(facts.Row)) return false;
            bool down=facts.Row>before.Last;
            var send=prepare(before,down ? -120 : 120);
            if(send==null) return false;
            ++facts.Steps;
            if(!send()) return false;
            settle();
            var after=observe();
            if(!after.Valid(count) || !SameSelection(facts,after,before.Selection) ||
               after.Client!=before.Client || after.Area!=before.Area) return false;
            // Do not correct an overshoot in the other direction or issue a
            // second notch when the first has no confirmed forward progress.
            if(down ? after.First<before.First || after.Last<=before.Last || after.First>facts.Row :
                      after.Last>before.Last || after.First>=before.First || after.Last<facts.Row)
                return false;
            ++facts.Changed;
            if(after.Includes(facts.Row)) return true;
            before=after;
        }
        return false;
    }

    static partial void MoveRows(WindowFacts facts,TableFacts table,AutomationElement node,GridPattern grid,
                                 IntPtr list,int pid,Action guard,Action owner,ref bool exposed) {
        int count=table.Rows,row=facts.Row;
        Require(table.NameCells.Length==count && table.Names.Length==count);
        Action identity=delegate {
            owner();
            Require(grid.Current.RowCount==count && grid.Current.ColumnCount==table.Columns);
            var name=DeviceTable.Cell(node,grid,row,0,pid,guard,false);
            var model=DeviceTable.Cell(node,grid,row,1,pid,guard,false);
            Require(Automation.Compare(name,table.NameCells[row]) &&
                    DeviceTable.Label(name,pid,guard)==table.Names[row] &&
                    DeviceTable.Label(model,pid,guard)=="PC-PT");
        };
        exposed=AdvanceRows(facts,count,delegate {
            identity();
            return DirectedName.ReadRows(facts,table,node,list,pid,guard);
        },delegate(VisibleRows before,int delta) {
            identity();
            return DirectedName.Wheel(table,node,grid,before,list,pid,guard,owner,delta);
        },()=>Thread.Sleep(100));
        if(!exposed) return;
        identity();
        var column=DeviceTable.Cell(node,grid,row,1,pid,guard);
        exposed=DirectedName.VisibleInList(table.NameCells[row],node,list,pid,guard) &&
                DirectedName.VisibleInList(column,node,list,pid,guard);
    }
}

public static partial class DirectedName {
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent,IntPtr child);

    // The complete inventory scan already pinned these elements. During motion
    // read geometry and selection only. Rebind the target and anchor separately.
    internal static VisibleRows ReadRows(WindowFacts facts,TableFacts table,AutomationElement node,
                                         IntPtr list,int pid,Action guard) {
        var band=new VisibleRows { Positions=new System.Windows.Rect[table.Rows] };
        band.Area=TableArea(node,list,pid,guard,out band.Client);
        for(int i=0;i<table.Rows;i++) {
            guard();
            var cell=table.NameCells[i];
            var rect=band.Positions[i]=cell.Current.BoundingRectangle;
            if(!InsideTable(rect,band.Area,band.Client)) continue;
            object hidden=cell.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true);
            if(true.Equals(hidden)) continue;
            DeviceTable.RequireVisible(hidden);
            if(band.First<0) band.First=i;
            else if(i!=band.Last+1 || rect.Top<band.Positions[band.Last].Bottom-1)
                throw new DeviceTable.HiddenCell();
            band.Last=i;
        }
        // Keep a valid interval even if a provider cannot prove selection on a
        // non-PC row. Missing observations never mean "not selected".
        if(!band.Valid(table.Rows)) return band;
        if(facts.Steps==0) { facts.First=band.First;facts.Last=band.Last; }
        for(int i=0;i<table.Rows;i++) {
            guard();
            var cell=table.NameCells[i];
            object selected=cell.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true);
            if(!(selected is bool)) {
                object pattern;
                if(!cell.TryGetCurrentPattern(SelectionItemPattern.Pattern,out pattern)) {
                    band.SelectionKnown=false;break;
                }
                selected=((SelectionItemPattern)pattern).Current.IsSelected;
            }
            if((bool)selected) band.Selection|=1u<<i;
        }
        guard();
        return band;
    }

    internal static IntPtr ScreenPoint(int x,int y) {
        if(x<short.MinValue || x>short.MaxValue || y<short.MinValue || y>short.MaxValue)
            throw new DeviceTable.HiddenCell();
        return new IntPtr((x&0xffff)|(y<<16));
    }

    internal static bool WheelCenter(System.Windows.Rect cell,System.Windows.Rect table,System.Windows.Rect client) {
        if(!InsideTable(cell,table,client)) return false;
        // Keep the anchor clear of the header and the bottom horizontal bar.
        double y=Math.Floor(cell.Top+cell.Height/2);
        return y>=table.Top+cell.Height && y<=table.Bottom-cell.Height;
    }

    static bool WheelOwner(IntPtr list,int pid,uint thread) {
        var gui=new Gui { Size=Marshal.SizeOf(typeof(Gui)) };
        return SameThread(list,pid,thread) && OwnedView.Ready(list,pid) &&
            GetGUIThreadInfo(thread,ref gui) && gui.Active==list && gui.Capture==IntPtr.Zero &&
            gui.Menu==IntPtr.Zero && gui.Move==IntPtr.Zero && (gui.Flags & ~1)==0 &&
            (gui.Focus==list || (gui.Focus!=IntPtr.Zero && IsChild(list,gui.Focus) &&
                SameThread(gui.Focus,pid,thread)));
    }

    internal static Func<bool> Wheel(TableFacts table,AutomationElement node,GridPattern grid,VisibleRows band,
                                     IntPtr list,int pid,Action guard,Action owner,int delta) {
        if(delta!=120 && delta!=-120) throw new InvalidOperationException();
        int index=(band.First+band.Last)/2;
        var item=DeviceTable.Cell(node,grid,index,0,pid,guard);
        if(!Automation.Compare(table.NameCells[index],item) || !item.Current.IsEnabled ||
            DeviceTable.Label(item,pid,guard)!=table.Names[index]) return null;
        System.Windows.Rect client;
        var area=TableArea(node,list,pid,guard,out client);
        var cell=item.Current.BoundingRectangle;
        if(area!=band.Area || client!=band.Client || cell!=band.Positions[index] ||
           !WheelCenter(cell,area,client)) return null;
        var point=new Point {
            X=checked((int)Math.Floor(cell.Left+cell.Width/2)),
            Y=checked((int)Math.Floor(cell.Top+cell.Height/2))
        };
        var local=point;
        Box bounds;
        if(!ScreenToClient(list,ref local) || !GetClientRect(list,out bounds) ||
           !Interior(local.X,local.Y,bounds.Right,bounds.Bottom) || !ClientToScreen(list,ref local) ||
           point.X!=local.X || point.Y!=local.Y) return null;

        // WM_MOUSEWHEEL carries signed screen coordinates, unlike the later
        // button pair. Only the owned list HWND receives this synchronous notch.
        var position=ScreenPoint(point.X,point.Y);
        var amount=new IntPtr(delta<<16);
        int process;
        uint thread=GetWindowThreadProcessId(list,out process);
        owner();
        if(item.Current.BoundingRectangle!=cell || node.Current.BoundingRectangle!=area) return null;
        guard();
        if(process!=pid || !WheelOwner(list,pid,thread)) return null;
        return delegate {
            UIntPtr reply;
            return SendMessageTimeoutW(list,0x020au,amount,position,0x22,1000,out reply)!=IntPtr.Zero &&
                   reply==UIntPtr.Zero && WheelOwner(list,pid,thread);
        };
    }
}
