import SwiftUI

struct AtlasSite: Decodable, Hashable, Identifiable {
    let longitude: Double
    let latitude: Double
    let aliases: [String]
    var id: String { aliases[0] }

    func matches(_ name: String) -> Bool {
        let upper = name.uppercased()
        let words = upper.split(whereSeparator: { !$0.isASCII || !$0.isLetter }).map(String.init)
        return aliases.contains { alias in
            if alias.unicodeScalars.contains(where: { !$0.isASCII }) {
                return upper.contains(alias)
            }
            let phrase = alias.split(separator: " ").map(String.init)
            return words.windows(ofCount: phrase.count).contains(phrase)
        }
    }
}

private extension Array where Element == String {
    func windows(ofCount width: Int) -> [[String]] {
        guard width > 0, count >= width else { return [] }
        if width == 1 { return map { [$0] } }
        return (0...(count - width)).map { Array(self[$0..<($0 + width)]) }
    }
}

struct AtlasGeography: Decodable {
    let land: [[[Double]]]
    let sites: [AtlasSite]

    static let shared: AtlasGeography = {
        guard let path = Bundle.main.url(forResource: "atlas-geography", withExtension: "json"),
              let data = try? Data(contentsOf: path),
              let geography = try? JSONDecoder().decode(AtlasGeography.self, from: data) else {
            return AtlasGeography(land: [], sites: [])
        }
        return geography
    }()

    func site(_ name: String) -> AtlasSite? {
        let lower = name.lowercased()
        guard !lower.contains("://"), !lower.contains("token="), !lower.contains("password=") else { return nil }
        return sites.first { $0.matches(name) }
    }
}

enum AtlasTab: String, CaseIterable {
    case route = "默认线路"
    case apps = "应用分流"
    case live = "活跃连接"
}

final class AtlasControls: ObservableObject {
    @Published var tab = AtlasTab.route
    @Published var group = ""
    @Published var zoom = 1.0
    @Published var pan = CGSize.zero
    @Published var showNodes = false
    @Published var search = ""
    @Published var city: String?
    @Published var application = ""

    func scale(_ factor: Double, around anchor: CGPoint, in size: CGSize) {
        let next = min(6, max(1, zoom * factor))
        if next == 1 { reset(); return }
        let ratio = next / zoom
        let x = anchor.x - size.width / 2
        let y = anchor.y - size.height / 2
        pan = CGSize(width: x + (pan.width - x) * ratio, height: y + (pan.height - y) * ratio)
        zoom = next
    }

    func reset() {
        zoom = 1
        pan = .zero
    }
}

struct AtlasMap: View {
    let state: ClientState
    let busy: Bool
    @ObservedObject var controls: AtlasControls
    let choose: (String?, String) -> Void
    let openNodes: () -> Void
    let openApps: () -> Void
    @Environment(\.colorScheme) private var appearance

    private var geography: AtlasGeography { .shared }
    private var selectedGroup: Group? { state.groups.first { $0.name == controls.group } ?? state.groups.first }
    private var application: AppRule? {
        state.apps.first { $0.id == controls.application } ?? state.apps.first
    }
    private var choosingFront: Bool {
        if controls.tab == .live { return false }
        if controls.tab == .apps { return application?.policy == "residential" }
        return state.pinned
    }
    private var current: String {
        if choosingFront { return state.fixedNode ?? "" }
        return selectedGroup?.now ?? ""
    }
    private var options: [String] {
        if controls.tab == .apps { return choosingFront ? state.proxies : [] }
        if state.pinned { return state.proxies }
        if state.routeMode == "direct" { return [] }
        return selectedGroup?.members ?? []
    }
    private var canChoose: Bool {
        !busy && controls.tab == .route && (choosingFront || selectedGroup?.manual == true)
    }

    private var markers: [(site: AtlasSite, names: [String], active: Bool)] {
        switch controls.tab {
        case .apps:
            return grouped(options, active: state.connected && state.residentialEnabled ? [current] : [])
        case .live:
            let liveNodes = state.flows.filter { !$0.node.isEmpty }.map(\.node)
            return grouped(liveNodes, active: Set(liveNodes))
        case .route:
            if let hop = state.dashboard["ip"]?.viaNode, state.connected {
                return grouped(options + [hop], active: [hop])
            }
            return grouped(options, active: state.connected && state.dashboard["ip"] == nil ? [current] : [])
        }
    }

