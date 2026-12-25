import Foundation
import Network
import SwiftUI

struct Group: Decodable, Identifiable {
    let name: String
    let members: [String]
    let now: String
    let manual: Bool
    var id: String { name }
}

struct Subscription: Decodable, Identifiable {
    let id: String
    let title: String
    let kind: String
    let usage: Usage?
    let updated: Double?
}

struct Usage: Decodable {
    let known: Bool
    let used: Int64
    let total: Int64
    let remaining: Int64
    let remainingKnown: Bool
    let expireText: String
    let expire: Int64?
    var warning: String {
        var parts: [String] = []
        if known && total > 0 && Double(used) >= 0.9 * Double(total) {
            parts.append("流量已用 " + (Double(used) / Double(total)).formatted(.percent.precision(.fractionLength(0))))
        }
        if let expire, expire > 0 {
            let days = (Double(expire) - Date().timeIntervalSince1970) / 86400
            if days <= 3 { parts.append(days <= 0 ? "订阅已到期" : "订阅将在 " + String(Int(ceil(days))) + " 天内到期") }
        }
        return parts.joined(separator: " · ")
    }

    var summary: String {
        func size(_ bytes: Int64) -> String {
            ByteCountFormatter.string(fromByteCount: bytes, countStyle: .binary)
        }
        var parts: [String] = []
        if known { parts.append("已用 " + size(used)) }
        if remainingKnown { parts.append("剩余 " + size(remaining) + " / " + size(total)) }
        if !expireText.isEmpty { parts.append("到期 " + expireText) }
        return parts.isEmpty ? "服务商未提供用量" : parts.joined(separator: " · ")
    }
}

struct Delay: Decodable {
    let node: String
    let status: String
    let milliseconds: Int?
    let httpStatus: Int?

    var badge: String {
        milliseconds.map { String($0) + " ms" } ?? (status == "timeout" ? "超时" : "失败")
    }

    var text: String {
        switch status {
        case "success": return "\(node) · \(milliseconds ?? 0) ms"
        case "timeout": return "\(node) · 测速超时"
        default:
            if let httpStatus { return "\(node) · 内核返回 HTTP \(httpStatus)" }
            return "\(node) · 测速失败"
        }
    }
}

struct Residential: Decodable, Equatable {
    let type: String
    let server: String
    let port: Int
    let username: String
    let hasPassword: Bool
    let engine: String
}

struct Flow: Decodable {
    let node: String
    let kind: String
    let count: Int
}

struct DashboardResult: Decodable {
    let status: String
    let address: String?
    let location: String?
    let coords: [Double]?
    let at: String?
    let residential: Bool?
    let viaNode: String?
    let direct: Bool?
    let http: Int?
    let ms: Int?

    var summary: String {
        if status == "ok", let ms { return "\(ms) ms" }
        switch status {
        case "pending": return "检测中"
        case "ok": return "已查询"
        case "redirect": return "重定向 · HTTP \(http ?? 0)"
        case "limited": return "受限 · HTTP \(http ?? 0)"
        case "response": return "HTTP \(http ?? 0)"
        case "timeout": return "超时"
        case "tls": return "TLS 失败"
        default: return "请求失败"
        }
    }
}

struct AppRule: Decodable, Identifiable {
    let path: String
    let policy: String
    var id: String { path }
    var title: String { URL(fileURLWithPath: path).lastPathComponent }
    var label: String { policy == "residential" ? "仅住宅 IP" : "原订阅规则" }
}

struct BrowserBinding: Decodable {
    let directory: String
    let port: Int
    let valid: Bool
    let armed: Bool
}

struct MigrationPreview: Decodable {
    let `protocol`: String
    let credentials: Bool
    let markers: [String]
}

struct Diagnosis: Decodable {
    let phase: String
    let detail: String
    let status: String
    let http: Int?
    var summary: String {
        let result = ["ok":"通过", "response":"收到响应", "timeout":"超时", "failed":"失败", "handshake":"握手失败"]
        return (http.map { "HTTP " + String($0) + " · " } ?? "") + phase + " " + (result[status] ?? status)
    }
}

