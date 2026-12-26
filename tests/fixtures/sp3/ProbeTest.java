import com.cisco.pt.ptmp.*;
import java.io.*;
import java.lang.reflect.*;
import java.util.concurrent.atomic.*;

public final class ProbeTest {
    static void require(boolean ok) {
        if (!ok) throw new AssertionError();
    }
    static <T> T mock(Class<T> t, InvocationHandler handler) {
        return t.cast(Proxy.newProxyInstance(t.getClassLoader(),new Class<?>[] {t},handler));
    }
    public static void main(String[] args) throws Exception {
        for(String mode : new String[] {"busy", "denied", "refused", "lost", "close", "abort", "stuck", "notReady"}) {
            var attempts=new AtomicInteger();
            var closes=new AtomicInteger();
            var open=new AtomicBoolean();
            var client=mock(PacketTracerSession.class,(o,m,a)->switch(m.getName()) {
                case "isConnected" -> open.get();
                case "isShutdown" -> !open.get();
                case "isIpcReady" -> !mode.equals("notReady");
                case "close" -> {
                    closes.incrementAndGet();
                    if(mode.equals("close")) throw new IOException();
                    open.set(mode.equals("stuck"));
                    yield null;
                }
                default -> throw new AssertionError(m.getName());
            });
            var factory=mock(PacketTracerSessionFactory.class,(o,m,a)->switch(m.getName()){
                case "openSessionCount" -> (mode.equals("busy") || open.get()) ? 1 : 0;
                case "openSession" -> {
                    attempts.incrementAndGet();
                    require(a.length==2 && a[0].equals("127.0.0.1") && a[1].equals(39000));
                    if(mode.equals("refused")) throw new java.net.ConnectException();
                    if(mode.equals("lost")) throw new IOException();
                    open.set(true);
                    yield client;
                }
                default -> throw new AssertionError(m.getName());
            });
            System.setIn(new ByteArrayInputStream(mode.equals("denied")?new byte[]{}:new byte[]{'O','X'}));
            String output=BlankProbe.observe(factory,new PrintStream(OutputStream.nullOutputStream()));
            int tries=mode.equals("denied")||mode.equals("busy") ? 0:1;
            require(attempts.get()==tries && closes.get()==(mode.equals("lost")||mode.equals("refused")?0:tries));
            require(output.equals(switch(mode) {
                case "denied","busy" -> "NO_OPEN";
                case "refused" -> "CONNECT_REFUSED";
                case "lost" -> "OPEN_UNKNOWN";
                case "notReady" -> "READY_CLOSED";
                case "abort" -> "PEER_CLOSED";
                default -> "PEER_UNKNOWN";
            }));
        }
        System.out.println("8 synthetic SDK boundary checks");
    }
}
