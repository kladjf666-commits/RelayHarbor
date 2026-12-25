import Foundation
import Security
import SystemConfiguration

typealias Proxy = [String: Any]
typealias Services = [String: Proxy]
enum Failure: Error { case access, conflict, invalid, storage, verify, changed }

let kinds = ["HTTP", "HTTPS", "SOCKS"]
func tuple(_ kind: String) -> [String] { ["Enable", "Proxy", "Port"].map { kind + $0 } }
let keys = Set(kinds.flatMap(tuple))
func isInstalled(_ values: Proxy, _ port: Int) -> Bool {
    Set(values.keys) == keys && kinds.allSatisfy {
        values[$0 + "Enable"] as? Int == 1 && values[$0 + "Port"] as? Int == port &&
        values[$0 + "Proxy"] as? String == "127.0.0.1"
    }
}
func managed(_ values: Proxy) -> Proxy { values.filter { keys.contains($0.key) } }
func equal(_ a: Proxy, _ b: Proxy) -> Bool { NSDictionary(dictionary: a).isEqual(to: b) }

protocol Store {
    func snapshot() throws -> Services
    func write(_ updates: Services) throws
    func effective(_ expected: Proxy) -> Bool
    func lock() throws
    func unlock()
}

final class NetworkStore: Store {
    private let prefs: SCPreferences
    private var authorization: AuthorizationRef?
    private let canWrite: Bool
    private var protocols: [String: SCNetworkProtocol] = [:]

    init(writable: Bool) throws {
        var auth: AuthorizationRef?
        canWrite = writable
        if writable && geteuid() != 0 {
            guard AuthorizationCreate(nil, nil, [], &auth) == errAuthorizationSuccess else { throw Failure.access }
        }
        let name = "RelayHarbor" as CFString
        guard let session = auth != nil ? SCPreferencesCreateWithAuthorization(nil, name, nil, auth)
                                     : SCPreferencesCreate(nil, name, nil) else { throw Failure.access }
        prefs = session
        authorization = auth
    }

    deinit {
        if let auth = authorization { AuthorizationFree(auth, []) }
    }

    func effective(_ expected: Proxy) -> Bool {
        guard let live = SCDynamicStoreCopyProxies(nil) as? Proxy else { return false }
        return equal(managed(live), expected)
    }

    func lock() throws {
        guard SCPreferencesLock(prefs, false) else { throw Failure.access }
        SCPreferencesSynchronize(prefs)
    }

    func unlock() { SCPreferencesUnlock(prefs) }

    func snapshot() throws -> Services {
        guard let set = SCNetworkSetCopyCurrent(prefs),
              let services = SCNetworkSetCopyServices(set) as? [SCNetworkService] else { throw Failure.access }
        var result = Services()
        protocols.removeAll()
        for service in services where SCNetworkServiceGetEnabled(service) {
            guard let net = SCNetworkServiceGetInterface(service),
                  let name = SCNetworkInterfaceGetBSDName(net) as String?,
                  name.range(of: "^en[0-9]+$", options: .regularExpression) != nil,
                  let id = SCNetworkServiceGetServiceID(service) as String?,
                  let proto = SCNetworkServiceCopyProtocol(service, kSCNetworkProtocolTypeProxies),
                  SCNetworkProtocolGetEnabled(proto) else { continue }
            protocols[id] = proto
            result[id] = SCNetworkProtocolGetConfiguration(proto) as? Proxy ?? [:]
        }
        return result
    }

    func write(_ updates: Services) throws {
        guard canWrite else { throw Failure.access }
        for (id, values) in updates {
            guard let proto = protocols[id],
                  SCNetworkProtocolSetConfiguration(proto, values as CFDictionary) else { throw Failure.access }
        }
        guard SCPreferencesCommitChanges(prefs), SCPreferencesApplyChanges(prefs) else { throw Failure.access }
        SCPreferencesSynchronize(prefs)
    }
}

struct Session {
    let store: Store
    let receipt: URL