    private func grouped(_ names: [String], active: Set<String>)
        -> [(site: AtlasSite, names: [String], active: Bool)] {
        var locations: [AtlasSite: [String]] = [:]
        for name in Set(names) {
            if let site = geography.site(name) { locations[site, default: []].append(name) }
        }
        return locations.keys.sorted { $0.id < $1.id }.map { site in
            let nodes = (locations[site] ?? []).sorted()
            return (site, nodes, !active.isDisjoint(with: nodes))
        }
    }

    func observation(_ result: DashboardResult?, title: String) -> AtlasSite? {
        guard controls.tab == .route, state.connected, result?.status == "ok",
              result?.address != nil, let coords = result?.coords, coords.count == 2,
              abs(coords[0]) <= 90, abs(coords[1]) <= 180 else { return nil }
        let city = result?.location?.components(separatedBy: " · ").last ?? ""
        return AtlasSite(longitude: coords[1], latitude: coords[0], aliases: [title, city])
    }

    private var exitTitle: String {
        if state.verifiedHomeIP { return "住宅出口" }
        return state.dashboard["ip"]?.direct == true ? "直连出口" : "当前出口"
    }

    private func badge(_ site: AtlasSite, _ color: Color) -> some View {
        VStack(spacing: 2) {
            Text(site.id).font(.system(size: 12, weight: .bold))
            if let city = site.aliases.last, !city.isEmpty {
                Text(city).font(.system(size: 10)).lineLimit(1).minimumScaleFactor(0.8)
            }
        }.padding(.horizontal, 4).frame(width: 72, height: 44)
            .foregroundStyle(.white).background(color, in: RoundedRectangle(cornerRadius: 10))
            .allowsHitTesting(false)
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 3) {
                ForEach(AtlasTab.allCases, id: \.self) { tab in
                    Button { controls.tab = tab; controls.reset() } label: {
                        Text(tab.rawValue).font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(tab == controls.tab ? Color.accent : .meta)
                            .padding(.horizontal, 11).frame(height: 30)
                            .background(tab == controls.tab ? Color(hex: 0xE6EFFF) : .clear,
                                        in: RoundedRectangle(cornerRadius: 9))
                    }.buttonStyle(.plain)
                }
                Spacer()
                if controls.tab != .live {
                    Menu {
                        if controls.tab == .apps {
                            ForEach(state.apps) { item in Button(item.title) { controls.application = item.id } }
                            Button("应用分流", action: openApps)
                        } else {
                            if !choosingFront {
                                ForEach(state.groups) { group in Button(group.name) { controls.group = group.name; controls.reset() } }
                            }
                            Button("节点列表", action: openNodes)
                        }
                    } label: {
                        HStack {
                            Text(scopeName).lineLimit(1).frame(maxWidth: 98)
                            Image(systemName: "chevron.down").font(.system(size: 9))
                        }.font(.system(size: 12, weight: .medium)).padding(.horizontal, 12)
                            .frame(height: 30).background(Color.mist, in: RoundedRectangle(cornerRadius: 9))
                    }.menuStyle(.borderlessButton).menuIndicator(.hidden)
                        .frame(maxWidth: 150, alignment: .trailing).clipped()
                }
            }.padding(.horizontal, 12).frame(height: 48)
            GeometryReader { geometry in
                let size = geometry.size
                let items = markers.sorted { $0.active && !$1.active }
                let exit = observation(state.dashboard["ip"], title: exitTitle)
                let original = state.checkingExit ? nil : observation(state.origin, title: "连接前")
                let measured = [exit, original].compactMap { $0 }
                let sites = measured + items.map(\.site)
                let hop = controls.tab == .route ? state.dashboard["ip"]?.viaNode.flatMap(geography.site) : nil
                let path = [original, hop, exit].compactMap { $0 }
                let projection = Projection(size, sites, controls, route: path)
                let labels = projection.labels(sites, route: path)
                let navy = Color(hex: 0x183A70)
                let teal = Color(hex: 0x007A72)
                ZStack(alignment: .topLeading) {
                    Canvas { context, _ in
                        projection.draw(&context, geography.land)
                        if let hop {
                            if let original {
                                projection.arc(&context, projection.point(original), projection.point(hop), .accent, false)
                            }
                            if let exit {
                                projection.arc(&context, projection.point(hop), projection.point(exit), teal, true)
                            }
                        } else if let original, let exit, state.dashboard["ip"]?.direct == true {
                            projection.arc(&context, projection.point(original), projection.point(exit), teal, true)
                        }
                        for marker in items {
                            let point = projection.point(marker.site)
                            if let label = labels[marker.site] {
                                var leader = Path()
                                leader.move(to: point)
                                leader.addLine(to: label)
                                context.stroke(leader, with: .color(Color.accent.opacity(0.48)), lineWidth: 1)
                            }
                            let r: CGFloat = marker.active ? 5 : 3
                            context.fill(Path(ellipseIn: CGRect(x: point.x-r, y: point.y-r, width: 2*r, height: 2*r)),
                                         with: .color(marker.active ? .accent : Color(hex: 0x6096DA)))
                        }
                        for site in measured {
                            let point = projection.point(site)
                            let color = site == exit ? teal : navy
                            if let label = labels[site] {
                                var line = Path()
                                line.move(to: point)
                                line.addLine(to: label)
                                context.stroke(line, with: .color(color), lineWidth: 1.5)
                            }
                            context.fill(Path(ellipseIn: CGRect(x: point.x-6, y: point.y-6, width: 12, height: 12)),
                                         with: .color(.white))
                            context.fill(Path(ellipseIn: CGRect(x: point.x-4, y: point.y-4, width: 8, height: 8)),
                                         with: .color(color))
                        }
                    }.background(Color(hex: 0xEAF3FF))
                    MapInput(controls: controls)
                    ForEach(measured) { site in
                        if let point = labels[site] {
                            badge(site, site == exit ? teal : navy).position(point)
                        }
                    }
                    ForEach(items, id: \.site.id) { marker in
                        if let point = labels[marker.site] {
                            markerView(marker.names, active: marker.active, city: marker.site.id).position(point)
                        }
                    }
                    VStack(spacing: 3) {
                        Text("N").font(.system(size: 11, weight: .bold))
                        Image(systemName: "location.north.fill")
                    }.foregroundStyle(Color(hex: 0x5778A4)).padding(16)
                        .frame(maxWidth: .infinity, alignment: .trailing).allowsHitTesting(false)
                    VStack(spacing: 6) {
                        mapButton("plus", label: "放大") { controls.scale(1.3, around: center(size), in: size) }
                        mapButton("minus", label: "缩小") { controls.scale(1 / 1.3, around: center(size), in: size) }
                        mapButton("scope", label: "恢复地图视图", action: controls.reset)
                    }.padding(12).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
                }.clipped()
            }
            HStack {
                VStack(alignment: .leading, spacing: 5) {
                    Text(state.active == nil && controls.tab == .route ? "添加订阅后查看线路" : footerTitle)
                        .font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    Text(footerHint).font(.system(size: 12)).foregroundStyle(Color.meta).lineLimit(2)
                }
                Spacer()
                if controls.tab == .apps { Button("查看应用", action: openApps) }
                if controls.tab == .route {
                    Button(options.isEmpty ? "节点页" : "所有节点 · \(options.count)") {
                        if options.isEmpty { openNodes() } else { controls.search = ""; controls.showNodes = true }
                    }.popover(isPresented: $controls.showNodes) { nodeList(options) }
                }
            }.buttonStyle(AtlasButton(kind: .secondary, height: 32)).padding(.horizontal, 16).frame(height: 66)
        }.card(true)
    }

    private var scopeName: String {
        if controls.tab == .apps { return application?.title ?? "选择应用" }
        if choosingFront { return "固定节点" }
        return selectedGroup?.name ?? "节点列表"
    }

    private var footerTitle: String {
        switch controls.tab {
        case .apps:
            guard let application else { return "尚未设置应用策略" }
            if application.policy == "original" { return "按原订阅规则分流" }
            if !state.connected { return "仅住宅 IP · 未连接" }
            if !state.residentialEnabled { return "仅住宅 IP · 已拒绝" }
            return current + " → 住宅出口"
        case .live:
            let count = state.flows.reduce(0) { $0 + $1.count }
            return count > 0 ? "\(count) 条活跃连接" : "没有活跃连接"
        case .route:
            if let ip = state.dashboard["ip"], ip.address != nil {
                if ip.direct == true { return "本次查询直连" }
                if let node = ip.viaNode { return node + " → " + exitTitle }
                return exitTitle + " · 未确认前置节点"
            }
            return state.routeDescription(selectedGroup, home: state.residentialEnabled)
        }
    }

    private var footerHint: String {
        if controls.tab == .route && state.active != nil {
            if state.checkingExit { return "正在检测出口 IP…" }
            if let result = state.dashboard["ip"] {
                if result.address == nil {
                    return "IPinfo " + result.summary + (state.automation["ip"] == true ? " · 将自动重试" : "")
                }
                if result.coords?.count != 2 { return "IPinfo 未返回出口坐标 · 节点按名称估算" }
                if state.residentialEnabled && result.residential != true {
                    return "本次查询未确认经过住宅 · 按当前规则显示出口"
                }
                return "IPinfo · " + exitTitle + " " + (result.at ?? "") + " · 节点按名称估算"
            }
            if state.residentialEnabled { return "住宅跟随固定节点 · 节点按名称估算" }
            switch state.routeMode {
            case "rule": return "按网站分流 · 换节点只影响使用这个组的请求"
            case "global": return "默认代理流量共用这个节点 · 地图为示意"
            default: return "单独设置的应用仍按应用策略处理"
            }
        }
        if controls.tab == .apps && choosingFront {
            return "仅住宅应用共用固定节点，可在「节点」页更换"
        }
        return "按名称示意 · 非实测路径"
    }

    private func center(_ size: CGSize) -> CGPoint {
        CGPoint(x: size.width / 2, y: size.height / 2)
    }

    private func nodeList(_ names: [String]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            TextField("按名称搜索", text: $controls.search)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(names.filter { controls.search.isEmpty || $0.localizedCaseInsensitiveContains(controls.search) },
                            id: \.self) { name in
                        Button {
                            use(name)
                            controls.city = nil
                            controls.showNodes = false
                            controls.search = ""
                        } label: {
                            HStack {
                                Label(name, systemImage: name == current ? "checkmark.circle.fill" : "circle")
                                    .lineLimit(1)
                                Spacer()
                                if let delay = state.delays.first(where: { $0.node == name }) {
                                    Text(delay.badge).font(.caption.monospacedDigit())
                                }
                            }
                        }
                        .disabled(!canChoose)
                    }
                }
            }
            .frame(maxHeight: 240)
        }
        .padding(12).frame(width: 260)
    }

    @ViewBuilder
    private func markerView(_ names: [String], active: Bool, city: String) -> some View {
        if controls.tab != .route {
            markerLabel(city, count: names.count, active: active)
        } else if names.count == 1, let name = names.first {
            Button { use(name) } label: { markerLabel(city, count: 1, active: active) }
                .buttonStyle(.plain).disabled(!canChoose)
                .accessibilityLabel(name)
        } else {
            Button {
                controls.search = ""
                controls.city = city
            } label: {
                markerLabel(city, count: names.count, active: active)
            }
            .buttonStyle(.plain)
            .popover(isPresented: Binding(get: { controls.city == city },
                                          set: { if !$0 { controls.city = nil } })) {
                nodeList(names)
            }
        }
    }

    private func markerLabel(_ city: String, count: Int, active: Bool) -> some View {
        VStack(spacing: 3) {
            Text(city).font(.system(size: 12, weight: .bold)).lineLimit(1)
            Text(count > 1 ? "\(count) 个节点" : active ? (controls.tab == .live ? "有连接" : "已选中") : "1 个节点").font(.system(size: 10))
        }.frame(width: 72, height: 44)
            .foregroundStyle(active ? Color.white : Color(hex: 0x284F86))
            .background(active ? Color(hex: 0x1D4ED8) : .surface, in: RoundedRectangle(cornerRadius: 10))
            .shadow(color: Color.ink.opacity(0.15), radius: 4, y: 2)
    }

    private func use(_ name: String) {
        guard canChoose else { return }
        if choosingFront {
            choose(nil, name)
        } else if let selectedGroup {
            choose(selectedGroup.name, name)
        }
    }

    private func mapButton(_ icon: String, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: icon).frame(width: 28, height: 28).card(radius: 8) }
            .buttonStyle(.plain)
            .help(label).accessibilityLabel(label)
    }

}

