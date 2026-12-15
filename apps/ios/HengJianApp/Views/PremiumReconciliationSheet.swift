import HengJianCore
import SwiftUI

struct PremiumReconciliationSheet: View {
    @Environment(\.dismiss) private var dismiss

    let summary: ReviewSummary
    let onConfirm: (PremiumReconciliationDecision) async throws -> Void

    @State private var selectedBasis: ReconciliationBasis
    @State private var confirmationNote: String
    @State private var isSaving = false
    @State private var errorMessage: String?

    init(
        summary: ReviewSummary,
        onConfirm: @escaping (PremiumReconciliationDecision) async throws -> Void
    ) {
        self.summary = summary
        self.onConfirm = onConfirm
        let existing = summary.premiumReconciliation?.selectedBasis ?? ""
        _selectedBasis = State(initialValue: ReconciliationBasis(rawValue: existing) ?? .reported)
        _confirmationNote = State(initialValue: summary.premiumReconciliation?.confirmationNote ?? "")
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("原件与月度明细对比") {
                    LabeledContent("原件未来一年应交汇总", value: HJFormat.currency(summary.reportedNextYearPremium))
                    LabeledContent("12 个月明细分项合计", value: HJFormat.currency(summary.calculatedNextYearPremium))
                    if let diff = summary.premiumReconciliation?.difference {
                        LabeledContent("口径差额", value: HJFormat.currency(diff))
                    }
                }

                Section("选择确认口径") {
                    ForEach(ReconciliationBasis.allCases) { basis in
                        Button {
                            selectedBasis = basis
                        } label: {
                            HStack(spacing: 10) {
                                Image(systemName: selectedBasis == basis ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(selectedBasis == basis ? HJColors.accent : HJColors.inkMuted)
                                Text(basis.title)
                                    .font(.subheadline)
                                    .foregroundStyle(HJColors.inkPrimary)
                                Spacer()
                            }
                        }
                    }
                }

                Section {
                    TextField(
                        "例如：已逐份核对交费通知书，全部长期主险均已缴清无未来一年待缴",
                        text: $confirmationNote,
                        axis: .vertical
                    )
                    .lineLimit(3...6)
                } header: {
                    Text("人工核对说明（必填）")
                } footer: {
                    Text("确认后的口径会写入修订记录，并在客户报告中准确呈现。")
                }

                if let errorMessage {
                    Section {
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(HJColors.danger)
                    }
                }
            }
            .navigationTitle("年度保费口径核对")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存确认") {
                        Task { await submit() }
                    }
                    .fontWeight(.semibold)
                    .disabled(confirmationNote.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isSaving)
                }
            }
        }
    }

    private func submit() async {
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }
        let decision = PremiumReconciliationDecision(
            basis: selectedBasis,
            note: confirmationNote.trimmingCharacters(in: .whitespacesAndNewlines)
        )
        do {
            try await onConfirm(decision)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
