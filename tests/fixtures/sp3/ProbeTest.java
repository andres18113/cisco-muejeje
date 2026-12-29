import com.cisco.pt.ptmp.*;
import java.io.*;
import java.lang.reflect.*;
import java.util.concurrent.atomic.*;

public final class ProbeTest {
    static void require(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    static <T> T mock(Class<T> t, InvocationHandler handler) {
        return t.cast(Proxy.newProxyInstance(t.getClassLoader(), new Class<?>[] {t}, handler));
    }

    static void exercise(String mode, String expected) throws Exception {
        var attempts = new AtomicInteger();
        var closes = new AtomicInteger();
        var reads = new AtomicInteger();
        var open = new AtomicBoolean();
        var client = mock(PacketTracerSession.class, (o,m,a) -> switch (m.getName()) {
            case "isConnected" -> {
                require(closes.get() == 0);
                if (mode.equals("connectedFault")) throw new IllegalStateException("private");
                yield !mode.equals("disconnected") && open.get();
            }
            case "connection" -> {
                require(closes.get() == 1);
                if (mode.equals("unreadable")) throw new IllegalStateException("private");
                if (mode.equals("attached"))
                    yield mock(PacketTracerConnection.class, (conn,method,args2) -> {
                        throw new AssertionError("must not query connection");
                    });
                yield null;
            }
            case "isShutdown" -> {
                if (mode.equals("shutdownFault") && closes.get() == 1)
                    throw new IllegalStateException("private");
                yield mode.equals("shutdown") || !open.get();
            }
            case "isIpcReady" -> {
                if (mode.equals("readyFault")) throw new IllegalStateException("private");
                yield !mode.equals("notReady");
            }
            case "close" -> {
                closes.incrementAndGet();
                if (mode.equals("close")) throw new IOException("private");
                open.set(mode.equals("stuck"));
                yield null;
            }
            default -> throw new AssertionError(m.getName());
        });
        var factory = mock(PacketTracerSessionFactory.class, (o,m,a) -> switch (m.getName()) {
            case "openSessionCount" -> {
                require(closes.get() == 0);
                if (open.get() && mode.equals("countFault")) throw new IOException("private");
                if (open.get() && mode.equals("extra")) yield 2;
                yield (mode.equals("busy") || open.get()) ? 1 : 0;
            }
            case "openSession" -> {
                attempts.incrementAndGet();
                require(a.length == 2 && a[0].equals("127.0.0.1") && a[1].equals(39000));
                if (mode.equals("refused")) throw new java.net.ConnectException();
                if (mode.equals("lost")) throw new IOException("private");
                if (mode.equals("missing")) yield null;
                open.set(true);
                yield client;
            }
            default -> throw new AssertionError(m.getName());
        });
        boolean allow = mode.startsWith("read") && !mode.equals("readyFault");
        byte[] pipe = mode.equals("denied") ? new byte[]{} : new byte[]{'O', (byte)(allow ? 'R' : 'X')};
        System.setIn(new ByteArrayInputStream(pipe));
        var replies = new ByteArrayOutputStream();
        String output = BlankProbe.observe(factory, new PrintStream(replies), owned -> {
            require(owned == client && closes.get() == 0 && allow);
            reads.incrementAndGet();
            if (mode.equals("readFault")) throw new IllegalStateException("private");
            return mode.equals("readMatch");
        });
        int tries = mode.equals("denied") || mode.equals("busy") ? 0 : 1;
        int sessions = switch (mode) {
            case "lost", "refused", "missing" -> 0;
            default -> tries;
        };
        require(attempts.get() == tries && closes.get() == sessions);
        require(reads.get() == (allow ? 1 : 0));
        boolean link = expected.startsWith("PEER_") || allow;
        require(replies.toString().equals(link ? "LINK" + System.lineSeparator() : ""));
        if (!expected.equals(output)) throw new AssertionError(mode);
    }

    public static void main(String[] args) throws Exception {
        String[][] cases = {
            {"busy","NO_OPEN"}, {"denied","NO_OPEN"}, {"refused","CONNECT_REFUSED"},
            {"lost","OPEN_UNKNOWN"}, {"missing","OPEN_NO_SESSION"},
            {"close","PEER_DENIED_CLOSE_THROW"}, {"abort","PEER_DENIED_LOCAL_DETACHED"},
            {"stuck","PEER_DENIED_SHUTDOWN_FALSE"}, {"attached","PEER_DENIED_ATTACHED"},
            {"unreadable","PEER_DENIED_CONNECTION_THROW"}, {"shutdownFault","PEER_DENIED_SHUTDOWN_THROW"},
            {"notReady","READY_TIMEOUT_LOCAL_DETACHED"}, {"shutdown","READY_SHUTDOWN_LOCAL_DETACHED"},
            {"disconnected","READY_DISCONNECTED_LOCAL_DETACHED"}, {"extra","READY_COUNT_LOCAL_DETACHED"},
            {"countFault","READY_COUNT_THROW_LOCAL_DETACHED"},
            {"connectedFault","READY_CONNECTED_THROW_LOCAL_DETACHED"},
            {"readyFault","READY_IPC_THROW_LOCAL_DETACHED"},
            {"readFault","READ_THROW_LOCAL_DETACHED"}, {"readMismatch","READ_MISMATCH_LOCAL_DETACHED"},
            {"readMatch","MATCH_LOCAL_DETACHED"}
        };
        for (String[] c : cases) exercise(c[0], c[1]);
        System.out.println(cases.length + " synthetic SDK boundary checks");
    }
}
