// Separate private blank-session experiment. No PT listener, topology or UI change.
import com.cisco.pt.ipc.IPCFactory;
import com.cisco.pt.ipc.ui.IPC;
import com.cisco.pt.ptmp.PacketTracerSession;
import com.cisco.pt.ptmp.PacketTracerSessionFactory;
import com.cisco.pt.ptmp.impl.PacketTracerSessionFactoryImpl;
import java.io.OutputStream;
import java.io.PrintStream;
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

    static String observe(PacketTracerSessionFactory factory, PrintStream replies) {
        String phase = "BASELINE";
        PacketTracerSession owned = null;
        boolean detached = false;
        try {
            if (factory.openSessionCount() != 0 || !permit('O')) return "NO_OPEN";
            phase = "OPEN";
            try {
                owned = factory.openSession("127.0.0.1", 39000);
            } catch (java.net.ConnectException refusal) {
                if (factory.openSessionCount() == 0) return "CONNECT_REFUSED";
                throw refusal;
            }
            phase = "READY";
            long started = System.nanoTime();
            while (owned != null && owned.isConnected() && !owned.isIpcReady()
                    && !owned.isShutdown() && System.nanoTime() - started < 1_500_000_000L) {
                Thread.sleep(50);
            }
            if (owned != null && owned.isConnected() && owned.isIpcReady()
                    && !owned.isShutdown() && factory.openSessionCount() == 1) {
                replies.println("LINK");
                phase = "PEER";
                if (permit('R')) {
                    phase = "READ";
                    if (inspect(new IPCFactory(owned).getIPC(), owned)) phase = "MATCH";
                }
            }
        } catch (Exception | LinkageError failure) {
            // Neither SDK diagnostics nor external values are evidence fields.
        } finally {
            if (owned != null) {
                try {
                    owned.close();
                    // 9.0.0.0 clears the connection before isConnected can
                    // safely read it. The factory also retains the entry.
                    // This observation says nothing about native release.
                    detached = owned.isShutdown() && owned.connection() == null;
                } catch (Exception | LinkageError failure) {
                    detached = false;
                }
            }
        }
        return phase + (detached ? "_LOCAL_DETACHED" : "_UNKNOWN");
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
