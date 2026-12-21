import Foundation

// MARK: - Auth & Account

public struct AuthAccount: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let username: String
    public let displayName: String
    public let role: String
    public let hermesConnected: Bool
    public let authProvider: String?

    public var isAdmin: Bool { role == "admin" }
    public var isAppleAccount: Bool { authProvider == "apple" }
}

public struct AuthStatusResponse: Codable, Sendable, Equatable {
    public let authDisabled: Bool
    public let totpRequired: Bool
    public let selfRegistrationEnabled: Bool?
    public let appleSignInEnabled: Bool?
    public let authenticated: Bool
    public let account: AuthAccount?
}

public struct AuthSessionResponse: Codable, Sendable, Equatable {
    public let ok: Bool
    public let account: AuthAccount
    public let accessToken: String?
    public let tokenType: String?
    public let expiresAt: String?
    public let recoveryKey: String?
    public let isNewAccount: Bool?
}

public struct AppMetaResponse: Codable, Sendable, Equatable {
    public let version: String
    public let releasedAt: String?
    public let deployedAt: String?
}

// MARK: - Customers & Review Jobs

public struct CustomerRecord: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let name: String
    public let sourceSystem: String?
    public let createdAt: String?
    public let updatedAt: String?
    public let latestReviewId: String?
    public let latestReviewStatus: String?
    public let reviewCount: Int?

    enum CodingKeys: String, CodingKey {
        case id, name
        case sourceSystem = "source_system"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case latestReviewId = "latest_review_id"
        case latestReviewStatus = "latest_review_status"
        case reviewCount = "review_count"
    }
}

public struct ReviewJobFile: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let filename: String?
    public let name: String?
    public let encrypted: Bool?
    public let status: String?

    public var displayName: String {
        filename ?? name ?? "保单文件.pdf"
    }
}

public struct ReviewJobCreated: Codable, Sendable, Equatable {
    public let id: String
    public let status: String
    public let files: [ReviewJobFile]
}

public struct ReviewJobStatus: Codable, Sendable, Equatable {
    public let id: String
    public let status: String
    public let progress: Int?
    public let message: String?
    public let reviewId: String?
    public let error: String?

    enum CodingKeys: String, CodingKey {
        case id, status, progress, message, error
        case reviewId = "review_id"
    }
}

// MARK: - Reviews, Policies & Schedules

public struct ReviewListItem: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let customerId: String?
    public let customerName: String?
    public let status: String
    public let revision: Int?
    public let policyCount: Int?
    public let reportDate: String?
    public let createdAt: String?
    public let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, status, revision
        case customerId = "customer_id"
        case customerName = "customer_name"
        case policyCount = "policy_count"
        case reportDate = "report_date"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

public struct SourceDocumentInfo: Codable, Sendable, Equatable, Identifiable {
    public let fileId: String?
    public let idValue: String?
    public let filename: String?
    public let pageCount: Int?

    public var id: String { fileId ?? idValue ?? filename ?? UUID().uuidString }

    enum CodingKeys: String, CodingKey {
        case fileId = "file_id"
        case idValue = "id"
        case filename
        case pageCount = "page_count"
    }
}

public struct PremiumReconciliation: Codable, Sendable, Equatable {
    public let status: String?
    public let selectedBasis: String?
    public let reportedTotal: Double?
    public let calculatedTotal: Double?
    public let difference: Double?
    public let requiresConfirmation: Bool?
    public let confirmationNote: String?

    enum CodingKeys: String, CodingKey {
        case status, difference
        case selectedBasis = "selected_basis"
        case reportedTotal = "reported_total"
        case calculatedTotal = "calculated_total"
        case requiresConfirmation = "requires_confirmation"
        case confirmationNote = "confirmation_note"
    }
}

public struct ReviewSummary: Codable, Sendable, Equatable {
    public var customerName: String?
    public var reportDate: String?
    public var policyCount: Int?
    public var totalPaid: Double?
    public var cashValue: Double?
    public var accountValue: Double?
    public var dividends: Double?
    public var nextYearPremium: Double?
    public var reportedNextYearPremium: Double?
    public var calculatedNextYearPremium: Double?
    public var futureTenYearPremium: Double?
    public var futureTotalPremium: Double?
    public var householdMembers: [String]?
    public var premiumReconciliation: PremiumReconciliation?
    public var sourceDocuments: [SourceDocumentInfo]?