    func begin(_ port: Int, save: (Data) throws -> Void) throws -> Proxy {
        guard (1024...65535).contains(port), !FileManager.default.fileExists(atPath: receipt.path)
            else { throw Failure.storage }
        try store.lock()
        defer { store.unlock() }
        let current = try store.snapshot()
        guard !current.isEmpty else { throw Failure.invalid }
        var after = current
        for (id, values) in current {
            guard (values["ProxyAutoConfigEnable"] as? NSNumber)?.boolValue != true,
                  (values["ProxyAutoDiscoveryEnable"] as? NSNumber)?.boolValue != true
                else { throw Failure.conflict }
            for kind in kinds {
                after[id]?[kind + "Enable"] = 1
                after[id]?[kind + "Proxy"] = "127.0.0.1"
                after[id]?[kind + "Port"] = port
            }
        }
        // A permission dialog may have outlived the requesting backend.
        var lease = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
        guard poll(&lease, 1, 0) == 0 else { throw Failure.changed }
        let plan = ["before": current.mapValues(managed), "after": after.mapValues(managed)]
        let data = try PropertyListSerialization.data(fromPropertyList: plan, format: .binary, options: 0)
        try data.write(to: receipt, options: [.withoutOverwriting])
        let file = try FileHandle(forWritingTo: receipt)
        try file.synchronize()
        try file.close()
        try save(data)
        try store.write(after)
        guard let installed = plan["after"], let sample = installed.values.first,
              equal(try store.snapshot().mapValues(managed), installed) else { throw Failure.verify }
        return sample
    }

    func restore() throws {
        try store.lock()
        defer { store.unlock() }
        guard let record = try PropertyListSerialization.propertyList(from: Data(contentsOf: receipt),
                    format: nil) as? [String: Services],
              let before = record["before"], let after = record["after"],
              let port = after.values.first?["HTTPPort"] as? Int, (1024...65535).contains(port),
              after.values.allSatisfy({ isInstalled($0, port) }),
              Set(before.keys) == Set(after.keys) else { throw Failure.storage }
        let current = try store.snapshot()
        var changes = Services()
        for (id, installed) in after {
            guard var values = current[id], let original = before[id] else { continue }
            for kind in kinds {
                let fields = tuple(kind)
                if fields.allSatisfy({ (values[$0] as? NSObject)?.isEqual(installed[$0]) == true }) {
                    for field in fields { values[field] = original[field] }
                }
            }
            if !equal(values, current[id]!) { changes[id] = values }
        }
        if !changes.isEmpty { try store.write(changes) }
        let actual = try store.snapshot()
        guard changes.allSatisfy({ equal(actual[$0.key] ?? [:], $0.value) }),
              Set(after.keys).isSubset(of: actual.keys) else { throw Failure.verify }
        try FileManager.default.removeItem(at: receipt)
    }
}

#if FIXTURE
final class FixtureStore: Store {
    let file: URL
    init(_ file: URL) { self.file = file }
    func snapshot() throws -> Services {
        guard let result = try PropertyListSerialization.propertyList(from: Data(contentsOf: file),
              format: nil) as? Services else { throw Failure.invalid }
        return result
    }
    func write(_ updates: Services) throws {
        let result = try snapshot().merging(updates) { _, next in next }
        try PropertyListSerialization.data(fromPropertyList: result, format: .binary, options: 0)
            .write(to: file, options: .atomic)
    }
    func effective(_ expected: Proxy) -> Bool {
        !FileManager.default.fileExists(atPath: file.deletingLastPathComponent()
            .appendingPathComponent("override").path)
    }
    func lock() throws {}
    func unlock() {}
}
#endif

// The elevated process connects back once. It never accepts a file path, host,
// credentials or restore dictionary over the channel. Its journal is private.
func connectBackend(_ path: String, _ pid: pid_t, _ uid: uid_t) throws {
    #if !FIXTURE
    guard geteuid() == 0, uid != 0 else { throw Failure.access }
    #endif
    var address = sockaddr_un()
    address.sun_family = sa_family_t(AF_UNIX)
    address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
    let size = MemoryLayout.size(ofValue: address.sun_path)
    guard path.utf8.count < size, pid > 1 else { throw Failure.invalid }
    withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path.utf8) }
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    guard fd >= 0 else { throw Failure.access }
    defer { close(fd) }
    let rc = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
        }
    }
    var peer: pid_t = 0
    var user: uid_t = 0
    var group: gid_t = 0
    var length = socklen_t(MemoryLayout<pid_t>.size)
    guard rc == 0, getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &peer, &length) == 0,
          peer == pid, getpeereid(fd, &user, &group) == 0, user == uid,
          dup2(fd, STDIN_FILENO) >= 0, dup2(fd, STDOUT_FILENO) >= 0 else { throw Failure.access }
}

func respond(_ message: String) throws {
    try FileHandle.standardOutput.write(contentsOf: Data((message + "\n").utf8))
}

