import HengJianCore
import SwiftUI

struct AccountSettingsView: View {
    @Environment(AppSession.self) private var session

    @State private var currentPassword = ""
    @State private var newPassword = ""
    @State private var passwordMessage: String?
    @State private var passwordError: String?
    @State private var showDeleteConfirm = false
    @State private var isDeleting = false

    var body: some View {
        @Bindable var bindableSession = session
        Form {
            if let account = session.account {
                Section("当前账号") {
                    LabeledContent("显示姓名", value: account.displayName)
                    LabeledContent("账号名", value: "@\(account.username)")
                    LabeledContent("登录方式", value: account.isAppleAccount ? "Apple 账号" : "账号密码")
                    LabeledContent("角色", value: account.isAdmin ? "管理员" : "独立账号")
                    LabeledContent("服务版本", value: "v\(session.serverVersion)")
                    NavigationLink {
                        AgentProfileView()
                    } label: {
                        Label("顾问报告名片设置", systemImage: "person.text.rectangle")
                    }
                }
            }

            Section {
                Toggle("启用面容 ID / 触控 ID 应用锁", isOn: $bindableSession.biometricLockEnabled)
                    .tint(HJColors.accent)
            } header: {
                Text("设备隐私保护")
            } footer: {
                Text("开启后，切回应用时需验证面容 ID 或设备密码；切入后台时始终自动模糊遮挡客户保单内容。")
            }

            if session.account?.isAdmin != true && session.account?.isAppleAccount != true {
                Section("修改登录密码") {
                    SecureField("当前密码", text: $currentPassword)
                        .textContentType(.password)
                    SecureField("新密码（至少 12 位）", text: $newPassword)
                        .textContentType(.newPassword)
                    Button("更新密码") {
                        Task { await submitPasswordChange() }
                    }
                    .disabled(currentPassword.isEmpty || newPassword.count < 12)

                    if let passwordMessage {
                        Text(passwordMessage).font(.footnote).foregroundStyle(HJColors.positive)
                    }
                    if let passwordError {
                        Text(passwordError).font(.footnote).foregroundStyle(HJColors.danger)
                    }
                }
            }

            Section("隐私与合规") {
                Link("隐私政策", destination: session.privacyPolicyURL)
                Link("技术支持与免责说明", destination: session.supportURL)
            }

            Section {
                Button("退出当前账号") {
                    Task { await session.signOut() }
                }

                if session.account?.isAdmin != true {
                    Button("删除我的账号和全部检视", role: .destructive) {
                        showDeleteConfirm = true
                    }
                    .disabled(isDeleting)
                }
            } footer: {
                Text("删除账号会立即使所有设备登录失效，并彻底清理您名下的全部客户档案、检视报告、时点提醒与条款台账。")
            }
        }
        .navigationTitle("我的与安全")
        .confirmationDialog(
            "确认永久删除账号和全部检视数据？",
            isPresented: $showDeleteConfirm,
            titleVisibility: .visible
        ) {
            Button("确认永久删除", role: .destructive) {
                Task { await performAccountDeletion() }
            }
            Button("取消", role: .cancel) {}
        } message: {
            Text("此操作不可恢复，将立即注销所有设备并删除您的全部保单检视记录。")
        }
    }

    private func submitPasswordChange() async {
        passwordMessage = nil
        passwordError = nil
        do {
            try await session.api.changePassword(
                currentPassword: currentPassword,
                newPassword: newPassword
            )
            currentPassword = ""
            newPassword = ""
            passwordMessage = "密码已更新，请使用新密码重新登录"
            await session.handleUnauthorized()
        } catch {
            passwordError = error.localizedDescription
        }
    }

    private func performAccountDeletion() async {
        isDeleting = true
        defer { isDeleting = false }
        do {
            try await session.deleteAccount()
        } catch {
            passwordError = error.localizedDescription
        }
    }
}
