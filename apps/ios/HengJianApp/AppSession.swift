import Foundation
import HengJianCore
import LocalAuthentication
import Observation
import UserNotifications

@MainActor
@Observable
final class AppSession {
    let baseURL: URL
    let api: HJAPIClient

    var privacyPolicyURL: URL { baseURL.appendingPathComponent("privacy.html") }
    var supportURL: URL { baseURL.appendingPathComponent("support.html") }

    var isBootstrapping = true
    var isAuthenticated = false
    var account: AuthAccount?
    var selfRegistrationEnabled = true
    var appleSignInEnabled = true
    var totpRequired = false
    var pendingRecoveryKey: String?
    var serverVersion: String = "1.0.1"

    // Biometric lock preference (non-sensitive boolean only)
    var biometricLockEnabled: Bool {
        didSet { UserDefaults.standard.set(biometricLockEnabled, forKey: "hj.biometricLockEnabled") }
    }
    var isAppLocked = false

    // Shared in-memory source PDFs for current review session (never persisted permanently)
    var localPDFURLs: [String: URL] = [:]
    // PDFs handed off from WeChat / Files / Mail via iOS "Open in 衡见"
    var incomingPDFURLs: [URL] = []

    var bannerMessage: String?

    init(api: HJAPIClient? = nil) {
        let configuredBase: URL
        if let raw = Bundle.main.object(forInfoDictionaryKey: "HJAPIBaseURL") as? String,
           let parsed = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
           parsed.scheme?.hasPrefix("http") == true {
            configuredBase = parsed
        } else {
            configuredBase = HJAPIClient.defaultBaseURL
        }
        self.baseURL = configuredBase
        self.api = api ?? HJAPIClient(baseURL: configuredBase)
        self.biometricLockEnabled = UserDefaults.standard.bool(forKey: "hj.biometricLockEnabled")
    }

    func bootstrap() async {
        isBootstrapping = true
        defer { isBootstrapping = false }

        async let metaTask = try? api.fetchMeta()
        do {
            let status = try await api.authStatus()
            selfRegistrationEnabled = status.selfRegistrationEnabled ?? true
            appleSignInEnabled = status.appleSignInEnabled ?? true
            totpRequired = status.totpRequired
            isAuthenticated = status.authenticated
            account = status.account
            if isAuthenticated && biometricLockEnabled {
                isAppLocked = true
            }
        } catch {
            isAuthenticated = false
            account = nil
        }
        if let meta = await metaTask {
            serverVersion = meta.version
        }
    }

    func signIn(username: String, password: String, totp: String?) async throws {
        let response = try await api.login(username: username, password: password, totp: totp)
        account = response.account
        isAuthenticated = true
        isAppLocked = false
    }

    func signUp(
        username: String,
        displayName: String,
        password: String,
        agreedToTerms: Bool
    ) async throws {
        let response = try await api.signup(
            username: username,
            displayName: displayName,
            password: password,
            agreedToTerms: agreedToTerms
        )
        account = response.account
        pendingRecoveryKey = response.recoveryKey
        isAuthenticated = true
        isAppLocked = false
    }

    func signInWithApple(
        identityToken: String,
        nonce: String?,
        displayName: String?
    ) async throws {
        let response = try await api.signInWithApple(
            identityToken: identityToken,
            nonce: nonce,
            displayName: displayName
        )
        account = response.account
        pendingRecoveryKey = nil
        isAuthenticated = true
        isAppLocked = false
    }

    func dismissRecoveryKey() {
        pendingRecoveryKey = nil
    }

    func signOut() async {
        await api.logout()
        clearLocalState()
    }

    func deleteAccount() async throws {
        try await api.deleteOwnAccount()
        clearLocalState()
    }

    func handleUnauthorized() async {
        await api.clearStoredToken()
        clearLocalState()
        bannerMessage = "登录已失效，请重新登录"
    }

    func unlockWithBiometrics() async -> Bool {
        let context = LAContext()
        var error: NSError?
        let reason = "解锁「衡见」以查看客户保单检视档案"
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            isAppLocked = false
            return true
        }
        do {
            let success = try await context.evaluatePolicy(
                .deviceOwnerAuthentication,
                localizedReason: reason
            )
            if success {
                isAppLocked = false
            }
            return success
        } catch {
            return false
        }
    }

    func scheduleLocalReminder(for deadline: PolicyDeadline) async throws {
        let center = UNUserNotificationCenter.current()
        let granted = try await center.requestAuthorization(options: [.alert, .sound, .badge])
        guard granted else {
            throw NSError(
                domain: "HengJian",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "请在系统「设置 → 通知」中开启衡见提醒权限"]
            )
        }

        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        guard let dueDate = formatter.date(from: String(deadline.dueDate.prefix(10))) else {
            throw NSError(
                domain: "HengJian",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: "到期日期格式无法识别"]
            )
        }

        // Remind 3 days before at 09:30 local time (or tomorrow morning if within 3 days)
        let calendar = Calendar.current
        let threeDaysBefore = calendar.date(byAdding: .day, value: -3, to: dueDate) ?? dueDate
        let targetDate = threeDaysBefore > Date() ? threeDaysBefore : Date().addingTimeInterval(60)
        var components = calendar.dateComponents([.year, .month, .day], from: targetDate)
        components.hour = threeDaysBefore > Date() ? 9 : calendar.component(.hour, from: targetDate)
        components.minute = threeDaysBefore > Date() ? 30 : calendar.component(.minute, from: targetDate)

        let content = UNMutableNotificationContent()
        content.title = "保单关键时点提醒 · \(HJFormat.deadlineTypeLabel(deadline.deadlineType))"
        content.body = "\(deadline.title)（到期日 \(HJFormat.shortDate(deadline.dueDate))），请及时核对办理凭证。"
        content.sound = .default

        let trigger = UNCalendarNotificationTrigger(dateMatching: components, repeats: false)
        let request = UNNotificationRequest(
            identifier: "hj-deadline-\(deadline.id)",
            content: content,
            trigger: trigger
        )
        try await center.add(request)
    }

    func enqueueIncomingPDF(_ url: URL) {
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else { return }
        let tempURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("hj-incoming-\(UUID().uuidString)-\(url.lastPathComponent)")
        do {
            try data.write(to: tempURL, options: [.atomic, .completeFileProtection])
            incomingPDFURLs.append(tempURL)
        } catch {
            bannerMessage = "读取共享 PDF 失败"
        }
    }

    private func clearLocalState() {
        isAuthenticated = false
        account = nil
        pendingRecoveryKey = nil
        isAppLocked = false
        localPDFURLs.removeAll()
        incomingPDFURLs.removeAll()
    }
}
