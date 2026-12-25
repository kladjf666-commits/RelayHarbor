import SwiftUI

struct HomeConsole: View {
    let state: ClientState
    let busy: Bool
    let connecting: Bool
    let ready: Bool
    let connect: () -> Void
    let setMode: (String) -> Void
    let send: (String, [String: Any]) -> Void
    let open: (HarborPage) -> Void
    @Binding var folded: Bool
    @Binding var copied: Bool
    @Binding var dropdown: Bool
    @Binding var revealIP: Bool
    @Binding var takeover: String
    @ObservedObject var atlas: AtlasControls
    let height: CGFloat
    let stacked: Bool

    private var active: Subscription? { state.subscriptions.first { $0.id == state.active } }
    private var group: Group? { state.groups.first { $0.name == atlas.group } ?? state.groups.first }
    private var mode: String { state.routeMode }

    var body: some View {
        VStack(spacing: 0) {
            hero
            row(113) { takeovers } right: { routes }
            rule
            row(134) { ip } right: { traffic }
            rule
            VStack(spacing: 7) {
                heading(active?.title ?? "尚未选择订阅", "OpenSub") {
                    Button(active == nil ? "添加订阅" : "管理订阅") { open(.subscriptions) }
                }
                HStack(spacing: 12) {
                    Text(active?.usage?.summary ?? (active == nil ? "导入订阅后显示用量" : "服务商未提供用量"))
                        .font(.system(size: 12)).foregroundStyle(Color.meta).lineLimit(1)
                        .frame(maxWidth: 232, alignment: .leading)
                    UsageBar(usage: active?.usage)
                }
            }.padding(.horizontal, 18).frame(height: 80)
        }.buttonStyle(AtlasButton(kind: .link, height: 26)).card(true)
    }

    private var rule: some View { Color.line.frame(height: 1) }

    @ViewBuilder private func row<L: View, R: View>(_ units: CGFloat, @ViewBuilder left: () -> L,
                                                  @ViewBuilder right: () -> R) -> some View {
        let h = stacked ? units : (height - 216) * units / 247
        let a = left().padding(.horizontal, 16).frame(maxWidth: .infinity, alignment: .leading)
        let b = right().padding(.horizontal, 16).frame(maxWidth: .infinity, alignment: .leading)
        if stacked {
            a.frame(height: h)
            rule
            b.frame(height: h)
        } else {
            HStack(spacing: 0) { a; Color.line.frame(width: 1); b }.frame(height: h)
        }
    }

    private func heading<T: View>(_ title: String, _ icon: String, @ViewBuilder action: () -> T) -> some View {
        HStack(spacing: 6) {
            glyph(icon)
            Text(title).font(.system(size: 14, weight: .semibold)).lineLimit(1)
            Spacer(minLength: 2)
            action().fixedSize()
        }.frame(height: 26)
    }

