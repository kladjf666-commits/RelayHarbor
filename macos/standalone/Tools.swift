import SwiftUI

struct LatencyBadge: View {
    let delay: Delay?
    var large = false
    var pending = false
    private var colors: (Int, Int) {
        guard let ms = delay?.milliseconds else {
            return delay == nil ? (0x5A708F, 0xE7EFFB) : (0xBD2334, 0xFDE6EB)
        }
        switch ms {
        case ...100: return (0x007858, 0xD5F7EA)
        case ...200: return (0x946500, 0xFFF2BD)
        case ...300: return (0xBB4A00, 0xFFE6D2)
        default: return (0xBD2334, 0xFDE6EB)
        }
    }
    var body: some View {
        let text = delay?.badge ?? (pending ? "测速中" : "未测速")
        Text(text).font(.system(size: large ? 16 : 11, weight: .semibold).monospacedDigit())
            .foregroundStyle(Color(hex: colors.0)).padding(.horizontal, large ? 10 : 6).padding(.vertical, 3)
            .background(Color(hex: colors.1), in: Capsule()).fixedSize().help(delay?.text ?? text)
    }
}

struct Automations: View {
    @ObservedObject var model: ClientModel
    private var state: ClientState { model.state }
    private func option(_ key: String, _ title: String) -> some View {
        Toggle(title, isOn: Binding(get: { state.automation[key] == true }, set: {
            model.send("automation", ["options": [key: $0]])
        })).toggleStyle(.switch).controlSize(.small)
            .disabled(model.busy || !model.ready || (key == "subscriptions" && state.automation["nodes"] != true))
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("自动化").font(.headline)
            option("speed", "自动检测节点和住宅延迟")
            Text("首页和节点列表显示时自动测速。成功结果保留 5 分钟，失败后 1 分钟重测。连接住宅后也测住宅全程。").foregroundStyle(Color.meta)
            option("ip", "自动检测并对比出口 IP")
            Text("连接前直接查询 IPinfo，原网络的公网 IP 对该服务可见。连接后按当前规则每分钟检测一次。切换线路、开关住宅、切网或唤醒时也会检测。")
                .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
            option("nodes", "节点连续失效时自动切换")
            Text("「自动选择」始终检查前置节点。打开此项后，手动选择的节点也会在连续失效时切换。")
                .foregroundStyle(Color.meta).fixedSize(horizontal: false, vertical: true)
            option("subscriptions", "全部节点失效时切换订阅").padding(.leading, 24)
            option("refresh", "断开时每 24 小时刷新当前 HTTPS 订阅")
            if !state.watch.isEmpty { Text(state.watch).foregroundStyle(Color.accent) }
        }
    }
}

struct NetworkChecks: View {
    @ObservedObject var model: ClientModel
    @Binding var address: String
    @Binding var kind: String
    @Binding var exportConfirmation: Bool
    private var state: ClientState { model.state }
    private let sites = [("chatgpt","ChatGPT"), ("claude","Claude"), ("gemini","Gemini"),
                         ("youtube","YouTube"), ("cloudflare","Cloudflare"), ("example","Example"),
                         ("http","HTTP"), ("ws","WebSocket")]
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("线路诊断").font(.headline)
            if !model.lastRouteTiming.isEmpty {
                Text(model.lastRouteTiming).monospacedDigit().foregroundStyle(Color.accent)
                    .help("从点击到应用收到操作结果，包含排队和系统授权时间。出口 IP 和网站连通性另行检测。")
            }
                Spacer()
                Button("六站排查") { model.send("diagnose", ["key":"six"]) }
                    .buttonStyle(AtlasButton(kind: .primary)).disabled(!state.connected || model.busy)
                Button("导出日志…") { exportConfirmation = true }.disabled(model.busy)
            }
            Text("使用当前分流规则。HEAD 返回 403 时，浏览器仍可能正常访问。").foregroundStyle(Color.meta)
            HStack {
                Picker("", selection: $kind) {
                    Text("HTTP").tag("http")
                    Text("WebSocket").tag("ws")
                }.labelsHidden().frame(width: 116)
                TextField(kind == "http" ? "https://…" : "wss://…", text: $address)
                Button("单测") { model.send("diagnose", ["key":kind, "url":address]) }
                    .disabled(!state.connected || model.busy || address.isEmpty)
            }
            ForEach(sites, id: \.0) { item in
                if let row = state.diagnosis[item.0] {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack {
                            Text(item.1).fontWeight(.semibold)
                            Spacer()
                            Text(row.summary).foregroundStyle(row.status == "ok" ? Color.green : Color.orange)
                        }
                        Text(row.detail).font(.caption.monospacedDigit()).foregroundStyle(Color.meta)
                    }.padding(12).background(Color.mist, in: RoundedRectangle(cornerRadius: 10))
                }
            }
            if !state.logIssue.isEmpty { Text(state.logIssue).foregroundStyle(.orange) }
            if !state.report.isEmpty {
                Button("在 Finder 显示日志") {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: state.report)])
                }
            }
        }.alert("导出本机诊断日志？", isPresented: $exportConfirmation) {
            Button("取消", role: .cancel) {}
            Button("导出") { model.send("export") }
        } message: { Text("日志含时间、测试域名、节点名和错误类型，分享前请检查。不会自动上传。") }
    }
}