struct UpdateState: Decodable {
    var checking = false
    var checked = 0
    var failed = false
    var due = 0
    var available = ""
    var page: URL? {
        guard available.range(of: #"^[0-9]{1,8}(\.[0-9]{1,8}){1,3}$"#, options: .regularExpression) != nil else { return nil }
        return URL(string: "https://github.com/kladjf666-commits/RelayHarbor/releases/tag/mac-" + available)
    }

    var summary: String {
        if checking { return "正在检查更新…" }
        if failed { return "未能检查更新，可稍后重试" }
        if !available.isEmpty { return "发现新版本 Mac" + available }
        return checked == 0 ? "尚未检查" : "已是最新版本"
    }
}

struct ClientState: Decodable {
    var updates = UpdateState()
    var automation: [String: Bool] = [:]
    var diagnosis: [String: Diagnosis] = [:]
    var watch = ""
    var report = ""
    var logIssue = ""
    var canUndo = false
    var xray = ""
    var favorites: [String] = []
    var picked: String?
    var homeDelay: Delay?
    var speedPending: [String] = []
    var pickingFront = false
    var autoFront = false
    var autoGroup: String?
    func automatic(in group: Group?) -> Bool {
        autoFront && (pinned || (autoGroup != nil && autoGroup == group?.name))
    }
    var speedTotal = 0
    var speedDone = 0
    var measuring: Bool { speedTotal > 0 }
    var speedProgress: String { "\(speedDone)/\(speedTotal)" }
    var currentNode = ""
    var ipPending = false
    var checkingExit: Bool { ipPending && dashboard["ip"] == nil }
    var previous: DashboardResult?
    var origin: DashboardResult?
    var pinned: Bool { routeMode == "global" || residentialEnabled }
    var frontDelay: Delay? { delays.first { $0.node == currentNode } }

    var geoFiles: [String] = []
    var networkAvailable = false
    var tunLab = false
    var tunDevice: String?
    var tunIPv6 = false
    var tunDNS = false
    var helperReady = false
    var tunRestriction: String? {
        if !tunLab || !networkAvailable { return "当前构建或会话未开放 TUN。" }
        if repair { return "请先修复上次系统代理。" }
        if !apps.isEmpty || firefox != nil { return "TUN 暂不支持应用分流和 Firefox 绑定。" }
        return nil
    }
    var takeover = "local"
    var pending = "local"
    var repair = false
    var networkWarning = ""
    // The next connection's selection is independent of the idle backend mode.
    static let defaultTakeover = "system"
    func selectedTakeover(_ preference: String, ready: Bool) -> String {
        if connected { return takeover }
        if ready && !networkAvailable { return "local" }
        return preference
    }
    var takeoverTitle: String { takeoverTitle(for: takeover) }
    func takeoverTitle(for mode: String) -> String {
        switch mode {
        case "system": return "系统代理"
        case "tun": return tunDevice.map { "TUN · " + $0 } ?? "TUN"
        default: return "手动代理"
        }
    }
    var preview: MigrationPreview?
    var apps: [AppRule] = []
    var gateReason = ""
    var firefox: BrowserBinding?
    var connected = false
    var port: Int?
    var version = ""
    var architecture = ""
    var coreAvailable = false
    var groups: [Group] = []
    var active: String?
    var probe: Bool?
    var delays: [Delay] = []
    var subscriptions: [Subscription] = []
    var normal = "rule"
    var residentialEnabled = false
    var residentialMode = "rule"
    var residential: Residential?
    var residentialCheck: [String: String] = [:]
    var checkResult: String { residentialCheck["result"] ?? "" }
    var verifiedHomeIP: Bool {
        guard connected, residentialEnabled, let ip = dashboard["ip"] else { return false }
        return ip.status == "ok" && ip.address != nil && ip.residential == true
    }
    var checkTitle: String {
        switch checkResult {
        case "node": return "普通节点也无法访问检测站点"
        case "residential": return "节点可用，住宅线路访问失败"
        default: break
        }
        if verifiedHomeIP { return "住宅出口已确认" }
        if checkResult == "passed" { return "上次检测通过" }
        if homeDelay?.status == "success" { return "住宅全程测速通过" }
        if checkingExit { return "正在检测出口" }
        if let homeDelay { return homeDelay.text }
        if let ip = dashboard["ip"] {
            return ip.address == nil ? "出口检测" + ip.summary : "本次查询未确认经过住宅"
        }
        return "住宅线路尚未检测"
    }
    var connectionTitle: String {
        if pending != "local" { return "待确认" }
        if !connected { return "未连接" }
        if !residentialEnabled { return "已连接" }
        if !checkResult.isEmpty && checkResult != "passed" { return "检测失败" }
        if verifiedHomeIP || checkResult == "passed" || homeDelay?.status == "success" { return "已连接" }
        if checkingExit { return "代理已开" }
        if homeDelay != nil || dashboard["ip"] != nil { return "出口未确认" }
        return "住宅待测"
    }
    var connectionColor: Int {
        switch connectionTitle {
        case "未连接", "检测失败": return 0xDC2626
        case "已连接": return 0x16A34A
        default: return 0xD97706
        }
    }
    var front: String?
    var legacyFront: String?
    var routeMode: String { residentialEnabled ? residentialMode : normal }
    var fixedNode: String? { residentialEnabled ? legacyFront ?? front : front }
    var strictApps: Bool { firefox != nil || apps.contains { $0.policy == "residential" } }
    var modeTitle: String {
        switch routeMode {
        case "global": return "全局"
        case "direct": return "直连"
        default: return "规则"
        }
    }