    private var hero: some View {
        ZStack(alignment: .bottomTrailing) {
            LinearGradient(stops: [.init(color: Color(hex: 0x122D67), location: 0),
                                   .init(color: Color(hex: 0x215AC8), location: 0.56),
                                   .init(color: Color(hex: 0x4197ED), location: 1)],
                           startPoint: .topLeading, endPoint: UnitPoint(x: 1, y: 0.45))
            if let image = Artwork.vectors["Beacon"] {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fit).frame(height: stacked ? 106 : 134)
            }
            VStack(alignment: .leading, spacing: 12) {
                power
                modes.frame(width: 234)
            }.padding(.leading, 20).padding(.trailing, 120)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }.frame(height: 134)
    }

    private var power: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 16) {
                Text(connecting && !state.connected ? "正在开启" : state.connectionTitle).font(.system(size: 26, weight: .bold)).foregroundStyle(.white)
                Button {
                    if state.connected { send("disconnect", [:]) }
                    else if active == nil { open(.subscriptions) }
                    else { connect() }
                } label: {
                    Capsule().fill(state.connected ? Color(hex: 0x0DB398) : Color(hex: 0x5374AF))
                        .frame(width: 58, height: 32)
                        .overlay(alignment: state.connected ? .trailing : .leading) {
                            Circle().fill(.white).frame(width: 24).padding(4)
                        }
                }.buttonStyle(.plain).disabled(!ready || busy || (!state.connected && takeover == "tun" && state.tunRestriction != nil)).animation(.easeOut(duration: 0.15), value: state.connected)
                    .accessibilityLabel(state.connected ? "断开" : "连接")
            }
            Text(detail).font(.system(size: 13)).foregroundStyle(Color(hex: 0xE4F0FF))
                .lineLimit(1).minimumScaleFactor(0.84).help(detail)
        }
    }

    private var detail: String {
        if active == nil { return "添加订阅后即可连接" }
        if state.connected && connecting { return "正在切换接管方式…" }
        if !state.connected && takeover == "tun" {
            if connecting { return "正在核验虚拟网卡和路由…" }
            if let reason = state.tunRestriction { return reason }
            return state.automation["ip"] == true ? "TUN 将修改路由，IPinfo 可见原网络公网 IP" : "TUN · 开启将修改系统路由"
        }
        if !state.connected && takeover == "system" {
            if connecting { return "正在开启系统代理…" }
            return state.automation["ip"] == true ? "开启将接管系统代理，IPinfo 可见原网络公网 IP" : "开启将接管系统代理，断开时恢复"
        }
        if !state.connected && state.automation["ip"] == true { return "连接前，IPinfo 可见原网络公网 IP" }
        if !state.connected { return "需在应用内手动填写代理地址" }
        if state.residentialEnabled && state.connectionTitle == "代理已开" {
            return state.takeoverTitle + " · 正在核实住宅出口"
        }
        let engine = state.takeover != "tun" && state.residential?.engine == "xray" ? "Xray" : "Mihomo"
        let label = state.residentialEnabled ? engine + " 住宅已加载" : "Mihomo " + state.version
        if state.takeover == "tun" { return state.takeoverTitle + " · " + label }
        return "127.0.0.1:\(String(state.port ?? 0))    ·    " + label
    }

    private var modes: some View {
        HStack(spacing: 2) {
            ForEach(state.residentialEnabled ? ["rule", "global"] : ["rule", "global", "direct"], id: \.self) { key in
                Button { setMode(key) } label: {
                    Text((state.residentialEnabled ? "住宅" : "") + (key == "rule" ? "规则" : key == "global" ? "全局" : "直连"))
                        .font(.system(size: 13, weight: .semibold))
                        .frame(maxWidth: .infinity).frame(height: 30)
                        .foregroundStyle(mode == key ? .white : Color(hex: 0x475569))
                        .background(mode == key ? Color.chosen : .clear, in: RoundedRectangle(cornerRadius: 8))
                }.buttonStyle(.plain).disabled(busy)
            }
        }.padding(3).background(Color(hex: 0xF1F6FF), in: RoundedRectangle(cornerRadius: 11))
    }

    private func tile<T: View>(_ selected: Bool, @ViewBuilder content: () -> T) -> some View {
        VStack(spacing: 3, content: content).font(.system(size: 12, weight: .semibold))
            .lineLimit(1).padding(.horizontal, 2).frame(maxWidth: .infinity).frame(height: 50)
            .foregroundStyle(selected ? Color.white : Color(hex: 0x475569))
            .background(selected ? Color.chosen : Color(hex: 0xF3F7FE), in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(selected ? Color.accent : .clear))
    }

    private var takeovers: some View {
        VStack(spacing: 8) {
            Text("接管方式").font(.system(size: 14, weight: .semibold))
                .frame(maxWidth: .infinity, alignment: .leading).frame(height: 26)
            HStack(spacing: 6) {
                ForEach(state.tunLab ? ["local", "system", "tun"] : ["local", "system"], id: \.self) { key in
                    let selected = takeover == key
                    Button { if !selected { takeover = key } } label: {
                        tile(selected) {
                            glyph(key == "local" ? "TakeoverLocal" : key == "system" ? "TakeoverSystem" : "TakeoverTun",
                                  16, selected ? .white : .meta)
                            Text(key == "local" ? "手动代理" : key == "system" ? "系统代理" : "TUN")
                                .minimumScaleFactor(0.8)
                        }
                    }.buttonStyle(.plain).disabled(!selected && (busy || !ready ||
                        (!state.networkAvailable && key != "local") ||
                        (state.connected && key == "tun" && state.tunRestriction != nil)))
                        .help(takeoverHelp(key))
                }
            }
        }
    }

    private func takeoverHelp(_ key: String) -> String {
        if key == "local" { return "只提供本机端口" }
        if key == "tun" { return state.tunRestriction ?? "首次开启需管理员授权，断开时核验路由恢复。" }
        if !state.networkAvailable { return "网络接管组件不可用" }
        return "开关将修改以太网和 Wi-Fi 的 HTTP、HTTPS 和 SOCKS 代理，影响其他用户。首次使用需管理员授权，断开时恢复。"
    }

    private var routes: some View {
        let current = state.pinned ? state.fixedNode : group?.now
        let options = state.pinned ? state.proxies : mode == "direct" ? [] : group?.members ?? []
        let first = [current].compactMap { $0 }.filter(options.contains)
        let stars = state.favorites.filter { options.contains($0) && $0 != current }
        let picks = (first + stars + options.filter { $0 != current && !stars.contains($0) }).prefix(3)
        return VStack(spacing: 8) {
            heading("线路选择", "NodeCell") {
                Button { if options.isEmpty { open(.nodes) } else { dropdown = true } } label: {
                    HStack(spacing: 4) {
                        Text(state.pickingFront ? "优选中…" : state.automatic(in: group) ? "自动选择" : current ?? "选择节点")
                            .lineLimit(1).frame(maxWidth: 92)
                        Image(systemName: "chevron.down").font(.caption2)
                    }
                }
            }
            if mode == "direct" {
                Text("普通流量不经过代理节点").foregroundStyle(Color.meta)
                    .frame(maxWidth: .infinity, alignment: .leading).frame(height: 50)
            } else if !state.pinned, mode == "rule", let group, !group.manual {
                Button { open(.nodes) } label: {
                    HStack {
                        Text("自动选择").foregroundStyle(Color.meta)
                        Spacer()
                        Text(group.now.isEmpty ? "连接后确定" : group.now).foregroundStyle(Color.accent).lineLimit(1)
                    }.padding(.horizontal, 12).frame(height: 50).background(Color.mist, in: RoundedRectangle(cornerRadius: 10))
                }.buttonStyle(.plain)
            } else {
                HStack(spacing: 6) {
                    ForEach(0..<3, id: \.self) { index in
                        let name = index < picks.count ? picks[index] : ""
                        let delay = state.delays.first { $0.node == name }
                        Button {
                            if name.isEmpty { open(.nodes) }
                            else if state.pinned { send("front", ["node": name]) }
                            else if let group, group.manual { send("select", ["group": group.name, "node": name]) }
                            else { open(.nodes) }
                        } label: {
                            tile(!name.isEmpty && name == current) {
                                Text(name.isEmpty ? (index == 0 ? "节点列表" : "—") : (current == name ? "✓ " : "") + name)
                                if !name.isEmpty || index == 0 {
                                    if name.isEmpty { Text("查看") }
                                    else { LatencyBadge(delay: delay, pending: state.speedPending.contains(name)) }
                                }
                            }
                        }.buttonStyle(.plain).disabled(busy || (index > 0 && name.isEmpty)).help(name)
                    }
                }
            }
        }
    }

    private var ip: some View {
        let result = state.dashboard["ip"]
        let automatic = state.automation["ip"] == true
        let pending = state.checkingExit || (automatic && connecting)
        return VStack(alignment: .leading, spacing: 6) {
            heading(result?.residential == true ? "住宅出口 IP" : "出口 IP", "IPCell") {
                Button(pending ? "检测中…" : "重新检测") { send("dashboard", ["key": "ip"]) }
                    .disabled(!state.connected || busy || state.ipPending || pending)
            }
            HStack {
                Text(result?.address.map { revealIP ? $0 : "•••.•••.•••.•••" } ?? (pending ? "正在检测出口…" : "—"))
                    .font(.system(size: 18, weight: .semibold)).lineLimit(1).minimumScaleFactor(0.55)
                if result?.address != nil { Button(revealIP ? "隐藏" : "显示") { revealIP.toggle() } }
            }.frame(height: 26)
            Text(ipDetail(result, automatic: automatic))
                .font(.system(size: 12)).foregroundStyle(Color.meta).lineLimit(1).minimumScaleFactor(0.75)
            Text(comparison).font(.system(size: 11)).foregroundStyle(Color.meta).lineLimit(1)
                .minimumScaleFactor(0.72).help(comparison)
        }
    }

    private func ipDetail(_ result: DashboardResult?, automatic: Bool) -> String {
        if !state.connected { return automatic ? "连接前后自动对比 IP" : "连接后可手动检测" }
        guard let result else { return state.ipPending ? "按当前规则查询 IPinfo" : "自动检测已关闭" }
        guard result.address != nil else { return result.summary + (automatic ? " · 将自动重试" : "") }
        if let location = result.location, !location.isEmpty { return location }
        return "IPinfo 未提供位置"
    }

    private var comparison: String {
        let automatic = state.automation["ip"] == true
        if !state.connected && automatic { return "可在「设置」关闭自动检测" }
        let result = state.dashboard["ip"]
        let time = result?.at.map { " · " + $0 } ?? ""
        guard let previous = state.previous else { return (automatic ? "自动检测" : "IPinfo") + time }
        if previous.status == "pending" { return "正在检测连接前 IP" }
        guard let address = previous.address else { return "切换前检测" + previous.summary + time }
        let title = result?.address.map { $0 == address ? "出口未变" : "出口已变化" } ?? "等待出口对比"
        return revealIP ? title + " · 上次 " + address : title + time
    }

    private var traffic: some View {
        VStack(spacing: 4) {
            heading("实时速率", "TrafficCell") { Text("近 60 秒").font(.system(size: 12)).foregroundStyle(Color.meta) }
            HStack {
                rate("下载", column: 0, color: .accent)
                rate("上传", column: 1, color: Color(hex: 0x14B8A6))
            }
            sparkline.frame(height: 32)
        }
    }

    private func rate(_ title: String, column: Int, color: Color) -> some View {
        let latest = state.traffic.last.flatMap { $0.indices.contains(column) ? $0[column] : nil } ?? 0
        return VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                Circle().fill(color).frame(width: 7, height: 7)
                Text(title).font(.system(size: 12)).foregroundStyle(Color.meta)
            }
            Text(latest == 0 ? "0 B/s" : ByteCountFormatter.string(fromByteCount: Int64(latest), countStyle: .binary) + "/s")
                .font(.system(size: 14, weight: .semibold).monospacedDigit()).lineLimit(1)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }

    private func badge(_ icon: String, size: CGFloat = 40) -> some View {
        glyph(icon, 20).frame(width: size, height: size).background(Color.pale, in: RoundedRectangle(cornerRadius: 11))
    }

    var latency: some View {
        VStack(spacing: 10) {
            HStack {
                Text("线路延迟").font(.system(size: 16, weight: .semibold))
                Spacer()
                if state.measuring {
                    Text(state.speedProgress).font(.system(size: 12).monospacedDigit())
                }
                Button(state.measuring ? "取消" : "测速") {
                    if state.measuring { send("cancel-speed", [:]); return }
                    let options = state.pinned ? state.proxies : group?.members ?? []
                    let picks = [state.currentNode] + state.favorites.filter(options.contains) + options
                    var seen = Set<String>()
                    let quick = picks.filter { state.proxies.contains($0) && seen.insert($0).inserted }.prefix(3)
                    send("quick-speed", ["nodes": Array(quick)])
                }.buttonStyle(AtlasButton(kind: .primary, height: 28))
                    .disabled(busy || !state.coreAvailable || state.proxies.isEmpty)
            }
            HStack {
                hop("前置节点", state.frontDelay)
                if state.residentialEnabled { hop("住宅全程", state.homeDelay) }
            }
            HStack {
                Button(folded ? "展开地图" : "收起地图") { folded.toggle() }
                Button(copied ? "已复制" : "复制地址") {
                    guard let port = state.port else { return }
                    NSPasteboard.general.clearContents()
                    copied = NSPasteboard.general.setString("127.0.0.1:" + String(port), forType: .string)
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { copied = false }
                }.disabled(!state.connected)
            }.buttonStyle(AtlasButton(height: 28))
        }.padding(.horizontal, 16).padding(.vertical, 10).frame(maxHeight: .infinity).card()
    }

    private func hop(_ name: String, _ delay: Delay?) -> some View {
        VStack(spacing: 4) {
            Text(name).foregroundStyle(Color.meta).font(.system(size: 12))
            LatencyBadge(delay: delay, large: true)
        }.frame(maxWidth: .infinity)
    }

    var connectivity: some View {
        VStack(spacing: 12) {
            HStack(spacing: 12) {
                badge("ProbeAll", size: 36)
                Text("平台连通性").font(.system(size: 16, weight: .semibold))
                Spacer()
                Button("完整排查") { open(.diagnostics) }.buttonStyle(AtlasButton(kind: .secondary, height: 32))
                Button("全部测试") { send("dashboard", ["key": "all"]) }
                    .buttonStyle(AtlasButton(kind: .secondary, height: 32)).disabled(busy || !state.connected)
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: stacked ? 2 : 4), spacing: 8) {
                ForEach(["ChatGPT", "Claude", "Gemini", "YouTube"], id: \.self) { name in
                    let key = name.lowercased()
                    Button { send("dashboard", ["key": key]) } label: {
                        HStack(spacing: 12) {
                            glyph("Probe" + name, 26, nil)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(name).font(.system(size: 14, weight: .semibold))
                                Text(state.dashboard[key]?.summary ?? "测试").font(.system(size: 12))
                                    .foregroundStyle(Color.accent).lineLimit(1)
                            }
                        }.frame(maxWidth: .infinity).frame(height: 68)
                            .background(Color.mist, in: RoundedRectangle(cornerRadius: 11))
                    }.buttonStyle(.plain).disabled(busy || !state.connected)
                }
            }
        }.padding(.horizontal, 20).padding(.vertical, 15).card()
    }

    var shortcuts: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 16), count: stacked ? 1 : 2), spacing: 16) {
            ForEach([HarborPage.residential, .apps], id: \.self) { page in
                let residential = page == .residential
                HStack(spacing: 12) {
                    badge(residential ? "GoResidential" : "GoApps")
                    VStack(alignment: .leading, spacing: 4) {
                        Text(page.rawValue).font(.system(size: 14, weight: .semibold))
                        Text(residential ? (state.residential == nil ? "尚未配置" : state.residentialEnabled ? "已开启" : "已关闭")
                             : "已设置 \(state.apps.count) 个应用").foregroundStyle(Color.meta)
                    }
                    Spacer()
                    if residential && state.residential != nil && !state.proxies.isEmpty && (state.residentialEnabled || state.legacyFront == nil) && state.routeMode != "direct" {
                        Button(state.residentialEnabled ? "关闭住宅" : "开启住宅") {
                            if state.residentialEnabled { send("residential", ["enabled": false, "mode": mode]) }
                            else { send("check-residential", ["group": group?.name ?? ""]) }
                        }.buttonStyle(AtlasButton(kind: .primary, height: 32)).disabled(busy)
                            .help("开启前通过住宅链路访问 Cloudflare")
                    }
                    Button(residential ? "配置" : "管理") { open(page) }.buttonStyle(AtlasButton(height: 32))
                }.padding(.horizontal, 20).frame(height: 72).card()
            }
        }
    }

    private var sparkline: some View {
        Canvas { context, size in
            let samples = state.traffic.filter { $0.count == 2 }
            let peak = Double(max(samples.flatMap { $0 }.max() ?? 1, 1))
            for column in 0..<2 {
                let path = Path { path in
                    for (index, sample) in samples.enumerated() {
                        let x = size.width * Double(30 - samples.count + index) / 29
                        let y = size.height * (1 - Double(sample[column]) / peak)
                        if index == 0 { path.move(to: CGPoint(x: x, y: y)) }
                        else { path.addLine(to: CGPoint(x: x, y: y)) }
                    }
                }
                context.stroke(path, with: .color(column == 0 ? .blue : .teal), lineWidth: 1.5)
            }
        }
    }
}