struct Projection {
    let size: CGSize
    let scale: CGFloat
    let origin: CGPoint
    let longitude: Double

    init(_ size: CGSize, _ sites: [AtlasSite], _ controls: AtlasControls, route: [AtlasSite]) {
        self.size = size
        var lon = 40.0, lat = 16.0, fit = size.width / 365
        // Fit the measured path first. Other cities remain selectable on the
        // map when in view, and in the full node list at every zoom level.
        let focus = route.count >= 2 ? route : sites
        let lons = focus.map(\.longitude).sorted()
        if let first = lons.first, let north = focus.map(\.latitude).max(), let south = focus.map(\.latitude).min() {
            let edges = zip(lons, lons.dropFirst() + [first + 360])
            // Prefer a map seam that does not cut across a measured leg, even
            // when another gap between unused candidate cities is wider.
            func score(_ edge: (Double, Double)) -> Double {
                let center = (edge.0 + edge.1) / 2 - 180
                let xs = route.map { $0.longitude + ((center - $0.longitude) / 360).rounded() * 360 }
                let splits = zip(xs, xs.dropFirst()).filter { abs($0.0 - $0.1) > 180 }.count
                return edge.1 - edge.0 - Double(splits) * 360
            }
            if let gap = edges.max(by: { score($0) < score($1) }) {
                let span = 360 - (gap.1 - gap.0)
                lon = gap.1 + span / 2
                if lon > 180 { lon -= 360 }
                lat = (north + south) / 2
                fit = max(0.25, min((size.width - 180) / max(span, 38), (size.height - 126) / max(north - south, 24)))
            }
        }
        longitude = lon
        scale = fit * controls.zoom
        origin = CGPoint(x: size.width / 2 + controls.pan.width - lon * scale,
                         y: size.height / 2 + controls.pan.height + lat * scale)
    }

