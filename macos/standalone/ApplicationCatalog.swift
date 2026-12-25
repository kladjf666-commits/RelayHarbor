import AppKit
import SwiftUI

struct ApplicationEntry: Identifiable {
    let name: String
    let executable: URL
    let bundle: URL

    var id: String { executable.path }

    init?(url: URL) {
        let realURL = url.resolvingSymlinksInPath()
        if realURL.pathExtension.lowercased() == "app" {
            guard let app = Bundle(url: realURL), let path = app.executableURL else { return nil }
            let resolved = path.resolvingSymlinksInPath()
            guard resolved.path.hasPrefix(realURL.path + "/"),
                  FileManager.default.isExecutableFile(atPath: resolved.path) else { return nil }
            name = app.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String
                ?? app.object(forInfoDictionaryKey: "CFBundleName") as? String
                ?? realURL.deletingPathExtension().lastPathComponent
            executable = resolved
        } else {
            guard (try? realURL.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true,
                  FileManager.default.isExecutableFile(atPath: realURL.path) else { return nil }
            name = realURL.lastPathComponent
            executable = realURL
        }
        bundle = realURL
    }
}

final class ApplicationCatalog: ObservableObject {
    @Published var entries: [ApplicationEntry] = []
    @Published var search = ""
    @Published var reading = false
    @Published var discover = false
    @Published var message: String?

    var filtered: [ApplicationEntry] {
        guard !search.isEmpty else { return entries }
        return entries.filter {
            $0.name.localizedCaseInsensitiveContains(search) ||
            $0.executable.path.localizedCaseInsensitiveContains(search) ||
            $0.bundle.lastPathComponent.localizedCaseInsensitiveContains(search)
        }
    }

    func reload() {
        if reading { return }
        discover = true
        reading = true
        let manager = FileManager.default
        let folders = manager.urls(for: .applicationDirectory, in: [.localDomainMask, .systemDomainMask, .userDomainMask])
        DispatchQueue.global(qos: .userInitiated).async {
            var found: [String: ApplicationEntry] = [:]
            for folder in folders {
                let finder = manager.enumerator(at: folder, includingPropertiesForKeys: nil,
                                                options: [.skipsHiddenFiles, .skipsPackageDescendants])
                while let url = finder?.nextObject() as? URL {
                    if url.pathExtension.lowercased() == "app", let entry = ApplicationEntry(url: url) {
                        found[entry.id] = entry
                    }
                }
            }
            let rows = found.values.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
            DispatchQueue.main.async {
                self.entries = rows + self.entries.filter { row in !rows.contains { $0.id == row.id } }
                self.reading = false
            }
        }
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.message = "选择应用包或可执行文件，查看其实际入口"
        panel.begin { response in
            guard response == .OK, let url = panel.url else { return }
            guard let entry = ApplicationEntry(url: url) else {
                self.message = "无法确定独立的可执行入口。"
                return
            }
            self.discover = true
            self.search = entry.executable.path
            if !self.entries.contains(where: { $0.id == entry.id }) {
                self.entries.insert(entry, at: 0)
            }
            self.message = nil
        }
    }
}

struct ApplicationPage: View {
    @ObservedObject var catalog: ApplicationCatalog
    @ObservedObject var model: ClientModel

    private var locked: Bool { model.busy || !model.ready || model.state.connected }

    private func chooseProfile() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.message = "请完全退出 Firefox。绑定会写入所选目录的 user.js，解除绑定会恢复受管偏好。"
        panel.prompt = "绑定此配置"
        panel.begin { response in
            if response == .OK, let directory = panel.url?.path {
                model.send("bind-firefox", ["directory": directory])
            }
        }
    }

    private func policyMenu(path: String) -> some View {
        let current = model.state.apps.first { $0.path == path }
        return Menu(current?.label ?? "设置策略") {
            Button("仅住宅 IP") { model.send("app", ["path": path, "policy": "residential"]) }
            Button("原订阅规则") { model.send("app", ["path": path, "policy": "original"]) }
            if current != nil {
                Button("移除策略") { model.send("app", ["path": path, "policy": "default"]) }
            }
        }.fixedSize().disabled(locked)
    }

    private var browser: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Firefox 个人配置 · 仅住宅 IP").font(.headline)
            Text("实验功能。先退出 Firefox，选择包含 prefs.js 的目录。绑定后需保持本程序运行，停用前请解除绑定。")
                .font(.callout).foregroundStyle(.secondary)
            if let record = model.state.firefox {
                Text(record.directory).font(.caption).textSelection(.enabled)
                HStack {
                    Text(!record.valid ? "入口或配置无法确认，请退出浏览器" :
                            record.armed ? "专用入口已核验" : "专用入口拒绝转发")
                    Spacer()
                    Button("解除绑定") { model.send("unbind-firefox") }.disabled(locked)
                }
            } else {
                Button("选择个人配置…", action: chooseProfile).disabled(locked)
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                glyph("NavApps", 20).frame(width: 36, height: 36)
                    .background(Color.pale, in: RoundedRectangle(cornerRadius: 11))
                Text("应用分流").font(.system(size: 18, weight: .bold))
            }
            Text("仅处理发往首页端口的 HTTP 和 SOCKS5 TCP 请求。按完整路径或最外层应用包识别，含包内 Helper。共享宿主和绕过代理的请求不受保护。")
                .foregroundStyle(.secondary)
            if model.state.connected {
                Label("请先断开连接再编辑策略或绑定。", systemImage: "info.circle")
            }
            if !model.state.gateReason.isEmpty {
                Text("最近拦截 · " + model.state.gateReason).foregroundStyle(.orange)
            }
            ForEach(model.state.apps) { rule in
                HStack {
                    Text(rule.path).font(.callout).textSelection(.enabled)
                    Spacer()
                    policyMenu(path: rule.path)
                }
            }
            Divider()
            browser
            Divider()
            HStack {
                TextField("搜索应用、别名或入口", text: $catalog.search)
                Button(catalog.discover ? "刷新应用" : "读取应用", action: catalog.reload)
                    .disabled(catalog.reading)
                Button("手动选择…", action: catalog.choose)
            }
            if let message = catalog.message { Text(message).foregroundStyle(.red) }
            if catalog.reading {
                ProgressView().controlSize(.small)
            } else if catalog.discover && catalog.filtered.isEmpty {
                Text("没有找到可核对的入口。").foregroundStyle(.secondary)
            }
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(catalog.filtered) { entry in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(entry.name).fontWeight(.medium)
                            Spacer()
                            policyMenu(path: entry.executable.path)
                        }
                        Text(entry.executable.path).font(.caption).foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                    Divider()
                }
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading).card()
    }
}
