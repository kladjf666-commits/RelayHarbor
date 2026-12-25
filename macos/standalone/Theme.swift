import SwiftUI

extension Color {
    private static let night: [Int: Int] = [
        0xFFFFFF: 0x18263A, 0xF4F7FC: 0x0E192B, 0x0F172A: 0xEEF4FF, 0x10254A: 0xECF3FF,
        0x64748B: 0xA8BDD7, 0x475569: 0xCEE0F6, 0x2563EB: 0x92BFFF, 0xEEF4FF: 0x203E67,
        0xDAE6F6: 0x30455E, 0xCDDEF5: 0x334866, 0xE6ECF5: 0x2D3E57, 0xF2F5F9: 0x26354C,
        0xD8E2F1: 0x405574, 0xE4EDFC: 0x364965, 0xF1F6FF: 0x101D31, 0xF3F7FE: 0x213149,
        0xE6EFFF: 0x243E60, 0xEAF3FF: 0x13283E, 0x284F86: 0xCBDEFF, 0x5778A4: 0xA1BADC,
        0xDDEDFE: 0x152B47, 0xCDE4FF: 0x1A3558, 0xA4C5E9: 0x426288, 0xF9FBFF: 0x263D59,
        0x7496BE: 0x91ACCE, 0xB7D1EF: 0x304D70, 0x153E82: 0x285EB3,
        0xD5F7EA: 0x144638, 0xFFF2BD: 0x503F17, 0xFFE6D2: 0x522F19, 0xFDE6EB: 0x532537,
        0x007858: 0x5DE4BA, 0x946500: 0xFFE079, 0xBB4A00: 0xFFAF76, 0xBD2334: 0xFF899B,
        0xE7EFFB: 0x243D5C, 0x5A708F: 0xB4C9E8
    ]
    init(hex: Int) {
        self.init(nsColor: NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            let value = dark ? Color.night[hex] ?? hex : hex
            return NSColor(srgbRed: CGFloat(value >> 16) / 255, green: CGFloat((value >> 8) & 255) / 255,
                           blue: CGFloat(value & 255) / 255, alpha: 1)
        })
    }
    static let surface = Color(hex: 0xFFFFFF)
    static let chosen = Color(hex: 0x153E82)
    static let accent = Color(hex: 0x2563EB)
    static let ink = Color(hex: 0x0F172A)
    static let meta = Color(hex: 0x64748B)
    static let mist = Color(hex: 0xF4F7FC)
    static let pale = Color(hex: 0xEEF4FF)
    static let line = Color(hex: 0xDAE6F6)
}

enum Artwork {
    static let logo = NSImage(contentsOf: Bundle.main.url(forResource: "RelayHarbor", withExtension: "icns")!)!
    static let vectors: [String: NSImage] = {
        let urls = Bundle.main.urls(forResourcesWithExtension: "svg", subdirectory: nil) ?? []
        return Dictionary(uniqueKeysWithValues: urls.compactMap { url in
            guard let image = NSImage(contentsOf: url) else { return nil }
            return (url.deletingPathExtension().lastPathComponent, image)
        })
    }()
}

func glyph(_ name: String, _ size: CGFloat = 16, _ color: Color? = .accent) -> some View {
    Image(nsImage: Artwork.vectors[name] ?? NSImage())
        .renderingMode(color == nil ? .original : .template)
        .resizable().frame(width: size, height: size).foregroundStyle(color ?? .primary)
}

extension View {
    func card(_ atlas: Bool = false, radius: CGFloat = 18) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return background(Color.surface).clipShape(shape)
            .overlay(shape.strokeBorder(atlas ? Color(hex: 0xCDDEF5) : Color(hex: 0xE6ECF5)))
            .shadow(color: Color(hex: 0x305886).opacity(0.045), radius: 5, y: 2)
    }
}

struct AtlasButton: ButtonStyle {
    enum Kind { case weak, primary, secondary, link }
    var kind: Kind = .weak
    var height: CGFloat = 36
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 13, weight: .semibold))
            .foregroundStyle(kind == .primary ? Color.white : kind == .weak ? Color(hex: 0x475569) : .accent)
            .padding(.horizontal, kind == .link ? 0 : 14).frame(height: height)
            .background(kind == .primary ? Color.chosen : kind == .weak ? Color(hex: 0xF2F5F9) :
                        kind == .secondary ? .pale : .clear, in: RoundedRectangle(cornerRadius: 11))
            .opacity(configuration.isPressed ? 0.65 : enabled ? 1 : 0.6)
    }
}

struct AtlasField: TextFieldStyle {
    func _body(configuration: TextField<Self._Label>) -> some View {
        configuration.textFieldStyle(.plain).padding(.horizontal, 12).frame(height: 40)
            .background(Color.surface, in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color(hex: 0xD8E2F1)))
    }
}

struct UsageBar: View {
    let usage: Usage?
    var body: some View {
        GeometryReader { geo in
            let total = Double(usage?.total ?? 0)
            let portion = total > 0 ? min(1, max(0, Double(usage?.used ?? 0) / total)) : 0
            Capsule().fill(Color(hex: 0xE4EDFC))
                .overlay(alignment: .leading) { Capsule().fill(Color.accent).frame(width: geo.size.width * portion) }
        }.frame(height: 6)
    }
}