    // A group may select another group. Show the actual leaf when known,
    // without presenting an unresolved or automatic choice as a verified hop.
    func routeDescription(_ group: Group?, home: Bool) -> String {
        if routeMode == "direct" { return "直连 · 不经过代理节点" }
        var path: [String] = []
        if routeMode == "global" || (home && fixedNode != nil) {
            guard let fixedNode else { return "未选择固定节点" }
            path = ["本机", fixedNode]
        } else {
            guard let group else { return "按网站匹配订阅中的规则" }
            path = [group.name]
            var item = group
            var visited = Set<String>()
            while visited.insert(item.name).inserted {
                let name = item.now
                if name.isEmpty { return (path + ["连接后自动选择"]).joined(separator: " → ") }
                if name == "DIRECT" { return (path + ["直连"]).joined(separator: " → ") }
                if name.hasPrefix("REJECT") { return (path + ["拒绝"]).joined(separator: " → ") }
                path.append(name)
                guard let next = groups.first(where: { $0.name == name }) else { break }
                item = next
            }
            guard let last = path.last, proxies.contains(last) else { return path.joined(separator: " → ") }
        }
        if home { path.append("住宅 IP") }
        return path.joined(separator: " → ")
    }
    var proxies: [String] = []
    var flows: [Flow] = []
    var dashboard: [String: DashboardResult] = [:]
    var traffic: [[Int]] = []
}

private struct Reply: Decodable {
    let networkHelper: String?
    let id: Int?
    let state: ClientState?
    let error: String?
}

/// NWPathMonitor can report the same usable path repeatedly while macOS
/// applies proxy settings. Track only routing inputs, never log their values.
struct NetworkChanges {
    private var last: [String]?
    private var latest: [String]?
    private var offlineSince: TimeInterval?
    private var forced = false
    private var due: TimeInterval?

    static func signature(_ path: NWPath) -> [String]? {
        guard path.status == .satisfied else { return nil }
        let interfaces = path.availableInterfaces.filter {
            path.usesInterfaceType($0.type) && $0.type != .loopback
        }.map { $0.name }.sorted()
        let gateways = path.gateways.map { String(describing: $0) }.sorted()
        return interfaces + gateways + [path.supportsIPv4 ? "4" : "", path.supportsIPv6 ? "6" : ""]
    }

    mutating func observe(_ value: [String]?, at now: TimeInterval) {
        guard let value else {
            if offlineSince == nil { offlineSince = now }
            return
        }
        if let since = offlineSince, now - since >= 1 { forced = true }
        let restored = offlineSince != nil
        offlineSince = nil
        guard latest != value || restored else { return }
        if last == nil { last = value }
        latest = value
        due = forced || value != last ? now + 1 : nil
    }

    mutating func wake(at now: TimeInterval) {
        forced = true
        due = now + 1
    }

    mutating func acknowledge() {
        last = latest
        forced = false
        due = nil
    }

    mutating func consume(at now: TimeInterval) -> Bool {
        guard offlineSince == nil, let due, now >= due else { return false }
        acknowledge()
        return true
    }
}

final class ClientModel: ObservableObject {
    @Published private(set) var state = ClientState()
    @Published private(set) var error: String?
    @Published private(set) var busy = true
    @Published private(set) var ready = false
    @Published private(set) var cancelling = false

