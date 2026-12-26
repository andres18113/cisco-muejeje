// Offline only. The Cisco registry and event decoder run unchanged.
// Public interface doubles supply emitter identity and intercept writes.
// No PTMP connection, native listener, credentials or mail operation.
import com.cisco.pt.UUID;
import com.cisco.pt.impl.IPCEventLTV;
import com.cisco.pt.impl.IPCEventSubscriptionLTV;
import com.cisco.pt.impl.UUIDImpl;
import com.cisco.pt.ipc.events.Pop3ClientEvent;
import com.cisco.pt.ipc.events.Pop3ClientEventListener;
import com.cisco.pt.ipc.events.Pop3ClientEventRegistry;
import com.cisco.pt.ipc.sim.Pop3Client;
import com.cisco.pt.ptmp.PacketTracerSession;
import java.io.IOException;
import java.lang.reflect.Proxy;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import static com.cisco.pt.ipc.events.IPCEventConstants.*;

public final class RegistryTrial {
    private static final List<String> MAIL = List.of(POP3CLIENT_MAIL_RECEIVED);
    private static void require(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    private static Pop3Client client(UUID id) {
        return Pop3Client.class.cast(Proxy.newProxyInstance(RegistryTrial.class.getClassLoader(),
            new Class<?>[]{Pop3Client.class}, (self, method, argv) -> {
                if ("getObjectUUID".equals(method.getName())) return id;
                throw new AssertionError(method.getName());
            }));
    }

    private static final class Sink {
        int writes;
        boolean reject;
        PacketTracerSession session() {
            return PacketTracerSession.class.cast(Proxy.newProxyInstance(
                RegistryTrial.class.getClassLoader(), new Class<?>[]{PacketTracerSession.class},
                (self, method, argv) -> {
                    if (!"write".equals(method.getName())) throw new AssertionError(method.getName());
                    require(argv[0] instanceof IPCEventSubscriptionLTV, "unexpected write");
                    ++writes;
                    if (reject) throw new IOException("injected write failure");
                    return null;
                }));
        }
    }

    private static IPCEventLTV event(UUID id) {
        return new IPCEventLTV(POP3CLIENT_CLASS_NAME, id, POP3CLIENT_MAIL_RECEIVED,
            List.of("from", "subject", "when", "body"));
    }

    private static final class Counter implements Pop3ClientEventListener {
        final UUID expected;
        private int calls;
        private boolean invalid;
        int count() {
            require(!invalid, "wrong event or emitter");
            return calls;
        }
        Counter(UUID expected) { this.expected = expected; }

        public void handleEvent(Pop3ClientEvent e) {
            if (!(e instanceof Pop3ClientEvent.MailReceived m)
                || !expected.equals(m.objectUUID)
                || !"from".equals(m.sender) || !"subject".equals(m.subject)
                || !"when".equals(m.dateTime) || !"body".equals(m.body)) {
                invalid = true;
                return;
            }
            ++calls;
        }
    }

    private static void observe(boolean silent) throws Exception {
        var sink = new Sink();
        var registry = new Pop3ClientEventRegistry(sink.session());
        UUID a = UUIDImpl.makeRandom(), b = UUIDImpl.makeRandom();
        var ca = client(a);
        var cb = client(b);
        var first = new Counter(a);
        var control = new Counter(b);
        registry.addSpecificListenerFiltered(first, ca, MAIL);
        registry.addSpecificListenerFiltered(control, cb, MAIL);
        registry.processEvent(event(b));
        var delayed = event(a);
        if (!silent) {
            registry.processEvent(event(a));
            registry.processEvent(event(a));
        }
        require(first.count() == (silent ? 0 : 2) && control.count() == 1, "initial routing");
        registry.removeSpecificListenerFiltered(first, ca, MAIL);
        int prior = first.count();
        registry.processEvent(event(a));
        registry.processEvent(event(b));
        require(first.count() == prior && control.count() == 2, "local removal");
        var next = new Counter(a);
        registry.addSpecificListenerFiltered(next, ca, MAIL);
        registry.processEvent(delayed);
        require(next.count() == 1 && first.count() == prior, "delayed event routing");
        registry.removeSpecificListenerFiltered(next, ca, MAIL);
        registry.removeSpecificListenerFiltered(control, cb, MAIL);
        registry.processEvent(event(a));
        registry.processEvent(event(b));
        require(next.count() == 1 && first.count() == prior && control.count() == 2, "late invocation");
        System.out.printf("silent=%b prior=%d old=%d control=%d delayedToNext=%d writes=%d%n",
            silent, prior, first.count(), control.count(), next.count(), sink.writes);
    }

    private static void fault(boolean duringAdd) throws Exception {
        var sink = new Sink();
        var registry = new Pop3ClientEventRegistry(sink.session());
        UUID id = UUIDImpl.makeRandom();
        var source = client(id);
        var observer = new Counter(id);
        if (!duringAdd) registry.addSpecificListenerFiltered(observer, source, MAIL);
        sink.reject = true;
        boolean threw = false;
        try {
            if (duringAdd) registry.addSpecificListenerFiltered(observer, source, MAIL);
            else registry.removeSpecificListenerFiltered(observer, source, MAIL);
        } catch (IOException expected) {
            threw = true;
        }
        sink.reject = false;
        require(threw, "write fault swallowed");
        registry.processEvent(event(id));
        require(observer.count() == (duringAdd ? 0 : 1), "listener after write exception");
        System.out.printf("faultDuringAdd=%b threw=%b callbacks=%d writes=%d%n",
            duringAdd, threw, observer.count(), sink.writes);
    }

    private static void sameEmitter() throws Exception {
        var sink = new Sink();
        var registry = new Pop3ClientEventRegistry(sink.session());
        UUID id = UUIDImpl.makeRandom();
        var source = client(id);
        var target = new Counter(id);
        var control = new Counter(id);
        registry.addSpecificListenerFiltered(target, source, MAIL);
        registry.addSpecificListenerFiltered(control, source, MAIL);
        registry.processEvent(event(id));
        require(target.count() == 1 && control.count() == 1, "two observers");
        registry.removeSpecificListenerFiltered(target, source, MAIL);
        registry.processEvent(event(id));
        require(target.count() == 1 && control.count() == 2, "same-emitter control");
        System.out.printf("sameEmitter target=%d control=%d%n", target.count(), control.count());
        registry.removeSpecificListenerFiltered(control, source, MAIL);
    }

    // Pause inside a real SDK callback, without sleeps or a native listener.
    private static void inFlight() throws Exception {
        var registry = new Pop3ClientEventRegistry(new Sink().session());
        UUID id = UUIDImpl.makeRandom();
        var source = client(id);
        var entered = new CountDownLatch(1);
        var resume = new CountDownLatch(1);
        var workers = Executors.newFixedThreadPool(2);
        Pop3ClientEventListener observer = e -> {
            entered.countDown();
            try {
                require(resume.await(6, TimeUnit.SECONDS), "callback deadline");
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                throw new AssertionError("interrupted", ex);
            }
        };
        try {
            registry.addSpecificListenerFiltered(observer, source, MAIL);
            var eventTask = workers.submit(() -> {
                registry.processEvent(event(id));
                return null;
            });
            require(entered.await(2, TimeUnit.SECONDS), "callback missing");
            var removal = workers.submit(() -> {
                registry.removeSpecificListenerFiltered(observer, source, MAIL);
                return null;
            });
            try {
                removal.get(2, TimeUnit.SECONDS);
                require(!eventTask.isDone(), "callback returned early");
                System.out.println("removalReturnedDuringCallback=true");
            } catch (TimeoutException ex) {
                throw new AssertionError("INCONCLUSIVE removal during callback", ex);
            } finally {
                resume.countDown();
            }
            eventTask.get(2, TimeUnit.SECONDS);
            removal.get(2, TimeUnit.SECONDS);
        } finally {
            resume.countDown();
            workers.shutdownNow();
            require(workers.awaitTermination(2, TimeUnit.SECONDS), "worker cleanup");
        }
    }

    public static void main(String[] args) throws Exception {
        sameEmitter();
        inFlight();
        for (boolean flag : List.of(true, false)) {
            observe(flag);
            fault(flag);
        }
    }
}
