import HengJianCore
import SwiftUI

struct DeadlinesListView: View {
    @Environment(AppSession.self) private var session

    @State private var deadlines: [PolicyDeadline] = []
    @State private var customers: [(id: String, name: String)] = []
    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var noticeMessage: String?
    @State private var completingDeadline: PolicyDeadline?
    @State private var evidenceText = ""
    @State private var showAddSheet = false

    var body: some View {
        Group {
            if isLoading && deadlines.isEmpty {
                ProgressView("正在加载关键时点…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if deadlines.isEmpty {
                ContentUnavailableView {
                    Label("暂无待跟进的关键时点", systemImage: "calendar.badge.checkmark")
                } description: {
                    Text("在检视详情页点击「提取时点」自动识别，或点右上角「+」手动添加关键提醒。")
                } actions: {
                    if !customers.isEmpty {
                        Button("手动新增时点") {
                            showAddSheet = true
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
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
                            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                                Button(role: .destructive) {
                                    Task { await deleteItem(item) }
                                } label: {
                                    Label("删除", systemImage: "trash")
                                }
                            }
                    }
                }
                .listStyle(.insetGrouped)
                .refreshable { await load() }
            }
        }
        .background(HJColors.canvas)
        .navigationTitle("关键时点闭环")
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                if !customers.isEmpty {
                    Button {
                        showAddSheet = true
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("手动新增时点")
                }
                Button {
                    Task { await load() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                }
            }
        }
        .sheet(isPresented: $showAddSheet) {
            if let first = customers.first {
                AddDeadlineSheet(
                    customerId: first.id,
                    customerName: first.name,
                    customerOptions: customers
                ) { created in
                    deadlines.append(created)
                    deadlines.sort { $0.dueDate < $1.dueDate }
                    noticeMessage = "已新增「\(created.title)」"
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

            if let notes = item.notes, !notes.isEmpty {
                Text(notes)
                    .font(.caption)
                    .foregroundStyle(HJColors.inkMuted)
            }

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
                        Image(systemName: "bell.badge")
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
            async let listTask = session.api.listDeadlines()
            async let reviewsTask = try? session.api.listReviews()
            deadlines = try await listTask
            if let reviews = await reviewsTask {
                var seen = Set<String>()
                var list: [(id: String, name: String)] = []
                for rev in reviews {
                    if let cid = rev.customerId, !seen.contains(cid) {
                        seen.insert(cid)
                        list.append((id: cid, name: rev.customerName ?? "未命名客户"))
                    }
                }
                customers = list
            }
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

    private func deleteItem(_ item: PolicyDeadline) async {
        errorMessage = nil
        do {
            try await session.api.deleteDeadline(id: item.id)
            deadlines.removeAll { $0.id == item.id }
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

struct AddDeadlineSheet: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss

    let customerId: String
    let customerName: String
    var reviewId: String? = nil
    var policies: [PolicyRecord] = []
    var customerOptions: [(id: String, name: String)] = []
    let onCreated: (PolicyDeadline) -> Void

    @State private var selectedCustomerId: String = ""
    @State private var selectedPolicyNumber: String = ""
    @State private var deadlineType: String = "renewal"
    @State private var title: String = ""
    @State private var dueDate: Date = Calendar.current.date(byAdding: .day, value: 30, to: Date()) ?? Date()
    @State private var notes: String = ""
    @State private var isSaving = false
    @State private var errorMessage: String?

    private let typeOptions: [(key: String, label: String)] = [
        ("renewal", "续保核对"),
        ("payment_due", "保费应交"),
        ("grace_period", "60天宽限期"),
        ("medical_upgrade", "医疗险升级/转换"),
        ("group_expiry", "团险到期衔接"),
        ("custom", "自定义提醒"),
    ]

    var body: some View {
        NavigationStack {
            Form {
                Section("关联对象") {
                    if customerOptions.count > 1 {
                        Picker("客户", selection: $selectedCustomerId) {
                            ForEach(customerOptions, id: \.id) { opt in
                                Text(opt.name).tag(opt.id)
                            }
                        }
                    } else {
                        LabeledContent("客户", value: customerName)
                    }

                    if !policies.isEmpty {
                        Picker("关联保单（可选）", selection: $selectedPolicyNumber) {
                            Text("不限 / 整份检视").tag("")
                            ForEach(policies, id: \.id) { pol in
                                Text("\(pol.productName ?? "未命名") · \(pol.policyNumber ?? "")")
                                    .tag(pol.policyNumber ?? "")
                            }
                        }
                    }
                }

                Section("提醒内容") {
                    Picker("提醒类型", selection: $deadlineType) {
                        ForEach(typeOptions, id: \.key) { opt in
                            Text(opt.label).tag(opt.key)
                        }
                    }

                    TextField("标题（例如：平安e生保续保核对 / 9月应交提醒）", text: $title)
                    DatePicker("到期日期", selection: $dueDate, displayedComponents: .date)
                    TextField("备注（可选，例如：核对保证续保条款或银行卡余额）", text: $notes, axis: .vertical)
                        .lineLimit(2...4)
                }

                if let errorMessage {
                    Section {
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(HJColors.danger)
                    }
                }
            }
            .navigationTitle("新增关键时点")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        Task { await save() }
                    }
                    .disabled(isSaving || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear {
                selectedCustomerId = customerId
            }
        }
    }

    private func save() async {
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        let dueDateStr = formatter.string(from: dueDate)
        do {
            let created = try await session.api.createDeadline(
                customerId: selectedCustomerId.isEmpty ? customerId : selectedCustomerId,
                reviewId: reviewId,
                policyNumber: selectedPolicyNumber.isEmpty ? nil : selectedPolicyNumber,
                deadlineType: deadlineType,
                title: title,
                dueDate: dueDateStr,
                notes: notes
            )
            onCreated(created)
            dismiss()
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
