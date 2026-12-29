// Compile-only signature check. No main, connection creation, credentials or lifecycle operations.
import com.cisco.pt.UUID;
import com.cisco.pt.ipc.IPCObject;
import com.cisco.pt.ipc.events.*;
import com.cisco.pt.ipc.sim.*;
import com.cisco.pt.ptmp.PacketTracerSession;
import com.cisco.pt.ptmp.PacketTracerSessionFactory;
import java.io.IOException;
import java.util.List;
import java.util.function.Function;
import java.util.function.Predicate;
import java.util.function.BiFunction;

final class ApiSurface {
    interface Subscribe<R, L, C> {
        void accept(R registry, L listener, C client, List<String> names) throws IOException;
    }
    interface Close<S> { void close(S session) throws IOException; }
    interface Count<S> { int count(S factory) throws IOException; }
    static void types() {
        BiFunction<Device,String,com.cisco.pt.ipc.sim.Process> lookup = Device::getProcess;
        Function<Pop3Client,UUID> popId = IPCObject::getObjectUUID;
        Function<SmtpClient,UUID> sendId = IPCObject::getObjectUUID;
        Function<Pop3Client,Device> popOwner = Pop3Client::getOwnerDevice;
        Function<SmtpClient,Device> sendOwner = SmtpClient::getOwnerDevice;
        Function<EmailClient,Pop3Client> pop = EmailClient::getPop3Client;
        Function<EmailClient,SmtpClient> smtp = EmailClient::getSmtpClient;
        Function<IPCEvent,UUID> source = e -> e.objectUUID;
        Function<IPCEvent,String> type = e -> e.className;
        Function<IPCEvent,String> event = e -> e.eventName;
        Function<Pop3ClientEvent.MailReceived,String> body = e -> e.body;
        Function<Pop3ClientEvent.MailReceived,String> sender = e -> e.sender;
        Function<Pop3ClientEvent.MailReceived,String> subject = e -> e.subject;
        Function<Pop3ClientEvent.MailReceived,String> dateTime = e -> e.dateTime;
        Function<SmtpClientEvent.MailSent,String> dest = e -> e.dest;
        Function<PacketTracerSession,IPCEventManager> manager = PacketTracerSession::getEventManager;
        Function<IPCEventManager,Pop3ClientEventRegistry> popRegistry = IPCEventManager::getPop3ClientEvents;
        Function<IPCEventManager,SmtpClientEventRegistry> smtpRegistry = IPCEventManager::getSmtpClientEvents;
        Subscribe<Pop3ClientEventRegistry,Pop3ClientEventListener,Pop3Client> addPop = Pop3ClientEventRegistry::addSpecificListenerFiltered;
        Subscribe<Pop3ClientEventRegistry,Pop3ClientEventListener,Pop3Client> delPop = Pop3ClientEventRegistry::removeSpecificListenerFiltered;
        Subscribe<SmtpClientEventRegistry,SmtpClientEventListener,SmtpClient> addSend = SmtpClientEventRegistry::addSpecificListenerFiltered;
        Subscribe<SmtpClientEventRegistry,SmtpClientEventListener,SmtpClient> delSend = SmtpClientEventRegistry::removeSpecificListenerFiltered;
        Predicate<IPCEventManager> alive = Thread::isAlive;
        Predicate<IPCEventManager> empty = m -> m.eventQueue.isEmpty();
        Predicate<PacketTracerSession> shutdown = PacketTracerSession::isShutdown;
        Predicate<PacketTracerSession> connected = PacketTracerSession::isConnected;
        Count<PacketTracerSessionFactory> sessions = PacketTracerSessionFactory::openSessionCount;
        Close<PacketTracerSession> close = PacketTracerSession::close;
    }
}
