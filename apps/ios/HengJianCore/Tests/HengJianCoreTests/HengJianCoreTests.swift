import Foundation
import Testing
@testable import HengJianCore

actor MockTransport: HTTPTransport {
    private let handler: @Sendable (URLRequest) throws -> (Int, Data)
    private(set) var lastRequest: URLRequest?

    init(handler: @escaping @Sendable (URLRequest) throws -> (Int, Data)) {
        self.handler = handler
    }

    func data(for request: URLRequest) async throws -> (Data, URLResponse) {
        self.lastRequest = request
        let (status, body) = try handler(request)
        let response = HTTPURLResponse(
            url: request.url ?? URL(string: "https://review.example.com")!,
            statusCode: status,
            httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (body, response)
    }
}

@Test func loginStoresBearerTokenAndSendsAuthorizationHeader() async throws {
    let store = InMemoryTokenStore()
    let loginPayload = """
    {
      "ok": true,
      "account": {
        "id": "acct-1",
        "username": "ios_user",
        "displayName": "测试用户",
        "role": "tester",
        "hermesConnected": false
      },
      "accessToken": "signed.token.value",
      "tokenType": "Bearer",
      "expiresAt": "2026-12-22T00:00:00+00:00"
    }
    """.data(using: .utf8)!

    let transport = MockTransport { req in
        if req.url?.path == "/api/v1/auth/login" {
            return (200, loginPayload)
        }
        if req.url?.path == "/api/v1/customers" {
            let auth = req.value(forHTTPHeaderField: "Authorization")
            #expect(auth == "Bearer signed.token.value")
            return (200, "[]".data(using: .utf8)!)
        }
        return (404, "{}".data(using: .utf8)!)
    }

    let client = HJAPIClient(tokenStore: store, transport: transport)
    let session = try await client.login(username: "ios_user", password: "StrongPassword!123")
    #expect(session.account.username == "ios_user")
    #expect(store.loadToken() == "signed.token.value")

    let customers = try await client.listCustomers()
    #expect(customers.isEmpty)
}

@Test func uploadReviewPDFsSendsConsentHeader() async throws {
    let store = InMemoryTokenStore(initialToken: "tok-123")
    let jobPayload = """
    {"id":"job-1","status":"awaiting_password","files":[{"id":"f-1","filename":"sample.pdf","encrypted":true}]}
    """.data(using: .utf8)!

    let transport = MockTransport { req in
        #expect(req.value(forHTTPHeaderField: "X-Policy-Review-Consent") == "privacy-v4")
        #expect(req.value(forHTTPHeaderField: "Authorization") == "Bearer tok-123")
        return (200, jobPayload)
    }

    let client = HJAPIClient(tokenStore: store, transport: transport)
    let job = try await client.uploadReviewPDFs(files: [(filename: "sample.pdf", data: Data("%PDF-1.4".utf8))])
    #expect(job.id == "job-1")
    #expect(job.files.first?.displayName == "sample.pdf")
}

@Test func formattingProducesDeterministicChineseLabels() {
    #expect(HJFormat.currency(nil) == "—")
    #expect(HJFormat.currency(12800) == "¥12,800")
    #expect(HJFormat.compactCurrency(125000) == "¥12.50万")
    #expect(HJFormat.deadlineStatusLabel("completed") == "已办妥")
    #expect(HJFormat.reviewStatusLabel("confirmed") == "已确认")
}

@Test func patchReviewDraftEncodesPremiumReconciliationDecision() async throws {
    let store = InMemoryTokenStore(initialToken: "tok-patch")
    let detailPayload = """
    {
      "id": "rev-1",
      "customer_id": "cust-1",
      "customer_name": "测试客户",
      "status": "draft",
      "schema_version": 2,
      "revision": 2,
      "summary": {"customer_name": "测试客户", "policy_count": 1},
      "policies": [],
      "schedules": [],
      "issues": []
    }
    """.data(using: .utf8)!

    let transport = MockTransport { req in
        #expect(req.httpMethod == "PATCH")
        #expect(req.url?.path == "/api/v1/reviews/rev-1/draft")
        let bodyString = String(data: req.httpBody ?? Data(), encoding: .utf8) ?? ""
        #expect(bodyString.contains("no_upcoming"))
        #expect(bodyString.contains("全部保单已缴清"))
        return (200, detailPayload)
    }

    let client = HJAPIClient(tokenStore: store, transport: transport)
    let updated = try await client.patchReviewDraft(
        id: "rev-1",
        schemaVersion: 2,
        revision: 1,
        premiumReconciliation: PremiumReconciliationDecision(basis: .noUpcoming, note: "全部保单已缴清")
    )
    #expect(updated.revision == 2)
}

@Test func signInWithAppleStoresBearerTokenAndSendsNonce() async throws {
    let store = InMemoryTokenStore()
    let applePayload = """
    {
      "ok": true,
      "isNewAccount": true,
      "account": {
        "id": "acct-apple-1",
        "username": "apple_1234567890abcdef",
        "displayName": "林顾问",
        "role": "tester",
        "hermesConnected": false,
        "authProvider": "apple"
      },
      "accessToken": "apple.bearer.token",
      "tokenType": "Bearer",
      "expiresAt": "2026-12-28T00:00:00+00:00"
    }
    """.data(using: .utf8)!

    let transport = MockTransport { req in
        #expect(req.httpMethod == "POST")
        #expect(req.url?.path == "/api/v1/auth/apple")
        let body = String(data: req.httpBody ?? Data(), encoding: .utf8) ?? ""
        #expect(body.contains("dummy.apple.jwt.token"))
        #expect(body.contains("nonce-abc-123"))
        #expect(body.contains("林顾问"))
        return (200, applePayload)
    }

    let client = HJAPIClient(tokenStore: store, transport: transport)
    let session = try await client.signInWithApple(
        identityToken: "dummy.apple.jwt.token",
        nonce: "nonce-abc-123",
        displayName: "林顾问"
    )
    #expect(session.account.isAppleAccount == true)
    #expect(session.isNewAccount == true)
    #expect(store.loadToken() == "apple.bearer.token")
}
