import AuthenticationServices
import CryptoKit
import HengJianCore
import Security
import SwiftUI

struct AuthView: View {
    @Environment(AppSession.self) private var session

    enum Mode: String, CaseIterable {
        case signIn = "登录"
        case signUp = "免费注册"
    }

    @State private var mode: Mode = .signIn
    @State private var username = ""
    @State private var displayName = ""
    @State private var password = ""
    @State private var confirmPassword = ""
    @State private var totp = ""
    @State private var agreedToTerms = false
    @State private var isSubmitting = false
    @State private var currentAppleNonce: String?
    @State private var errorMessage: String?

    var body: some View {
        ScrollView {
            VStack(spacing: 24) {
                VStack(spacing: 10) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(HJColors.inkPrimary)
                            .frame(width: 64, height: 64)
                        Image(systemName: "shield.lefthalf.filled.badge.checkmark")
                            .font(.system(size: 30, weight: .semibold))
                            .foregroundStyle(.white)
                    }
                    Text("衡见 · 独立保单检视")
                        .font(.title2.bold())
                        .foregroundStyle(HJColors.inkPrimary)
                    Text("确定性保单解析 · 源页核对 · 清晰客户报告")
                        .font(.subheadline)
                        .foregroundStyle(HJColors.inkSecondary)
                }
                .padding(.top, 28)

                if session.appleSignInEnabled {
                    VStack(spacing: 10) {
                        SignInWithAppleButton(.continue) { request in
                            let rawNonce = Self.randomNonceString()
                            currentAppleNonce = rawNonce
                            request.requestedScopes = [.fullName]
                            request.nonce = Self.sha256Hex(rawNonce)
                        } onCompletion: { result in
                            Task { await handleAppleSignIn(result) }
                        }
                        .signInWithAppleButtonStyle(.black)
                        .frame(height: 50)
                        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .disabled(isSubmitting)

                        Text("使用 Apple 账号一键登录即表示同意《衡见隐私政策》与免责声明")
                            .font(.caption2)
                            .foregroundStyle(HJColors.inkMuted)
                            .multilineTextAlignment(.center)
                    }

                    HStack(spacing: 12) {
                        Rectangle()
                            .fill(HJColors.border)
                            .frame(height: 1)
                        Text("或使用账号密码")
                            .font(.caption)
                            .foregroundStyle(HJColors.inkMuted)
                        Rectangle()
                            .fill(HJColors.border)
                            .frame(height: 1)
                    }
                    .padding(.vertical, 2)
                }

                if session.selfRegistrationEnabled {
                    Picker("账号操作", selection: $mode) {
                        ForEach(Mode.allCases, id: \.self) { item in
                            Text(item.rawValue).tag(item)
                        }
                    }
                    .pickerStyle(.segmented)
                    .padding(.horizontal, 4)
                }

                VStack(spacing: 16) {
                    if let errorMessage {
                        HStack(alignment: .top, spacing: 8) {
                            Image(systemName: "exclamationmark.triangle.fill")
                                .foregroundStyle(HJColors.danger)
                            Text(errorMessage)
                                .font(.footnote)
                                .foregroundStyle(HJColors.danger)
                            Spacer()
                        }
                        .padding(12)
                        .background(HJColors.danger.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                    }

                    VStack(alignment: .leading, spacing: 6) {
                        Text("账号名")
                            .font(.footnote.weight(.medium))
                            .foregroundStyle(HJColors.inkSecondary)
                        TextField("3-40 位英文字母、数字或下划线", text: $username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .textContentType(.username)
                            .padding(12)
                            .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))
                    }

                    if mode == .signUp {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("显示姓名")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(HJColors.inkSecondary)
                            TextField("例如：张顾问", text: $displayName)
                                .textContentType(.name)
                                .padding(12)
                                .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))
                        }
                    }

                    VStack(alignment: .leading, spacing: 6) {
                        Text(mode == .signUp ? "设置密码（至少 12 位）" : "密码")
                            .font(.footnote.weight(.medium))
                            .foregroundStyle(HJColors.inkSecondary)
                        SecureField(mode == .signUp ? "请输入至少 12 位强密码" : "请输入登录密码", text: $password)
                            .textContentType(mode == .signUp ? .newPassword : .password)
                            .padding(12)
                            .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))
                    }

                    if mode == .signUp {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("确认密码")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(HJColors.inkSecondary)
                            SecureField("请再次输入密码", text: $confirmPassword)
                                .textContentType(.newPassword)
                                .padding(12)
                                .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))
                        }

                        Toggle(isOn: $agreedToTerms) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("我已阅读并同意隐私政策与免责声明")
                                    .font(.footnote)
                                    .foregroundStyle(HJColors.inkPrimary)
                                Link(
                                    "查看《衡见隐私政策》",
                                    destination: session.privacyPolicyURL
                                )
                                .font(.caption)
                            }
                        }
                        .tint(HJColors.accent)
                    } else if session.totpRequired {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("动态验证码（管理员如已配置）")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(HJColors.inkSecondary)
                            TextField("选填，未配置请留空", text: $totp)
                                .keyboardType(.numberPad)
                                .textContentType(.oneTimeCode)
                                .padding(12)
                                .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))
                        }
                    }

                    Button {
                        Task { await submit() }
                    } label: {
                        HStack {
                            if isSubmitting {
                                ProgressView()
                                    .tint(.white)
                            }
                            Text(mode == .signIn ? "安全登录" : "创建独立账号")
                                .font(.headline)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 14)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(isSubmitting || !canSubmit)
                }
                .padding(20)
                .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))
                .shadow(color: .black.opacity(0.04), radius: 8, y: 2)

                VStack(spacing: 6) {
                    Text("账号数据按租户严格隔离 · 随时可在设置中一键删除账号及全部记录")
                        .font(.caption)
                        .foregroundStyle(HJColors.inkMuted)
                        .multilineTextAlignment(.center)
                    HStack(spacing: 16) {
                        Link("隐私政策", destination: session.privacyPolicyURL)
                        Link("技术支持", destination: session.supportURL)
                    }
                    .font(.caption)
                    Text("v\(session.serverVersion)")
                        .font(.caption2)
                        .foregroundStyle(HJColors.inkMuted)
                }
            }
            .padding(HJLayout.pagePadding)
            .frame(maxWidth: 460)
            .frame(maxWidth: .infinity)
        }
        .background(HJColors.canvas.ignoresSafeArea())
    }

    private var canSubmit: Bool {
        let trimmedUser = username.trimmingCharacters(in: .whitespacesAndNewlines)
        if mode == .signIn {
            return trimmedUser.count >= 3 && !password.isEmpty
        }
        return trimmedUser.count >= 3
            && !displayName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && password.count >= 12
            && password == confirmPassword
            && agreedToTerms
    }

    private func submit() async {
        errorMessage = nil
        isSubmitting = true
        defer { isSubmitting = false }

        do {
            if mode == .signIn {
                try await session.signIn(username: username, password: password, totp: totp)
            } else {
                guard password == confirmPassword else {
                    errorMessage = "两次输入的密码不一致"
                    return
                }
                try await session.signUp(
                    username: username,
                    displayName: displayName,
                    password: password,
                    agreedToTerms: agreedToTerms
                )
            }
            password = ""
            confirmPassword = ""
            totp = ""
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func handleAppleSignIn(_ result: Result<ASAuthorization, Error>) async {
        errorMessage = nil
        switch result {
        case .failure(let error):
            if let authError = error as? ASAuthorizationError, authError.code == .canceled {
                currentAppleNonce = nil
                return
            }
            currentAppleNonce = nil
            errorMessage = "Apple 授权未完成：\(error.localizedDescription)"
        case .success(let authorization):
            guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential,
                  let tokenData = credential.identityToken,
                  let identityToken = String(data: tokenData, encoding: .utf8)
            else {
                currentAppleNonce = nil
                errorMessage = "未能获取有效的 Apple 登录凭证，请重试"
                return
            }
            let nonce = currentAppleNonce
            currentAppleNonce = nil
            let fullName = Self.formattedFullName(credential.fullName)

            isSubmitting = true
            defer { isSubmitting = false }
            do {
                try await session.signInWithApple(
                    identityToken: identityToken,
                    nonce: nonce,
                    displayName: fullName
                )
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    private static func formattedFullName(_ components: PersonNameComponents?) -> String? {
        guard let components else { return nil }
        let family = components.familyName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let given = components.givenName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let combined = "\(family)\(given)".trimmingCharacters(in: .whitespacesAndNewlines)
        return combined.isEmpty ? nil : combined
    }

    private static func randomNonceString(length: Int = 32) -> String {
        let charset = Array("0123456789ABCDEFGHIJKLMNOPQRSTUVXYZabcdefghijklmnopqrstuvwxyz-._")
        var result = ""
        result.reserveCapacity(length)
        var remaining = length
        while remaining > 0 {
            var bytes = [UInt8](repeating: 0, count: 16)
            let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
            if status != errSecSuccess {
                return UUID().uuidString.replacingOccurrences(of: "-", with: "")
            }
            for byte in bytes where remaining > 0 {
                if Int(byte) < charset.count {
                    result.append(charset[Int(byte)])
                    remaining -= 1
                }
            }
        }
        return result
    }

    private static func sha256Hex(_ input: String) -> String {
        let digest = SHA256.hash(data: Data(input.utf8))
        return digest.map { String(format: "%02x", $0) }.joined()
    }
}

struct RecoveryKeyOnboardingView: View {
    let recoveryKey: String
    let onContinue: () -> Void
    @State private var copied = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Label("账号已创建", systemImage: "checkmark.seal.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(HJColors.positive)

                Text("请立即保存本人恢复密钥")
                    .font(.title2.bold())
                    .foregroundStyle(HJColors.inkPrimary)

                Text("该密钥仅在此页面显示一次，服务器只保留不可逆哈希。以后重置密码时必须使用，请存放在安全备忘录或密码管理器中。")
                    .font(.subheadline)
                    .foregroundStyle(HJColors.inkSecondary)

                Text(recoveryKey)
                    .font(.system(.footnote, design: .monospaced))
                    .textSelection(.enabled)
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 12))

                Button {
                    #if canImport(UIKit)
                    UIPasteboard.general.string = recoveryKey
                    #endif
                    copied = true
                } label: {
                    Label(copied ? "已复制恢复密钥" : "复制恢复密钥", systemImage: copied ? "checkmark" : "doc.on.doc")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                }
                .buttonStyle(.bordered)

                Button {
                    onContinue()
                } label: {
                    Text("我已妥善保存，进入衡见")
                        .font(.headline)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 14)
                }
                .buttonStyle(.borderedProminent)
            }
            .padding(24)
            .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))
            .padding(HJLayout.pagePadding)
            .frame(maxWidth: 480)
            .frame(maxWidth: .infinity)
        }
        .background(HJColors.canvas.ignoresSafeArea())
    }
}
