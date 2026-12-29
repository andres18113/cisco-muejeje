// Compiled only by the configured worker. Its parent owns the private
// desktop, the challenge channel and the lifetime of the child process.
internal sealed partial class WorkspaceScope {
    bool requested;
    internal static WorkspaceScope Configured(string profile,Func<bool> active) {
        switch (profile) {
        case "A1-reply":
        case "A1":
            var a1=new Dictionary<string,string>(StringComparer.Ordinal) {
                    {"HQ-DEFAULT-ACCESS-SW-01", "IE-2000"},
                    {"HQ-DEFAULT-PC-01", "PC-PT"}, {"HQ-DEFAULT-PC-02", "PC-PT"},
                    {"HQ-DEFAULT-SERVER-01", "Server-PT"}
                };
            return profile=="A1" ?
                new WorkspaceScope("HQ-DEFAULT-PC-02", "user01", profile, active, a1) :
                new WorkspaceScope("HQ-DEFAULT-PC-01", "user02", profile, active, a1);
        case "A2":
            return new WorkspaceScope("HQ-HQ-A-LAB-PC-01", "user04", profile, active,
                new Dictionary<string,string>(StringComparer.Ordinal) {
                    {"HQ-EDGE-RTR-01", "1941"},
                    {"HQ-HQ-A-LAB-PC-01", "PC-PT"}, {"HQ-HQ-A-LAB-PC-02", "PC-PT"},
                    {"HQ-HQ-A-LAB-PC-03", "PC-PT"}, {"HQ-HQ-A-LAB-PC-04", "PC-PT"},
                    {"HQ-HQ-A-LAB-PC-05", "PC-PT"}, {"HQ-HQ-A-LAB-PC-06", "PC-PT"},
                    {"HQ-HQ-A-LAB-SERVER-01", "Server-PT"},
                    {"HQ-LAB-ACCESS-SW-01", "2960-24TT"}
                });
        case "A3":
            return new WorkspaceScope("BR1-DEFAULT-PC-01", "user07", profile, active,
                new Dictionary<string,string>(StringComparer.Ordinal) {
                    {"BR1-DEFAULT-ACCESS-SW-01", "IE-2000"},
                    {"BR1-DEFAULT-PC-01", "PC-PT"}, {"BR1-DEFAULT-PC-02", "PC-PT"},
                    {"BR1-DEFAULT-PC-03", "PC-PT"}, {"BR1-EDGE-RTR-01", "2911"},
                    {"BR2-DEFAULT-ACCESS-SW-01", "IE-2000"},
                    {"BR2-DEFAULT-PC-01", "PC-PT"}, {"BR2-DEFAULT-PC-02", "PC-PT"},
                    {"BR2-DEFAULT-PC-03", "PC-PT"}, {"BR2-EDGE-RTR-01", "1941"},
                    {"HQ-DEFAULT-ACCESS-SW-01", "2960-24TT"},
                    {"HQ-DEFAULT-PC-01", "PC-PT"}, {"HQ-DEFAULT-PC-02", "PC-PT"},
                    {"HQ-DEFAULT-PC-03", "PC-PT"}, {"HQ-DEFAULT-SERVER-01", "Server-PT"},
                    {"HQ-EDGE-RTR-01", "1941"}
                });
        default: throw new InvalidOperationException();
        }
    }
    internal void Authorize(Func<string,string> exchange,bool inspect=false) {
        if (requested || Profile==null || !active()) throw new InvalidOperationException();
        requested=true;
        string profile=Profile;
        if (exchange(inspect ? "inspect:" + profile : "authorize:" + profile)!="allow" || !active())
            throw new InvalidOperationException();
        Inspection=inspect;
        allowed=true;
    }
}

public sealed partial class TabFacts {
    public bool EmailAttempted, EmailReturned;
    public MailFacts Mail;
}

public sealed partial class DesktopTab {
    AutomationElement emailButton, emailLabel;
    partial void MarkButton(AutomationElement item) { emailButton=item; }
    partial void MarkLabel(AutomationElement item) { emailLabel=item; }
    void CheckEmail(AutomationElement item,ControlType type,string suffix) {
        Require(Public(item) && Visible(item) && Read(item,AutomationElement.ControlTypeProperty)==type);
        string id=Read(item,AutomationElement.AutomationIdProperty) as string;
        Require(id!=null && (id==suffix || id.EndsWith("."+suffix,StringComparison.Ordinal)));
        var parent=TreeWalker.RawViewWalker.GetParent(item);
        Require(Public(parent) && Automation.Compare(parent,buttonParent));
    }
    partial void ObserveMailbox() {
        if (scope==WorkspaceScope.Empty) return;
        diagnostic.Step("email");
        Require(!scope.Inspection);
        Require(facts.Selected && facts.Paired && facts.Matches==1 && facts.Invokable==1 && !facts.EmailAttempted);
        Require(Automation.Compare(target,Current()));
        CheckEmail(emailLabel,ControlType.Text,"EmailLbl");
        Require("Email".Equals(Read(emailLabel,AutomationElement.NameProperty)));
        CheckEmail(emailButton,ControlType.Button,"EmailBtn");
        var action=(InvokePattern)emailButton.GetCurrentPattern(InvokePattern.Pattern);
        Exact();
        scope.RequirePermission();
        facts.EmailAttempted=true;
        action.Invoke();
        facts.EmailReturned=true;
        diagnostic.Step("mail");
        facts.Mail=scope.Batch==null ?
            MailProbe.Run(pid,handle,dialog,scope.CanProceed) :
            MailProbe.Run(pid,handle,dialog,scope.CanProceed,scope.Batch);
        if (facts.Mail.Stage!="complete") diagnostic.Stop("incomplete");
    }
}

