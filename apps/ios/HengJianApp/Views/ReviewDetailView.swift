import HengJianCore
import SwiftUI

struct ReviewDetailView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    let reviewId: String

    @State private var review: ReviewDetail?
    @State private var diffSummary: ReviewDiffSummary?
    @State private var groupSummary: GroupInsuranceSummary?
    @State private var isLoading = false
    @State private var isConfirming = false
    @State private var errorMessage: String?
    @State private var statusBanner: String?

    @State private var showExportSheet = false
    @State private var showReconcileSheet = false
    @State private var showAddDeadlineSheet = false
    @State private var editingPolicyIndex: Int?
    @State private var pdfSheetPage: Int?
    @State private var showSplitPDF = true
    @State private var splitPDFPage = 1

    private var hasLocalPDF: Bool {
        session.localPDFURLs[reviewId] != nil
    }

    private var isSideBySideActive: Bool {
        horizontalSizeClass == .regular && hasLocalPDF && showSplitPDF
    }

    var body: some View {
        Group {
            if isSideBySideActive, let pdfURL = session.localPDFURLs[reviewId] {
                // True iPadOS Side-by-Side Workspace: Live PDFKit on left, interactive review form on right
                HStack(spacing: 0) {
                    VStack(spacing: 0) {
                        HStack {
                            Label("原始保单 · 第 \(splitPDFPage) 页", systemImage: "doc.richtext")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(HJColors.inkSecondary)
                            Spacer()
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(HJColors.surface)
                        Divider()
                        EmbeddedPDFKitView(url: pdfURL, targetPage: splitPDFPage)
                    }
                    .frame(maxWidth: .infinity)

                    Divider()

                    reviewScrollContent
                        .frame(maxWidth: .infinity)
                }
            } else {
                reviewScrollContent
            }
        }
        .background(HJColors.canvas)
        .navigationTitle(review?.customerName ?? "检视详情")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                if hasLocalPDF {
                    if horizontalSizeClass == .regular {
                        Button {
                            withAnimation { showSplitPDF.toggle() }
                        } label: {
                            Label(
                                showSplitPDF ? "收起原件" : "分屏原件",
                                systemImage: showSplitPDF ? "rectangle.righthalf.inset.filled" : "rectangle.split.2x1"
                            )
                        }
                    } else {
                        Button {
                            pdfSheetPage = 1
                        } label: {
                            Label("原件", systemImage: "doc.richtext")
                        }
                    }
                }
            }
        }
        .sheet(isPresented: $showExportSheet) {
            if let review {
                ExportShareView(review: review)
            }
        }
        .sheet(isPresented: $showAddDeadlineSheet) {
            if let review, let customerId = review.customerId {
                AddDeadlineSheet(
                    customerId: customerId,
                    customerName: review.customerName ?? "当前客户",
                    reviewId: review.id,
                    policies: review.policies
                ) { created in
                    statusBanner = "已新增关键时点「\(created.title)」至「时点」标签页"
                }
            }
        }
        .sheet(isPresented: $showReconcileSheet) {
            if let review {
                PremiumReconciliationSheet(summary: review.summary) { decision in
                    let updated = try await session.api.patchReviewDraft(
                        id: review.id,
                        schemaVersion: review.schemaVersion ?? 2,
                        revision: review.revision,
                        premiumReconciliation: decision
                    )
                    self.review = updated
                    statusBanner = "年度保费口径核对已保存"
                }
            }
        }
        .sheet(item: Binding(
            get: { editingPolicyIndex.map { PolicyEditTarget(index: $0) } },
            set: { editingPolicyIndex = $0?.index }
        )) { target in
            if let review, review.policies.indices.contains(target.index) {
                PolicyEditorSheet(policy: review.policies[target.index]) { editedPolicy in
                    var updatedPolicies = review.policies
                    updatedPolicies[target.index] = editedPolicy
                    let updated = try await session.api.patchReviewDraft(
                        id: review.id,
                        schemaVersion: review.schemaVersion ?? 2,
                        revision: review.revision,
                        policies: updatedPolicies
                    )
                    self.review = updated
                    statusBanner = "已保存保单「\(editedPolicy.productName ?? editedPolicy.policyNumber)」的核对修改"
                }
            }
        }
        .sheet(item: Binding(
            get: { pdfSheetPage.map { PDFPageTarget(page: $0) } },
            set: { pdfSheetPage = $0?.page }
        )) { target in
            if let url = session.localPDFURLs[reviewId] {
                SourcePDFViewerView(fileURL: url, initialPage: target.page)
            }
        }
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
    }

    private var reviewScrollContent: some View {
        ScrollView {
            if isLoading && review == nil {
                ProgressView("正在加载检视详情…")
                    .padding(.top, 60)
            } else if let review {
                VStack(alignment: .leading, spacing: 18) {
                    if let statusBanner {
                        Label(statusBanner, systemImage: "checkmark.circle.fill")
                            .font(.footnote.weight(.medium))
                            .foregroundStyle(HJColors.positive)
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(HJColors.positive.opacity(0.1), in: RoundedRectangle(cornerRadius: 12))
                    }

                    if let errorMessage {
                        Label(errorMessage, systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote)
                            .foregroundStyle(HJColors.danger)
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(HJColors.danger.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                    }

                    headerCard(review)
                    kpiGrid(review.summary)
                    reconciliationCard(review)

                    if let diff = diffSummary, diff.hasPrevious {
                        HStack(spacing: 12) {
                            Image(systemName: "arrow.left.arrow.right.circle.fill")
                                .font(.title3)
                                .foregroundStyle(HJColors.accent)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("较上次检视变动")
                                    .font(.subheadline.weight(.semibold))
                                Text("新增 \(diff.addedCount ?? 0) 份 · 未见 \(diff.missingCount ?? 0) 份 · 字段变动 \(diff.changedCount ?? 0) 处")
                                    .font(.caption)
                                    .foregroundStyle(HJColors.inkSecondary)
                            }
                            Spacer()
                        }
                        .padding(14)
                        .background(HJColors.accentSoft, in: RoundedRectangle(cornerRadius: 14))
                    }

                    if let group = groupSummary, group.hasGroupPolicies == true {
                        groupInsuranceCard(group)
                    }

                    // Primary Actions
                    HStack(spacing: 12) {
                        if review.status != "confirmed" {
                            Button {
                                Task { await confirm(review) }
                            } label: {
                                HStack {
                                    if isConfirming { ProgressView().tint(.white) }
                                    Label("确认核对结果", systemImage: "checkmark.seal.fill")
                                        .font(.subheadline.weight(.semibold))
                                }
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 12)
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(isConfirming)
                        }

                        Button {
                            showExportSheet = true
                        } label: {
                            Label("导出与微信分享", systemImage: "square.and.arrow.up")
                                .font(.subheadline.weight(.semibold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 12)
                        }
                        .buttonStyle(.bordered)
                    }

                    // Issues Section
                    if !review.issues.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("重点核对提示（\(review.issues.count)）")
                                .font(.headline)
                                .foregroundStyle(HJColors.inkPrimary)
                            ForEach(Array(review.issues.enumerated()), id: \.offset) { index, issue in
                                HStack(alignment: .top, spacing: 10) {
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(issue.title ?? issue.code ?? "需核对事项")
                                            .font(.subheadline.weight(.semibold))
                                            .foregroundStyle(issue.resolved == true ? HJColors.positive : HJColors.warning)
                                        if let msg = issue.message {
                                            Text(msg)
                                                .font(.footnote)
                                                .foregroundStyle(HJColors.inkSecondary)
                                        }
                                    }
                                    Spacer()
                                    if issue.resolved != true {
                                        Button("已核对") {
                                            Task { await resolveIssue(reviewId: review.id, index: index) }
                                        }
                                        .font(.caption.weight(.semibold))
                                        .buttonStyle(.bordered)
                                    } else {
                                        Image(systemName: "checkmark.circle.fill")
                                            .foregroundStyle(HJColors.positive)
                                    }
                                }
                                .padding(12)
                                .background(
                                    (issue.resolved == true ? HJColors.positive : HJColors.warning).opacity(0.08),
                                    in: RoundedRectangle(cornerRadius: 12)
                                )
                            }
                        }
                    }

                    // Policies Section (tap any card to edit)
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 10) {
                            Text("保单明细（\(review.policies.count) 份）")
                                .font(.headline)
                                .foregroundStyle(HJColors.inkPrimary)
                            Spacer()
                            Button {
                                showAddDeadlineSheet = true
                            } label: {
                                Label("新增时点", systemImage: "plus.circle")
                                    .font(.caption.weight(.semibold))
                            }
                            Button {
                                Task { await syncDeadlines(review.id) }
                            } label: {
                                Label("提取时点", systemImage: "calendar.badge.plus")
                                    .font(.caption.weight(.semibold))
                            }
                        }

                        ForEach(Array(review.policies.enumerated()), id: \.offset) { index, policy in
                            policyCard(policy, index: index)
                        }
                    }

                    // Monthly Schedule Section
                    if !review.schedules.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("未来 12 个月应交保费日历")
                                .font(.headline)
                                .foregroundStyle(HJColors.inkPrimary)
                            VStack(spacing: 0) {
                                ForEach(review.schedules) { row in
                                    HStack {
                                        Text(row.month)
                                            .font(.subheadline)
                                            .foregroundStyle(HJColors.inkPrimary)
                                        Spacer()
                                        Text(HJFormat.currency(row.amount))
                                            .font(.subheadline.monospacedDigit().weight(.medium))
                                            .foregroundStyle((row.amount ?? 0) > 0 ? HJColors.inkPrimary : HJColors.inkMuted)
                                    }
                                    .padding(.horizontal, 14)
                                    .padding(.vertical, 10)
                                    Divider()
                                }
                            }
                            .background(HJColors.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                        }
                    }

                    Text("提示：以上金额、日期与状态均来源于保单原件确定性整理与人工核对，不构成收益承诺或投保建议，具体保障责任以正式保险合同原文为准。")
                        .font(.caption)
                        .foregroundStyle(HJColors.inkMuted)
                        .padding(.top, 4)
                }
                .padding(HJLayout.pagePadding)
            }
        }
    }

    @ViewBuilder
    private func headerCard(_ review: ReviewDetail) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(review.customerName ?? review.summary.customerName ?? "待确认客户")
                    .font(.title3.bold())
                    .foregroundStyle(HJColors.inkPrimary)
                Text("修订版本 v\(review.revision) · 报告日 \(HJFormat.shortDate(review.summary.reportDate ?? review.updatedAt))")
                    .font(.caption)
                    .foregroundStyle(HJColors.inkSecondary)
            }
            Spacer()
            Text(HJFormat.reviewStatusLabel(review.status))
                .font(.caption.weight(.semibold))
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(
                    review.status == "confirmed" ? HJColors.positive.opacity(0.14) : HJColors.warning.opacity(0.14),
                    in: Capsule()
                )
                .foregroundStyle(review.status == "confirmed" ? HJColors.positive : HJColors.warning)
        }
        .padding(16)
        .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))
    }

    @ViewBuilder
    private func kpiGrid(_ summary: ReviewSummary) -> some View {
        let columns = [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)]
        LazyVGrid(columns: columns, spacing: 10) {
            kpiCard(title: "有效保单数", value: "\(summary.policyCount ?? 0) 份", tint: HJColors.accent)
            kpiCard(title: "累计已交保费", value: HJFormat.compactCurrency(summary.totalPaid), tint: HJColors.inkPrimary)
            kpiCard(title: "未来一年应交", value: HJFormat.compactCurrency(summary.nextYearPremium), tint: HJColors.warning)
            kpiCard(title: "主险现金价值", value: HJFormat.compactCurrency(summary.cashValue), tint: HJColors.positive)
        }
    }

    private func kpiCard(title: String, value: String, tint: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.caption)
                .foregroundStyle(HJColors.inkSecondary)
            Text(value)
                .font(.title3.bold().monospacedDigit())
                .foregroundStyle(tint)
                .minimumScaleFactor(0.8)
                .lineLimit(1)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(HJColors.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func reconciliationCard(_ review: ReviewDetail) -> some View {
        let needsConfirm = review.summary.premiumReconciliation?.requiresConfirmation == true
        return HStack(spacing: 12) {
            Image(systemName: needsConfirm ? "exclamationmark.circle.fill" : "checkmark.shield.fill")
                .font(.title3)
                .foregroundStyle(needsConfirm ? HJColors.warning : HJColors.positive)
            VStack(alignment: .leading, spacing: 2) {
                Text(needsConfirm ? "需人工确认年度保费口径" : "年度应交保费口径")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(HJColors.inkPrimary)
                Text(
                    review.summary.premiumReconciliation?.confirmationNote
                        ?? "点击核对原件汇总、12 个月明细或确认已缴清无未来待缴"
                )
                .font(.caption)
                .foregroundStyle(HJColors.inkSecondary)
                .lineLimit(2)
            }
            Spacer()
            Button("核对") {
                showReconcileSheet = true
            }
            .font(.caption.weight(.semibold))
            .buttonStyle(.bordered)
        }
        .padding(14)
        .background(HJColors.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func groupInsuranceCard(_ group: GroupInsuranceSummary) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("团体险衔接提醒（\(group.count ?? 0) 份）", systemImage: "person.3.fill")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(HJColors.accent)
            if let checklist = group.checklist {
                ForEach(checklist.prefix(4), id: \.self) { item in
                    Text("• \(item)")
                        .font(.caption)
                        .foregroundStyle(HJColors.inkSecondary)
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(HJColors.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func policyCard(_ policy: PolicyRecord, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(policy.productName ?? "未命名险种")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(HJColors.inkPrimary)
                    Text("\(policy.insurer ?? "保险公司待核对") · \(policy.policyNumber)")
                        .font(.caption)
                        .foregroundStyle(HJColors.inkSecondary)
                }
                Spacer()
                if let category = policy.category, !category.isEmpty {
                    Text(category)
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(HJColors.categoryTint(for: category).opacity(0.14), in: Capsule())
                        .foregroundStyle(HJColors.categoryTint(for: category))
                }
            }

            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("被保人").font(.caption2).foregroundStyle(HJColors.inkMuted)
                    Text(policy.insured ?? "—").font(.caption.weight(.medium))
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("已交保费").font(.caption2).foregroundStyle(HJColors.inkMuted)
                    Text(HJFormat.currency(policy.totalPaid)).font(.caption.monospacedDigit().weight(.medium))
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("现金价值").font(.caption2).foregroundStyle(HJColors.inkMuted)
                    Text(HJFormat.currency(policy.cashValue)).font(.caption.monospacedDigit().weight(.medium))
                }
                Spacer()
                if let firstPage = policy.sourcePages?.first, hasLocalPDF {
                    Button {
                        if isSideBySideActive {
                            splitPDFPage = firstPage
                        } else {
                            pdfSheetPage = firstPage
                        }
                    } label: {
                        Label("第 \(firstPage) 页", systemImage: "doc.viewfinder")
                            .font(.caption.weight(.semibold))
                            .lineLimit(1)
                            .fixedSize()
                    }
                    .buttonStyle(.bordered)
                    .fixedSize()
                }
                Button {
                    editingPolicyIndex = index
                } label: {
                    Image(systemName: "pencil")
                        .font(.caption.weight(.semibold))
                }
                .buttonStyle(.bordered)
                .accessibilityLabel("编辑保单")
            }
        }
        .padding(14)
        .background(HJColors.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            async let detailTask = session.api.getReview(id: reviewId)
            async let diffTask = try? session.api.getReviewDiff(id: reviewId)
            async let groupTask = try? session.api.getGroupSummary(reviewId: reviewId)
            review = try await detailTask
            diffSummary = await diffTask
            groupSummary = await groupTask
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func confirm(_ current: ReviewDetail) async {
        isConfirming = true
        errorMessage = nil
        defer { isConfirming = false }
        do {
            review = try await session.api.confirmReview(id: current.id, revision: current.revision)
            statusBanner = "已确认核对结果，现在可以导出客户报告"
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func resolveIssue(reviewId: String, index: Int) async {
        errorMessage = nil
        do {
            review = try await session.api.resolveIssue(reviewId: reviewId, issueIndex: index)
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func syncDeadlines(_ id: String) async {
        errorMessage = nil
        do {
            let synced = try await session.api.syncDeadlines(reviewId: id)
            statusBanner = "已同步 \(synced.count) 条关键时点提醒至「时点」标签页"
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

private struct PDFPageTarget: Identifiable {
    let page: Int
    var id: Int { page }
}

private struct PolicyEditTarget: Identifiable {
    let index: Int
    var id: Int { index }
}
