import PDFKit
import SwiftUI
import VisionKit

/// Native Apple VisionKit document scanner that photographs paper policies,
/// auto-deskews them, and produces a clean multi-page PDF for deterministic review.
struct DocumentScannerView: UIViewControllerRepresentable {
    let onScanPDF: (URL, Data) -> Void
    let onCancel: () -> Void

    static var isAvailable: Bool {
        VNDocumentCameraViewController.isSupported
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(onScanPDF: onScanPDF, onCancel: onCancel)
    }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController()
        controller.delegate = context.coordinator
        return controller
    }

    func updateUIViewController(_ uiViewController: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let onScanPDF: (URL, Data) -> Void
        let onCancel: () -> Void

        init(onScanPDF: @escaping (URL, Data) -> Void, onCancel: @escaping () -> Void) {
            self.onScanPDF = onScanPDF
            self.onCancel = onCancel
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            onCancel()
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFailWithError error: Error
        ) {
            onCancel()
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFinishWith scan: VNDocumentCameraScan
        ) {
            let document = PDFDocument()
            for index in 0..<scan.pageCount {
                let image = scan.imageOfPage(at: index)
                if let page = PDFPage(image: image) {
                    document.insert(page, at: document.pageCount)
                }
            }
            guard let data = document.dataRepresentation() else {
                onCancel()
                return
            }
            let filename = "扫描保单-\(Int(Date().timeIntervalSince1970)).pdf"
            let url = FileManager.default.temporaryDirectory.appendingPathComponent(filename)
            do {
                try data.write(to: url, options: [.atomic, .completeFileProtection])
                onScanPDF(url, data)
            } catch {
                onCancel()
            }
        }
    }
}