    private let process = Process()
    private let incoming = Pipe()
    private let outgoing = Pipe()
    private var pending = Data()
    private var nextID = 0
    @Published private(set) var importedHTTPS = 0
    private var importingHTTPS = false
    private var request: Int?
    private var backgroundRequest = false
    @Published private(set) var connecting = false
    @Published private(set) var lastRouteTiming = ""
    private var routeRequest: (title: String, started: TimeInterval)?
    private var requestedTunnel = false
    var startingTunnel: Bool {
        (connecting && requestedTunnel) || (deferred?.1["takeover"] as? String == "tun")
    }
    private var deferred: (String, [String: Any])?
    private var closing = false
    private var shutdownCompletion: (() -> Void)?
    private var timer: Timer?
    private let pathMonitor = NWPathMonitor()
    private var networkChanges = NetworkChanges()
    var visibleGroup: (() -> (group: String, allNodes: Bool)?)?
    private var lastSnapshot = Date.distantPast

    init(resources: URL, root: URL, testKey: URL? = nil) {
        let binary = resources.appendingPathComponent("mihomo")
        let checksum = resources.appendingPathComponent("mihomo.sha256")
        let digest = ((try? String(contentsOf: checksum, encoding: .utf8)) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        var arguments = [
            "-I", "-B", "-S", resources.appendingPathComponent("backend.py").path,
            root.path, binary.path, digest, resources.appendingPathComponent("check-socket").path,
            resources.appendingPathComponent("catalog-vault").path
        ]
        if let testKey { arguments.append(testKey.path) }
        process.arguments = arguments
        process.environment = ["PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"]
        process.standardInput = outgoing
        process.standardOutput = incoming
        process.standardError = FileHandle.nullDevice
        incoming.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            if chunk.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { self?.receive(chunk) }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.didExit() }
        }
        do {
            try process.run()
            outgoing.fileHandleForReading.closeFile()
            incoming.fileHandleForWriting.closeFile()
        } catch {
            incoming.fileHandleForReading.readabilityHandler = nil
            busy = false
            self.error = "无法启动本机 Python 后台。请安装 Apple 命令行工具。"
        }
        if testKey == nil {
            pathMonitor.pathUpdateHandler = { [weak self] path in
                guard let self else { return }
                self.networkChanges.observe(NetworkChanges.signature(path), at: ProcessInfo.processInfo.systemUptime)
            }
            pathMonitor.start(queue: .main)
        }
        var nextPoll = Date.distantPast
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            guard let self, self.state.measuring || self.state.ipPending || Date() >= nextPoll else { return }
            nextPoll = Date().addingTimeInterval(self.state.speedPending.isEmpty ? 1.95 : 0.95)
            let updates = self.state.updates
            let due = self.state.automation["updates"] == true && updates.due > 0 &&
                Date().timeIntervalSince1970 >= Double(updates.due)
            guard updates.checking || due || self.state.measuring || self.state.connected || (self.state.coreAvailable && self.state.active != nil &&
                (self.state.automation["speed"] == true || self.state.automation["refresh"] == true)) else { return }
            if !self.state.flows.isEmpty && Date().timeIntervalSince(self.lastSnapshot) >= 6 {
                self.state.flows = []
            }
            self.pollVisible()
        }
    }

    func pollVisible() {
        let scope = visibleGroup?()
        send("status", ["visible": scope != nil, "group": scope?.group ?? "", "allNodes": scope?.allNodes ?? false])
    }

    func networkChanged() {
        guard state.active != nil else { return }
        // Coalesce path and wake notifications, including during a route change.
        networkChanges.wake(at: ProcessInfo.processInfo.systemUptime)
    }

    func send(_ action: String, _ fields: [String: Any] = [:]) {
        guard ready, !closing else { return }
        var fields = fields
        let titles = ["connect": "开启代理", "switch-takeover": "切换接管", "select": "切换节点", "front": "切换前置"]
        if titles[action] != nil && fields["clicked"] == nil {
            // Preserve the time of the click if a background poll is in flight.
            fields["clicked"] = ProcessInfo.processInfo.systemUptime
        }
        let background = ["status", "check-updates", "measure", "measure-group", "measure-all", "measure-home",
                          "quick-speed", "cancel-speed"].contains(action)
        if request != nil {
            if action != "status", backgroundRequest, deferred == nil {
                deferred = (action, fields)
                busy = !background
            }
            return
        }
        if let title = titles[action], let started = fields.removeValue(forKey: "clicked") as? TimeInterval {
            routeRequest = (title, started)
        } else {
            routeRequest = nil
        }
        importingHTTPS = action == "import" && fields["kind"] as? String == "https"
        // Speed commands only schedule/cancel work. Allow a user action to
        // queue behind their brief acknowledgement, just like a status poll.
        backgroundRequest = background
        connecting = action == "connect" || action == "switch-takeover"
        requestedTunnel = fields["takeover"] as? String == "tun"
        nextID += 1
        request = nextID
        busy = !backgroundRequest
        cancelling = false
        if action != "status" { error = nil }
        var payload = fields
        if action == "status", networkChanges.consume(at: ProcessInfo.processInfo.systemUptime) {
            payload["networkChanged"] = true
        }
        payload["action"] = action
        payload["id"] = nextID
        write(payload)
    }

    func stopForSleep() {
        if request == nil { send("disconnect"); return }
        if busy { cancel() }
        deferred = ("disconnect", [:])
    }

    func cancel() {
        guard busy, ready, !closing, !cancelling else { return }
        if deferred != nil {
            deferred = nil
            busy = false
        } else {
            cancelling = true
            write(["action": "cancel"])
        }
    }

    func showError(_ message: String) { error = message }

    private func write(_ payload: [String: Any]) {
        do {
            var data = try JSONSerialization.data(withJSONObject: payload)
            data.append(10)
            try outgoing.fileHandleForWriting.write(contentsOf: data)
        } catch {
            didExit()
        }
    }

    private func receive(_ chunk: Data) {
        guard !chunk.isEmpty else { return }
        pending.append(chunk)
        while let end = pending.firstIndex(of: 10) {
            let line = pending[..<end]
            pending.removeSubrange(...end)
            guard let reply = try? JSONDecoder().decode(Reply.self, from: line) else {
                error = "无法解析后台状态，请退出并重新打开应用。"
                busy = false
                request = nil
                connecting = false
                continue
            }
            if let token = reply.networkHelper {
                guard connecting, !closing, !cancelling, process.isRunning else { continue }
                let pid = process.processIdentifier
                let id = request
                DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                    if !requestNetworkHelper(token, backend: pid) {
                        DispatchQueue.main.async { [weak self] in
                            guard let self, self.request == id else { return }
                            self.cancel()
                        }
                    }
                }
                continue
            }
            if let updated = reply.state {
                if backgroundRequest { lastSnapshot = Date() }
                // The backend already began a fresh probe after takeover.
                if connecting && reply.error == nil && updated.connected {
                    networkChanges.acknowledge()
                }
                state = updated
                if !closing && process.isRunning { ready = true }
            }
            if let message = reply.error { error = message }
            if reply.id == request || reply.id == nil {
                if let timing = routeRequest {
                    let elapsed = ProcessInfo.processInfo.systemUptime - timing.started
                    lastRouteTiming = timing.title + (reply.error == nil ? "完成" : "失败") + String(format: " · %.2f 秒", elapsed)
                    routeRequest = nil
                }
                if importingHTTPS && reply.error == nil && reply.state != nil { importedHTTPS += 1 }
                importingHTTPS = false
                request = nil
                connecting = false
                busy = false
                cancelling = false
                if let (action, fields) = deferred {
                    deferred = nil
                    send(action, fields)
                }
            }
        }
    }

    private func didExit() {
        ready = false
        busy = false
        cancelling = false
        request = nil
        connecting = false
        state.connected = false
        state.port = nil
        state.probe = nil
        state.dashboard = [:]
        state.previous = nil
        state.origin = nil
        state.ipPending = false
        state.speedTotal = 0
        state.traffic = []
        state.flows = []
        state.firefox = nil
        if !closing && error == nil { error = "后台已退出。请重新打开 RelayHarbor。" }
        let completion = shutdownCompletion
        shutdownCompletion = nil
        completion?()
    }

    func shutdown(_ completion: @escaping () -> Void) {
        guard !closing else { return }
        closing = true
        pathMonitor.cancel()
        timer?.invalidate()
        shutdownCompletion = completion
        try? outgoing.fileHandleForWriting.close()
        if !process.isRunning { didExit() }
    }
}
