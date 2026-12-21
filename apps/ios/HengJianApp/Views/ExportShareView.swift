import HengJianCore
import SwiftUI

struct ExportShareView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss

    let review: ReviewDetail

    @State private var selectedFormat: ExportFormat = .summaryPNG
    @State private var exportPassword = ""
    @State private var isExporting = false
    @State private var exportedFileURL: URL?
    @State private var errorMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("选择报告格式") {
                    ForEach(ExportFormat.allCases) { format in
                        Button {
                            selectedFormat = format
                            exportedFileURL = nil
                        } label: {
                            HStack(alignment: .top, spacing: 12) {
                                Image(systemName: selectedFormat == format ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(selectedFormat == format ? HJColors.accent : HJColors.inkMuted)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(format.title)
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(HJColors.inkPrimary)
                                    Text(format.subtitle)
                                        .font(.caption)
                                        .foregroundStyle(HJColors.inkSecondary)
                                }
                            }
                        }
                    }
                }

                if selectedFormat.supportsPassword {
                    Section {
                        SecureField(
                            selectedFormat.requiresPassword ? "必填：设置 8 位以上打开密码" : "选填：设置 8 位以上加密密码",
                            text: $exportPassword
                        )
                        .textContentType(.newPassword)
                    } header: {
                        Text("文件打开密码")
                    } footer: {
                        Text("密码仅用于本次加密生成，服务器和本机都不会保存。")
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
                        Task { await generate() }
                    } label: {
                        HStack {
                            Spacer()
                            if isExporting {
                                ProgressView()
                            } else {
                                Label("生成报告文件", systemImage: "arrow.down.doc.fill")
                                    .font(.headline)
                            }
                            Spacer()
                        }
                    }
                    .disabled(isExporting || !passwordValid)

                    if let fileURL = exportedFileURL {
                        ShareLink(item: fileURL) {
                            HStack {
                                Spacer()
                                Label("转发给微信 / 存相册 / 系统分享", systemImage: "square.and.arrow.up")
                                    .font(.headline)
                                Spacer()
                            }
                        }
                    }
                }
            }
            .navigationTitle("导出客户报告")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                }
            }
        }
    }

    private var passwordValid: Bool {
        if selectedFormat.requiresPassword {
            return exportPassword.count >= 8
        }
        if !exportPassword.isEmpty {
            return exportPassword.count >= 8
        }
        return true
    }

    private func generate() async {
        errorMessage = nil
        isExporting = true
        defer { isExporting = false }
        do {
            let data = try await session.api.exportReview(
                reviewId: review.id,
                format: selectedFormat,
                password: selectedFormat.supportsPassword ? exportPassword : nil
            )
            let rawName = review.customerName ?? ""
            let cleanedChars = rawName.unicodeScalars.filter {
                !CharacterSet(charactersIn: "\\/:*?\"<>| \t\n\r").contains($0)
            }
            let safeName = String(String.UnicodeScalarView(cleanedChars))
                .trimmingCharacters(in: CharacterSet(charactersIn: "_-"))
            let displayName = safeName.isEmpty ? "客户" : safeName
            let formatLabel: String = switch selectedFormat {
            case .pdf: "保单检视报告"
            case .summaryPNG: "保单检视摘要"
            case .longPNG: "保单检视长图"
            case .html: "保单检视离线版"
            }
            let reportDate = (review.summary.reportDate ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let dateSuffix = reportDate.count == 10 ? "-\(reportDate)" : ""
            let filename = "衡见\(formatLabel)-\(displayName)\(dateSuffix).\(selectedFormat.fileExtension)"
            let url = FileManager.default.temporaryDirectory.appendingPathComponent(filename)
            try data.write(to: url, options: [.atomic, .completeFileProtection])
            exportedFileURL = url
            exportPassword = ""
        } catch HJAPIError.unauthorized {
            await session.handleUnauthorized()
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
