import HengJianCore
import SwiftUI

struct CustomersListView: View {
    @Environment(AppSession.self) private var session
    @Binding var initialReviewId: String?

    @State private var reviews: [ReviewListItem] = []
    @State private var searchText = ""
    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var navigationPath: [String] = []
    @State private var pendingDeleteItem: ReviewListItem?
    @State private var deleteErrorMessage: String?

    var filteredReviews: [ReviewListItem] {
        let trimmed = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return reviews }
        return reviews.filter { item in
            (item.customerName ?? "").localizedCaseInsensitiveContains(trimmed)
                || item.status.localizedCaseInsensitiveContains(trimmed)
        }
    }

    var body: some View {
        NavigationStack(path: $navigationPath) {
            Group {
                if isLoading && reviews.isEmpty {
                    ProgressView("正在加载检视档案…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let errorMessage, reviews.isEmpty {
                    ContentUnavailableView {
                        Label("加载失败", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(errorMessage)
                    } actions: {
                        Button("重试") { Task { await load() } }
                            .buttonStyle(.borderedProminent)
                    }
                } else if filteredReviews.isEmpty {
                    ContentUnavailableView(
                        "暂无保单检视记录",
                        systemImage: "doc.text.magnifyingglass",
                        description: Text("点击底部「新建」导入客户加密保单 PDF，即可开始确定性解析与核对。")
                    )
                } else {
                    List(filteredReviews) { item in
                        NavigationLink(value: item.id) {
                            ReviewRowCard(item: item)
                        }
                        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                            Button(role: .destructive) {
                                pendingDeleteItem = item
                            } label: {
                                Label("删除", systemImage: "trash")
                            }
                        }
                    }
                    .listStyle(.insetGrouped)
                    .refreshable {
                        await load()
                    }
                }
            }
            .background(HJColors.canvas)
            .navigationTitle("保单检视")
            .searchable(text: $searchText, prompt: "搜索客户姓名")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await load() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                    .accessibilityLabel("刷新列表")
                }
            }
            .navigationDestination(for: String.self) { reviewId in
                ReviewDetailView(reviewId: reviewId)
            }
            .confirmationDialog(
                "确认删除这条检视记录？",
                isPresented: Binding(
                    get: { pendingDeleteItem != nil },
                    set: { if !$0 { pendingDeleteItem = nil } }
                ),
                titleVisibility: .visible
            ) {
                Button("删除记录", role: .destructive) {
                    if let target = pendingDeleteItem {
                        pendingDeleteItem = nil
                        Task { await deleteReview(target) }
                    }
                }
                Button("取消", role: .cancel) {
                    pendingDeleteItem = nil
                }
            } message: {
                Text("删除「\(pendingDeleteItem?.customerName ?? "该客户")」的检视记录后不可恢复，如需查看请重新上传 PDF。")
            }
            .alert(
                "删除失败",
                isPresented: Binding(
                    get: { deleteErrorMessage != nil },
                    set: { if !$0 { deleteErrorMessage = nil } }
                )
            ) {
                Button("知道了", role: .cancel) { deleteErrorMessage = nil }
            } message: {
                Text(deleteErrorMessage ?? "")
            }
            .task {
                if let id = initialReviewId {
                    navigationPath = [id]
                    initialReviewId = nil
                }
                await load()
            }
            .onChange(of: initialReviewId) { _, newValue in
                if let id = newValue {
                    navigationPath = [id]
                    initialReviewId = nil
                }
            }
        }
    }

    private func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            reviews = try await session.api.listReviews()
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func deleteReview(_ item: ReviewListItem) async {
        do {
            try await session.api.deleteReview(id: item.id)
            reviews.removeAll { $0.id == item.id }
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            deleteErrorMessage = error.localizedDescription
        }
    }
}

private struct ReviewRowCard: View {
    let item: ReviewListItem

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(item.customerName ?? "待确认客户")
                    .font(.headline)
                    .foregroundStyle(HJColors.inkPrimary)
                Spacer()
                Text(HJFormat.reviewStatusLabel(item.status))
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        item.status == "confirmed" ? HJColors.positive.opacity(0.14) : HJColors.warning.opacity(0.14),
                        in: Capsule()
                    )
                    .foregroundStyle(item.status == "confirmed" ? HJColors.positive : HJColors.warning)
            }
            HStack(spacing: 12) {
                if let count = item.policyCount {
                    Label("\(count) 份保单", systemImage: "doc.on.doc")
                }
                if let date = item.reportDate ?? item.updatedAt {
                    Label(HJFormat.shortDate(date), systemImage: "calendar")
                }
            }
            .font(.caption)
            .foregroundStyle(HJColors.inkSecondary)
        }
        .padding(.vertical, 4)
    }
}