// The only privileged inputs are MTU and DNS/IPv6 flags. sing-tun passes
// the utun descriptor directly over the authenticated control socket.
func runTunnel(_ directory: URL) throws {
    var packet = [UInt8](repeating: 0, count: 3)
    guard recv(STDIN_FILENO, &packet, 3, MSG_WAITALL) == 3 else { throw Failure.access }
    let mtu = Int(packet[0]) * 256 + Int(packet[1])
    guard (1280...1500).contains(mtu), packet[2] <= 3 else { throw Failure.invalid }
    let task = Process()
    task.executableURL = directory.appendingPathComponent("tun-lease")
    task.arguments = [String(mtu), String(packet[2])]
    task.standardInput = FileHandle.standardInput
    task.standardOutput = FileHandle.nullDevice
    task.standardError = FileHandle.nullDevice
    do { try task.run() }
    catch { try respond("TUN_FAILED SPAWN"); return }
    task.waitUntilExit()
    guard task.terminationReason == .exit else { throw Failure.access }
    let status = task.terminationStatus
    if status == 7 { throw Failure.access }
    let errors: [Int32: String] = [10: "ROUTE", 11: "DNS", 12: "INTERFACE", 13: "FD"]
    try respond(status == 0 ? "STOPPED" : "TUN_FAILED " + (errors[status] ?? "SPAWN"))
}

func runSession(_ store: Store, _ receipt: URL, allowTunnel: Bool) throws {
    let session = Session(store: store, receipt: receipt)
    while true {
        var port: UInt16 = 0
        guard recv(STDIN_FILENO, &port, 2, MSG_WAITALL) == 2 else { return }
        guard !FileManager.default.fileExists(atPath: receipt.path) else { throw Failure.storage }
        if port == 0, allowTunnel {
            try runTunnel(receipt.deletingLastPathComponent())
            continue
        }
        do {
            let expected = try session.begin(Int(UInt16(bigEndian: port))) { data in
                // The backend must durably save the recovery record before commit.
                try respond("PLAN " + data.base64EncodedString())
                var wait = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
                var ack: UInt8 = 0
                guard poll(&wait, 1, 5000) == 1, read(STDIN_FILENO, &ack, 1) == 1,
                      ack == 1 else { throw Failure.changed }
            }
            for _ in 0..<30 {
                if store.effective(expected) { break }
                usleep(100_000)
            }
            guard store.effective(expected) else { throw Failure.verify }
            try respond("READY")
        } catch {
            if FileManager.default.fileExists(atPath: receipt.path) {
                try session.restore()
                try respond("ROLLED_BACK")
            }
            throw error
        }
        var stop: UInt8 = 0
        let count = read(STDIN_FILENO, &stop, 1)
        try session.restore()
        guard count == 1, stop == 0 else { return }
        try respond("RESTORED")
    }
}

umask(0o077)
signal(SIGPIPE, SIG_IGN)
let args = CommandLine.arguments
guard args.count >= 2 else { exit(2) }
let command = args[1]
let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
let journal = root.appendingPathComponent("system-proxy.plist")
do {
    #if FIXTURE
    let store: Store = FixtureStore(root.appendingPathComponent("fixture.plist"))
    #else
    let store: Store = try NetworkStore(writable: command == "serve" || command == "serve-tun" || command == "repair")
    #endif
    let session = Session(store: store, receipt: journal)
    if command == "inspect" {
        print(try store.snapshot().count)
    } else if command == "verify", args.count == 3 {
        guard let plan = try PropertyListSerialization.propertyList(
                from: Data(contentsOf: URL(fileURLWithPath: args[2])), format: nil) as? [String: Services],
              let after = plan["after"] else { throw Failure.storage }
        let live = try store.snapshot()
        let auto = live.values.contains {
            ($0["ProxyAutoConfigEnable"] as? NSNumber)?.boolValue == true ||
            ($0["ProxyAutoDiscoveryEnable"] as? NSNumber)?.boolValue == true
        }
        let active = after.values.first.map { store.effective($0) } ?? false
        print(active && !auto && equal(live.mapValues(managed), after) ? "OK" : "CHANGED")
    } else if command == "repair" {
        try session.restore()
    } else if (command == "serve" || command == "serve-tun"), args.count == 5, let pid = pid_t(args[3]), let uid = uid_t(args[4]) {
        try connectBackend(args[2], pid, uid)
        try runSession(store, root.appendingPathComponent("lease.plist"), allowTunnel: command == "serve-tun")
    } else { exit(2) }
} catch Failure.conflict { try? respond("PAC"); exit(3) }
catch Failure.invalid { try? respond("EMPTY"); exit(4) }
catch { exit(5) }
