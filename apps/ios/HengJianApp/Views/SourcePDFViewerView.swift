import PDFKit
import SwiftUI

struct SourcePDFViewerView: View {
    @Environment(\.dismiss) private var dismiss
    let fileURL: URL
    let initialPage: Int

    var body: some View {
        NavigationStack {
            EmbeddedPDFKitView(url: fileURL, targetPage: initialPage)
                .ignoresSafeArea(edges: .bottom)
                .navigationTitle("原始保单 · 第 \(initialPage) 页")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("完成") { dismiss() }
                    }
                }
        }
    }
}

/// Reusable live-jumping PDFKit view used both in iPhone sheet presentation
/// and in the iPad side-by-side review workspace.
struct EmbeddedPDFKitView: UIViewRepresentable {
    let url: URL
    let targetPage: Int

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.displayDirection = .vertical
        loadIfNeeded(view, coordinator: context.coordinator)
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {
        loadIfNeeded(uiView, coordinator: context.coordinator)
        if context.coordinator.lastPage != targetPage, let document = uiView.document {
            let index = max(0, min(targetPage - 1, document.pageCount - 1))
            if let page = document.page(at: index) {
                uiView.go(to: page)
                context.coordinator.lastPage = targetPage
            }
        }
    }

    private func loadIfNeeded(_ view: PDFView, coordinator: Coordinator) {
        if coordinator.loadedURL != url {
            if let document = PDFDocument(url: url) {
                view.document = document
                coordinator.loadedURL = url
                let index = max(0, min(targetPage - 1, document.pageCount - 1))
                if let page = document.page(at: index) {
                    view.go(to: page)
                    coordinator.lastPage = targetPage
                }
            }
        }
    }

    final class Coordinator {
        var loadedURL: URL?
        var lastPage: Int = 0
    }
}
