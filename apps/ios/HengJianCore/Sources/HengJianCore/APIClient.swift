import Foundation

public enum HJAPIError: Error, LocalizedError, Equatable, Sendable {
    case invalidURL
    case unauthorized(String)
    case serverError(Int, String)
    case decodingError(String)
    case networkError(String)

    public var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "服务地址无效"
        case .unauthorized(let message):
            return message.isEmpty ? "登录已失效，请重新登录" : message
        case .serverError(_, let message):
            return message
        case .decodingError(let message):
            return "数据解析失败：\(message)"
        case .networkError(let message):
            return "网络请求失败：\(message)"
        }
    }
}

public protocol HTTPTransport: Sendable {
    func data(for request: URLRequest) async throws -> (Data, URLResponse)
}

extension URLSession: HTTPTransport {}

public actor HJAPIClient {
    public static let defaultBaseURL = URL(string: "https://review.example.com")!
    public static let consentVersion = "privacy-v4"

    private let baseURL: URL
    private let transport: HTTPTransport
    private let tokenStore: TokenStore
    private let decoder: JSONDecoder

    public init(
        baseURL: URL = HJAPIClient.defaultBaseURL,
        tokenStore: TokenStore = KeychainTokenStore(),
        transport: HTTPTransport = URLSession.shared
    ) {
        self.baseURL = baseURL
        self.tokenStore = tokenStore
        self.transport = transport
        self.decoder = JSONDecoder()
    }

    public func currentToken() -> String? {
        tokenStore.loadToken()
    }

    public func clearStoredToken() {
        tokenStore.clearToken()
    }

    // MARK: - Auth

    public func fetchMeta() async throws -> AppMetaResponse {
        try await request(path: "/api/v1/meta", method: "GET")
    }

    public func authStatus() async throws -> AuthStatusResponse {
        try await request(path: "/api/v1/auth/status", method: "GET")
    }

    public func login(username: String, password: String, totp: String? = nil) async throws -> AuthSessionResponse {
        struct Body: Encodable {
            let username: String
            let password: String
            let totp: String?
            let return_token: Bool
        }
        let body = Body(
            username: username.trimmingCharacters(in: .whitespacesAndNewlines),
            password: password,
            totp: totp?.isEmpty == true ? nil : totp,
            return_token: true
        )
        let response: AuthSessionResponse = try await request(
            path: "/api/v1/auth/login",
            method: "POST",
            jsonBody: body
        )
        if let token = response.accessToken {
            try tokenStore.saveToken(token)
        }
        return response
    }

    public func signup(
        username: String,
        displayName: String,
        password: String,
        agreedToTerms: Bool
    ) async throws -> AuthSessionResponse {
        struct Body: Encodable {
            let username: String
            let display_name: String
            let password: String
            let agreed_to_terms: Bool
            let return_token: Bool
        }
        let body = Body(
            username: username.trimmingCharacters(in: .whitespacesAndNewlines),
            display_name: displayName.trimmingCharacters(in: .whitespacesAndNewlines),
            password: password,
            agreed_to_terms: agreedToTerms,
            return_token: true
        )
        let response: AuthSessionResponse = try await request(
            path: "/api/v1/auth/signup",
            method: "POST",
            jsonBody: body
        )
        if let token = response.accessToken {
            try tokenStore.saveToken(token)
        }
        return response
    }

    public func signInWithApple(
        identityToken: String,
        nonce: String? = nil,
        displayName: String? = nil
    ) async throws -> AuthSessionResponse {
        struct Body: Encodable {
            let identity_token: String
            let nonce: String?
            let display_name: String?
            let return_token: Bool
        }
        let cleanedName = displayName?.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = Body(
            identity_token: identityToken,
            nonce: nonce,
            display_name: cleanedName?.isEmpty == true ? nil : cleanedName,
            return_token: true
        )
        let response: AuthSessionResponse = try await request(
            path: "/api/v1/auth/apple",
            method: "POST",
            jsonBody: body
        )
        if let token = response.accessToken {
            try tokenStore.saveToken(token)
        }
        return response
    }

    public func logout() async {
        defer { tokenStore.clearToken() }
        struct Empty: Decodable {}
        let _: Empty? = try? await request(path: "/api/v1/auth/logout", method: "POST")
    }

    public func changePassword(currentPassword: String, newPassword: String) async throws {
        struct Body: Encodable {
            let current_password: String
            let new_password: String
        }
        struct Ack: Decodable { let ok: Bool? }
        let _: Ack = try await request(
            path: "/api/v1/auth/change-password",
            method: "POST",
            jsonBody: Body(current_password: currentPassword, new_password: newPassword)
        )
        tokenStore.clearToken()
    }

    public func deleteOwnAccount() async throws {
        struct Ack: Decodable { let status: String? }
        let _: Ack = try await request(path: "/api/v1/account", method: "DELETE")
        tokenStore.clearToken()
    }

    // MARK: - Customers & Reviews

    public func listCustomers() async throws -> [CustomerRecord] {
        try await request(path: "/api/v1/customers", method: "GET")
    }

    public func listReviews() async throws -> [ReviewListItem] {
        try await request(path: "/api/v1/reviews", method: "GET")
    }

    public func getReview(id: String) async throws -> ReviewDetail {
        try await request(path: "/api/v1/reviews/\(id)", method: "GET")
    }

    public func confirmReview(id: String, revision: Int) async throws -> ReviewDetail {
        try await request(
            path: "/api/v1/reviews/\(id)/confirm",
            method: "POST",
            extraHeaders: ["If-Match": "\"\(revision)\""]
        )
    }

    public func getReviewDiff(id: String) async throws -> ReviewDiffSummary {
        try await request(path: "/api/v1/reviews/\(id)/diff", method: "GET")
    }

    public func getGroupSummary(reviewId: String) async throws -> GroupInsuranceSummary {
        try await request(path: "/api/v1/reviews/\(reviewId)/group-summary", method: "GET")
    }

    public func patchReviewDraft(
        id: String,
        schemaVersion: Int,
        revision: Int,
        customerName: String? = nil,
        policies: [PolicyRecord]? = nil,
        premiumReconciliation: PremiumReconciliationDecision? = nil
    ) async throws -> ReviewDetail {
        struct PatchBody: Encodable {
            let schema_version: Int
            let revision: Int
            let customer_name: String?
            let policies: [PolicyRecord]?
            let premium_reconciliation: PremiumReconciliationDecision?
        }
        return try await request(
            path: "/api/v1/reviews/\(id)/draft",
            method: "PATCH",
            jsonBody: PatchBody(
                schema_version: schemaVersion,
                revision: revision,
                customer_name: customerName,
                policies: policies,
                premium_reconciliation: premiumReconciliation
            )
        )
    }

    public func resolveIssue(reviewId: String, issueIndex: Int) async throws -> ReviewDetail {
        try await request(
            path: "/api/v1/reviews/\(reviewId)/issues/\(issueIndex)/resolve",
            method: "POST"
        )
    }

    // MARK: - Agent Profile

    public func getAgentProfile() async throws -> AgentProfile {
        try await request(path: "/api/v1/agent-profile", method: "GET")
    }

    public func updateAgentProfile(
        displayName: String,
        phone: String?,
        wechat: String?,
        qrDataUrl: String? = nil
    ) async throws -> AgentProfile {
        struct Body: Encodable {
            let display_name: String
            let phone: String?
            let wechat: String?
            let qr_data_url: String?
        }
        return try await request(
            path: "/api/v1/agent-profile",
            method: "PUT",
            jsonBody: Body(
                display_name: displayName.trimmingCharacters(in: .whitespacesAndNewlines),
                phone: phone?.isEmpty == true ? nil : phone,
                wechat: wechat?.isEmpty == true ? nil : wechat,
                qr_data_url: qrDataUrl
            )
        )
    }

    // MARK: - Upload, Unlock & Poll

    public func uploadReviewPDFs(files: [(filename: String, data: Data)]) async throws -> ReviewJobCreated {
        let boundary = "Boundary-\(UUID().uuidString)"
        var body = Data()
        for file in files {
            body.append("--\(boundary)\r\n".data(using: .utf8)!)
            body.append(
                "Content-Disposition: form-data; name=\"files\"; filename=\"\(file.filename)\"\r\n"
                    .data(using: .utf8)!
            )
            body.append("Content-Type: application/pdf\r\n\r\n".data(using: .utf8)!)
            body.append(file.data)
            body.append("\r\n".data(using: .utf8)!)
        }
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)

        return try await request(
            path: "/api/v1/review-jobs",
            method: "POST",
            rawBody: body,
            contentType: "multipart/form-data; boundary=\(boundary)",
            extraHeaders: ["X-Policy-Review-Consent": Self.consentVersion]
        )
    }

    public func unlockReviewJob(jobId: String, passwords: [String: String]) async throws -> ReviewJobStatus {
        struct Body: Encodable {
            let passwords: [String: String]
        }
        return try await request(
            path: "/api/v1/review-jobs/\(jobId)/unlock",
            method: "POST",
            jsonBody: Body(passwords: passwords)
        )
    }

    public func getReviewJob(jobId: String) async throws -> ReviewJobStatus {
        try await request(path: "/api/v1/review-jobs/\(jobId)", method: "GET")
    }

    public func deleteReview(id: String) async throws {
        _ = try await rawRequest(
            path: "/api/v1/reviews/\(id)",
            method: "DELETE"
        )
    }

    // MARK: - Exports

    public func exportReview(
        reviewId: String,
        format: ExportFormat,
        password: String? = nil
    ) async throws -> Data {
        struct Body: Encodable {
            let format: String
            let password: String?
        }
        let body = Body(
            format: format.rawValue,
            password: password?.isEmpty == true ? nil : password
        )
        let encoded = try JSONEncoder().encode(body)
        return try await rawRequest(
            path: "/api/v1/reviews/\(reviewId)/exports",
            method: "POST",
            rawBody: encoded,
            contentType: "application/json"
        )
    }

    // MARK: - Service Loop (Deadlines & Clauses)

    public func syncDeadlines(reviewId: String) async throws -> [PolicyDeadline] {
        struct Wrapper: Decodable { let items: [PolicyDeadline] }
        let wrapped: Wrapper = try await request(
            path: "/api/v1/reviews/\(reviewId)/deadlines/sync",
            method: "POST"
        )
        return wrapped.items
    }

    public func listDeadlines() async throws -> [PolicyDeadline] {
        try await request(path: "/api/v1/deadlines", method: "GET")
    }

    public func createDeadline(
        customerId: String,
        reviewId: String? = nil,
        policyNumber: String? = nil,
        deadlineType: String,
        title: String,
        dueDate: String,
        notes: String? = nil
    ) async throws -> PolicyDeadline {
        struct Body: Encodable {
            let customer_id: String
            let review_id: String?
            let policy_number: String?
            let deadline_type: String
            let title: String
            let due_date: String
            let notes: String?
        }
        return try await request(
            path: "/api/v1/deadlines",
            method: "POST",
            jsonBody: Body(
                customer_id: customerId,
                review_id: reviewId,
                policy_number: policyNumber?.isEmpty == true ? nil : policyNumber,
                deadline_type: deadlineType,
                title: title.trimmingCharacters(in: .whitespacesAndNewlines),
                due_date: dueDate,
                notes: notes?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == true ? nil : notes
            )
        )
    }

    public func deleteDeadline(id: String) async throws {
        _ = try await rawRequest(path: "/api/v1/deadlines/\(id)", method: "DELETE")
    }

    public func updateDeadline(
        id: String,
        status: String,
        evidenceNote: String? = nil
    ) async throws -> PolicyDeadline {
        struct Body: Encodable {
            let status: String
            let evidence_note: String?
        }
        return try await request(
            path: "/api/v1/deadlines/\(id)",
            method: "PATCH",
            jsonBody: Body(status: status, evidence_note: evidenceNote)
        )
    }

    public func listClauses() async throws -> [ClauseReference] {
        try await request(path: "/api/v1/clauses", method: "GET")
    }

    public func createClause(
        clauseCode: String,
        productName: String,
        insurer: String?,
        versionYear: String?,
        benefitScope: String?,
        wardStandard: String?,
        exclusions: String?,
        sourceDocNote: String?,
        verified: Bool
    ) async throws -> ClauseReference {
        struct Body: Encodable {
            let clause_code: String
            let product_name: String
            let insurer: String?
            let version_year: String?
            let benefit_scope: String?
            let ward_standard: String?
            let exclusions: String?
            let source_doc_note: String?
            let verified: Bool
        }
        return try await request(
            path: "/api/v1/clauses",
            method: "POST",
            jsonBody: Body(
                clause_code: clauseCode,
                product_name: productName,
                insurer: insurer,
                version_year: versionYear,
                benefit_scope: benefitScope,
                ward_standard: wardStandard,
                exclusions: exclusions,
                source_doc_note: sourceDocNote,
                verified: verified
            )
        )
    }

    // MARK: - Internal Transport

    private func request<T: Decodable, Body: Encodable>(
        path: String,
        method: String,
        jsonBody: Body,
        extraHeaders: [String: String] = [:]
    ) async throws -> T {
        let encoded = try JSONEncoder().encode(jsonBody)
        let data = try await rawRequest(
            path: path,
            method: method,
            rawBody: encoded,
            contentType: "application/json",
            extraHeaders: extraHeaders
        )
        return try decode(T.self, from: data)
    }

    private func request<T: Decodable>(
        path: String,
        method: String,
        rawBody: Data? = nil,
        contentType: String? = nil,
        extraHeaders: [String: String] = [:]
    ) async throws -> T {
        let data = try await rawRequest(
            path: path,
            method: method,
            rawBody: rawBody,
            contentType: contentType,
            extraHeaders: extraHeaders
        )
        return try decode(T.self, from: data)
    }

    private func rawRequest(
        path: String,
        method: String,
        rawBody: Data? = nil,
        contentType: String? = nil,
        extraHeaders: [String: String] = [:]
    ) async throws -> Data {
        guard let url = URL(string: path, relativeTo: baseURL)?.absoluteURL else {
            throw HJAPIError.invalidURL
        }
        var urlRequest = URLRequest(url: url)
        urlRequest.httpMethod = method
        urlRequest.timeoutInterval = 90
        urlRequest.setValue("application/json", forHTTPHeaderField: "Accept")
        if let contentType {
            urlRequest.setValue(contentType, forHTTPHeaderField: "Content-Type")
        }
        if let token = tokenStore.loadToken(), !token.isEmpty {
            urlRequest.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        for (key, value) in extraHeaders {
            urlRequest.setValue(value, forHTTPHeaderField: key)
        }
        urlRequest.httpBody = rawBody

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await transport.data(for: urlRequest)
        } catch {
            throw HJAPIError.networkError(error.localizedDescription)
        }
        guard let http = response as? HTTPURLResponse else {
            throw HJAPIError.networkError("无效的服务器响应")
        }

        if (200..<300).contains(http.statusCode) {
            return data
        }

        let detail = Self.extractErrorDetail(from: data) ?? "请求失败（HTTP \(http.statusCode)）"
        if http.statusCode == 401 {
            throw HJAPIError.unauthorized(detail)
        }
        throw HJAPIError.serverError(http.statusCode, detail)
    }

    private func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do {
            return try decoder.decode(type, from: data)
        } catch {
            throw HJAPIError.decodingError(error.localizedDescription)
        }
    }

    private static func extractErrorDetail(from data: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        if let detail = object["detail"] as? String, !detail.isEmpty {
            return detail
        }
        if let items = object["detail"] as? [[String: Any]],
           let first = items.first?["msg"] as? String {
            return first
        }
        return nil
    }
}
