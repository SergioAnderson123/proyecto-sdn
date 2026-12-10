/* SPDX-License-Identifier: Apache-2.0 */
package pe.edu.sdn.mab;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Arrays;
import java.util.Collections;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import org.onlab.packet.Ethernet;
import org.onlab.packet.MacAddress;
import org.onosproject.core.ApplicationId;
import org.onosproject.core.CoreService;
import org.onosproject.cluster.ClusterService;
import org.onosproject.net.DeviceId;
import org.onosproject.net.PortNumber;
import org.onosproject.net.flow.DefaultFlowRule;
import org.onosproject.net.flow.DefaultTrafficSelector;
import org.onosproject.net.flow.DefaultTrafficTreatment;
import org.onosproject.net.flow.FlowRule;
import org.onosproject.net.flow.FlowRuleService;
import org.onosproject.net.flow.criteria.Criterion;
import org.onosproject.net.flow.criteria.PortCriterion;
import org.onosproject.net.flow.criteria.EthTypeCriterion;
import org.onosproject.net.meter.Band;
import org.onosproject.net.meter.DefaultBand;
import org.onosproject.net.meter.DefaultMeterRequest;
import org.onosproject.net.meter.Meter;
import org.onosproject.net.meter.MeterId;
import org.onosproject.net.meter.MeterService;
import org.onosproject.net.meter.MeterState;
import org.onosproject.net.packet.PacketContext;
import org.onosproject.net.packet.PacketPriority;
import org.onosproject.net.packet.PacketProcessor;
import org.onosproject.net.packet.PacketService;
import org.onosproject.net.flow.TrafficSelector;
import org.onosproject.net.device.DeviceService;
import org.osgi.service.component.annotations.Activate;
import org.osgi.service.component.annotations.Component;
import org.osgi.service.component.annotations.Deactivate;
import org.osgi.service.component.annotations.Reference;
import org.osgi.service.component.annotations.ReferenceCardinality;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Observa ARP solo en puertos de usuario y limita la tasa antes de generar Packet-In. */
@Component(immediate = true)
public class FallbackMab {
    private static final Logger LOG = LoggerFactory.getLogger(FallbackMab.class);
    private static final String APP = "pe.edu.sdn.fallback-mab";
    private static final short ARP = (short) 0x0806;
    private static final int PRIORITY = 40004;
    private static final int NEXT_TABLE = 60;
    private static final long ARP_RATE = 10;
    private static final long ARP_BURST = 10;
    private static final long CACHE_MS = 15_000;
    private static final int MAX_CACHE = 4096;

    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected CoreService coreService;
    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected ClusterService clusterService;
    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected PacketService packetService;
    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected MeterService meterService;
    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected FlowRuleService flowRuleService;
    @Reference(cardinality = ReferenceCardinality.MANDATORY) protected DeviceService deviceService;

    private ApplicationId appId;
    private ScheduledExecutorService reconciler;
    private ExecutorService worker;
    private boolean activeNode;
    private final Map<String, Long> seen = new ConcurrentHashMap<>();
    private final Map<DeviceId, MeterId> requestedMeters = new ConcurrentHashMap<>();
    private final Map<DeviceId, Long> meterRetryAfter = new ConcurrentHashMap<>();
    private final Set<String> conflictsReported = ConcurrentHashMap.newKeySet();
    private final Set<String> accessPorts = Arrays.stream(System.getenv().getOrDefault(
            "MAB_ACCESS_PORTS", "of:0000e6925d87354b/1,of:0000766a0c84c741/1").split(","))
            .map(String::trim).filter(s -> !s.isEmpty()).collect(Collectors.toSet());
    private final String activeNodeId = System.getenv("MAB_ACTIVE_NODE");
    private final String endpoint = System.getenv().getOrDefault(
            "MAB_MAPPER_URL", "http://10.50.0.1:5000/api/mab-request");
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    private final PacketProcessor processor = this::process;

