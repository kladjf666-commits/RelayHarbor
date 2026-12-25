// Offline map regression. Build separately with the production Swift views.
import SwiftUI

@main
struct AtlasRegression {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        // Self-generated notifications around first connection must not
        // invalidate a probe which is already using the new path.
        var changes = NetworkChanges()
        changes.observe(["en0", "gateway-A"], at: 0)
        changes.observe(["en0", "gateway-B"], at: 0.2)
        changes.acknowledge()
        for second in 1...6 {
            changes.observe(["en0", "gateway-B"], at: Double(second))
            precondition(!changes.consume(at: Double(second)))
        }
        changes.observe(["en1"], at: 7)
        changes.observe(["en0", "gateway-B"], at: 7.5)
        precondition(!changes.consume(at: 9))
        changes.observe(["en1"], at: 10)
        changes.observe(["en1", "gateway-C"], at: 10.7)
        precondition(!changes.consume(at: 11))
        precondition(changes.consume(at: 12))
        precondition(!changes.consume(at: 14))
        changes.observe(nil, at: 15)
        changes.observe(["en1", "gateway-C"], at: 17)
        precondition(changes.consume(at: 18.1))
        changes.wake(at: 19)
        changes.wake(at: 19.4)
        precondition(changes.consume(at: 21))
        precondition(!changes.consume(at: 22))
        var startup = ClientState()
        let initial = ClientState.defaultTakeover
        precondition(startup.selectedTakeover(initial, ready: false) == "system")
        precondition(startup.selectedTakeover(initial, ready: true) == "local")
        startup.networkAvailable = true
        startup.tunLab = true
        precondition(!startup.connected && startup.selectedTakeover(initial, ready: true) == "system")
        precondition(startup.takeoverTitle(for: initial) == "系统代理")
        for mode in ["local", "tun"] {
            precondition(startup.selectedTakeover(mode, ready: true) == mode)
        }
        startup.connected = true
        startup.takeover = "tun"
        precondition(startup.selectedTakeover(initial, ready: true) == "tun")
        let controls = AtlasControls()
        var state = ClientState()
        state.active = "fixture"
        state.connected = true
        state.residentialEnabled = true
        state.front = "香港 02"
        state.proxies = ["香港 01", "香港 02", "伦敦", "英国", "日本", "美国", "新加坡", "台湾"]
        precondition(state.connectionTitle == "住宅待测")
        state.ipPending = true
        precondition(state.connectionTitle == "代理已开" && !state.verifiedHomeIP)
        state.ipPending = false
        state.homeDelay = Delay(node: "住宅全程", status: "success", milliseconds: 219, httpStatus: nil)
        precondition(state.connectionTitle == "已连接" && !state.verifiedHomeIP)
        state.homeDelay = nil
        let decoder = JSONDecoder()
        func ip(_ json: String) throws -> DashboardResult {
            try decoder.decode(DashboardResult.self, from: Data(json.utf8))
        }
        state.dashboard["ip"] = try ip(#"{"status":"ok","address":"fixture","direct":true,"residential":false}"#)
        precondition(!state.verifiedHomeIP && state.connectionTitle == "出口未确认")
        state.origin = try ip(#"{"status":"ok","address":"origin","coords":[31.2,121.5],"location":"Shanghai"}"#)
        let exit = try ip(#"{"status":"ok","address":"fixture","coords":[45.5,-122.7],"location":"US · Oregon · Portland","residential":true,"viaNode":"香港 02","at":"12:30:45"}"#)
        state.dashboard["ip"] = exit
        precondition(state.verifiedHomeIP && state.connectionTitle == "已连接")
        state.ipPending = true
        precondition(!state.checkingExit && state.connectionTitle == "已连接")
        state.ipPending = false
        state.residentialCheck = ["result":"residential"]
        precondition(state.connectionTitle == "检测失败")
        state.residentialCheck = [:]
        let map = AtlasMap(state: state, busy: false, controls: controls, choose: {_,_ in}, openNodes: {}, openApps: {})
        precondition(map.observation(nil, title: "住宅出口") == nil)
        let origin = map.observation(state.origin, title: "连接前")!
        let endpoint = map.observation(exit, title: "住宅出口")!
        precondition(endpoint.latitude == 45.5 && endpoint.longitude == -122.7 && endpoint.aliases.last == "Portland")
        let hk = AtlasGeography.shared.site("香港 02")!
        let sites = [endpoint, origin, hk] + state.proxies.compactMap(AtlasGeography.shared.site)
        for size in [CGSize(width: 554, height: 349), CGSize(width: 340, height: 260)] {
            let projection = Projection(size, sites, controls, route: [origin, hk, endpoint])
            let labels = projection.labels(sites, route: [origin, hk, endpoint])
            precondition(labels[endpoint] != nil && labels[origin] != nil && labels[hk] != nil)
            let a = projection.point(hk), b = projection.point(endpoint)
            precondition(b.x > a.x && b.y < a.y && b.x-a.x < 180 * projection.scale)
        }
        if CommandLine.arguments.count == 2 {
            let view = NSHostingView(rootView: map.frame(width: 554, height: 463).padding(12).background(Color.mist))
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 578, height: 487),
                                  styleMask: [.borderless], backing: .buffered, defer: false)
            window.contentView = view
            window.display()
            RunLoop.main.run(until: Date().addingTimeInterval(0.2))
            let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
            view.cacheDisplay(in: view.bounds, to: bitmap)
            try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
        }
    }
}
