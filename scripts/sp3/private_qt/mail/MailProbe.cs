// One Save and Receive per recipient. No values, addresses or control identifiers in output.
public sealed class MailFacts {
    public string Stage="open"; public SetupFacts Setup=new SetupFacts();
    public bool Empty,Clicked,Returned,Sender,Subject,Stable;
    public int Enabled,Save,SaveEnabled,ReceiveEnabled,SetupGroups,SetupButtons,Rows=-1,Grids,Headers,Nodes,Buttons,Receive,Compose,Configure,
        Selections,Skipped,Columns,Labels,FromColumn=-1,SubjectColumn=-1,RowReads;
}
public sealed class MailProbe {
    readonly MailFacts f=new MailFacts();
    readonly int pid;
    readonly IntPtr h;
    readonly Func<IntPtr> dialog;
    readonly Func<bool> canProceed;
    readonly Stopwatch clock=Stopwatch.StartNew();
    readonly string sender=Environment.GetEnvironmentVariable("SP3_SENDER");
    readonly string subject=Environment.GetEnvironmentVariable("SP3_SUBJECT");
    readonly string[][] batch;
    string[][] firstRows;
    AutomationElement[] firstCells;
    string selectedSubject;
    AutomationElement grid,selected,receive;
    GridPattern pattern;
    [StructLayout(LayoutKind.Sequential)] struct Point { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)] struct Box { public int L,T,R,B; }
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref Point p);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h,ref Point p);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Box b);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeoutW(IntPtr h,uint m,IntPtr button,IntPtr pos,uint flags,uint timeout,out UIntPtr result);

    MailProbe(int p,IntPtr window,Func<IntPtr> check, Func<bool> proceed,string[][] messages) {
        pid=p;h=window;dialog=check;canProceed=proceed;batch=messages;
    }
    static void Need(bool ok) { if(!ok) throw new InvalidOperationException(); }
    void Guard() {
        Need(clock.ElapsedMilliseconds<55000 && OwnedView.Ready(h,pid));
    }
    void Exact() {
        Guard(); Need(dialog()==h && canProceed()); Guard();
    }
    object Read(AutomationElement item,AutomationProperty key) {
        Guard(); return item.GetCurrentPropertyValue(key,true);
    }
    bool Public(AutomationElement item) {
        Need(item!=null && pid.Equals(Read(item,AutomationElement.ProcessIdProperty)));
        return false.Equals(Read(item,AutomationElement.IsPasswordProperty));
    }
    bool Visible(AutomationElement item) {
        return false.Equals(Read(item,AutomationElement.IsOffscreenProperty));
    }
    string Name(AutomationElement item) {
        Need(Public(item));return Read(item,AutomationElement.NameProperty) as string;
    }
    int mask;
    bool unique;
    AutomationElement[] slots;
    void Record(AutomationElement item,string name,bool group) {
        int i=MailSetup.Slot(name,group);
        if(i<0) return;
        if(slots[i]!=null) unique=false;
        slots[i]=item;
        mask|=1<<i;
    }
    void Walk(AutomationElement item,int depth) {
        Need(++f.Nodes<=380 && depth<=16);
        if (!Public(item)) { ++f.Skipped; return; }
        var kind=Read(item,AutomationElement.ControlTypeProperty);
        if(kind==ControlType.Button) {
            if (!Visible(item)) return;
            ++f.Buttons;
            string name=Name(item);Record(item,name,false);
            bool enabled=item.Current.IsEnabled;
            if(enabled) ++f.Enabled;
            if(name=="Reset" || name=="Remove" || name=="Clear") ++f.SetupButtons;
            if(name=="Save") { ++f.Save; if(enabled) ++f.SaveEnabled; }
            if (name=="Receive") { receive=item;++f.Receive;if(item.Current.IsEnabled) ++f.ReceiveEnabled; }
            if (name=="Configure Mail") ++f.Configure;
            if (name=="Compose") ++f.Compose;
            if (name=="close" || name=="X") {++f.Labels;}
            return;
        }
        if(kind==ControlType.Group && Visible(item)) {
            var label=Name(item);Record(item,label,true);
            if(label=="User Information" || label=="Server Information" || label=="Logon Information") ++f.SetupGroups;
        }
        if(kind==ControlType.Text || kind==ControlType.ComboBox || kind==ControlType.Menu || kind==ControlType.TabItem) return;
        if(kind==ControlType.Edit || kind==ControlType.Document) {
            return;
        }
        object p;
        Guard();
        if(item.TryGetCurrentPattern(GridPattern.Pattern,out p) && Visible(item)) {
            ++f.Grids;
            grid=item;pattern=(GridPattern)p;
            f.Rows=pattern.Current.RowCount;f.Columns=pattern.Current.ColumnCount;
            return;
        }
        if(kind!=ControlType.Window && kind!=ControlType.Group && kind!=ControlType.Tab &&
            kind!=ControlType.Pane && kind!=ControlType.Custom && kind!=ControlType.List &&
            kind!=ControlType.DataGrid && kind!=ControlType.Table && kind!=ControlType.Tree) return;
        var tree=TreeWalker.RawViewWalker;
        Guard();
        var child=tree.GetFirstChild(item);
        for(int i=0;child!=null;++i) {
            Need(i<128);Walk(child,depth+1);Guard();child=tree.GetNextSibling(child);
        }
    }
    void Scan() {
        Exact();mask=0;unique=true;slots=new AutomationElement[10];f.Nodes=f.Skipped=f.Buttons=f.Receive=f.Compose=f.Configure=f.Grids=f.Labels=f.Columns=0;
        f.Rows=-1;grid=receive=null; f.Enabled=f.Save=f.SaveEnabled=f.ReceiveEnabled=f.SetupGroups=f.SetupButtons=0;
        var root=AutomationElement.FromHandle(h);
        Need(Public(root) && root.Current.NativeWindowHandle==h.ToInt32());
        Walk(root,0);
    }
    void CommitSetup() {
        AutomationElement[] first=null;
        AutomationElement table=null;
        System.Windows.Rect box=System.Windows.Rect.Empty;
        InvokePattern action=null;
        Need(MailSetup.Cycle(f.Setup,delegate {
            f.Setup.Stage="mask";
            Need(unique && mask==1023 && f.Save==1 && f.SaveEnabled==1 && f.ReceiveEnabled==0 &&
                 f.SetupGroups==3 && f.SetupButtons==3 && f.Rows==0 && Browser());
            first=slots; table=grid;
            f.Setup.Stage="bounds";
            box=first[3].Current.BoundingRectangle;
            Need(!box.IsEmpty && box.Width>5 && box.Height>5 &&
                AutomationElement.FromHandle(h).Current.BoundingRectangle.Contains(box));
            return true;
        },()=>Ask("save"),delegate {
            Scan();
            f.Setup.Stage="match";
            Need(Browser() && f.Rows==0 && unique && mask==1023 && Automation.Compare(table,grid));
            for(int i=0;i<slots.Length;i++) Need(Automation.Compare(first[i],slots[i]));
            f.Setup.Stage="pattern";
            object p;
            Need(MailSetup.Accept(mask,unique,slots[3].Current.BoundingRectangle==box,
                f.SaveEnabled==1,f.ReceiveEnabled!=0,slots[3].TryGetCurrentPattern(InvokePattern.Pattern,out p)));
            action=(InvokePattern)p;
            Exact();
            Need(Public(slots[3]) && Visible(slots[3]) && slots[3].Current.IsEnabled &&
                Name(slots[3])=="Save" && slots[3].Current.ControlType==ControlType.Button &&
                slots[3].Current.BoundingRectangle==box && !receive.Current.IsEnabled && pattern.Current.RowCount==0);
            Exact();
            return true;
        },delegate {
            action.Invoke();
        },delegate {
            AutomationElement previous=null,button=null;
            for(int j=0;j<6;j++) {
                Thread.Sleep(250);
                Scan();
                if(!Browser() || f.Rows!=0 || !unique || mask!=896 || f.ReceiveEnabled!=1 || !grid.Current.IsEnabled) {
                    previous=null;continue;
                }
                if(previous!=null && Automation.Compare(previous,grid) && Automation.Compare(button,receive)) return true;
                previous=grid;button=receive;
            }
            return false;
        }));
    }
    bool Browser() {
        return f.Grids==1 && f.Columns==3 && f.Receive==1 && f.Compose==1 && f.Configure==1;
    }
    void Headers() {
        object table;
        Guard();
        if(grid.TryGetCurrentPattern(TablePattern.Pattern,out table)) {
            var items=((TablePattern)table).Current.GetColumnHeaders();
            if(items==null || items.Length==0) return;
            Need(items.Length==3);
            string[] expected={"From","Subject","Received"};
            for(int i=0;i<3;++i) if(Name(items[i])==expected[i]) ++f.Headers;
            Need(f.Headers==3);
        }
    }
    bool Ask(string phase) {
        Exact();
        Console.Out.WriteLine(phase);Console.Out.Flush();
        string response=Console.In.ReadLine();
        Exact();return response=="allow";
    }
    // UI order is chosen by Packet Tracer. Match whole pairs with multiplicity,
    // then require each position and its control identity to remain unchanged.
    internal static bool Matches(string[][] expected,string[][] rows,string[][] previous) {
        if(expected==null || rows==null || expected.Length<1 || expected.Length>32 ||
            rows.Length!=expected.Length || (previous!=null && previous.Length!=rows.Length)) return false;
        bool[] used=new bool[rows.Length];
        for(int i=0;i<rows.Length;i++) {
            if(previous!=null && (previous[i][0]!=rows[i][0] || previous[i][1]!=rows[i][1])) return false;
            int j=0;
            while(j<expected.Length && (used[j] || expected[j][0]!=rows[i][0] || expected[j][1]!=rows[i][1])) j++;
            if(j==expected.Length) return false;
            used[j]=true;
        }
        return true;
    }
    bool BatchRows() {
        int n=batch.Length;
        if(f.Rows!=n || pattern.Current.ColumnCount!=3) return false;
        var rows=new string[n][];
        var cells=new AutomationElement[2*n];
        for(int i=0;i<n;i++) {
            var from=cells[2*i]=DeviceTable.Cell(grid,pattern,i,0,pid,Guard,false);
            var sub=cells[2*i+1]=DeviceTable.Cell(grid,pattern,i,1,pid,Guard,false);
            Need(!Automation.Compare(from,sub));
            rows[i]=new string[]{Name(from),Name(sub)};
            if(firstCells!=null) Need(Automation.Compare(firstCells[2*i],from) &&
                                     Automation.Compare(firstCells[2*i+1],sub));
            if(selected==null && Visible(from) && Visible(sub)) {
                selected=sub;selectedSubject=rows[i][1];
            }
        }
        if(!Matches(batch,rows,firstRows) || selected==null) return false;
        Exact();
        Need(pattern.Current.RowCount==n && pattern.Current.ColumnCount==3);
        firstRows=rows;firstCells=cells;
        f.Sender=f.Subject=true;f.FromColumn=0;f.SubjectColumn=1;
        ++f.RowReads;
        return true;
    }
    bool Row() {
        Exact(); Need(Public(grid) && Visible(grid));
        f.Rows=pattern.Current.RowCount;
        if(batch!=null) return BatchRows();
        if(f.Rows!=1 || pattern.Current.ColumnCount!=3) return false;
        var from=DeviceTable.Cell(grid,pattern,0,0,pid,Guard);
        var sub=DeviceTable.Cell(grid,pattern,0,1,pid,Guard);
        Need(!Automation.Compare(from,sub));
        f.Sender=Name(from)==sender; f.Subject=Name(sub)==subject;
        if(f.Sender) f.FromColumn=0;
        if(f.Subject) f.SubjectColumn=1;
        if(!f.Sender || !f.Subject) return false;
        if(selected!=null) Need(Automation.Compare(selected,sub));
        selected=sub;
        ++f.RowReads;
        return pattern.Current.RowCount==1;
    }
    IntPtr Center() {
        Need(Public(selected) && Visible(selected) && Name(selected)==(batch==null ? subject : selectedSubject)
             && selected.Current.IsEnabled);
        var rect=selected.Current.BoundingRectangle;
        var area=grid.Current.BoundingRectangle;
        Need(!rect.IsEmpty && rect.Width>=6 && rect.Height>=6);
        Point pt=new Point{X=checked((int)(rect.Left+rect.Width/2)),Y=checked((int)(rect.Top+rect.Height/2))};
        Need(area.Contains(pt.X,pt.Y));
        return ClientPoint(rect);
    }
    IntPtr ClientPoint(System.Windows.Rect rect) {
        Point pt=new Point{X=checked((int)(rect.Left+rect.Width/2)),Y=checked((int)(rect.Top+rect.Height/2))};
        Point p=pt; Box box;
        Need(ScreenToClient(h,ref p));Need(GetClientRect(h,out box));
        Need(DirectedName.Interior(p.X,p.Y,box.R,box.B));
        IntPtr result=new IntPtr(p.X|(p.Y<<16));
        Need(ClientToScreen(h,ref p) && p.X==pt.X && p.Y==pt.Y);
        return result;
    }
    void ClickRow() {
        IntPtr point=Center();
        int owner; uint tid=GetWindowThreadProcessId(h,out owner);
        Need(owner==pid && tid!=0 && DirectedName.Free(tid,h));
        Need(Row() && point==Center() && f.Selections==0);
        Exact();
        var click=new ClickFacts(); ++f.Selections;
        DirectedName.Pair(click,()=>OwnedView.SameProcess(h,pid),delegate(bool down) {
            UIntPtr reply;
            return SendMessageTimeoutW(h,down?0x201u:0x202u,down?new IntPtr(1):IntPtr.Zero,point,0x22,2500,out reply)!=IntPtr.Zero;
        },()=>DirectedName.Free(tid,IntPtr.Zero));
        Need(click.Up && click.Down && click.CaptureFree);
    }
    void Execute() {
        Need(batch!=null ? batch.Length>=1 && batch.Length<=32 :
             !String.IsNullOrEmpty(sender) && !String.IsNullOrEmpty(subject));
        f.Stage="browser";
        for(int i=0;i<4;++i) { Thread.Sleep(350);Scan();if(Browser()) break; }
        Need(Browser() && f.Rows==0);
        f.Stage="setup";CommitSetup();
        Need(Browser() && f.Save==0 && f.SetupGroups==0 && f.SetupButtons==0 &&
            f.ReceiveEnabled==1 && f.Rows==0 && grid.Current.IsEnabled);
        f.Stage="baseline";
        Headers();
        Need(f.Rows==0 && Ask("baseline"));
        Need(pattern.Current.RowCount==0); f.Empty=true;
        f.Stage="receive";
        Need(Public(receive) && Visible(receive) && Name(receive)=="Receive" && receive.Current.IsEnabled);
        var action=(InvokePattern)receive.GetCurrentPattern(InvokePattern.Pattern);
        Exact(); Need(!f.Clicked && pattern.Current.RowCount==0 && receive.Current.IsEnabled);
        f.Clicked=true; action.Invoke(); f.Returned=true;
        f.Stage="poll";
        for(int i=0;i<48;++i) {
            Thread.Sleep(250);
            Guard();
            Need(canProceed());
            f.Rows=pattern.Current.RowCount;
            if(batch==null ? f.Rows!=0 : f.Rows>=batch.Length) break;
        }
        f.Stage="row";bool row=Row();
        if(row && f.SaveEnabled==0 && grid.Current.IsEnabled) {
            f.Stage="select"; ClickRow();
            Thread.Sleep(600); f.Stable=Row();
        }
        f.Stage="post"; Need(Ask("fetched"));
        if(row) f.Stable=Row() && f.Stable;
        f.Stage="complete";
    }
    internal static MailFacts Run(int pid,IntPtr h,Func<IntPtr> dialog,Func<bool> canProceed,string[][] batch=null) {
        var probe=new MailProbe(pid,h,dialog,canProceed,batch);
        try {probe.Execute();} catch(Exception) { /* Only bounded stage facts leave the worker. */ }
        return probe.f;
    }
}