    @Activate
    protected void activate() {
        appId = coreService.registerApplication(APP);
        String localNodeId = clusterService.getLocalNode().id().toString();
        activeNode = shouldRunOnNode(activeNodeId, localNodeId, clusterService.getNodes().size());
        if (!activeNode) {
            LOG.info("Fallback MAB loaded but inactive on {}; configure MAB_ACTIVE_NODE for a multi-node cluster",
                    localNodeId);
            return;
        }
        worker = new ThreadPoolExecutor(1, 1, 0, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(32), new ThreadPoolExecutor.AbortPolicy());
        packetService.addProcessor(processor, PacketProcessor.advisor(2));
        // Register interest only on the two configured access devices/ports.
        // REACTIVE priority (5) stays below the metered 40004 ARP rule.
        requestArpPackets(true);
        reconciler = Executors.newSingleThreadScheduledExecutor();
        reconciler.scheduleWithFixedDelay(this::reconcile, 0, 2, TimeUnit.SECONDS);
        LOG.info("Fallback MAB active on node {} for {}; ARP cap={}pps burst={}",
                localNodeId, accessPorts, ARP_RATE, ARP_BURST);
    }

    @Deactivate
    protected void deactivate() {
        if (activeNode) {
            if (reconciler != null) {
                reconciler.shutdownNow();
            }
            packetService.removeProcessor(processor);
            if (worker != null) worker.shutdownNow();
            requestArpPackets(false);
            flowRuleService.removeFlowRulesById(appId);
            for (Meter meter : meterService.getAllMeters()) {
                if (appId.equals(meter.appId())) {
                    meterService.withdraw(DefaultMeterRequest.builder().forDevice(meter.deviceId())
                            .fromApp(appId).withUnit(meter.unit()).burst().withBands(meter.bands()).remove(), meter.id());
                }
            }
            requestedMeters.clear();
            meterRetryAfter.clear();
        }
        seen.clear();
        LOG.info("Fallback MAB stopped; only resources owned by {} were removed", APP);
    }


    static boolean shouldRunOnNode(String configuredNode, String localNode, int clusterSize) {
        if (configuredNode != null && !configuredNode.trim().isEmpty()) {
            return localNode.equals(configuredNode.trim());
        }
        // Safe default for this single-controller VNRT; multi-node deployments must pin one node.
        return clusterSize == 1;
    }

    private void requestArpPackets(boolean request) {
        for (String cp : accessPorts) {
            try {
                String[] parts = cp.split("/", 2);
                if (parts.length != 2 || !parts[1].matches("[1-9][0-9]*")) continue;
                DeviceId device = DeviceId.deviceId(parts[0]);
                PortNumber port = PortNumber.portNumber(parts[1]);
                TrafficSelector selector = DefaultTrafficSelector.builder()
                        .matchInPort(port).matchEthType(ARP).build();
                if (request) {
                    packetService.requestPackets(selector, PacketPriority.REACTIVE, appId,
                            Optional.of(device));
                } else {
                    packetService.cancelPackets(selector, PacketPriority.REACTIVE, appId,
                            Optional.of(device));
                }
            } catch (RuntimeException error) {
                LOG.warn("Could not {} ARP packet request for {}: {}",
                        request ? "register" : "cancel", cp, error.toString());
            }
        }
    }

    private void reconcile() {
        for (String cp : accessPorts) {
            try {
                String[] parts = cp.split("/", 2);
                if (parts.length != 2 || !parts[1].matches("[1-9][0-9]*")) {
                    LOG.error("Ignoring malformed MAB access point {}", cp);
                    continue;
                }
                DeviceId device = DeviceId.deviceId(parts[0]);
                PortNumber port = PortNumber.portNumber(parts[1]);
                if (!deviceService.isAvailable(device)) continue;
                Meter meter = meterFor(device);
                if (meter == null || meter.state() != MeterState.ADDED) continue;
                if (!hasIngressRule(device, port)) {
                    FlowRule rule = DefaultFlowRule.builder().forDevice(device).fromApp(appId)
                            .withSelector(DefaultTrafficSelector.builder().matchInPort(port).matchEthType(ARP).build())
                            .withTreatment(DefaultTrafficTreatment.builder().meter(meter.id())
                                    .setOutput(PortNumber.CONTROLLER).transition(NEXT_TABLE).build())
                            .withPriority(PRIORITY).forTable(0).makePermanent().build();
                    flowRuleService.applyFlowRules(rule);
                    LOG.info("MAB ARP guard requested for {}/{} with meter {}", device, port, meter.id());
                }
            } catch (RuntimeException error) {
                LOG.warn("MAB guard reconcile failed for {}: {}", cp, error.toString());
            }
        }
    }

