import PDFKit
import SwiftUI

struct SourcePDFViewerView: View {
    @Environment(\.dismiss) private var dismiss
    let fileURL: URL
    let initialPage: Int

    var body: some View {
        NavigationStack {
            PDFKitRepresentable(url: fileURL, initialPage: initialPage)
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

private struct PDFKitRepresentable: UIViewRepresentable {
    let url: URL
    let initialPage: Int

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.displayDirection = .vertical
        if let document = PDFDocument(url: url) {
            view.document = document
            let index = max(0, min(initialPage - 1, document.pageCount - 1))
            if let page = document.page(at: index) {
                view.go(to: page)
            }
        }
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {}
}
