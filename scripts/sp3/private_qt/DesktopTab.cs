// Compiled with discovery20's private OwnedView. The caller owns dialog closure.
public sealed partial class TabFacts {
    public string Stage="root";
    public int Labels;
    public string Release="none";
    public bool Paired;
    public int GroupItems, ButtonSkipped;
    public int Nodes, Tabs, Desktop, Buttons, Matches, Ids, Names, Help, Invokable, Excluded;
    public bool Prior, Attempted, Selected, RestoreAttempted, Restored;
}

public sealed partial class DesktopTab {
    readonly TabFacts facts = new TabFacts();
    readonly Stopwatch timer = Stopwatch.StartNew();
    readonly int pid;
    readonly IntPtr handle;
    readonly Func<IntPtr> dialog;
    AutomationElement target, group, prior;
    bool cleanup;
    AutomationElement buttonParent, labelParent;
    readonly WorkspaceScope scope;
    readonly WorkerDiagnostic diagnostic;
    // Empty launchers omit all three partial methods at compile time.
    partial void MarkButton(AutomationElement item);
    partial void MarkLabel(AutomationElement item);
    partial void ObserveMailbox();

    DesktopTab(int p,IntPtr h,Func<IntPtr> check,WorkspaceScope selected,WorkerDiagnostic detail) {
        pid=p; handle=h; dialog=check; scope=selected; diagnostic=detail;
    }

