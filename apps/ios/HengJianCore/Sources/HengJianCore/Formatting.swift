import Foundation

public enum HJFormat {
    public static func currency(_ value: Double?) -> String {
        guard let value else { return "—" }
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.maximumFractionDigits = value.truncatingRemainder(dividingBy: 1) == 0 ? 0 : 2
        formatter.minimumFractionDigits = 0
        let formatted = formatter.string(from: NSNumber(value: value)) ?? "\(value)"
        return "¥\(formatted)"
    }

    public static func compactCurrency(_ value: Double?) -> String {
        guard let value else { return "—" }
        if abs(value) >= 10_000 {
            let wan = value / 10_000.0
            return String(format: "¥%.2f万", wan)
        }
        return currency(value)
    }

    public static func reviewStatusLabel(_ status: String) -> String {
        switch status {
        case "confirmed": return "已确认"
        case "draft": return "待核对"
        default: return status
        }
    }

    public static func deadlineStatusLabel(_ status: String) -> String {
        switch status {
        case "pending": return "待提醒"
        case "notified": return "已通知"
        case "client_confirmed": return "客户已确认"
        case "completed": return "已办妥"
        default: return status
        }
    }

    public static func deadlineTypeLabel(_ type: String) -> String {
        switch type {
        case "renewal": return "续保/满期"
        case "payment": return "应交保费"
        case "grace_period": return "宽限期"
        case "group_expiry": return "团险到期"
        default: return "自定义提醒"
        }
    }

    public static func shortDate(_ iso: String?) -> String {
        guard let iso, !iso.isEmpty else { return "—" }
        return String(iso.prefix(10))
    }
}