public sealed class InventoryResult {
    public ListFacts Inventory;
    public WorkerDiagnostic Diagnostic=new WorkerDiagnostic();
}

public static class Configured {
    internal static bool Active(string path,WorkerDiagnostic diagnostic,
                                Func<string,System.IO.FileAttributes> attributes) {
        try {
            if (String.IsNullOrEmpty(path) || !System.Text.RegularExpressions.Regex.IsMatch(path,@"\A[A-Za-z]:\\") ||
                System.IO.Path.GetFullPath(path)!=path || System.IO.Path.GetFileName(path)!="CANCEL")
                return diagnostic.Stop("cancel_path");
            var parent=attributes(System.IO.Path.GetDirectoryName(path));
            if ((parent & System.IO.FileAttributes.Directory)==0) return diagnostic.Stop("cancel_path");
            try { attributes(path); }
            catch (System.IO.FileNotFoundException) { return true; }
            return diagnostic.Stop("cancelled");
        } catch (UnauthorizedAccessException) { return diagnostic.Stop("cancel_access"); }
          catch (System.Security.SecurityException) { return diagnostic.Stop("cancel_access"); }
          catch (Exception) { return diagnostic.Stop("cancel_path"); }
    }
    internal static bool Expected(WorkspaceScope scope,string sender,string subject) {
        return sender!=null && subject!=null && sender.StartsWith(scope.Sender+"@",StringComparison.Ordinal) &&
            System.Text.RegularExpressions.Regex.IsMatch(sender,@"\Auser[0-9]{2}@[a-z0-9.-]{1,253}\z") &&
            System.Text.RegularExpressions.Regex.IsMatch(subject,@"\AMCP-E6-MAIL-[a-f0-9]{32}\z");
    }
    static WorkspaceScope Prepare(int pid,long ticks,long document,long log,string profile,bool inspect,
                                  WorkerDiagnostic diagnostic) {
        diagnostic.Step("profile");
        string path=Environment.GetEnvironmentVariable("SP3_CANCEL_PATH");
        var scope=WorkspaceScope.Configured(profile,()=>Active(path,diagnostic,System.IO.File.GetAttributes));
        diagnostic.Profile=scope.Profile;
        if (!inspect && !Expected(scope,Environment.GetEnvironmentVariable("SP3_SENDER"),
                      Environment.GetEnvironmentVariable("SP3_SUBJECT"))) {
            diagnostic.Stop("precondition");
            throw new InvalidOperationException();
        }
        BindAndAuthorize(pid,ticks,document,log,scope,diagnostic,inspect);
        return scope;
    }
    internal static void BindAndAuthorize(int pid,long ticks,long document,long log,
                                           WorkspaceScope scope,WorkerDiagnostic diagnostic,bool inspect) {
        diagnostic.Step("bind");
        OwnedView.Bind(pid,ticks,new IntPtr(document),new IntPtr(log));
        diagnostic.Step("authorize");
        scope.Authorize(delegate(string request) {
            Console.Out.WriteLine(request);
            Console.Out.Flush();
            string reply=Console.In.ReadLine();
            if (reply!="allow") diagnostic.Stop("denied");
            return reply;
        },inspect);
    }

    public static InventoryResult Inspect(int pid,long ticks,long document,long log,string profile) {
        var result=new InventoryResult();
        var diagnostic=result.Diagnostic;
        try {
            var scope=Prepare(pid,ticks,document,log,profile,true,diagnostic);
            var list=ListProbe.Observe(pid,ticks,document,log,null,null,scope,diagnostic);
            result.Inventory=list;
            diagnostic.Finish(list.Closed && list.Menu.Restored && list.ListStage=="observed");
        } catch (Exception error) { diagnostic.Capture(error); }
        return result;
    }

    public static ClickResult Run(int pid,long ticks,long document,long log,string profile) {
        var result=new ClickResult();
        try {
            var scope=Prepare(pid,ticks,document,log,profile,false,result.Diagnostic);
            Recipient.Click(pid,ticks,document,log,scope,result);
        } catch (Exception error) { result.Diagnostic.Capture(error); }
        return result;
    }
}
