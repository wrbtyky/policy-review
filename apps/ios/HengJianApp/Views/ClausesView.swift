import HengJianCore
import SwiftUI

struct ClausesView: View {
    @Environment(AppSession.self) private var session

    @State private var clauses: [ClauseReference] = []
    @State private var isLoading = false
    @State private var showAddSheet = false
    @State private var errorMessage: String?

    var body: some View {
        Group {
            if isLoading && clauses.isEmpty {
                ProgressView("正在加载条款台账…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if clauses.isEmpty {
                ContentUnavailableView(
                    "暂无条款依据台账",
                    systemImage: "book.closed",
                    description: Text("按具体合同条款编号登记保障范围、病房标准与除外责任，严格区分条款版本。")
                )
            } else {
                List(clauses) { item in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(item.productName)
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            Text(item.verified ? "已核对原文" : "需核对合同原文")
                                .font(.caption2.weight(.semibold))
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(
                                    item.verified ? HJColors.positive.opacity(0.14) : HJColors.warning.opacity(0.14),
                                    in: Capsule()
                                )
                                .foregroundStyle(item.verified ? HJColors.positive : HJColors.warning)
                        }
                        Text("\(item.insurer ?? "保险公司") · 编号 \(item.clauseCode)\(item.versionYear.map { " · \($0)版" } ?? "")")
                            .font(.caption)
                            .foregroundStyle(HJColors.inkSecondary)
                        if let ward = item.wardStandard, !ward.isEmpty {
                            Text("病房标准：\(ward)")
                                .font(.caption)
                                .foregroundStyle(HJColors.inkPrimary)
                        }
                        if let scope = item.benefitScope, !scope.isEmpty {
                            Text("保障范围：\(scope)")
                                .font(.caption)
                                .foregroundStyle(HJColors.inkSecondary)
                                .lineLimit(3)
                        }
                    }
                    .padding(.vertical, 4)
                }
                .listStyle(.insetGrouped)
                .refreshable { await load() }
            }
        }
        .background(HJColors.canvas)
        .navigationTitle("条款依据台账")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    showAddSheet = true
                } label: {
                    Image(systemName: "plus")
                }
                .accessibilityLabel("新增条款记录")
            }
        }
        .sheet(isPresented: $showAddSheet) {
            AddClauseSheet { created in
                clauses.insert(created, at: 0)
            }
        }
        .task { await load() }
    }

    private func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            clauses = try await session.api.listClauses()
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

private struct AddClauseSheet: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let onCreated: (ClauseReference) -> Void

    @State private var clauseCode = ""
    @State private var productName = ""
    @State private var insurer = ""
    @State private var versionYear = ""
    @State private var wardStandard = ""
    @State private var benefitScope = ""
    @State private var exclusions = ""
    @State private var verified = false
    @State private var isSaving = false
    @State private var errorMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("条款基础标识") {
                    TextField("条款编号（必填，如 AIA-MED-2024）", text: $clauseCode)
                    TextField("产品名称（必填）", text: $productName)
                    TextField("保险公司", text: $insurer)
                    TextField("条款版本年份（如 2024）", text: $versionYear)
                }
                Section("核心约定摘录") {
                    TextField("病房标准（如 普通部 / 特需 / 国际部）", text: $wardStandard)
                    TextField("保障范围摘录", text: $benefitScope, axis: .vertical)
                        .lineLimit(2...5)
                    TextField("主要除外责任", text: $exclusions, axis: .vertical)
                        .lineLimit(2...4)
                    Toggle("已逐字核对正式合同原文", isOn: $verified)
                        .tint(HJColors.accent)
                }
                if let errorMessage {
                    Section {
                        Text(errorMessage).font(.footnote).foregroundStyle(HJColors.danger)
                    }
                }
            }
            .navigationTitle("登记合同条款")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") {
                        Task { await save() }
                    }
                    .disabled(clauseCode.trimmingCharacters(in: .whitespaces).isEmpty || productName.trimmingCharacters(in: .whitespaces).isEmpty || isSaving)
                }
            }
        }
    }

    private func save() async {
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }
        do {
            let created = try await session.api.createClause(
                clauseCode: clauseCode.trimmingCharacters(in: .whitespacesAndNewlines),
                productName: productName.trimmingCharacters(in: .whitespacesAndNewlines),
                insurer: insurer.isEmpty ? nil : insurer,
                versionYear: versionYear.isEmpty ? nil : versionYear,
                benefitScope: benefitScope.isEmpty ? nil : benefitScope,
                wardStandard: wardStandard.isEmpty ? nil : wardStandard,
                exclusions: exclusions.isEmpty ? nil : exclusions,
                sourceDocNote: nil,
                verified: verified
            )
            onCreated(created)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
