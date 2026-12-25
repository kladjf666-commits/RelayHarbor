import AppKit
import Darwin
import SwiftUI

enum HarborPage: String, CaseIterable {
    case home = "首页"
    case subscriptions = "订阅"
    case nodes = "节点"
    case residential = "住宅 IP"
    case apps = "应用分流"
    case diagnostics = "诊断"
    case settings = "设置"

    var icon: String {
        switch self {
        case .home: return "NavHome"
        case .subscriptions: return "NavSubscriptions"
        case .nodes: return "NavNodes"
        case .residential: return "NavResidential"
        case .apps: return "NavApps"
        case .diagnostics: return "NavDiagnostics"
        case .settings: return "NavSettings"
        }
    }
}

private final class HarborForm: ObservableObject {
    @Published var page = HarborPage.home
    @Published var port = ""
    @Published var takeover = ClientState.defaultTakeover
    @Published var tunExpanded = false
    @Published var renaming: Subscription?
    @Published var title = ""
    @Published var httpsURL = ""
    @Published var pickFixed = false
    @Published var switchGlobal = false
    @Published var dropdown = false
    @Published var copyLocal = false
    @Published var folded = false
    @Published var theme = "system"
    @Published var filter = ""
    @Published var favoriteOnly = false
    @Published var hideFailed = false
    @Published var sort = "default"
    @Published var engine = "mihomo"
    @Published var migration = ""
    @Published var nodeSearch = ""
    @Published var delayURL = "https://cp.cloudflare.com/generate_204"
    @Published var address = ""
    @Published var testKind = "http"
    @Published var exportConfirmation = false
    @Published var probeURL = ""
    @Published var expected = ""
    @Published var copied = false
    @Published var revealIP = false
    @Published var residentialForm = false
    @Published var residentialKind = "http"
    @Published var residentialServer = ""
    @Published var residentialPort = ""
    @Published var residentialUsername = ""
    @Published var residentialPassword = ""
}

private struct HarborView: View {
    @ObservedObject var model: ClientModel
    @ObservedObject var form: HarborForm
    @ObservedObject var atlas: AtlasControls
    @ObservedObject var applications: ApplicationCatalog
    @AppStorage("tunStack") private var tunStack = 0
    @AppStorage("tunMTU") private var tunMTU = 1400
    @AppStorage("tunDNS") private var tunDNS = true