    enum CodingKeys: String, CodingKey {
        case customerName = "customer_name"
        case reportDate = "report_date"
        case policyCount = "policy_count"
        case totalPaid = "total_paid"
        case cashValue = "cash_value"
        case accountValue = "account_value"
        case dividends
        case nextYearPremium = "next_year_premium"
        case reportedNextYearPremium = "reported_next_year_premium"
        case calculatedNextYearPremium = "calculated_next_year_premium"
        case futureTenYearPremium = "future_ten_year_premium"
        case futureTotalPremium = "future_total_premium"
        case householdMembers = "household_members"
        case premiumReconciliation = "premium_reconciliation"
        case sourceDocuments = "source_documents"
    }
}

public struct PolicyRecord: Codable, Sendable, Equatable, Identifiable {
    public var id: String { "\(policyNumber)-\(productName ?? "")-\(sourcePages?.first ?? 0)" }
    public var policyNumber: String
    public var insurer: String?
    public var productName: String?
    public var mainOrRider: String?
    public var category: String?
    public var applicant: String?
    public var insured: String?
    public var effectiveDate: String?
    public var expiryDate: String?
    public var paymentFrequency: String?
    public var paymentPeriod: String?
    public var coverageDetails: String?
    public var totalPaid: Double?
    public var cashValue: Double?
    public var accountValue: Double?
    public var beneficiaryType: String?
    public var sourceFileId: String?
    public var sourcePages: [Int]?
    public var confidence: Double?
    public var reviewState: String?

    enum CodingKeys: String, CodingKey {
        case policyNumber = "policy_number"
        case insurer
        case productName = "product_name"
        case mainOrRider = "main_or_rider"
        case category, applicant, insured
        case effectiveDate = "effective_date"
        case expiryDate = "expiry_date"
        case paymentFrequency = "payment_frequency"
        case paymentPeriod = "payment_period"
        case coverageDetails = "coverage_details"
        case totalPaid = "total_paid"
        case cashValue = "cash_value"
        case accountValue = "account_value"
        case beneficiaryType = "beneficiary_type"
        case sourceFileId = "source_file_id"
        case sourcePages = "source_pages"
        case confidence
        case reviewState = "review_state"
    }
}

public struct ReviewSchedule: Codable, Sendable, Equatable, Identifiable {
    public var id: String { month }
    public var month: String
    public var amount: Double?
    public var lineItemsComplete: Bool?

    enum CodingKeys: String, CodingKey {
        case month, amount
        case lineItemsComplete = "line_items_complete"
    }
}

public struct ReviewIssue: Codable, Sendable, Equatable, Identifiable {
    public var id: String { "\(code ?? "issue")-\(title ?? message ?? "")" }
    public var code: String?
    public var severity: String?
    public var title: String?
    public var message: String?
    public var suggestion: String?
    public var resolved: Bool?
    public var resolvedBy: String?

    enum CodingKeys: String, CodingKey {
        case code, severity, title, message, suggestion, resolved
        case resolvedBy = "resolved_by"
    }
}

public struct ReviewDetail: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let customerId: String?
    public let customerName: String?
    public let status: String
    public let schemaVersion: Int?
    public let revision: Int
    public let snapshotId: String?
    public let summary: ReviewSummary
    public let policies: [PolicyRecord]
    public let schedules: [ReviewSchedule]
    public let issues: [ReviewIssue]
    public let createdAt: String?
    public let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, status, revision, summary, policies, schedules, issues
        case customerId = "customer_id"
        case customerName = "customer_name"
        case schemaVersion = "schema_version"
        case snapshotId = "snapshot_id"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

// MARK: - Service Loop (v1.0.0 Deadlines, Diff, Group Summary, Clauses)

public struct PolicyDeadline: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let customerId: String
    public let customerName: String?
    public let reviewId: String?
    public let policyNumber: String?
    public let deadlineType: String
    public let title: String
    public let dueDate: String
    public let status: String
    public let notes: String?
    public let evidenceNote: String?
    public let daysRemaining: Int?

    enum CodingKeys: String, CodingKey {
        case id, title, status, notes
        case customerId = "customer_id"
        case customerName = "customer_name"
        case reviewId = "review_id"
        case policyNumber = "policy_number"
        case deadlineType = "deadline_type"
        case dueDate = "due_date"
        case evidenceNote = "evidence_note"
        case daysRemaining = "days_remaining"
    }
}