    func nearest(_ lon: Double, _ lat: Double) -> CGPoint {
        xy(lon + ((longitude-lon)/360).rounded() * 360, lat)
    }

    func point(_ site: AtlasSite) -> CGPoint { nearest(site.longitude, site.latitude) }
    func xy(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: origin.x + x * scale, y: origin.y - y * scale) }

    func labels(_ sites: [AtlasSite], route: [AtlasSite]) -> [AtlasSite: CGPoint] {
        var result = [AtlasSite: CGPoint]()
        var used = [CGRect(x: size.width-48, y: size.height-120, width: 48, height: 120),
                    CGRect(x: size.width-44, y: 0, width: 44, height: 62)]
        let bounds = CGRect(origin: .zero, size: size)
        var trace = [CGPoint]()
        for (from, to) in zip(route, route.dropFirst()) {
            let a = point(from), b = point(to), c = bend(a, b)
            for i in 0...40 {
                let t = CGFloat(i) / 40, u = 1 - t
                trace.append(CGPoint(x: u*u*a.x + 2*t*u*c.x + t*t*b.x, y: u*u*a.y + 2*t*u*c.y + t*t*b.y))
            }
        }
        for site in sites where result[site] == nil {
            let p = point(site)
            if !bounds.contains(p) { continue }
            var fallback: CGRect?
            for (dx,dy) in [(0,-32),(0,32),(46,0),(-46,0),(52,-38),(-52,38),(0,84),(0,-84),(84,0),(-84,0)] {
                let region = CGRect(x: p.x + CGFloat(dx) - 38, y: p.y + CGFloat(dy) - 24, width: 76, height: 48)
                if bounds.contains(region) && !used.contains(where: { $0.intersects(region) }) {
                    if fallback == nil { fallback = region }
                    if trace.contains(where: { region.contains($0) }) { continue }
                    fallback = region
                    break
                }
            }
            if let region = fallback {
                used.append(region)
                result[site] = CGPoint(x: region.midX, y: region.midY)
            }
        }
        return result
    }

    private func bend(_ a: CGPoint, _ b: CGPoint) -> CGPoint {
        CGPoint(x: (a.x+b.x)/2, y: min(a.y, b.y)-min(86, abs(a.x-b.x)*0.3))
    }

    func arc(_ context: inout GraphicsContext, _ a: CGPoint, _ b: CGPoint, _ tone: Color, _ dashed: Bool) {
        guard hypot(a.x-b.x, a.y-b.y) > 8 else { return }
        var path = Path()
        path.move(to: a)
        path.addQuadCurve(to: b, control: bend(a, b))
        context.stroke(path, with: .color(tone), style: StrokeStyle(lineWidth: dashed ? 1.5 : 2.8,
                                                                   lineCap: .round, dash: dashed ? [5,4] : []))
    }

    func draw(_ context: inout GraphicsContext, _ land: [[[Double]]]) {
        let start = Int(floor(-origin.x/scale/360 + 0.5))
        let end = Int(floor((size.width-origin.x)/scale/360 + 0.5))
        var paths = [Path]()
        for turn in start...end {
            for polygon in land {
                var shape = Path()
                shape.addLines(polygon.map { xy($0[0] + Double(turn*360), $0[1]) })
                shape.closeSubpath()
                if shape.boundingRect.intersects(CGRect(origin: .zero, size: size)) { paths.append(shape) }
            }
        }
        for (width, color) in [(19.0,0xDDEDFE), (10.0,0xCDE4FF), (1.0,0xA4C5E9)] {
            for path in paths {
                if width == 1 { context.fill(path, with: .color(Color(hex: 0xF9FBFF))) }
                context.stroke(path, with: .color(Color(hex: color)), style: StrokeStyle(lineWidth: width, lineJoin: .round))
            }
        }
        let step = [0.25,0.5,1,2,5,10,15,30,45,60,90].first { $0 * scale >= 62 } ?? 90
        var grid = Path()
        func label(_ number: Double, _ suffix: String) -> Text {
            Text(String(format: "%g°", abs(number)) + (number == 0 ? "" : suffix))
                .font(.system(size: 10)).foregroundColor(Color(hex: 0x7496BE))
        }
        let x0 = ceil(-origin.x/scale/step)*step
        for lon in stride(from: x0, through: (size.width-origin.x)/scale, by: step) {
            let x = xy(lon,0).x
            grid.move(to: CGPoint(x: x,y: 0)); grid.addLine(to: CGPoint(x: x,y: size.height))
            let n = lon - (lon/360).rounded() * 360
            context.draw(label(n, n < 0 ? "W" : "E"), at: CGPoint(x: x+4,y: 9), anchor: .leading)
        }
        for lat in stride(from: -90.0, through: 90, by: step) {
            let y = xy(0,lat).y
            guard y > 0 && y < size.height else { continue }
            grid.move(to: CGPoint(x: 0,y: y)); grid.addLine(to: CGPoint(x: size.width,y: y))
            context.draw(label(lat, lat < 0 ? "S" : "N"), at: CGPoint(x: 6,y: y-8), anchor: .leading)
        }
        context.stroke(grid, with: .color(Color(hex: 0xB7D1EF)), style: StrokeStyle(lineWidth: 0.8, dash: [3,4]))
    }
}

private struct MapInput: NSViewRepresentable {
    let controls: AtlasControls
    func makeNSView(context: Context) -> Surface { Surface() }
    func updateNSView(_ view: Surface, context: Context) { view.controls = controls }

    final class Surface: NSView {
        weak var controls: AtlasControls?
        override var isFlipped: Bool { true }

        private func zoom(_ event: NSEvent, factor: Double) {
            controls?.scale(factor, around: convert(event.locationInWindow, from: nil), in: bounds.size)
        }

        override func scrollWheel(with event: NSEvent) {
            let delta = event.scrollingDeltaY * (event.hasPreciseScrollingDeltas ? 0.012 : 0.18)
            zoom(event, factor: exp(max(-0.6, min(0.6, delta))))
        }
        override func magnify(with event: NSEvent) { zoom(event, factor: 1 + event.magnification) }
        override func mouseDown(with event: NSEvent) {
            if event.clickCount == 2 { zoom(event, factor: 1.65) }
        }
        override func mouseDragged(with event: NSEvent) {
            controls?.pan.width += event.deltaX
            controls?.pan.height += event.deltaY
        }
    }
}
