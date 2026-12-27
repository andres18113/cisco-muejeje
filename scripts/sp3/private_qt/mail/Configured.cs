// Compiled only by the configured worker. Its parent owns the private
// desktop, the challenge channel and the lifetime of the child process.
internal sealed partial class WorkspaceScope {
    bool requested;
    internal static WorkspaceScope Configured(string profile,Func<bool> active) {
        switch (profile) {
        case "A1":
            return new WorkspaceScope("HQ-DEFAULT-PC-02", "user01", profile, active,
                new Dictionary<string,string>(StringComparer.Ordinal) {
                    {"HQ-DEFAULT-ACCESS-SW-01", "IE-2000"},
                    {"HQ-DEFAULT-PC-01", "PC-PT"}, {"HQ-DEFAULT-PC-02", "PC-PT"},
                    {"HQ-DEFAULT-SERVER-01", "Server-PT"}
                });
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
    internal void Authorize(Func<string,string> exchange) {
        if (requested || Profile==null || !active()) throw new InvalidOperationException();
        requested=true;
        string profile=Profile;
        if (exchange("authorize:" + profile)!="allow" || !active()) throw new InvalidOperationException();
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
        facts.Mail=MailProbe.Run(pid,handle,dialog,scope.CanProceed);
    }
}

public static class Configured {
    internal static bool Active(string path) {
        try {
            if (String.IsNullOrEmpty(path) || !System.Text.RegularExpressions.Regex.IsMatch(path,@"\A[A-Za-z]:\\") ||
                System.IO.Path.GetFullPath(path)!=path || System.IO.Path.GetFileName(path)!="CANCEL" ||
                !System.IO.Directory.Exists(System.IO.Path.GetDirectoryName(path))) return false;
            try { System.IO.File.GetAttributes(path); }
            catch (System.IO.FileNotFoundException) { return true; }
        } catch (Exception) { /* An inaccessible cancellation signal denies permission. */ }
        return false;
    }
    internal static bool Expected(WorkspaceScope scope,string sender,string subject) {
        return sender!=null && subject!=null && sender.StartsWith(scope.Sender+"@",StringComparison.Ordinal) &&
            System.Text.RegularExpressions.Regex.IsMatch(sender,@"\Auser[0-9]{2}@[a-z0-9.-]{1,253}\z") &&
            System.Text.RegularExpressions.Regex.IsMatch(subject,@"\AMCP-E6-MAIL-[a-f0-9]{32}\z");
    }
    public static ClickResult Run(int pid,long ticks,long document,long log,string profile) {
        string path=Environment.GetEnvironmentVariable("SP3_CANCEL_PATH");
        var scope=WorkspaceScope.Configured(profile,()=>Active(path));
        if (!Expected(scope,Environment.GetEnvironmentVariable("SP3_SENDER"),
                      Environment.GetEnvironmentVariable("SP3_SUBJECT"))) throw new InvalidOperationException();
        OwnedView.Bind(pid,ticks,new IntPtr(document),new IntPtr(log));
        scope.Authorize(delegate(string request) {
            Console.Out.WriteLine(request);
            Console.Out.Flush();
            return Console.In.ReadLine();
        });
        return Recipient.Click(pid,ticks,document,log,scope);
    }
}
