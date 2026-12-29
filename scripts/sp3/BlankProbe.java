// Separate private blank-session experiment. No PT listener, topology or UI change.
import com.cisco.pt.ipc.IPCFactory;
import com.cisco.pt.ipc.ui.IPC;
import com.cisco.pt.ptmp.PacketTracerSession;
import com.cisco.pt.ptmp.PacketTracerSessionFactory;
import com.cisco.pt.ptmp.impl.PacketTracerSessionFactoryImpl;
import java.io.OutputStream;
import java.io.PrintStream;
import java.util.function.Predicate;
import java.util.logging.LogManager;

public final class BlankProbe {
    static boolean inspect(IPC ipc, PacketTracerSession session) {
        if (ipc.getPacketTracerSession() != session) return false;
        var app = ipc.appWindow();
        var network = ipc.network();
        var manager = ipc.ipcManager();
        if (app == null || network == null || manager == null
                || app.getPacketTracerSession() != session
                || manager.getPacketTracerSession() != session
                || network.getPacketTracerSession() != session) return false;
        String identity = app.getSessionId();
        if (identity == null || identity.isBlank() || !app.isRealtimeMode()
                || !"9.0.1.0858".equals(app.getVersion())
                || manager.getListeningPort() != 39000 || network.getLinkCount() != 0)
            return false;
        var dialogs = app.getDialogManager();
        return dialogs != null && dialogs.getPacketTracerSession() == session
            && "".equals(dialogs.getFocusedDialogName())
            && identity.equals(app.getSessionId()) && network.getLinkCount() == 0;
    }

    private static boolean permit(int expected) throws Exception {
        // Python keeps the private pipe open and terminates this process on deadline.
        return System.in.read() == expected;
    }

    // Distinguish a returned close from each subsequent local observation.
    // The factory retains the entry. isConnected() dereferences the cleared field.
    // These codes cannot establish worker exit or native listener release.
    private static String detach(PacketTracerSession session) {
        String reason = "CLOSE_THROW";
        try {
            session.close();
            reason = "SHUTDOWN_THROW";
            if (!session.isShutdown()) return "SHUTDOWN_FALSE";
            reason = "CONNECTION_THROW";
            return session.connection() == null ? "LOCAL_DETACHED" : "ATTACHED";
        } catch (Exception | LinkageError failure) {
            return reason;
        }
    }

    static String observe(PacketTracerSessionFactory factory, PrintStream replies) {
        return observe(factory, replies, owned -> inspect(new IPCFactory(owned).getIPC(), owned));
    }

    static String observe(PacketTracerSessionFactory factory, PrintStream replies,
                          Predicate<PacketTracerSession> read) {
        String reason = "BASELINE_THROW";
        PacketTracerSession owned = null;
        String local = "";
        try {
            if (factory.openSessionCount() != 0 || !permit('O')) return "NO_OPEN";
            reason = "OPEN_UNKNOWN";
            try {
                owned = factory.openSession("127.0.0.1", 39000);
            } catch (java.net.ConnectException refusal) {
                if (factory.openSessionCount() == 0) return "CONNECT_REFUSED";
                throw refusal;
            }
            if (owned == null) return "OPEN_NO_SESSION";
            long started = System.nanoTime();
            while (true) {
                reason = "READY_SHUTDOWN_THROW";
                if (owned.isShutdown()) { reason = "READY_SHUTDOWN"; break; }
                reason = "READY_CONNECTED_THROW";
                if (!owned.isConnected()) { reason = "READY_DISCONNECTED"; break; }
                reason = "READY_IPC_THROW";
                boolean ready = owned.isIpcReady();
                if (System.nanoTime() - started >= 1_500_000_000L) {
                    reason = "READY_TIMEOUT";
                    break;
                }
                if (!ready) {
                    reason = "READY_INTERRUPTED";
                    Thread.sleep(50);
                    continue;
                }
                reason = "READY_COUNT_THROW";
                if (factory.openSessionCount() != 1) { reason = "READY_COUNT"; break; }
                reason = "PEER_THROW";
                replies.println("LINK");
                if (replies.checkError()) break;
                if (!permit('R')) { reason = "PEER_DENIED"; break; }
                reason = "READ_THROW";
                reason = read.test(owned) ? "MATCH" : "READ_MISMATCH";
                break;
            }
        } catch (Exception | LinkageError failure) {
            // Never emit diagnostics or provider values.
            if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
        } finally {
            if (owned != null) local = "_" + detach(owned);
        }
        return reason + local;
    }

    public static void main(String[] args) {
        var output = System.out;
        var sink = new PrintStream(OutputStream.nullOutputStream());
        System.setOut(sink);
        System.setErr(sink);
        LogManager.getLogManager().reset();
        if (args.length != 1) return;
        try {
            var factory = PacketTracerSessionFactoryImpl.getInstance();
            if ("--offline".equals(args[0])) {
                if (factory.openSessionCount() == 0) output.println("OFFLINE_READY");
            } else if ("--owned-blank".equals(args[0])) {
                output.println(observe(factory, output));
            }
        } catch (Exception | LinkageError failure) {
            output.println("INITIALIZATION_UNKNOWN");
        }
    }
}