    static void Require(bool ok) {
        if (!ok) throw new InvalidOperationException();
    }
    void Guard() {
        if (timer.ElapsedMilliseconds >= (cleanup ? 6500 : 4500)) throw new TimeoutException();
        Require(OwnedView.Ready(handle,pid));
    }
    void Exact() {
        Guard();
        Require(dialog()==handle);
        Guard();
    }
    object Read(AutomationElement item,AutomationProperty property) {
        Guard();
        return item.GetCurrentPropertyValue(property,true);
    }
    bool Public(AutomationElement item) {
        Require(item!=null && pid.Equals(Read(item,AutomationElement.ProcessIdProperty)));
        return false.Equals(Read(item,AutomationElement.IsPasswordProperty));
    }
    bool Visible(AutomationElement item) {
        return false.Equals(Read(item,AutomationElement.IsOffscreenProperty)) &&
            true.Equals(Read(item,AutomationElement.IsEnabledProperty));
    }
    void Button(AutomationElement item) {
        ++facts.Buttons;
        string id=Read(item,AutomationElement.AutomationIdProperty) as string;
        bool key=id!=null && (id=="EmailBtn" || id.EndsWith(".EmailBtn",StringComparison.Ordinal));
        bool name="Email".Equals(Read(item,AutomationElement.NameProperty));
        bool help="Open the Email application.".Equals(Read(item,AutomationElement.HelpTextProperty));
        if (!key && !name && !help) return;
        ++facts.Matches;
        if (key) { ++facts.Ids; MarkButton(item); buttonParent=TreeWalker.RawViewWalker.GetParent(item); }
        if (name) ++facts.Names;
        if (help) ++facts.Help;
        if (true.Equals(Read(item,AutomationElement.IsInvokePatternAvailableProperty))) ++facts.Invokable;
    }
    void Walk(AutomationElement node,int depth,bool buttons) {
        Require(depth<=12 && ++facts.Nodes<=640);
        if (!Public(node)) { ++facts.Excluded; if (buttons) ++facts.ButtonSkipped; return; }
        var type=Read(node,AutomationElement.ControlTypeProperty);
        if (type==ControlType.Text && buttons) {
            string id=Read(node,AutomationElement.AutomationIdProperty) as string;
            if (id!=null && (id=="EmailLbl" || id.EndsWith(".EmailLbl",StringComparison.Ordinal)) &&
                Visible(node) && "Email".Equals(Read(node,AutomationElement.NameProperty))) {
                ++facts.Labels; MarkLabel(node);
                labelParent=TreeWalker.RawViewWalker.GetParent(node);
            }
            return;
        }
        if (type==ControlType.Button) {
            if (buttons && Visible(node)) Button(node);
            return;
        }
        if (type==ControlType.TabItem) {
            if (!buttons && Visible(node)) {
                ++facts.Tabs;
                if ("Desktop".Equals(Read(node,AutomationElement.NameProperty))) {
                    ++facts.Desktop;
                    target=node;
                }
            }
            return;
        }
        if (type!=ControlType.Pane && type!=ControlType.Custom && type!=ControlType.Group &&
            type!=ControlType.Tab && !(depth==0 && type==ControlType.Window)) return;
        Guard();
        var walker=TreeWalker.RawViewWalker;
        var child=walker.GetFirstChild(node);
        for (int i=0; child!=null; ++i) {
            Require(i<96);
            Walk(child,depth+1,buttons);
            Guard();
            child=walker.GetNextSibling(child);
        }
    }
    SelectionItemPattern Tab(AutomationElement item) {
        Require(Public(item) && Visible(item) && Read(item,AutomationElement.ControlTypeProperty)==ControlType.TabItem);
        if (Automation.Compare(item,target)) Require("Desktop".Equals(Read(item,AutomationElement.NameProperty)));
        Guard();
        var pattern=(SelectionItemPattern)item.GetCurrentPattern(SelectionItemPattern.Pattern);
        Guard();
        var container=TreeWalker.RawViewWalker.GetParent(item);
        Guard();
        Require(Automation.Compare(container,pattern.Current.SelectionContainer));
        Require(Public(container) && Visible(container) && Read(container,AutomationElement.ControlTypeProperty)==ControlType.Tab);
        if (group==null) group=container;
        else Require(Automation.Compare(group,container));
        return pattern;
    }
    AutomationElement Current() {
        Exact();
        var desktop=Tab(target);
        Guard();
        var walker=TreeWalker.RawViewWalker;
        int count=0, named=0;
        AutomationElement choice=null;
        bool sawTarget=false, sawPrior=false;
        var item=walker.GetFirstChild(group);
        while (item!=null) {
            Require(++count<=5);
            var pattern=Tab(item);
            if (prior==null) facts.GroupItems=count;
            bool same=Automation.Compare(item,target);
            if ("Desktop".Equals(Read(item,AutomationElement.NameProperty))) {
                Require(same && !sawTarget);
                ++named;
            }
            if (same) sawTarget=true;
            if (prior!=null && Automation.Compare(item,prior)) sawPrior=true;
            Guard();
            if (pattern.Current.IsSelected) {
                Require(choice==null);
                choice=item;
            }
            Guard();
            item=walker.GetNextSibling(item);
        }
        Require(count==5 && named==1 && sawTarget && (prior==null || sawPrior) && choice!=null);
        Guard();
        Require(desktop.Current.IsSelected==Automation.Compare(choice,target));
        if (prior!=null) Require(Tab(prior).Current.IsSelected==Automation.Compare(choice,prior));
        Exact();
        return choice;
    }
    void Select(AutomationElement item,bool restoring) {
        var pattern=Tab(item);
        Exact();
        Require(!pattern.Current.IsSelected);
        Exact();
        if (!restoring) scope.RequirePermission();
        if (restoring) facts.RestoreAttempted=true;
        else facts.Attempted=true;
        pattern.Select();
        Thread.Sleep(150);
    }
    AutomationElement Root() {
        Exact();
        var root=AutomationElement.FromHandle(handle);
        Require(Public(root) && Visible(root) && root.Current.NativeWindowHandle==handle.ToInt32());
        return root;
    }
    void Observe() {
        try {
            var root=Root();
            facts.Stage="tabs";
            Walk(root,0,false);
            Require(facts.Desktop==1 && facts.Tabs==5);
            facts.Stage="prior";
            prior=Current();
            facts.Prior=true;
            Require(Automation.Compare(prior,Current()));
            if (!Automation.Compare(prior,target)) {
                facts.Stage="select";
                Select(target,false);
            }
            facts.Stage="readback";
            Require(Automation.Compare(target,Current()));
            facts.Selected=true;
            facts.Stage="buttons";
            Walk(Root(),0,true);
            Require(Automation.Compare(target,Current()));
            facts.Paired=facts.Ids==1 && facts.Labels==1 && buttonParent!=null && labelParent!=null &&
                Public(buttonParent) && Public(labelParent) && Automation.Compare(buttonParent,labelParent);
            facts.Stage="observed";
            ObserveMailbox();
        } catch (TimeoutException) { facts.Stage="timeout"; diagnostic.Stop("timeout"); }
          catch (Exception error) { diagnostic.Capture(error); }
        finally {
            diagnostic.Step("tab_release");
            cleanup=true;
            timer.Restart();
            if (facts.Prior) {
                try {
                    facts.Release="original";
                    var selected=Current();
                    if (facts.Attempted && Automation.Compare(selected,target)) {
                        facts.Release="select";
                        Select(prior,true);
                    }
                    if (!facts.Attempted || facts.RestoreAttempted) {
                        facts.Release="settle";
                        for (int i=0; i<10; i++) {
                            var actual=Current();
                            if (Automation.Compare(actual,prior)) {
                                Thread.Sleep(100);
                                if (Automation.Compare(prior,Current())) {
                                    facts.Restored=true;
                                    facts.Release="confirmed";
                                    break;
                                }
                            } else Require(Automation.Compare(actual,target));
                            Thread.Sleep(150);
                        }
                    }
                } catch (TimeoutException) { facts.Release="timeout"; }
                  catch (Exception) { facts.Restored=false; }
                if (!facts.Restored) diagnostic.Stop("release");
            }
        }
    }
    internal static TabFacts Probe(int pid,IntPtr h,Func<IntPtr> check,WorkspaceScope scope,WorkerDiagnostic diagnostic) {
        var probe=new DesktopTab(pid,h,check,scope,diagnostic);
        probe.Observe();
        return probe.facts;
    }
}