    private var state: ClientState { model.state }
    private var selectedGroup: Group? {
        state.groups.first(where: { $0.name == atlas.group }) ?? state.groups.first
    }
    var body: some View {
        GeometryReader { geometry in
            VStack(spacing: 0) {
                header(geometry.size.width)
                Divider()
                if let page = state.updates.page {
                    HStack {
                        Label("可更新至 Mac" + state.updates.available, systemImage: "arrow.down.circle")
                        Spacer()
                        Link("打开 GitHub 下载页", destination: page)
                    }.padding(.horizontal, 22).padding(.vertical, 9).background(Color.pale)
                }
                if let error = model.error {
                    Label(error, systemImage: "exclamationmark.circle")
                        .foregroundStyle(.red)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 24).padding(.top, 16)
                        .accessibilityIdentifier("operation-error")
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        switch form.page {
                        case .home: home(geometry.size.width)
                        case .subscriptions: panel("订阅") { subscriptions }
                        case .nodes: panel("节点") { nodes(geometry.size.width) }
                        case .residential: panel("住宅 IP") { residential }
                        case .apps: ApplicationPage(catalog: applications, model: model)
                        case .diagnostics: panel("诊断") { diagnostics }
                        case .settings: panel("设置") { settings }
                        }
                    }
                    .frame(maxWidth: 1340, alignment: .leading)
                    .padding(.horizontal, geometry.size.width < 660 ? 10 : geometry.size.width < 970 ? 16 : 22)
                    .padding(.vertical, 14)
                    .frame(maxWidth: .infinity)
                }
                if model.busy {
                    Divider()
                    HStack(spacing: 12) {
                        ProgressView().controlSize(.small)
                        Text(model.cancelling ? "正在取消" : "正在处理")
                        Spacer()
                        Button("取消") { model.cancel() }.disabled(model.cancelling || !model.ready)
                    }
                    .padding(12)
                    .background(.background)
                }
            }
            .background(Color.mist)
            .buttonStyle(AtlasButton()).textFieldStyle(AtlasField())
            .font(.system(size: 13)).foregroundStyle(Color.ink)
        }
        .frame(minWidth: 490, minHeight: 480)
        .tint(Color(red: 0.15, green: 0.39, blue: 0.92))
        .onChange(of: form.page) { _ in model.pollVisible() }
        .onChange(of: form.dropdown) { if $0 { model.pollVisible() } }
        .onChange(of: form.pickFixed) { if $0 { model.pollVisible() } }
        .onChange(of: atlas.group) { _ in model.pollVisible() }
        .onChange(of: form.sort) { UserDefaults.standard.set($0, forKey: "order") }
        .onChange(of: form.hideFailed) { UserDefaults.standard.set($0, forKey: "hideFailed") }
        .onChange(of: form.folded) { UserDefaults.standard.set($0, forKey: "folded") }
        .onChange(of: form.theme) { theme in
            UserDefaults.standard.set(theme, forKey: "theme")
            NSApp.appearance = theme == "system" ? nil : NSAppearance(named: theme == "dark" ? .darkAqua : .aqua)
        }
        .onChange(of: model.importedHTTPS) { _ in form.httpsURL = "" }
        .onChange(of: state.active) { _ in
            atlas.group = state.picked ?? ""
            form.pickFixed = false
            atlas.city = nil
            atlas.showNodes = false
            atlas.reset()
        }
        .onChange(of: state.connected) { _ in form.revealIP = false }
        .onChange(of: state.takeover) { mode in
            if state.connected { form.takeover = mode }
        }
        .onChange(of: state.automation["ip"]) { _ in form.revealIP = false }
        .onChange(of: state.dashboard["ip"]?.coords) { coords in
            if atlas.tab == .route, coords?.count == 2 { atlas.reset() }
        }
        .sheet(item: $form.renaming) { record in
            VStack(alignment: .leading, spacing: 16) {
                Text("重命名订阅").font(.headline)
                TextField("留空恢复自动名称", text: $form.title)
                HStack {
                    Spacer()
                    Button("取消") { form.renaming = nil }.keyboardShortcut(.cancelAction)
                    Button("保存") {
                        model.send("rename", ["subscription": record.id, "title": form.title])
                        form.renaming = nil
                    }
                    .disabled(model.busy || form.title.count > 80)
                    .keyboardShortcut(.defaultAction)
                }
            }.padding(24).frame(width: 360)
        }
        .alert(form.migration == "legacy-apply" ? "备份并导入旧住宅配置？" : "撤销住宅迁移？",
               isPresented: Binding(get: { !form.migration.isEmpty }, set: { if !$0 { form.migration = "" } })) {
            Button("取消", role: .cancel) {}
            Button("确认") { model.send(form.migration, ["confirmed": true]) }
        } message: {
            Text("只更改本应用加密存档中的住宅配置。请先停用旧版后台。迁移后如又修改存档，将保留改动并停止自动撤销。")
        }
        .sheet(isPresented: $form.dropdown) { routeChoices }
        .sheet(isPresented: $form.pickFixed) { fixedPicker }
        .sheet(isPresented: $form.residentialForm) { residentialSheet }
    }

    private func header(_ width: CGFloat) -> some View {
        HStack(spacing: 8) {
            Image(nsImage: Artwork.logo).resizable().frame(width: 36, height: 36)
            if width >= 730 {
                Text("RelayHarbor " + appVersion).font(.system(size: 17, weight: .bold)).fixedSize()
            }
            Spacer(minLength: 0)
            HStack(spacing: 2) {
                ForEach(HarborPage.allCases, id: \.self) { page in
                    let selected = form.page == page
                    let tone = selected ? Color.accent : Color(hex: 0x475569)
                    Button { form.page = page } label: {
                        HStack(spacing: 6) {
                            glyph(page.icon, 18, tone)
                            if width >= 1070 {
                                Text(page.rawValue).font(.system(size: 14, weight: .semibold)).foregroundStyle(tone)
                            }
                        }.fixedSize().padding(.horizontal, width < 610 ? 8 : width < 1150 ? 8 : 10).frame(height: 38)
                            .background(selected ? Color.pale : .clear, in: RoundedRectangle(cornerRadius: 11))
                    }.buttonStyle(.plain).help(page.rawValue).accessibilityLabel(page.rawValue)
                }
            }
            Spacer(minLength: 0)
            Circle().fill(Color(hex: state.connectionColor)).frame(width: 8, height: 8)
            if width >= 610 { Text(state.connectionTitle).fixedSize().foregroundStyle(Color.meta) }
            Button { model.send("status") } label: { glyph("RefreshTop", 18, .meta).padding(6) }
                .buttonStyle(.plain).keyboardShortcut(KeyEquivalent(Character(UnicodeScalar(NSF5FunctionKey)!)), modifiers: [])
                .help("刷新状态（F5）").accessibilityLabel("刷新状态")
        }.padding(.horizontal, width < 660 ? 10 : width < 970 ? 16 : 22).frame(height: 65).background(Color.surface)
    }

    private func panel<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                glyph(form.page.icon, 20).frame(width: 36, height: 36)
                    .background(Color.pale, in: RoundedRectangle(cornerRadius: 11))
                Text(title).font(.system(size: 18, weight: .bold)).foregroundStyle(Color(hex: 0x10254A))
            }
            content()
        }
        .padding(20).frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private func home(_ width: CGFloat) -> some View {
        let inner = min(1340, width - (width < 660 ? 20 : width < 970 ? 32 : 44))
        let height = min(550, max(463, inner * 0.40))
        let console = HomeConsole(state: state, busy: model.busy, connecting: model.connecting, ready: model.ready, connect: connect, setMode: { changeMode($0) },
                                  send: { model.send($0, $1) }, open: { form.page = $0 },
                                  folded: $form.folded, copied: $form.copyLocal, dropdown: $form.dropdown, revealIP: $form.revealIP, takeover: takeoverSelection,
                                  atlas: atlas, height: height, stacked: inner < 477)
        let map = AtlasMap(state: state, busy: model.busy, controls: atlas, choose: { group, node in
            if let group {
                model.send("select", ["group": group, "node": node])
            } else {
                model.send("front", ["node": node])
            }
        }, openNodes: { form.page = .nodes }, openApps: { form.page = .apps })
        return VStack(spacing: 16) {
            networkActions
            if let usage = state.subscriptions.first(where: { $0.id == state.active })?.usage, !usage.warning.isEmpty {
                Text(usage.warning).foregroundStyle(.orange)
            }
            if let delay = state.homeDelay, delay.status != "success" {
                Text(state.frontDelay?.status == "success" ? "前置节点可用，住宅全程未通过。请检查住宅配置或测试具体网站。" : "住宅全程测速失败，请先检查前置节点。")
                    .foregroundStyle(.orange)
            }
            if form.folded { console } else if width >= 1080 {
                HStack(alignment: .top, spacing: 14) {
                    console.frame(maxWidth: .infinity)
                    map.frame(maxWidth: .infinity).frame(height: height)
                }
            } else {
                VStack(spacing: 12) {
                    console
                    map.frame(height: min(556, max(374, inner * 0.78 + 32)))
                }
            }
            if model.ready && !state.coreAvailable {
                Label("应用包内缺少经过校验的 Mihomo。请按构建说明重新打包。",
                      systemImage: "exclamationmark.circle").foregroundStyle(.secondary)
            }
            if !state.watch.isEmpty { Text(state.watch).foregroundStyle(Color.meta) }
            if width >= 992 {
                HStack(spacing: 14) {
                    console.latency.frame(width: 260)
                    console.connectivity
                }.fixedSize(horizontal: false, vertical: true)
            } else {
                console.latency
                console.connectivity
            }
            console.shortcuts
            DisclosureGroup("连接详情与快捷操作") {
                HStack {
                    Text("本机端口")
                    TextField("自动选择", text: $form.port).frame(width: 112)
                        .disabled(state.connected || model.busy).onSubmit(connect)
                    Spacer()
                    Button("导入订阅") { form.page = .subscriptions }
                    Button("诊断") { form.page = .diagnostics }
                }.padding(.top, 12)
            }.padding(18).card()
        }
    }

    @ViewBuilder private var networkActions: some View {
        if state.repair {
            HStack {
                Text("上次系统代理未完全恢复，请切回原网络位置后修复。")
                Spacer()
                Button("修复系统代理") { model.send("repair") }.disabled(!state.networkAvailable || model.busy || state.connected)
            }.padding(16).card()
        }
        if !state.networkWarning.isEmpty { Text(state.networkWarning).foregroundStyle(.red) }
    }

    private func empty(_ icon: String, _ title: String, _ detail: String) -> some View {
        VStack(spacing: 8) {
            glyph(icon, 32, .meta)
            Text(title).font(.system(size: 14, weight: .semibold))
            Text(detail).foregroundStyle(Color.meta)
        }.frame(maxWidth: .infinity).frame(height: 214)
    }

    private var subscriptions: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 8) {
                SecureField("HTTPS 订阅地址", text: $form.httpsURL).onSubmit(importHTTPS)
                Button("导入", action: importHTTPS).buttonStyle(AtlasButton(kind: .primary, height: 40))
                    .disabled(form.httpsURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                Button("本地文件", action: importLocal).buttonStyle(AtlasButton(kind: .secondary, height: 40))
            }
            if state.automation["speed"] == true {
                Text("导入后自动通过节点访问 Cloudflare 测速，可在设置中关闭。").foregroundStyle(Color.meta)
            }
            if state.subscriptions.isEmpty {
                empty("NavSubscriptions", "还没有订阅", "添加 HTTPS 地址或从本地导入 YAML。")
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 300, maximum: 450), spacing: 14)], spacing: 14) {
                ForEach(state.subscriptions) { record in
                    let current = record.id == state.active
                    VStack(alignment: .leading, spacing: 14) {
                        HStack {
                            Text(record.title).font(.system(size: 16, weight: .semibold)).lineLimit(1)
                            Spacer()
                            if current {
                                Text("✓ 当前订阅").foregroundStyle(Color.white).padding(.horizontal, 8).padding(.vertical, 4)
                                    .background(Color.chosen, in: Capsule())
                            } else {
                                Button("启用") { model.send("activate", ["subscription": record.id]) }
                                    .buttonStyle(AtlasButton(kind: .link, height: 24))
                            }
                            Button { model.send("refresh", ["subscription": record.id]) } label: {
                                glyph("RefreshTop", 16, .meta)
                            }.buttonStyle(.plain).help("刷新")
                            Menu {
                                Button("重命名") { form.title = record.title; form.renaming = record }
                                Button("移除", role: .destructive) { model.send("remove", ["subscription": record.id]) }
                            } label: { Image(systemName: "ellipsis") }
                                .menuStyle(.borderlessButton).menuIndicator(.hidden).frame(width: 24)
                        }
                        HStack {
                            Text(record.kind == "local" ? "本地文件" : "HTTPS 订阅")
                            Spacer()
                            if let stamp = record.updated {
                                Text(Date(timeIntervalSince1970: stamp).formatted(date: .abbreviated, time: .shortened))
                            }
                        }.font(.caption).foregroundStyle(Color.meta)
                        UsageBar(usage: record.usage)
                        Text(record.usage?.summary ?? "服务商未提供用量").font(.system(size: 12)).lineLimit(1)
                    }.padding(18).card(radius: 13)
                        .overlay(RoundedRectangle(cornerRadius: 13).stroke(current ? Color.accent.opacity(0.55) : .clear))
                }
            }
        }.disabled(model.busy || !model.ready)
    }

    private func groupRows(_ group: Group) -> some View {
        LazyVStack(alignment: .leading, spacing: 5) {
            ForEach(state.groups) { item in
                let chosen = item.name == group.name
                Button {
                    atlas.group = item.name
                    atlas.reset()
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text((chosen ? "✓ " : "") + item.name).fontWeight(.semibold).foregroundStyle(chosen ? Color.white : .ink)
                        Text(item.manual ? "手动 · \(item.members.count) 个节点" : "自动选择").font(.caption)
                            .foregroundStyle(chosen ? Color.white.opacity(0.85) : Color.meta)
                    }.lineLimit(1).padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .background(chosen ? Color.chosen : .mist, in: RoundedRectangle(cornerRadius: 11))
                }.buttonStyle(.plain)
            }
        }
    }

    private func automaticChoice(group: Group? = nil, global: Bool = false) -> some View {
        let selected = group == nil ? state.autoFront : state.automatic(in: group)
        return Button {
            var fields: [String: Any] = [:]
            if let group { fields["group"] = group.name }
            if global { fields["mode"] = "global" }
            form.pickFixed = false
            form.dropdown = false
            model.send("auto-front", fields)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: selected ? "checkmark.circle.fill" : "bolt.circle")
                    .font(.title3).foregroundStyle(Color.accent)
                VStack(alignment: .leading, spacing: 3) {
                    Text(state.pickingFront ? "正在优选节点…" : "自动选择").fontWeight(.semibold)
                    Text("首次优选低延迟节点，连续两次检测失败才切换")
                        .font(.caption).foregroundStyle(Color.meta)
                }
                Spacer()
                if selected, let name = group?.now ?? state.fixedNode {
                    Text(name).lineLimit(1).foregroundStyle(Color.accent).frame(maxWidth: 96)
                }
            }.padding(10).background(selected ? Color.pale : .mist, in: RoundedRectangle(cornerRadius: 10))
        }.buttonStyle(.plain).disabled(model.busy || state.measuring || state.proxies.isEmpty || !state.coreAvailable)
    }

    private var routeChoices: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("线路选择").font(.headline)
                Spacer()
                if !state.pinned {
                    Menu(selectedGroup?.name ?? "策略组") {
                        ForEach(state.groups) { group in
                            Button(group.name) { atlas.group = group.name; atlas.reset() }
                        }
                    }.frame(maxWidth: 180)
                }
                Button("完成") { form.dropdown = false }.keyboardShortcut(.cancelAction)
            }
            if state.pinned { automaticChoice() }
            else if let group = selectedGroup, group.manual { automaticChoice(group: group) }
            TextField("搜索节点", text: $form.filter).textFieldStyle(AtlasField())
            ScrollView {
                if state.pinned {
                    nodeRows(Group(name: "", members: state.proxies, now: state.fixedNode ?? "", manual: true))
                } else if let group = selectedGroup { nodeRows(group) }
            }
            HStack {
                Button("所有节点") { form.dropdown = false; form.page = .nodes }
                Spacer()
                if state.measuring {
                    Text(state.speedProgress).monospacedDigit()
                    Button("取消测速") { model.send("cancel-speed") }
                } else {
                    Button(state.pinned ? "测速全部节点" : "测速当前组") {
                        if state.pinned { model.send("measure-all", ["url": form.delayURL]) }
                        else if let group = selectedGroup {
                            model.send("measure-group", ["group": group.name, "url": form.delayURL])
                        }
                    }.disabled(model.busy || !state.coreAvailable || form.delayURL.isEmpty)
                }
            }
        }.padding(20).frame(width: 472, height: 486)
    }

    private var filters: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("搜索节点或地区", text: $form.filter)
            HStack {
                Picker("排序", selection: $form.sort) {
                    Text("订阅顺序").tag("default")
                    Text("延迟优先").tag("delay")
                    Text("地区排序").tag("region")
                    Text("收藏优先").tag("stars")
                    Text("按名称").tag("name")
                }.frame(width: 150)
                Spacer()
                Toggle("只看收藏", isOn: $form.favoriteOnly)
                Toggle("隐藏失败", isOn: $form.hideFailed)
            }.toggleStyle(.checkbox)
        }
    }

    private func displayed(_ group: Group) -> [String] {
        let delays = Dictionary(uniqueKeysWithValues: state.delays.map { ($0.node, $0) })
        let stars = Set(state.favorites)
        let names = group.members.filter { name in
            if !form.filter.isEmpty && !name.localizedCaseInsensitiveContains(form.filter) { return false }
            if form.favoriteOnly && !stars.contains(name) { return false }
            if form.hideFailed, let d = delays[name], d.status != "success" { return false }
            return true
        }
        switch form.sort {
        case "delay": return names.sorted { (delays[$0]?.milliseconds ?? .max) < (delays[$1]?.milliseconds ?? .max) }
        case "region":
            let labels = names.map { ($0, AtlasGeography.shared.site($0)?.id) }
            return labels.sorted { ($0.1 ?? "\u{FFFF}") < ($1.1 ?? "\u{FFFF}") }.map { $0.0 }
        case "stars":
            return names.sorted { a, b in
                if stars.contains(a) != stars.contains(b) { return stars.contains(a) }
                return (delays[a]?.milliseconds ?? .max) < (delays[b]?.milliseconds ?? .max)
            }
        case "name": return names.sorted { $0.localizedStandardCompare($1) == .orderedAscending }
        default: return names
        }
    }

    private func nodeRows(_ group: Group) -> some View {
        let names = displayed(group)
        return LazyVStack(alignment: .leading, spacing: 6) {
            if names.isEmpty { Text("没有符合条件的节点").foregroundStyle(Color.meta) }
            ForEach(names, id: \.self) { name in
                node(name, in: group)
            }
        }
    }

    private func node(_ name: String, in group: Group) -> some View {
        let selected = !state.automatic(in: group) && (state.pinned ? state.fixedNode == name : name == group.now)
        let proxy = state.proxies.contains(name)
        let star = state.favorites.contains(name)
        let tone = selected ? Color.white : .ink
        return HStack {
            Button {
                form.dropdown = false
                if state.pinned { model.send("front", ["node": name]) }
                else { model.send("select", ["group": group.name, "node": name]) }
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                    Text(name).fontWeight(.semibold).lineLimit(1)
                }.foregroundStyle(tone).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
            }.buttonStyle(.plain).disabled(model.busy || (state.pinned ? !proxy : !group.manual))
            if proxy {
                LatencyBadge(delay: state.delays.first { $0.node == name }, pending: state.speedPending.contains(name))
                Button { model.send("favorite", ["node": name]) } label: {
                    Image(systemName: star ? "star.fill" : "star").foregroundStyle(star ? Color.orange : tone)
                }.buttonStyle(.plain).disabled(model.busy).help(star ? "取消收藏" : "收藏")
                Button("测速") {
                    if state.pinned { model.send("quick-speed", ["nodes": [name], "url": form.delayURL]) }
                    else { model.send("measure", ["group": group.name, "url": form.delayURL, "node": name]) }
                }
                    .buttonStyle(.plain).foregroundStyle(tone)
                    .disabled(model.busy || state.measuring || !state.coreAvailable || form.delayURL.isEmpty)
            }
        }.padding(.horizontal, 14).frame(height: 48)
            .background(selected ? Color.chosen : .mist, in: RoundedRectangle(cornerRadius: 11))
    }

    private func changeMode(_ mode: String, node: String? = nil) {
        if mode == "global" && node == nil && (state.fixedNode == nil || state.legacyFront != nil) {
            guard !state.proxies.isEmpty else { form.page = .subscriptions; return }
            showFixedPicker(switching: true)
            return
        }
        var fields: [String: Any] = ["mode": mode]
        if let node { fields["node"] = node }
        if state.residentialEnabled {
            fields["enabled"] = true
            model.send("residential", fields)
        } else {
            model.send("normal", fields)
        }
    }

    private func showFixedPicker(switching: Bool) {
        form.switchGlobal = switching
        form.nodeSearch = ""
        form.pickFixed = true
    }

    private var fixedPicker: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(form.switchGlobal ? "选择节点并切换到全局" : "选择前置节点")
                .font(.system(size: 18, weight: .bold))
            Text("全局模式和「仅住宅 IP」应用共用这个节点。规则模式下，各组的选择保持不变。")
                .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
            if let old = state.legacyFront {
                Text("旧版普通节点为「\(state.front ?? "未设置")」，住宅节点为「\(old)」。选定后统一使用新节点。")
                    .foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
            automaticChoice(global: form.switchGlobal)
            TextField("搜索节点", text: $form.nodeSearch).textFieldStyle(AtlasField())
            ScrollView {
                LazyVStack(spacing: 5) {
                    ForEach(state.proxies.filter { form.nodeSearch.isEmpty || $0.localizedCaseInsensitiveContains(form.nodeSearch) },
                            id: \.self) { name in
                        Button {
                            form.pickFixed = false
                            if form.switchGlobal { changeMode("global", node: name) }
                            else { model.send("front", ["node": name]) }
                        } label: {
                            HStack {
                                Text(name).lineLimit(1)
                                Spacer()
                                LatencyBadge(delay: state.delays.first { $0.node == name }, pending: state.speedPending.contains(name))
                                if !state.autoFront && name == state.fixedNode { Image(systemName: "checkmark") }
                            }.padding(12).contentShape(Rectangle())
                                .foregroundStyle(name == state.fixedNode ? Color.accent : .ink)
                                .background(name == state.fixedNode ? Color.pale : .mist, in: RoundedRectangle(cornerRadius: 10))
                        }.buttonStyle(.plain).disabled(model.busy)
                    }
                }
            }
            HStack {
                Spacer()
                Button("取消") { form.pickFixed = false }.keyboardShortcut(.cancelAction)
            }
        }.padding(22).frame(width: 430, height: 460)
    }

    private var nodeSummary: some View {
        VStack(alignment: .leading, spacing: 10) {
            if state.active != nil {
                HStack {
                    glyph("NavNodes", 18)
                    Text(state.autoFront ? "自动选择" : "固定节点").fontWeight(.semibold)
                    Text(state.fixedNode ?? "未选择").foregroundStyle(Color.accent).lineLimit(1)
                    Spacer()
                    Button(state.fixedNode == nil ? "选择节点" : "更换") { showFixedPicker(switching: false) }
                        .buttonStyle(AtlasButton(kind: .secondary, height: 30)).disabled(model.busy || state.proxies.isEmpty)
                }
                if let old = state.legacyFront {
                    Text("旧版另存了住宅节点「\(old)」。点击「更换」可统一两个选择。")
                        .foregroundStyle(.orange)
                } else if state.strictApps {
                    Text("全局模式和「仅住宅 IP」应用共用该节点。住宅关闭时，仅住宅应用会被拦截。")
                        .foregroundStyle(Color.meta)
                }
            }
            if state.pinned {
                Text("全局或住宅模式下，点击下方的具体节点即可切换。左侧分组只用于查找和测速。")
                    .foregroundStyle(Color.meta)
            } else if state.routeMode == "direct" {
                Text("首页已选直连。这里的分组选择仅用于规则模式和按原订阅分流的应用。")
                    .foregroundStyle(Color.meta)
            } else if let group = selectedGroup {
                Text(state.routeDescription(group, home: state.residentialEnabled)).fontWeight(.semibold)
                Text(group.manual ? "不同网站可以使用不同的组。切换节点只影响使用「\(group.name)」的请求。"
                                  : "「\(group.name)」由内核自动选节点。需要手动切换时，请选择手动组。")
                    .foregroundStyle(Color.meta)
            }
        }.fixedSize(horizontal: false, vertical: true).padding(14).frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.mist, in: RoundedRectangle(cornerRadius: 13))
    }

    private func nodes(_ width: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            if state.active != nil {
                nodeSummary
                if state.pinned { automaticChoice() }
                else if let group = selectedGroup, group.manual { automaticChoice(group: group) }
                filters
            }
            if let group = selectedGroup {
                HStack {
                    Button("测速全部节点") { model.send("measure-all", ["url": form.delayURL]) }
                        .buttonStyle(AtlasButton(kind: .secondary))
                        .disabled(model.busy || state.measuring || !state.coreAvailable || form.delayURL.isEmpty)
                    Button("测速当前组") {
                        model.send("measure-group", ["group": group.name, "url": form.delayURL])
                    }.buttonStyle(AtlasButton(kind: .secondary))
                        .disabled(model.busy || state.measuring || !state.coreAvailable || form.delayURL.isEmpty)
                    if state.measuring {
                        Text(state.speedProgress).monospacedDigit()
                        Button("取消测速") { model.send("cancel-speed") }.disabled(model.busy)
                    }
                }
                DisclosureGroup("测速地址") { TextField("HTTPS 测速地址", text: $form.delayURL) }
                let results = state.delays.filter { group.members.contains($0.node) }
                Text(results.isEmpty ? "仅测试实际代理节点，每个节点限时 4 秒。" :
                     "成功 \(results.filter { $0.status == "success" }.count) · 超时 \(results.filter { $0.status == "timeout" }.count) · 失败 \(results.filter { $0.status == "failed" }.count)")
                    .foregroundStyle(Color.meta)
                if width >= 790 {
                    HStack(alignment: .top, spacing: 16) {
                        groupRows(group).frame(width: 220)
                        nodeRows(group)
                    }
                } else {
                    groupRows(group)
                    nodeRows(group)
                }
            } else {
                empty("NavNodes", "暂无节点", "选择订阅后，在这里切换节点或测速。")
            }
        }
    }

    private var needsFixed: Bool {
        state.proxies.isEmpty || state.legacyFront != nil
    }

    private var residential: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 14) {
                glyph("NavResidential", 24).frame(width: 48, height: 48)
                    .background(Color.pale, in: RoundedRectangle(cornerRadius: 14))
                VStack(alignment: .leading, spacing: 5) {
                    Text(state.residentialEnabled ? "住宅已开启" : "住宅未启用").font(.system(size: 16, weight: .semibold))
                    if let profile = state.residential {
                        Text("\(state.takeover != "tun" && profile.engine == "xray" ? "Xray" : "Mihomo") · \(profile.type.uppercased()) · \(profile.server):\(String(profile.port))")
                            .foregroundStyle(Color.meta).lineLimit(1).textSelection(.enabled)
                    } else {
                        Text("先填写住宅代理的地址和账号。").foregroundStyle(Color.meta)
                    }
                }
                Spacer()
                if state.residentialEnabled {
                    Button("关闭住宅 IP") {
                        model.send("residential", ["enabled": false, "mode": state.routeMode])
                    }.buttonStyle(AtlasButton(kind: .secondary)).disabled(model.busy || !model.ready)
                }
            }
            HStack {
                Picker("模式", selection: Binding(get: { state.routeMode }, set: { changeMode($0) })) {
                    Text("住宅规则").tag("rule")
                    Text("住宅全局").tag("global")
                }.labelsHidden().pickerStyle(.segmented).frame(width: 218).disabled(model.busy)
                Spacer()
                Button("编辑配置", action: editResidential).disabled(model.busy || state.residentialEnabled)
            }
            if state.residential != nil {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text(state.checkTitle).fontWeight(.semibold)
                            .foregroundStyle(state.connected && state.residentialEnabled
                                ? Color(hex: state.connectionColor) : Color.meta)
                        Spacer()
                        Button(state.residentialEnabled ? "重新检测" : "开启住宅") {
                            model.send("check-residential", ["group": selectedGroup?.name ?? ""])
                        }.buttonStyle(AtlasButton(kind: .primary)).fixedSize()
                            .disabled(model.busy || !model.ready || state.active == nil || state.routeMode == "direct" ||
                                      (!state.residentialEnabled && needsFixed))
                    }
                    if let path = state.residentialCheck["path"] {
                        Text("检测线路 · " + path).fixedSize(horizontal: false, vertical: true)
                    }
                    Text("未指定前置时先自动优选，再通过住宅 IP 访问 cp.cloudflare.com。检测失败时保留原线路。")
                        .font(.system(size: 12)).foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
                }
            }
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Text(state.residentialEnabled ? (state.connected ? "住宅线路" : "连接后的住宅线路") : "开启后的线路")
                        .font(.system(size: 14, weight: .semibold))
                    Text("跟随首页 · " + state.modeTitle).font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Color.accent).padding(.horizontal, 9).padding(.vertical, 4)
                        .background(Color.pale, in: Capsule())
                    Spacer()
                    Button("返回首页") { form.page = .home }.buttonStyle(AtlasButton(kind: .link, height: 26))
                }
                if state.active == nil {
                    Text("请先导入订阅，再开启住宅出口。").foregroundStyle(Color.meta)
                    Button("添加订阅") { form.page = .subscriptions }.buttonStyle(AtlasButton(kind: .secondary))
                } else if state.routeMode == "direct" {
                    Text("直连不会使用住宅 IP。请先到首页切换为规则或全局。").foregroundStyle(Color.meta)
                } else {
                    if state.routeMode == "rule" {
                        Text("需要代理的网站统一经过前置节点，再从住宅 IP 访问。直连和拒绝规则保持不变。")
                            .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
                        if let group = selectedGroup {
                            routeLine("代理线路", state.fixedNode == nil ? "自动选择前置 → 住宅 IP" : state.routeDescription(group, home: true))
                        }
                    } else {
                        routeLine("默认线路", state.routeDescription(nil, home: true))
                        Text("普通公网 TCP 流量共用首页的前置节点。本地直连例外保留。")
                            .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
                    }
                    if state.strictApps {
                        routeLine("仅住宅 IP 应用", state.fixedNode.map { $0 + " → 住宅 IP" } ?? "自动选择前置 → 住宅 IP")
                    }
                    if state.apps.contains(where: { $0.policy == "original" }) {
                        routeLine("原订阅规则应用", "保留原线路，不经过住宅 IP")
                    }
                    if needsFixed && !state.residentialEnabled {
                        Text("开启前请到「节点」选定共用的固定节点。").foregroundStyle(.orange)
                    }
                    if !state.proxies.isEmpty { automaticChoice() }
                    Button("手动选择前置节点") { showFixedPicker(switching: false) }
                        .buttonStyle(AtlasButton(kind: .secondary, height: 32))
                }
            }.padding(18).frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.mist, in: RoundedRectangle(cornerRadius: 14))
        }
    }

    private func routeLine(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 12)).foregroundStyle(Color.meta)
            Text(value).font(.system(size: 15, weight: .semibold)).foregroundStyle(Color.accent)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var residentialSheet: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("住宅代理配置").font(.title3.weight(.semibold))
            Picker("协议", selection: $form.residentialKind) {
                Text("HTTP").tag("http")
                Text("HTTPS").tag("https")
                Text("SOCKS5").tag("socks5")
            }
            if form.residentialKind == "http" && !state.xray.isEmpty {
                Picker(state.takeover == "tun" ? "非 TUN 模式住宅内核" : "住宅内核", selection: $form.engine) {
                    Text("Xray " + state.xray).tag("xray")
                    Text("Mihomo").tag("mihomo")
                }
            } else { Text("住宅内核 · Mihomo").foregroundStyle(.secondary) }
            if state.tunLab {
                Text("TUN 模式统一使用 Mihomo。").foregroundStyle(.secondary)
            }
            Text("HTTP 代理也能打开 HTTPS 网站。只有服务商明确说明代理入口使用 TLS 时才选 HTTPS。")
                .font(.system(size: 12)).foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
            TextField("服务器域名或 IP", text: $form.residentialServer)
            TextField("端口", text: $form.residentialPort)
            TextField("用户名（可选）", text: $form.residentialUsername)
            SecureField(state.residential?.hasPassword == true ? "密码（同一入口留空则保留）" : "密码（可选）",
                        text: $form.residentialPassword)
            HStack {
                Spacer()
                Button("取消") { form.residentialPassword = ""; form.residentialForm = false }
                    .keyboardShortcut(.cancelAction)
                Button("加密保存") {
                    model.send("residential-profile", ["profile": [
                        "engine": form.residentialKind == "http" ? form.engine : "mihomo",
                        "type": form.residentialKind, "server": form.residentialServer,
                        "port": form.residentialPort, "username": form.residentialUsername,
                        "password": form.residentialPassword
                    ]])
                    form.residentialPassword = ""
                    form.residentialForm = false
                }
                .keyboardShortcut(.defaultAction)
                .disabled(form.residentialServer.isEmpty || form.residentialPort.isEmpty)
            }
        }
        .padding(24).frame(width: 425)
    }

    private func editResidential() {
        let profile = state.residential
        form.engine = profile?.engine ?? (state.xray.isEmpty ? "mihomo" : "xray")
        form.residentialKind = profile?.type ?? "http"
        form.residentialServer = profile?.server ?? ""
        form.residentialPort = profile.map { String($0.port) } ?? ""
        form.residentialUsername = profile?.username ?? ""
        form.residentialPassword = ""
        form.residentialForm = true
    }

    private var appVersion: String {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "开发版"
        if Bundle.main.object(forInfoDictionaryKey: "RelayHarborRelease") as? Bool == true { return "Mac" + version }
        return Bundle.main.object(forInfoDictionaryKey: "RelayHarborTUNLab") as? Bool == true ? version + " · 本地测试" : version
    }

    private var databaseSummary: String {
        state.geoFiles.isEmpty ? "未找到可用数据库" : state.geoFiles.joined(separator: " · ")
    }

    private func copyDiagnostics() {
        let os = ProcessInfo.processInfo.operatingSystemVersion
        let summary = [
            "RelayHarbor " + appVersion,
            "macOS \(os.majorVersion).\(os.minorVersion).\(os.patchVersion) · " + state.architecture,
            "Mihomo " + state.version,
            "已校验数据库 · " + databaseSummary,
            "连接 · " + (state.connected ? state.takeoverTitle : "已断开"),
            "模式 · " + state.normal + (state.residentialEnabled ? " · 住宅 " + state.residentialMode : ""),
            "住宅检测 · " + state.checkTitle,
            "系统代理待修复 · " + (state.repair ? "是" : "否")
        ].joined(separator: "\n")
        NSPasteboard.general.clearContents()
        form.copied = NSPasteboard.general.setString(summary, forType: .string)
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { form.copied = false }
    }

    private var diagnostics: some View {
        VStack(alignment: .leading, spacing: 16) {
            NetworkChecks(model: model, address: $form.address, kind: $form.testKind, exportConfirmation: $form.exportConfirmation)
            Divider()
            LabeledContent("Xray", value: state.xray.isEmpty ? "此构建未提供" : state.xray)
            LabeledContent("已校验数据库", value: databaseSummary)
            LabeledContent("内核", value: state.version.isEmpty ? "正在读取" :
                            "Mihomo \(state.version) · \(state.architecture)")
            LabeledContent("接入方式", value: state.connected ? state.takeoverTitle : "已断开")
            if let current = state.port {
                LabeledContent("已核验的监听", value: "127.0.0.1:\(String(current))")
            }
            Divider()
            HStack {
                Button(form.copied ? "已复制" : "复制诊断摘要", action: copyDiagnostics)
                    .buttonStyle(AtlasButton(kind: .secondary))
                Text("不含订阅、节点、IP 地址和账号信息。").foregroundStyle(Color.meta)
            }
            Divider()
            Text("回环请求验证").font(.headline)
            Text("通过当前代理请求本机测试地址，并核对测试节点返回的内容。")
                .foregroundStyle(.secondary)
            TextField("http://127.0.0.1:端口/路径", text: $form.probeURL)
            TextField("预期响应", text: $form.expected)
            Button("验证路径") {
                model.send("probe", ["url": form.probeURL, "expected": form.expected])
            }
            .disabled(!state.connected || model.busy || form.probeURL.isEmpty || form.expected.isEmpty)
            if let probe = state.probe {
                Label(probe ? "回环响应与预期一致" : "回环响应与预期不符",
                      systemImage: probe ? "checkmark.circle" : "exclamationmark.circle")
                    .foregroundStyle(probe ? Color.green : Color.red)
            }
        }
    }

    private var tunSettings: some View {
        DisclosureGroup(isExpanded: $form.tunExpanded) {
            VStack(alignment: .leading, spacing: 12) {
                if state.takeover == "tun" {
                    Text((state.tunIPv6 ? "IPv4 和 IPv6 路由已核验" : "IPv4 路由已核验") +
                         (state.tunDNS ? " · 临时 DNS 已接管" : " · 使用原 DNS"))
                }
                if state.connected {
                    Text("断开连接后可修改 TUN 设置。").foregroundStyle(.secondary)
                }
                SwiftUI.Group {
                    Picker("协议栈", selection: $tunStack) {
                        Text("gVisor").tag(0)
                        Text("Mixed").tag(1)
                        Text("System").tag(2)
                    }.pickerStyle(.segmented).frame(maxWidth: 355)
                    Toggle("接管 DNS", isOn: $tunDNS).toggleStyle(.switch).controlSize(.small)
                    Stepper("MTU  \(String(tunMTU))", value: $tunMTU, in: 1280...1500, step: 10)
                        .fixedSize()
                }.disabled(state.connected || model.busy || !model.ready)
                Text(tunDNS ? "开启 TUN 时临时启用 Fake-IP 和 DNS 转发，断开时检查恢复。" :
                     "沿用原网络 DNS，部分查询可能绕过 TUN。")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }.frame(maxWidth: .infinity, alignment: .leading).padding(.top, 10)
        } label: {
            Text("TUN 高级设置").font(.headline)
        }
    }

    private var settings: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("软件更新 · " + appVersion).font(.headline)
                    Spacer()
                    Button("检查更新") { model.send("check-updates") }
                        .buttonStyle(AtlasButton(kind: .secondary))
                        .disabled(!model.ready || model.busy || state.updates.checking)
                }
                Toggle("自动检查更新", isOn: Binding(get: { state.automation["updates"] == true }, set: {
                    model.send("automation", ["options": ["updates": $0]])
                })).toggleStyle(.switch).controlSize(.small).disabled(!model.ready || model.busy)
                Text("连接前直连 GitHub，连接后通过本机代理再查一次。运行期间每 24 小时复查，失败后 1 小时重试。仅提示新版，不自动安装。")
                    .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
                HStack {
                    Text(state.updates.summary)
                    if state.updates.checked > 0 {
                        Text(Date(timeIntervalSince1970: Double(state.updates.checked)), format: .dateTime.month().day().hour().minute())
                            .foregroundStyle(Color.meta)
                    }
                }
            }
            Divider()
            Automations(model: model)
            Divider()
            if state.tunLab {
                tunSettings
                Divider()
            }
            Picker("外观", selection: $form.theme) {
                Text("跟随系统").tag("system")
                Text("浅色").tag("light")
                Text("深色").tag("dark")
            }.pickerStyle(.segmented).frame(maxWidth: 355)
            LabeledContent("关闭窗口", value: "保留菜单栏入口与当前连接")
            LabeledContent("接管方式", value: state.takeoverTitle(for: selectedTakeover))
            Text(!state.networkAvailable ? "当前会话未启用系统接管。" :
                 state.tunLab ? (state.helperReady ? "网络助手已连接，退出应用后恢复网络设置。" :
                 "系统代理与 TUN 共用按需启动的网络助手。首次安装或更新助手时需要管理员授权。") :
                 "系统代理首次接管需要系统授权。此版本未开放 TUN。")
                .foregroundStyle(.secondary)
            Divider()
            Text("旧版迁移预览").font(.headline)
            Text("先只读检查 browser-switch 目录。确认后仅导入住宅配置，保留旧版脚本和浏览器偏好。")
                .foregroundStyle(.secondary)
            Button("选择旧版目录…") {
                let panel = NSOpenPanel()
                panel.canChooseDirectories = true
                panel.canChooseFiles = false
                panel.allowsMultipleSelection = false
                panel.begin { response in
                    if response == .OK, let directory = panel.url?.path {
                        model.send("legacy-preview", ["directory": directory])
                    }
                }
            }.disabled(model.busy || !model.ready)
            if let preview = state.preview {
                LabeledContent("住宅配置", value: preview.protocol.uppercased() +
                               (preview.credentials ? " · 含账号" : " · 无账号"))
                if !preview.markers.isEmpty {
                    Text("需单独核对 · " + preview.markers.joined(separator: "、"))
                        .font(.callout).foregroundStyle(.secondary)
                }
            }
            if state.canUndo {
                Button("撤销住宅迁移…") { form.migration = "legacy-undo" }
                    .disabled(model.busy || state.connected || state.residentialEnabled)
            } else if state.preview != nil {
                Button("备份并导入住宅配置…") { form.migration = "legacy-apply" }
                    .disabled(model.busy || state.connected || state.residentialEnabled)
            }
            Divider()
            Button("完全退出") { NSApplication.shared.terminate(nil) }
        }
    }

    private var selectedTakeover: String {
        state.selectedTakeover(form.takeover, ready: model.ready)
    }

    private var takeoverSelection: Binding<String> {
        Binding(get: { selectedTakeover }, set: { mode in
            if state.connected {
                model.send("switch-takeover", takeoverOptions(mode))
            } else {
                form.takeover = mode
            }
        })
    }

    private func takeoverOptions(_ mode: String) -> [String: Any] {
        ["takeover": mode, "tunStack": tunStack, "tunMTU": tunMTU, "tunDNS": tunDNS]
    }

    private func connect() {
        let value = form.port.trimmingCharacters(in: .whitespacesAndNewlines)
        guard state.active != nil, !state.connected else { return }
        guard value.isEmpty || Int(value).map({ (1024...65535).contains($0) }) == true else {
            model.showError("端口必须留空或填写 1024–65535。")
            return
        }
        var payload = takeoverOptions(selectedTakeover)
        payload["port"] = Int(value) ?? 0
        model.send("connect", payload)
    }

    private func importHTTPS() {
        let url = form.httpsURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !url.isEmpty else { return }
        model.send("import", ["kind": "https", "source": url])
    }

    private func importLocal() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.message = "选择 Clash 或 Mihomo 订阅文件"
        panel.begin { response in
            if response == .OK, let path = panel.url?.path {
                model.send("import", ["kind": "local", "source": path])
            }
        }
    }
}

