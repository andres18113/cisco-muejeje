// Only for the disposable, fully provisioned A1 recipient. No field inspection.
public sealed class SetupFacts {
    public string Stage="idle";
    public bool Attempted,Returned,Released;
}
internal static class MailSetup {
    const int Form=127, Browser=896;
    static readonly string[] Names={"User Information","Server Information","Logon Information",
        "Save","Remove","Clear","Reset","Receive","Compose","Configure Mail"};
    static void Need(bool ok) { if(!ok) throw new InvalidOperationException(); }
    internal static bool Accept(int mask,bool unique,bool scoped,bool enabled,bool receiveEnabled,bool canInvoke) {
        return mask==(Form|Browser) && unique && scoped && enabled && !receiveEnabled && canInvoke;
    }
    internal static bool Cycle(SetupFacts s,Func<bool> before,Func<bool> authorize,
            Func<bool> recheck,Action send,Func<bool> restored) {
        lock(s) {
            if(s.Stage!="idle" || s.Attempted) return false;
            s.Stage="shape"; if(!before()) return false;
            s.Stage="permit"; if(!authorize()) return false;
            s.Stage="recheck"; if(!recheck()) return false;
            s.Stage="invoke"; s.Attempted=true;
            send(); s.Returned=true;
            s.Stage="restore"; if(!restored()) return false;
            s.Stage="observed"; s.Released=true;
            return true;
        }
    }

    internal static int Slot(string name,bool group) {
        int i=Array.IndexOf(Names,name);
        return i>=0 && ((i<3)==group) ? i : -1;
    }
}
