import HengJianCore
import SwiftUI

struct BiometricLockView: View {
    @Environment(AppSession.self) private var session
    @State private var authFailed = false

    var body: some View {
        VStack(spacing: 20) {
            Image(systemName: "faceid")
                .font(.system(size: 52, weight: .regular))
                .foregroundStyle(HJColors.accent)
            Text("衡见已锁定")
                .font(.title2.bold())
                .foregroundStyle(HJColors.inkPrimary)
            Text("使用面容 ID、触控 ID 或设备密码解锁以保护客户保单隐私")
                .font(.subheadline)
                .foregroundStyle(HJColors.inkSecondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 32)

            Button {
                Task {
                    authFailed = !(await session.unlockWithBiometrics())
                }
            } label: {
                Label("验证解锁", systemImage: "lock.open.fill")
                    .font(.headline)
                    .padding(.horizontal, 28)
                    .padding(.vertical, 12)
            }
            .buttonStyle(.borderedProminent)

            if authFailed {
                Text("验证未通过，请重试")
                    .font(.caption)
                    .foregroundStyle(HJColors.danger)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.ultraThinMaterial)
        .task {
            _ = await session.unlockWithBiometrics()
        }
    }
}

struct PrivacyShieldView: View {
    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: "lock.shield.fill")
                .font(.system(size: 40))
                .foregroundStyle(HJColors.inkPrimary)
            Text("衡见 · 隐私保护中")
                .font(.headline)
                .foregroundStyle(HJColors.inkPrimary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.regularMaterial)
        .ignoresSafeArea()
    }
}