final class HarborApplication: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    private let testRoot: URL?
    private var model: ClientModel!
    private let form = HarborForm()
    private let atlas = AtlasControls()
    private var statusItem: NSStatusItem!
    private var window: NSWindow!
    private var quitting = false

    init(testRoot: URL?) { self.testRoot = testRoot }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let resources = Bundle.main.resourceURL,
              let support = FileManager.default.urls(for: .applicationSupportDirectory,
                                                       in: .userDomainMask).first else {
            NSApplication.shared.terminate(nil)
            return
        }
        let root = testRoot ?? support.appendingPathComponent("RelayHarbor/Standalone", isDirectory: true)
        model = ClientModel(resources: resources, root: root,
                            testKey: testRoot?.appendingPathComponent(".fixture-key"))
        if testRoot != nil { NSApp.appearance = NSAppearance(named: .aqua) }
        else {
            form.sort = UserDefaults.standard.string(forKey: "order") ?? "default"
            form.hideFailed = UserDefaults.standard.bool(forKey: "hideFailed")
            form.folded = UserDefaults.standard.bool(forKey: "folded")
            form.theme = UserDefaults.standard.string(forKey: "theme") ?? "system"
            if form.theme != "system" { NSApp.appearance = NSAppearance(named: form.theme == "dark" ? .darkAqua : .aqua) }
        }
        model.visibleGroup = { [weak self] in
            guard let self, self.window?.isVisible == true else { return nil }
            let state = self.model.state
            let group = state.groups.first { $0.name == self.atlas.group } ?? state.groups.first
            if self.form.pickFixed || (self.form.page == .home && state.pinned) { return ("", true) }
            if self.form.page == .nodes || self.form.page == .home {
                return (group?.name ?? "", group == nil)
            }
            return self.form.page == .residential ? ("", true) : nil
        }
        NSApp.applicationIconImage = Artwork.logo
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(sleeping),
            name: NSWorkspace.willSleepNotification, object: nil)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(waking),
            name: NSWorkspace.didWakeNotification, object: nil)
        installMenu()
        window = NSWindow(contentViewController: NSHostingController(rootView: HarborView(model: model, form: form,
                                                                         atlas: atlas, applications: ApplicationCatalog())))
        window.styleMask = [.titled, .closable, .miniaturizable, .resizable]
        window.title = "RelayHarbor"
        window.titleVisibility = .hidden
        let available = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1168, height: 830)
        window.setContentSize(NSSize(width: min(1168, available.width * 0.94),
                                     height: min(875, available.height * 0.92)))
        window.center()
        window.isReleasedWhenClosed = false
        window.delegate = self
        showWindow()
        if let testRoot { smokeTest(in: testRoot) }
    }

    private func installMenu() {
        let mainMenu = NSMenu()
        let menuRoot = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "打开 RelayHarbor", action: #selector(showWindow), keyEquivalent: "1").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        appMenu.addItem(withTitle: "完全退出 RelayHarbor", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menuRoot.submenu = appMenu
        mainMenu.addItem(menuRoot)
        let edit = NSMenu(title: "编辑")
        let editRoot = NSMenuItem(title: "编辑", action: nil, keyEquivalent: "")
        editRoot.submenu = edit
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        mainMenu.addItem(editRoot)
        NSApp.mainMenu = mainMenu

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let icon = Artwork.logo.copy() as! NSImage
        icon.size = NSSize(width: 19, height: 19)
        statusItem.button?.image = icon
        statusItem.button?.toolTip = "RelayHarbor"
        let menu = NSMenu()
        menu.addItem(withTitle: "打开 RelayHarbor", action: #selector(showWindow), keyEquivalent: "").target = self
        let routes = NSMenu(title: "切换节点")
        routes.delegate = self
        let routeItem = menu.addItem(withTitle: "切换节点", action: nil, keyEquivalent: "")
        routeItem.submenu = routes
        menu.addItem(withTitle: "断开", action: #selector(disconnect), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "完全退出", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        statusItem.menu = menu
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let state = model.state
        let group = state.groups.first { $0.name == state.picked && $0.manual } ?? state.groups.first { $0.manual }
        let choices = state.pinned ? state.proxies : (group?.members ?? [])
        let stars = Set(state.favorites)
        let leaves = Set(state.proxies)
        let delays = Dictionary(uniqueKeysWithValues: state.delays.map { ($0.node, $0) })
        let sorted = choices.filter(leaves.contains).sorted { a, b in
            if stars.contains(a) != stars.contains(b) { return stars.contains(a) }
            return (delays[a]?.milliseconds ?? .max) < (delays[b]?.milliseconds ?? .max)
        }
        if !model.busy && state.routeMode != "direct" {
            let automatic = state.automatic(in: group)
            if !sorted.isEmpty {
                let item = menu.addItem(withTitle: "自动选择", action: #selector(selectNode(_:)), keyEquivalent: "")
                item.target = self
                item.state = automatic ? .on : .off
                item.representedObject = ["group": state.pinned ? "" : group?.name ?? "", "id": state.active ?? ""]
                menu.addItem(.separator())
            }
            for node in sorted.prefix(15) {
                let label = (stars.contains(node) ? "★ " : "") + (delays[node]?.text ?? node)
                let item = menu.addItem(withTitle: label, action: #selector(selectNode(_:)), keyEquivalent: "")
                item.target = self
                item.state = !automatic && node == state.currentNode ? .on : .off
                item.representedObject = ["node": node, "group": state.pinned ? "" : group?.name ?? "",
                                          "id": state.active ?? ""]
            }
            if !sorted.isEmpty { menu.addItem(.separator()) }
        }
        menu.addItem(withTitle: "所有节点…", action: #selector(showNodes), keyEquivalent: "").target = self
    }

    @objc private func selectNode(_ sender: NSMenuItem) {
        guard let row = sender.representedObject as? [String:String],
              row["id"] == model.state.active, let group = row["group"], !model.busy else { return }
        guard let node = row["node"] else {
            if !group.isEmpty { atlas.group = group }
            model.send("auto-front", ["group": group])
            return
        }
        if group.isEmpty { model.send("front", ["node": node]) }
        else { atlas.group = group; model.send("select", ["group": group, "node": node]) }
    }

    @objc private func showNodes() { form.page = .nodes; showWindow() }

    @objc private func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func sleeping() {
        if model.state.takeover == "tun" || model.state.pending == "tun" || model.startingTunnel {
            model.stopForSleep()
        }
    }
    // The regular poll consumes this flag. Keep wake callbacks free of IPC.
    @objc private func waking() { model.networkChanged() }
    @objc private func disconnect() { model.send("disconnect") }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.orderOut(nil)
        return false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { showWindow() }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting { return .terminateLater }
        guard let model else { return .terminateNow }
        quitting = true
        model.shutdown {
            DispatchQueue.main.async { sender.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }

    private func smokeTest(in root: URL) {
        guard let model, let window, let statusItem else { exit(2) }
        let deadline = Date().addingTimeInterval(25)
        var stage = 0
        Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { timer in
            if Date() > deadline || model.error != nil {
                fputs("AppKit smoke failed: \(model.error ?? "timeout")\n", stderr)
                exit(2)
            }
            guard model.ready, !model.busy else { return }
            if [0, 2, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 15, 16, 17].contains(stage), let view = window.contentView,
               let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
                view.cacheDisplay(in: view.bounds, to: rep)
                try? rep.representation(using: .png, properties: [:])?.write(
                    to: root.appendingPathComponent("home-\(stage).png"))
            }
            switch stage {
            case 0:
                guard self.form.takeover == "system", !model.state.connected else {
                    fputs("Expected system proxy selected without connecting\n", stderr)
                    exit(2)
                }
                guard window.isVisible, statusItem.menu?.items.count == 5 else {
                    fputs("Main window or status menu missing\n", stderr)
                    exit(2)
                }
                let actions = NSApp.mainMenu?.items.flatMap { $0.submenu?.items ?? [] }.compactMap { $0.action } ?? []
                guard actions.contains(#selector(NSText.paste(_:))) else {
                    fputs("Paste command missing\n", stderr)
                    exit(2)
                }
                guard Artwork.vectors.count == 23, statusItem.button?.image != nil else {
                    fputs("Atlas artwork missing\n", stderr)
                    exit(2)
                }
                let controls = AtlasControls()
                controls.scale(2, around: CGPoint(x: 80, y: 70), in: CGSize(width: 400, height: 200))
                guard controls.pan == CGSize(width: 120, height: 30),
                      AtlasGeography.shared.site("香港 01") != nil else {
                    fputs("Atlas location or zoom failed\n", stderr)
                    exit(2)
                }
                model.send("import", ["kind": "local", "source": root.appendingPathComponent("fixture.yaml").path])
            case 1:
                guard model.state.active != nil else { exit(2) }
                model.send("connect")
            case 2...8:
                if stage == 2, let routes = statusItem.menu?.items[1].submenu {
                    self.menuNeedsUpdate(routes)
                    guard routes.items.count >= 3 else { exit(2) }
                }
                self.form.page = HarborPage.allCases[stage - 2]
                window.setContentSize(NSSize(width: stage == 2 || stage == 6 ? 520 : 1120, height: 650))
            case 9:
                self.form.page = .residential
                model.send("residential-profile", ["profile": ["type": "http", "server": "127.0.0.1", "port": 3128]])
            case 10:
                guard model.state.residential != nil else { exit(2) }
                // Simulate an enabled 0.2.0 profile without a public network check.
                model.send("residential", ["enabled": true, "mode": "rule", "node": model.state.proxies.first ?? ""])
            case 11:
                guard model.state.connectionTitle == "住宅待测", let node = model.state.proxies.first else { exit(2) }
                model.send("residential", ["enabled": true, "mode": "global", "node": node])
            case 12:
                window.setContentSize(NSSize(width: 520, height: 650))
            case 13:
                self.form.page = .home
                window.setContentSize(NSSize(width: 1168, height: 840))
                NSApp.appearance = NSAppearance(named: .darkAqua)
            case 14:
                NSApp.appearance = NSAppearance(named: .aqua)
            case 15:
                guard model.state.connected, model.state.routeMode == "global",
                      model.state.fixedNode == model.state.proxies.first else { exit(2) }
                window.performClose(nil)
                guard !window.isVisible, model.state.connected,
                      let open = statusItem.menu?.items.first, let action = open.action else { exit(2) }
                NSApp.sendAction(action, to: open.target, from: open)
                guard window.isVisible else { exit(2) }
                model.send("disconnect")
                if model.state.tunLab { self.form.takeover = "tun" }
            case 16:
                guard !model.state.connected else { exit(2) }
                self.form.page = .settings
                self.form.tunExpanded = true
                window.setContentSize(NSSize(width: 520, height: 840))
            case 17:
                print("AppKit window, bundled backend, connection and menu reopen verified")
                fflush(stdout)
                timer.invalidate()
                NSApp.terminate(nil)
            default:
                exit(2)
            }
            stage += 1
        }
    }
}

@main
enum RelayHarbor {
    static func main() {
        signal(SIGPIPE, SIG_IGN)
        let args = CommandLine.arguments
        let smokeRoot = args.count == 3 && args[1] == "--ui-smoke"
            ? URL(fileURLWithPath: args[2], isDirectory: true) : nil
        let app = NSApplication.shared
        let delegate = HarborApplication(testRoot: smokeRoot)
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
        withExtendedLifetime(delegate) {}
    }
}
