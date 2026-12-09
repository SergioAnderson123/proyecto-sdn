/* SPDX-License-Identifier: Apache-2.0 */
package pe.edu.sdn.mab;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.util.List;
import java.util.Map;
import java.util.concurrent.AbstractExecutorService;
import java.util.concurrent.TimeUnit;
import org.junit.Test;
import org.onlab.packet.Ethernet;
import org.onosproject.net.ConnectPoint;
import org.onosproject.net.DeviceId;
import org.onosproject.net.PortNumber;
import org.onosproject.net.packet.InboundPacket;
import org.onosproject.net.packet.PacketContext;

import static org.junit.Assert.assertEquals;

public class FallbackMabSafetyTest {
    static final class CapturingExecutor extends AbstractExecutorService {
        int count;
        public void execute(Runnable task) { count++; }
        public void shutdown() { }
        public List<Runnable> shutdownNow() { return List.of(); }
        public boolean isShutdown() { return false; }
        public boolean isTerminated() { return false; }
        public boolean awaitTermination(long n, TimeUnit unit) { return true; }
    }

    static PacketContext context(short type, byte first, int port, boolean handled, String device) {
        Ethernet eth = new Ethernet().setEtherType(type)
                .setSourceMACAddress(new byte[]{first, 17, 34, 51, 68, 85});
        ConnectPoint point = new ConnectPoint(DeviceId.deviceId(device), PortNumber.portNumber(port));
        InboundPacket packet = (InboundPacket) Proxy.newProxyInstance(InboundPacket.class.getClassLoader(),
                new Class[]{InboundPacket.class}, (p, m, a) -> {
                    if (m.getName().equals("parsed")) return eth;
                    if (m.getName().equals("receivedFrom")) return point;
                    throw new AssertionError("Unexpected packet access " + m.getName());
                });
        return (PacketContext) Proxy.newProxyInstance(PacketContext.class.getClassLoader(),
                new Class[]{PacketContext.class}, (p, m, a) -> {
                    if (m.getName().equals("isHandled")) return handled;
                    if (m.getName().equals("inPacket")) return packet;
                    throw new AssertionError("Packet must remain unmodified: " + m.getName());
                });
    }

    @Test
    public void activeNodeDefaultsOnlyForSingleControllerUnlessPinned() {
        assertEquals(true, FallbackMab.shouldRunOnNode(null, "10.50.0.2", 1));
        assertEquals(false, FallbackMab.shouldRunOnNode(null, "10.50.0.2", 3));
        assertEquals(true, FallbackMab.shouldRunOnNode("10.50.0.2", "10.50.0.2", 3));
        assertEquals(false, FallbackMab.shouldRunOnNode("192.168.201.2", "10.50.0.2", 3));
    }

    @SuppressWarnings("unchecked")
    @Test
    public void onlyAccessArpIsQueuedAndPacketsAreNeverConsumedOrEmitted() throws Exception {
        FallbackMab app = new FallbackMab();
        CapturingExecutor worker = new CapturingExecutor();
        Field executor = FallbackMab.class.getDeclaredField("worker");
        executor.setAccessible(true);
        executor.set(app, worker);
        Field cacheField = FallbackMab.class.getDeclaredField("seen");
        cacheField.setAccessible(true);
        Map<String, Long> seen = (Map<String, Long>) cacheField.get(app);
        Method process = FallbackMab.class.getDeclaredMethod("process", PacketContext.class);
        process.setAccessible(true);

        String acc1 = "of:0000e6925d87354b";
        String acc2 = "of:0000766a0c84c741";
        PacketContext arp = context(Ethernet.TYPE_ARP, (byte) 2, 1, false, acc1);
        process.invoke(app, arp);
        process.invoke(app, arp);
        assertEquals("duplicate ARP is throttled by MAC+port", 1, worker.count);
        process.invoke(app, context(Ethernet.TYPE_ARP, (byte) 2, 1, false, acc2));
        assertEquals("other configured access port is allowed", 2, worker.count);
        process.invoke(app, context(Ethernet.TYPE_ARP, (byte) 2, 2, false, acc1));
        process.invoke(app, context(Ethernet.TYPE_ARP, (byte) 3, 1, false, acc1));
        process.invoke(app, context(Ethernet.TYPE_ARP, (byte) 2, 1, true, acc1));
        process.invoke(app, context(Ethernet.TYPE_IPV4, (byte) 2, 1, false, acc1));
        assertEquals("trunk, multicast, handled, and non-ARP frames are ignored", 2, worker.count);

        seen.clear();
        for (int i = 0; i < 4096; i++) seen.put("test-" + i, System.currentTimeMillis() + 30_000);
        process.invoke(app, context(Ethernet.TYPE_ARP, (byte) 2, 1, false, acc1));
        assertEquals("bounded cache fails closed", 2, worker.count);
    }
}
