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
        diagnostic.Window=new WindowFacts();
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
