import HengJianCore
import SwiftUI

struct ReviewDetailView: View {
    @Environment(AppSession.self) private var session
    let reviewId: String

    @State private var review: ReviewDetail?
    @State private var diffSummary: ReviewDiffSummary?
    @State private var isLoading = false
    @State private var isConfirming = false
    @State private var errorMessage: String?
    @State private var statusBanner: String?
    @State private var showExportSheet = false
    @State private var pdfViewerPage: Int?

    var body: some View {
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

                    // Header Card
                    headerCard(review)

                    // 5 Unified KPIs
                    kpiGrid(review.summary)

                    // Incremental Diff Banner (if previous review exists)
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

                    // Action Bar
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
                            ForEach(review.issues) { issue in
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(issue.title ?? issue.code ?? "需核对事项")
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(HJColors.warning)
                                    if let msg = issue.message {
                                        Text(msg)
                                            .font(.footnote)
                                            .foregroundStyle(HJColors.inkSecondary)
                                    }
                                }
                                .padding(12)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(HJColors.warning.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                            }
                        }
                    }

                    // Policies Section
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text("保单明细（\(review.policies.count) 份）")
                                .font(.headline)
                                .foregroundStyle(HJColors.inkPrimary)
                            Spacer()
                            Button {
                                Task { await syncDeadlines(review.id) }
                            } label: {
                                Label("提取关键时点", systemImage: "calendar.badge.plus")
                                    .font(.caption.weight(.semibold))
                            }
                        }

                        ForEach(review.policies) { policy in
                            policyCard(policy)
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

                    // Compliance Disclaimer
                    Text("提示：以上金额、日期与状态均来源于保单原件确定性整理与人工核对，不构成收益承诺或投保建议，具体保障责任以正式保险合同原文为准。")
                        .font(.caption)
                        .foregroundStyle(HJColors.inkMuted)
                        .padding(.top, 4)
                }
                .padding(HJLayout.pagePadding)
            }
        }
        .background(HJColors.canvas)
        .navigationTitle(review?.customerName ?? "检视详情")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                if session.localPDFURLs[reviewId] != nil {
                    Button {
                        pdfViewerPage = 1
                    } label: {
                        Label("原件", systemImage: "doc.richtext")
                    }
                }
            }
        }
        .sheet(isPresented: $showExportSheet) {
            if let review {
                ExportShareView(review: review)
            }
        }
        .sheet(item: Binding(
            get: { pdfViewerPage.map { PDFPageTarget(page: $0) } },
            set: { pdfViewerPage = $0?.page }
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

    private func policyCard(_ policy: PolicyRecord) -> some View {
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

            HStack(spacing: 16) {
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
                if let firstPage = policy.sourcePages?.first, session.localPDFURLs[reviewId] != nil {
                    Button {
                        pdfViewerPage = firstPage
                    } label: {
                        Label("第 \(firstPage) 页", systemImage: "doc.viewfinder")
                            .font(.caption.weight(.semibold))
                    }
                    .buttonStyle(.bordered)
                }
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
            review = try await detailTask
            diffSummary = await diffTask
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
