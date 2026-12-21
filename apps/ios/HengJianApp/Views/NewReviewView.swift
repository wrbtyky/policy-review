import HengJianCore
import SwiftUI
import UniformTypeIdentifiers

struct NewReviewView: View {
    @Environment(AppSession.self) private var session
    let onReviewReady: (String) -> Void

    struct SelectedPDF: Identifiable {
        let id = UUID()
        let filename: String
        let tempURL: URL
        let data: Data
    }

    @State private var selectedFiles: [SelectedPDF] = []
    @State private var showFileImporter = false
    @State private var showDocumentScanner = false
    @State private var consentAccepted = false
    @State private var activeJob: ReviewJobCreated?
    @State private var passwords: [String: String] = [:]
    @State private var jobStatus: ReviewJobStatus?
    @State private var isBusy = false
    @State private var errorMessage: String?

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                // Step 1: Select PDFs
                VStack(alignment: .leading, spacing: 12) {
                    Label("第一步 · 选择保单 PDF", systemImage: "1.circle.fill")
                        .font(.headline)
                        .foregroundStyle(HJColors.inkPrimary)
                    Text("支持官方加密保单 PDF（可一次选择多份）。PDF 打开密码仅在当次解析内存中使用，不会写入手机或服务器。")
                        .font(.footnote)
                        .foregroundStyle(HJColors.inkSecondary)

                    HStack(spacing: 10) {
                        Button {
                            showFileImporter = true
                        } label: {
                            Label(
                                selectedFiles.isEmpty ? "从「文件」选择 PDF" : "选择 PDF（\(selectedFiles.count)）",
                                systemImage: "folder.badge.plus"
                            )
                            .font(.subheadline.weight(.semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                        }
                        .buttonStyle(.bordered)

                        if DocumentScannerView.isAvailable {
                            Button {
                                showDocumentScanner = true
                            } label: {
                                Label("扫描纸质保单", systemImage: "doc.viewfinder")
                                    .font(.subheadline.weight(.semibold))
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 12)
                            }
                            .buttonStyle(.bordered)
                        }
                    }

                    ForEach(selectedFiles) { file in
                        HStack {
                            Image(systemName: "doc.fill")
                                .foregroundStyle(HJColors.accent)
                            Text(file.filename)
                                .font(.subheadline)
                                .lineLimit(1)
                            Spacer()
                            Text(ByteCountFormatter.string(fromByteCount: Int64(file.data.count), countStyle: .file))
                                .font(.caption)
                                .foregroundStyle(HJColors.inkMuted)
                        }
                        .padding(10)
                        .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 10))
                    }

                    Toggle(isOn: $consentAccepted) {
                        Text("我已获得客户授权，了解原始 PDF 仅用于本次确定性解析并在到期后自动清理，最终结论以人工核对与保险合同原文为准。")
                            .font(.caption)
                            .foregroundStyle(HJColors.inkSecondary)
                    }
                    .tint(HJColors.accent)