public struct ClauseReference: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let clauseCode: String
    public let productName: String
    public let insurer: String?
    public let versionYear: String?
    public let benefitScope: String?
    public let wardStandard: String?
    public let exclusions: String?
    public let sourceDocNote: String?
    public let verified: Bool

    enum CodingKeys: String, CodingKey {
        case id, insurer, exclusions, verified
        case clauseCode = "clause_code"
        case productName = "product_name"
        case versionYear = "version_year"
        case benefitScope = "benefit_scope"
        case wardStandard = "ward_standard"
        case sourceDocNote = "source_doc_note"
    }
}

public struct ReviewDiffSummary: Codable, Sendable, Equatable {
    public let hasPrevious: Bool
    public let previousReviewId: String?
    public let addedCount: Int?
    public let missingCount: Int?
    public let changedCount: Int?

    enum CodingKeys: String, CodingKey {
        case hasPrevious = "has_previous"
        case previousReviewId = "previous_review_id"
        case addedCount = "added_count"
        case missingCount = "missing_count"
        case changedCount = "changed_count"
    }
}

public struct AgentProfile: Codable, Sendable, Equatable {
    public var displayName: String?
    public var phone: String?
    public var wechat: String?
    public var qrDataUrl: String?

    enum CodingKeys: String, CodingKey {
        case phone, wechat
        case displayName = "display_name"
        case qrDataUrl = "qr_data_url"
    }
}

public struct GroupPolicyItem: Codable, Sendable, Equatable, Identifiable {
    public var id: String { "\(policyNumber ?? "grp")-\(productName ?? "")" }
    public let policyNumber: String?
    public let productName: String?
    public let insurer: String?
    public let expiryDate: String?
    public let daysRemaining: Int?

    enum CodingKeys: String, CodingKey {
        case insurer
        case policyNumber = "policy_number"
        case productName = "product_name"
        case expiryDate = "expiry_date"
        case daysRemaining = "days_remaining"
    }
}

public struct GroupInsuranceSummary: Codable, Sendable, Equatable {
    public let hasGroupPolicies: Bool?
    public let count: Int?
    public let policies: [GroupPolicyItem]?
    public let checklist: [String]?

    enum CodingKeys: String, CodingKey {
        case count, policies, checklist
        case hasGroupPolicies = "has_group_policies"
    }
}

public enum ReconciliationBasis: String, CaseIterable, Sendable, Identifiable {
    case reported = "reported"
    case schedule = "schedule"
    case noUpcoming = "no_upcoming"

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .reported: return "以原件汇总口径为准"
        case .schedule: return "以月度明细分项合计数为准"
        case .noUpcoming: return "确认无未来一年待缴（如已缴清/趸交）"
        }
    }
}

public struct PremiumReconciliationDecision: Encodable, Sendable, Equatable {
    public let selected_basis: String
    public let confirmation_note: String

    public init(basis: ReconciliationBasis, note: String) {
        self.selected_basis = basis.rawValue
        self.confirmation_note = note
    }
}

public enum ExportFormat: String, CaseIterable, Sendable, Identifiable {
    case summaryPNG = "summary_png"
    case pdf = "pdf"
    case html = "html"
    case longPNG = "png"

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .summaryPNG: return "微信摘要长图（3 屏速览）"
        case .pdf: return "完整 PDF 报告"
        case .html: return "离线加密 HTML"
        case .longPNG: return "完整高清长图"
        }
    }

    public var subtitle: String {
        switch self {
        case .summaryPNG: return "1080px 手机高清版，最适合微信直接发客户"
        case .pdf: return "A4 排版，可设置 8 位以上打开密码"
        case .html: return "单文件 AES-256 加密，客户浏览器离线打开"
        case .longPNG: return "包含全部分项明细的纵向长图"
        }
    }

    public var fileExtension: String {
        switch self {
        case .summaryPNG, .longPNG: return "png"
        case .pdf: return "pdf"
        case .html: return "html"
        }
    }

    public var supportsPassword: Bool {
        self == .pdf || self == .html
    }

    public var requiresPassword: Bool {
        self == .html
    }
}
