import HengJianCore
import SwiftUI

struct AgentProfileView: View {
    @Environment(AppSession.self) private var session

    @State private var displayName = ""
    @State private var phone = ""
    @State private var wechat = ""
    @State private var isLoading = false
    @State private var isSaving = false
    @State private var statusMessage: String?
    @State private var errorMessage: String?

    var body: some View {
        Form {
            Section {
                TextField("顾问姓名 / 报告落款", text: $displayName)
                TextField("联系电话（选填）", text: $phone)
                    .keyboardType(.phonePad)
                TextField("微信号（选填）", text: $wechat)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
            } header: {
                Text("客户报告名片信息")
            } footer: {
                Text("将展示在您导出的微信摘要长图、PDF 与离线报告底部，仅对您自己的账号生效。")
            }

            if let statusMessage {
                Section {
                    Label(statusMessage, systemImage: "checkmark.circle.fill")
                        .font(.footnote)
                        .foregroundStyle(HJColors.positive)
                }
            }

            if let errorMessage {
                Section {
                    Text(errorMessage)
                        .font(.footnote)
                        .foregroundStyle(HJColors.danger)
                }
            }

            Section {
                Button {
                    Task { await save() }
                } label: {
                    HStack {
                        Spacer()
                        if isSaving { ProgressView() }
                        Text("保存名片资料")
                            .font(.headline)
                        Spacer()
                    }
                }
                .disabled(displayName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isSaving)
            }
        }
        .navigationTitle("顾问报告名片")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func load() async {
        isLoading = true
        defer { isLoading = false }
        do {
            let profile = try await session.api.getAgentProfile()
            displayName = profile.displayName ?? session.account?.displayName ?? ""
            phone = profile.phone ?? ""
            wechat = profile.wechat ?? ""
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func save() async {
        isSaving = true
        statusMessage = nil
        errorMessage = nil
        defer { isSaving = false }
        do {
            _ = try await session.api.updateAgentProfile(
                displayName: displayName,
                phone: phone,
                wechat: wechat
            )
            statusMessage = "报告名片已更新"
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
