// Synthetic tests only. No UIA or native calls.
public static class SetupCheck {
    static void Need(bool ok) { if(!ok) throw new InvalidOperationException(); }
    static void SlotTests() { if(MailSetup.Slot("Configure Mail",true)!=-1 || MailSetup.Slot("Save",true)!=-1 || MailSetup.Slot("Save",false)!=3 || MailSetup.Slot("Configure Mail",false)!=9) throw new Exception("role"); }
    public static void Check() {
        SlotTests();
        for(int mask=0;mask<2048;++mask)
            for(int v=0;v<32;++v) {
                bool ok=MailSetup.Accept(mask,(v&1)!=0,(v&2)!=0,(v&4)!=0,(v&8)!=0,(v&16)!=0);
                Need(ok==(mask==1023 && v==23));
            }
        for(int fault=0;fault<=5;++fault)
            for(int mode=0;mode<=1;++mode) {
                var s=new SetupFacts();
                int seen=0,attempts=0;
                Func<bool> phase=delegate {
                    ++seen;
                    if(seen!=fault) return true;
                    if(mode==1 || fault==4) throw new TimeoutException();
                    return false;
                };
                bool ok=false,thrown=false;
                try {
                    ok=MailSetup.Cycle(s,phase,phase,phase,delegate { ++attempts;phase(); },phase);
                } catch(TimeoutException) { thrown=true; }
                Need(thrown==(fault!=0 && (mode==1 || fault==4)));
                Need(ok==(fault==0) && s.Released==ok);
                Need(seen==(fault==0 ? 5 : fault));
                Need(attempts==((fault==0 || fault>=4) ? 1 : 0));
                Need(s.Attempted==(attempts==1));
                Need(s.Returned==(fault==0 || fault==5));
                int prior=seen;
                Need(!MailSetup.Cycle(s,phase,phase,phase,delegate { ++attempts; },phase));
                Need(prior==seen && attempts<=1);
            }
        var spent=new SetupFacts { Attempted=true };
        Func<bool> forbidden=delegate { throw new InvalidOperationException(); };
        Need(!MailSetup.Cycle(spent,forbidden,forbidden,forbidden,delegate { forbidden(); },forbidden));
    }
}
