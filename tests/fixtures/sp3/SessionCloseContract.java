// Offline, JDK 17 and Cisco 9.0.0.0 only. No real transport or subscription.
import com.cisco.pt.ipc.events.IPCEventManager;
import com.cisco.pt.ptmp.PacketTracerConnection;
import com.cisco.pt.ptmp.PacketTracerReadWorker;
import com.cisco.pt.ptmp.Pipeline;
import com.cisco.pt.ptmp.impl.PacketTracerSessionFactoryImpl;
import com.cisco.pt.ptmp.impl.PacketTracerSessionImpl;
import java.io.IOException;
import java.io.OutputStream;
import java.io.PrintStream;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.logging.LogManager;

/** Version-specific witness. It cannot authorize any LIVE action. */
public final class SessionCloseContract extends PacketTracerSessionFactoryImpl {
    private enum Fault { NONE, WRITE, DISCONNECT, HELD_INTERRUPT }

    private static void check(boolean yes) {
        if (!yes) throw new AssertionError("contract mismatch");
    }

    private void exercise(Fault fault, boolean viaFactory) throws Exception {
        var session = blankSession();
        openSessions = new ArrayList<>(List.of(session));
        List<String> calls = new ArrayList<>();
        attach(session, "packetTracerConnection", PacketTracerConnection.class, (p, m, args) -> {
            if (m.getName().equals("isConnected")) return true;
            check(m.getName().equals("disconnect"));
            calls.add("disconnect");
            if (fault == Fault.DISCONNECT) throw new IOException();
            return null;
        });
        attach(session, "pipeline", Pipeline.class, (p, m, args) -> {
            check(m.getName().equals("write"));
            calls.add("write");
            if (fault == Fault.WRITE) throw new IOException();
            return null;
        });
        attach(session, "readWorker", PacketTracerReadWorker.class, (p, m, args) -> {
            check(m.getName().equals("shouldStop"));
            calls.add("stop");
            return null;
        });
        put(session, "sessionStatus", PacketTracerSessionImpl.STATUS_IPC_READY);
        var events = new IPCEventManager(session);
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        put(session, "eventManager", events);
        if (fault == Fault.HELD_INTERRUPT) {
            events.registerNotifier(e -> {
                if (e instanceof InterruptedException) entered.countDown();
                try {
                    check(release.await(5, TimeUnit.SECONDS));
                } catch (InterruptedException unexpected) {
                    Thread.currentThread().interrupt();
                }
            });
            events.start();
        }
        try {
            check(session.isIpcReady() && !session.isShutdown() && session.connection() != null);
            check(session.getEventManager() == events && session.isConnected());
            boolean threw = false;
            try {
                if (viaFactory) close();
                else session.close();
            } catch (IOException ex) {
                threw = true;
            }
            check(threw == (fault == Fault.DISCONNECT));
            check(calls.equals(List.of("stop", "write", "disconnect")));
            check(openSessionCount() == 1 && session.getEventManager() == null);
            if (fault == Fault.HELD_INTERRUPT) {
                check(entered.await(2, TimeUnit.SECONDS) && events.isAlive());
            }
            if (threw) {
                check(!session.isShutdown() && session.connection() != null);
                return;
            }
            check(session.isShutdown() && session.connection() == null);
            check(!session.isIpcReady() && session.getSessionStatus()
                    == PacketTracerSessionImpl.STATUS_NETWORK_DISCONNECTED);
            check(session.pipeline() != null);
            try {
                session.isConnected();
                throw new AssertionError("post-close connection check unexpectedly returned");
            } catch (NullPointerException expected) {
                // This SDK dereferences the cleared field. Never use this as release evidence.
            }
        } finally {
            release.countDown();
            events.join(2000);
            check(!events.isAlive());
        }
    }

    // Observe synchronously inside the dependencies before they finish. Check outside
    // emergencyShutdown(), which may swallow an assertion thrown by a dependency.
    private static void shutdownOrder() throws Exception {
        List<String> trace = new ArrayList<>();
        for (boolean emergency : new boolean[]{false, true}) {
            var session = blankSession();
            check(!session.isShutdown());
            attach(session, "readWorker", PacketTracerReadWorker.class, (p, m, args) -> {
                trace.add(m.getName() + ":" + session.isShutdown() + ":" + (session.connection() != null));
                return null;
            });
            attach(session, "packetTracerConnection", PacketTracerConnection.class, (p, m, args) -> {
                trace.add(m.getName() + ":" + session.isShutdown() + ":" + (session.connection() == p));
                return null;
            });
            attach(session, "pipeline", Pipeline.class, (p, m, args) -> {
                trace.add(m.getName());
                return null;
            });
            if (emergency) {
                var method = PacketTracerSessionImpl.class.getDeclaredMethod("emergencyShutdown");
                method.setAccessible(true);
                method.invoke(session);
            } else {
                session.close();
            }
            check(session.isShutdown() && session.connection() == null);
        }
        check(trace.equals(List.of("shouldStop:false:true", "write", "disconnect:false:true",
                "shouldStop:true:true", "disconnect:true:true")));
    }

    // Both public constructors create a network connection. Allocate an otherwise empty
    // instance with the JDK serialization constructor for this disposable test JVM only.
    private static PacketTracerSessionImpl blankSession() throws Exception {
        var rf = Class.forName("sun.reflect.ReflectionFactory");
        var factory = rf.getMethod("getReflectionFactory").invoke(null);
        var ctor = (java.lang.reflect.Constructor<?>) rf.getMethod(
                "newConstructorForSerialization", Class.class, java.lang.reflect.Constructor.class)
                .invoke(factory, PacketTracerSessionImpl.class, Object.class.getConstructor());
        return PacketTracerSessionImpl.class.cast(ctor.newInstance());
    }

    private static void put(PacketTracerSessionImpl session, String name, Object value)
            throws Exception {
        var f = PacketTracerSessionImpl.class.getDeclaredField(name);
        f.setAccessible(true);
        f.set(session, value);
    }

    private static void attach(PacketTracerSessionImpl session, String name,
                               Class<?> type, InvocationHandler handler) throws Exception {
        put(session, name, Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, handler));
    }

    @SuppressWarnings("removal") // JDK 17 policy assertion only. Never create a socket.
    private static void denySocket() {
        var manager = System.getSecurityManager();
        check(manager != null);
        try {
            manager.checkConnect("127.0.0.1", 39000);
            throw new AssertionError("socket policy unexpectedly permits connect");
        } catch (SecurityException expected) {
            // The permission check itself must be denied.
        }
    }

    public static void main(String[] args) throws Exception {
        denySocket();
        System.out.println("VERIFIED denied connect permission");
        var out = System.out;
        System.setOut(new PrintStream(OutputStream.nullOutputStream()));
        LogManager.getLogManager().reset();
        shutdownOrder();
        out.println("VERIFIED shutdown order, normal false/false, emergency true/true, connection attached");
        for (boolean factory : new boolean[]{false, true}) {
            for (var fault : Fault.values()) {
                new SessionCloseContract().exercise(fault, factory);
                out.println("VERIFIED " + (factory ? "factory " : "session ") + fault);
            }
        }
    }
}
