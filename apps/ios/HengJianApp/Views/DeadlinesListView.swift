import HengJianCore
import SwiftUI

struct DeadlinesListView: View {
    @Environment(AppSession.self) private var session

    @State private var deadlines: [PolicyDeadline] = []
    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var noticeMessage: String?
    @State private var completingDeadline: PolicyDeadline?
    @State private var evidenceText = ""

    var body: some View {
        Group {
            if isLoading && deadlines.isEmpty {
                ProgressView("正在加载关键时点…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if deadlines.isEmpty {
                ContentUnavailableView(
                    "暂无待跟进的关键时点",
                    systemImage: "calendar.badge.checkmark",
                    description: Text("在任意检视详情页点击「提取关键时点」，系统会自动识别续保、应交与宽限期节点。")
                )
            } else {
                List {
                    if let noticeMessage {
                        Section {
                            Label(noticeMessage, systemImage: "bell.badge.fill")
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

                    ForEach(deadlines) { item in
                        deadlineRow(item)
                    }
                }
                .listStyle(.insetGrouped)
                .refreshable { await load() }
            }
        }
        .background(HJColors.canvas)
        .navigationTitle("关键时点闭环")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    Task { await load() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                }
            }
        }
        .alert("填写办理凭证（已通知 ≠ 已办妥）", isPresented: Binding(
            get: { completingDeadline != nil },
            set: { if !$0 { completingDeadline = nil } }
        )) {
            TextField("例如：银行扣款回单号 / 续保批单确认", text: $evidenceText)
            Button("取消", role: .cancel) {
                completingDeadline = nil
                evidenceText = ""
            }
            Button("确认办妥") {
                if let item = completingDeadline {
                    let note = evidenceText
                    completingDeadline = nil
                    evidenceText = ""
                    Task { await advance(item, to: "completed", evidence: note) }
                }
            }
        } message: {
            Text("标记「已办妥」前，必须记录真实核验凭证。")
        }
        .task { await load() }
    }

    private func deadlineRow(_ item: PolicyDeadline) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(HJFormat.deadlineTypeLabel(item.deadlineType))
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(HJColors.accentSoft, in: Capsule())
                    .foregroundStyle(HJColors.accent)
                Spacer()
                Text(HJFormat.deadlineStatusLabel(item.status))
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(item.status == "completed" ? HJColors.positive : HJColors.warning)
            }

            Text(item.title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(HJColors.inkPrimary)

            HStack {
                Label("到期 \(HJFormat.shortDate(item.dueDate))", systemImage: "calendar")
                if let customer = item.customerName {
                    Text("· \(customer)")
                }
            }
            .font(.caption)
            .foregroundStyle(HJColors.inkSecondary)

            if let evidence = item.evidenceNote, !evidence.isEmpty {
                Label("办理凭证：\(evidence)", systemImage: "checkmark.shield")
                    .font(.caption)
                    .foregroundStyle(HJColors.positive)
            }

            if item.status != "completed" {
                HStack(spacing: 8) {
                    if item.status == "pending" {
                        Button("标记已通知") {
                            Task { await advance(item, to: "notified") }
                        }
                        .buttonStyle(.bordered)
                    } else if item.status == "notified" {
                        Button("客户已确认") {
                            Task { await advance(item, to: "client_confirmed") }
                        }
                        .buttonStyle(.bordered)
                    }
                    Button("标记已办妥") {
                        completingDeadline = item
                    }
                    .buttonStyle(.borderedProminent)

                    Spacer()
                    Button {
                        Task { await scheduleNotification(item) }
                    } label: {
                        Image(systemName: "bell.badge.plus")
                    }
                    .buttonStyle(.bordered)
                    .accessibilityLabel("加入 iOS 本地通知提醒")
                }
                .font(.caption)
                .padding(.top, 2)
            }
        }
        .padding(.vertical, 4)
    }

    private func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            deadlines = try await session.api.listDeadlines()
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func advance(_ item: PolicyDeadline, to status: String, evidence: String? = nil) async {
        errorMessage = nil
        do {
            let updated = try await session.api.updateDeadline(
                id: item.id,
                status: status,
                evidenceNote: evidence
            )
            if let idx = deadlines.firstIndex(where: { $0.id == updated.id }) {
                deadlines[idx] = updated
            }
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func scheduleNotification(_ item: PolicyDeadline) async {
        errorMessage = nil
        do {
            try await session.scheduleLocalReminder(for: item)
            noticeMessage = "已为「\(item.title)」设置 iOS 本地提醒（提前 3 天 09:30）"
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