    private Meter meterFor(DeviceId device) {
        for (Meter meter : meterService.getMeters(device)) {
            if (!appId.equals(meter.appId())) continue;
            if (meter.unit() != Meter.Unit.PKTS_PER_SEC || meter.bands().size() != 1) continue;
            Band band = meter.bands().iterator().next();
            if (band.type() == Band.Type.DROP && band.rate() == ARP_RATE
                    && band.burst() != null && band.burst() == ARP_BURST) {
                requestedMeters.put(device, meter.id());
                return meter;
            }
        }
        MeterId requested = requestedMeters.get(device);
        long now = System.currentTimeMillis();
        if (requested != null) {
            if (meterRetryAfter.getOrDefault(device, Long.MAX_VALUE) > now) return null;
            requestedMeters.remove(device, requested);
        }
        if (meterRetryAfter.getOrDefault(device, 0L) > now) return null;
        Band band = DefaultBand.builder().ofType(Band.Type.DROP).withRate(ARP_RATE)
                .burstSize(ARP_BURST).build();
        Meter submitted = meterService.submit(DefaultMeterRequest.builder().forDevice(device).fromApp(appId)
                .withUnit(Meter.Unit.PKTS_PER_SEC).burst().withBands(Collections.singleton(band)).add());
        requestedMeters.put(device, submitted.id());
        meterRetryAfter.put(device, now + 30_000);
        return submitted;
    }

    private boolean hasIngressRule(DeviceId device, PortNumber port) {
        for (FlowRule f : flowRuleService.getFlowEntries(device)) {
            if (f.priority() != PRIORITY || f.tableId() != 0) continue;
            Criterion inPortCriterion = f.selector().getCriterion(Criterion.Type.IN_PORT);
            Criterion ethTypeCriterion = f.selector().getCriterion(Criterion.Type.ETH_TYPE);
            boolean inPort = inPortCriterion instanceof PortCriterion
                    && port.equals(((PortCriterion) inPortCriterion).port());
            boolean arp = ethTypeCriterion instanceof EthTypeCriterion
                    && ((EthTypeCriterion) ethTypeCriterion).ethType().toShort() == ARP;
            if (inPort && arp) {
                if (!appId.equals(f.appId()) && conflictsReported.add(device + "/" + port)) {
                    LOG.error("MAB guard blocked: existing priority-{} ARP rule on {}/{} is owned by {}; preserving it",
                            PRIORITY, device, port, f.appId());
                }
                return true;
            }
        }
        conflictsReported.remove(device + "/" + port);
        return false;
    }

    private void process(PacketContext context) {
        if (context.isHandled() || context.inPacket() == null) return;
        Ethernet ethernet = context.inPacket().parsed();
        if (ethernet == null || ethernet.getEtherType() != Ethernet.TYPE_ARP) return;
        MacAddress mac = ethernet.getSourceMAC();
        if (mac == null || mac.isMulticast() || "00:00:00:00:00:00".equals(mac.toString())) return;
        String device = context.inPacket().receivedFrom().deviceId().toString();
        String port = context.inPacket().receivedFrom().port().toString();
        if (!accessPorts.contains(device + "/" + port)) return;
        long now = System.currentTimeMillis();
        String key = mac + "@" + device + "/" + port;
        if (seen.size() >= MAX_CACHE) seen.entrySet().removeIf(e -> e.getValue() <= now);
        if (seen.size() >= MAX_CACHE) return;
        Long previous = seen.putIfAbsent(key, now + CACHE_MS);
        if (previous != null && (previous > now || !seen.replace(key, previous, now + CACHE_MS))) return;
        try {
            worker.submit(() -> send(mac.toString(), device, port, key));
        } catch (RejectedExecutionException error) {
            seen.put(key, now + 5_000);
        }
    }

    private void send(String mac, String device, String port, String key) {
        try {
            String body = String.format("{\"mac\":\"%s\",\"deviceId\":\"%s\",\"port\":\"%s\"}", mac, device, port);
            HttpRequest request = HttpRequest.newBuilder(URI.create(endpoint)).version(HttpClient.Version.HTTP_1_1)
                    .header("Content-Type", "application/json").timeout(Duration.ofSeconds(8))
                    .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
            seen.put(key, System.currentTimeMillis() + (response.statusCode() == 200 ? 30_000 : 5_000));
            LOG.info("MAB lookup mac={} device={} port={} HTTP={}", mac, device, port, response.statusCode());
        } catch (Exception error) {
            seen.put(key, System.currentTimeMillis() + 5_000);
            LOG.warn("MAB lookup failed for {}: {}", mac, error.getClass().getSimpleName());
        }
    }
}
