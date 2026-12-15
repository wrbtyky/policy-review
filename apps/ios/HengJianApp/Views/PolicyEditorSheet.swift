import HengJianCore
import SwiftUI

struct PolicyEditorSheet: View {
    @Environment(\.dismiss) private var dismiss

    let initialPolicy: PolicyRecord
    let onSave: (PolicyRecord) async throws -> Void

    @State private var productName: String
    @State private var insurer: String
    @State private var category: String
    @State private var applicant: String
    @State private var insured: String
    @State private var effectiveDate: String
    @State private var expiryDate: String
    @State private var paymentFrequency: String
    @State private var paymentPeriod: String
    @State private var beneficiaryType: String
    @State private var totalPaidText: String
    @State private var cashValueText: String
    @State private var accountValueText: String
    @State private var coverageDetails: String
    @State private var isSaving = false
    @State private var errorMessage: String?

    private let categoryOptions = ["重疾险", "医疗险", "意外险", "寿险", "年金/储蓄险", "团体险", "其他"]

    init(policy: PolicyRecord, onSave: @escaping (PolicyRecord) async throws -> Void) {
        self.initialPolicy = policy
        self.onSave = onSave
        _productName = State(initialValue: policy.productName ?? "")
        _insurer = State(initialValue: policy.insurer ?? "")
        _category = State(initialValue: policy.category ?? "其他")
        _applicant = State(initialValue: policy.applicant ?? "")
        _insured = State(initialValue: policy.insured ?? "")
        _effectiveDate = State(initialValue: policy.effectiveDate ?? "")
        _expiryDate = State(initialValue: policy.expiryDate ?? "")
        _paymentFrequency = State(initialValue: policy.paymentFrequency ?? "")
        _paymentPeriod = State(initialValue: policy.paymentPeriod ?? "")
        _beneficiaryType = State(initialValue: policy.beneficiaryType ?? "")
        _totalPaidText = State(initialValue: policy.totalPaid.map { Self.plainNumber($0) } ?? "")
        _cashValueText = State(initialValue: policy.cashValue.map { Self.plainNumber($0) } ?? "")
        _accountValueText = State(initialValue: policy.accountValue.map { Self.plainNumber($0) } ?? "")
        _coverageDetails = State(initialValue: policy.coverageDetails ?? "")
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("基础合同信息") {
                    LabeledContent("保单号", value: initialPolicy.policyNumber)
                    TextField("产品名称", text: $productName)
                    TextField("保险公司", text: $insurer)
                    Picker("险种分类", selection: $category) {
                        ForEach(categoryOptions, id: \.self) { option in
                            Text(option).tag(option)
                        }
                    }
                }

                Section("投保人与被保人") {
                    TextField("投保人", text: $applicant)
                    TextField("被保人", text: $insured)
                    Picker("身故受益人", selection: $beneficiaryType) {
                        Text("未标注").tag("")
                        Text("法定").tag("法定")
                        Text("指定").tag("指定")
                    }
                }

                Section("期间与缴费") {
                    TextField("生效日期（如 2024-01-15）", text: $effectiveDate)
                    TextField("满期/止期（如 终身 或 2034-01-14）", text: $expiryDate)
                    TextField("交费频率（如 年交 / 趸交）", text: $paymentFrequency)
                    TextField("交费期间（如 20年 / 缴清）", text: $paymentPeriod)
                }

                Section {
                    numericRow("累计已交保费（元）", text: $totalPaidText)
                    numericRow("主险现金价值（元）", text: $cashValueText)
                    numericRow("账户价值（元）", text: $accountValueText)
                } header: {
                    Text("确定性金额核对")
                } footer: {
                    Text("留空表示原件未披露或待核对，切勿将“未披露”误填为 0。")
                }

                Section("核心保障摘录") {
                    TextField("保障责任与保额摘要", text: $coverageDetails, axis: .vertical)
                        .lineLimit(3...6)
                }

                if let errorMessage {
                    Section {
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(HJColors.danger)
                    }
                }
            }
            .navigationTitle("核对并编辑保单")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") {
                        Task { await submit() }
                    }
                    .fontWeight(.semibold)
                    .disabled(isSaving)
                }
            }
        }
    }

    private func numericRow(_ title: String, text: Binding<String>) -> some View {
        HStack {
            Text(title)
                .font(.subheadline)
            Spacer()
            TextField("未披露请留空", text: text)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 150)
        }
    }

    private func submit() async {
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }

        var updated = initialPolicy
        updated.productName = productName.nilIfBlank
        updated.insurer = insurer.nilIfBlank
        updated.category = category
        updated.applicant = applicant.nilIfBlank
        updated.insured = insured.nilIfBlank
        updated.effectiveDate = effectiveDate.nilIfBlank
        updated.expiryDate = expiryDate.nilIfBlank
        updated.paymentFrequency = paymentFrequency.nilIfBlank
        updated.paymentPeriod = paymentPeriod.nilIfBlank
        updated.beneficiaryType = beneficiaryType.nilIfBlank
        updated.totalPaid = parseOptionalNumber(totalPaidText)
        updated.cashValue = parseOptionalNumber(cashValueText)
        updated.accountValue = parseOptionalNumber(accountValueText)
        updated.coverageDetails = coverageDetails.nilIfBlank
        updated.reviewState = "edited"

        do {
            try await onSave(updated)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func parseOptionalNumber(_ raw: String) -> Double? {
        let cleaned = raw.replacingOccurrences(of: ",", with: "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty else { return nil }
        return Double(cleaned)
    }

    private static func plainNumber(_ value: Double) -> String {
        value.truncatingRemainder(dividingBy: 1) == 0 ? String(Int(value)) : String(format: "%.2f", value)
    }
}

private extension String {
    var nilIfBlank: String? {
        let trimmed = trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }
}