                    if activeJob == nil {
                        Button {
                            Task { await upload() }
                        } label: {
                            HStack {
                                if isBusy { ProgressView().tint(.white) }
                                Text("上传并开始检视")
                                    .font(.headline)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 13)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(selectedFiles.isEmpty || !consentAccepted || isBusy)
                    }
                }
                .padding(18)
                .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))

                // Step 2: Unlock encrypted PDFs if needed
                if let job = activeJob {
                    VStack(alignment: .leading, spacing: 12) {
                        Label("第二步 · 输入打开密码（如有加密）", systemImage: "2.circle.fill")
                            .font(.headline)
                            .foregroundStyle(HJColors.inkPrimary)

                        ForEach(job.files) { file in
                            VStack(alignment: .leading, spacing: 6) {
                                Text(file.displayName)
                                    .font(.footnote.weight(.medium))
                                    .foregroundStyle(HJColors.inkSecondary)
                                SecureField(
                                    "如未加密请留空；密码仅用于本次内存解密",
                                    text: Binding(
                                        get: { passwords[file.id] ?? "" },
                                        set: { passwords[file.id] = $0 }
                                    )
                                )
                                .textContentType(.oneTimeCode)
                                .padding(10)
                                .background(HJColors.surfaceSubtle, in: RoundedRectangle(cornerRadius: 10))
                            }
                        }

                        Button {
                            Task { await unlockAndPoll(jobId: job.id) }
                        } label: {
                            HStack {
                                if isBusy { ProgressView().tint(.white) }
                                Text("解密并解析保单")
                                    .font(.headline)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 13)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(isBusy)
                    }
                    .padding(18)
                    .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))
                }

                // Step 3: Parsing Progress
                if let status = jobStatus {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text("解析状态：\(status.message ?? status.status)")
                                .font(.subheadline.weight(.medium))
                            Spacer()
                            if let progress = status.progress {
                                Text("\(progress)%")
                                    .font(.subheadline.monospacedDigit())
                                    .foregroundStyle(HJColors.accent)
                            }
                        }
                        ProgressView(value: Double(status.progress ?? 0), total: 100)
                            .tint(HJColors.accent)
                    }
                    .padding(16)
                    .background(HJColors.surface, in: RoundedRectangle(cornerRadius: HJLayout.cardCornerRadius, style: .continuous))
                }

                if let errorMessage {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundStyle(HJColors.danger)
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(HJColors.danger)
                        Spacer()
                    }
                    .padding(14)
                    .background(HJColors.danger.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .padding(HJLayout.pagePadding)
        }
        .background(HJColors.canvas)
        .navigationTitle("新建保单检视")
        .fileImporter(
            isPresented: $showFileImporter,
            allowedContentTypes: [.pdf],
            allowsMultipleSelection: true
        ) { result in
            handleFileSelection(result)
        }
        .sheet(isPresented: $showDocumentScanner) {
            DocumentScannerView(
                onScanPDF: { url, data in
                    selectedFiles.append(
                        SelectedPDF(filename: url.lastPathComponent, tempURL: url, data: data)
                    )
                    activeJob = nil
                    showDocumentScanner = false
                },
                onCancel: {
                    showDocumentScanner = false
                }
            )
            .ignoresSafeArea()
        }
        .onAppear {
            consumeIncomingPDFs()
        }
        .onChange(of: session.incomingPDFURLs.count) { _, _ in
            consumeIncomingPDFs()
        }
    }

    private func consumeIncomingPDFs() {
        guard !session.incomingPDFURLs.isEmpty else { return }
        let urls = session.incomingPDFURLs
        session.incomingPDFURLs.removeAll()
        for url in urls {
            if let data = try? Data(contentsOf: url) {
                selectedFiles.append(
                    SelectedPDF(filename: url.lastPathComponent, tempURL: url, data: data)
                )
            }
        }
        activeJob = nil
    }

    private func handleFileSelection(_ result: Result<[URL], Error>) {
        errorMessage = nil
        switch result {
        case .failure(let error):
            errorMessage = error.localizedDescription
        case .success(let urls):
            var loaded: [SelectedPDF] = []
            for url in urls {
                let accessed = url.startAccessingSecurityScopedResource()
                defer { if accessed { url.stopAccessingSecurityScopedResource() } }
                do {
                    let data = try Data(contentsOf: url)
                    let tempURL = FileManager.default.temporaryDirectory
                        .appendingPathComponent("hj-\(UUID().uuidString)-\(url.lastPathComponent)")
                    try data.write(to: tempURL, options: [.atomic, .completeFileProtection])
                    loaded.append(SelectedPDF(filename: url.lastPathComponent, tempURL: tempURL, data: data))
                } catch {
                    errorMessage = "读取文件 \(url.lastPathComponent) 失败：\(error.localizedDescription)"
                }
            }
            selectedFiles = loaded
            activeJob = nil
            passwords = [:]
            jobStatus = nil
        }
    }

    private func upload() async {
        errorMessage = nil
        isBusy = true
        defer { isBusy = false }
        do {
            let job = try await session.api.uploadReviewPDFs(
                files: selectedFiles.map { ($0.filename, $0.data) }
            )
            activeJob = job
            if job.status != "awaiting_password" {
                await pollUntilFinished(jobId: job.id)
            }
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func unlockAndPoll(jobId: String) async {
        errorMessage = nil
        isBusy = true
        defer {
            isBusy = false
            passwords.removeAll()
        }
        do {
            let fileIds = activeJob?.files.map(\.id) ?? Array(passwords.keys)
            var payloadPasswords: [String: String] = [:]
            for fileId in fileIds {
                payloadPasswords[fileId] = passwords[fileId] ?? ""
            }
            let initial = try await session.api.unlockReviewJob(jobId: jobId, passwords: payloadPasswords)
            jobStatus = initial
            await pollUntilFinished(jobId: jobId)
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func pollUntilFinished(jobId: String) async {
        for _ in 0..<120 {
            do {
                let status = try await session.api.getReviewJob(jobId: jobId)
                jobStatus = status
                if status.status == "completed", let reviewId = status.reviewId {
                    if let first = selectedFiles.first {
                        session.localPDFURLs[reviewId] = first.tempURL
                    }
                    activeJob = nil
                    selectedFiles = []
                    onReviewReady(reviewId)
                    return
                }
                if status.status == "failed" {
                    errorMessage = status.error ?? status.message ?? "解析失败，请核对密码或 PDF 文件"
                    return
                }
                if status.status == "awaiting_password" {
                    errorMessage = status.message ?? "部分文件密码有误，请重新输入"
                    return
                }
                try await Task.sleep(for: .seconds(1))
            } catch HJAPIError.unauthorized {
                await session.handleUnauthorized()
                return
            } catch {
                errorMessage = error.localizedDescription
                return
            }
        }
        errorMessage = "解析等待超时，请稍后在「检视」列表中刷新查看"
    }
}
