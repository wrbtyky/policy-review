import SwiftUI

/// Single source of truth for Apple high-contrast visual tokens,
/// aligned 1:1 with `design/tokens.json` while supporting native iOS Dark Mode.
public enum HJColors {
    public static let canvas = Color(light: 0xF5F5F7, dark: 0x000000)
    public static let surface = Color(light: 0xFFFFFF, dark: 0x1C1C1E)
    public static let surfaceSubtle = Color(light: 0xF5F5F7, dark: 0x2C2C2E)
    public static let inkPrimary = Color(light: 0x1D1D1F, dark: 0xF5F5F7)
    public static let inkSecondary = Color(light: 0x515154, dark: 0xAEAEB2)
    public static let inkMuted = Color(light: 0x6E6E73, dark: 0x8E8E93)
    public static let accent = Color(light: 0x0071E3, dark: 0x0A84FF)
    public static let accentSoft = Color(light: 0xE8F2FC, dark: 0x0A2A4A)
    public static let border = Color(light: 0xD2D2D7, dark: 0x38383A)

    public static let positive = Color(light: 0x1E7E34, dark: 0x30D158)
    public static let warning = Color(light: 0xB85000, dark: 0xFF9F0A)
    public static let danger = Color(light: 0xC62828, dark: 0xFF453A)

    public static func categoryTint(for category: String?) -> Color {
        switch category ?? "" {
        case let value where value.contains("重疾"):
            return Color(light: 0xC62828, dark: 0xFF6961)
        case let value where value.contains("医疗"):
            return Color(light: 0x0071E3, dark: 0x64D2FF)
        case let value where value.contains("意外"):
            return Color(light: 0xB85000, dark: 0xFF9F0A)
        case let value where value.contains("寿险"):
            return Color(light: 0x5856D6, dark: 0xBF5AF2)
        case let value where value.contains("年金"), let value where value.contains("储蓄"), let value where value.contains("理财"):
            return Color(light: 0x1E7E34, dark: 0x30D158)
        default:
            return inkSecondary
        }
    }
}

public extension Color {
    init(hex: UInt32, opacity: Double = 1.0) {
        let r = Double((hex >> 16) & 0xFF) / 255.0
        let g = Double((hex >> 8) & 0xFF) / 255.0
        let b = Double(hex & 0xFF) / 255.0
        self.init(.sRGB, red: r, green: g, blue: b, opacity: opacity)
    }

    init(light: UInt32, dark: UInt32) {
        #if canImport(UIKit)
        self.init(uiColor: UIColor { traits in
            traits.userInterfaceStyle == .dark
                ? UIColor(Color(hex: dark))
                : UIColor(Color(hex: light))
        })
        #else
        self.init(hex: light)
        #endif
    }
}

public enum HJLayout {
    public static let cardCornerRadius: CGFloat = 16
    public static let controlCornerRadius: CGFloat = 12
    public static let pagePadding: CGFloat = 16
    public static let sectionSpacing: CGFloat = 16
}
