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
