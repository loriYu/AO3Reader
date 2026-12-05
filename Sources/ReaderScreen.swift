import SwiftUI
import WebKit

struct ReaderScreen: View {
    let url: URL
    let title: String
    let onClose: () -> Void

    @EnvironmentObject private var downloadStore: DownloadStore
    @State private var webView: WKWebView?
    @State private var saving = false
    @State private var showSavedAlert = false

    var body: some View {
        NavigationStack {
            AppWebView(url: url) { webView in
                self.webView = webView
            }
            .navigationTitle(title)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("完成") {
                        onClose()
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    HStack(spacing: 16) {
                        Button {
                            webView?.reload()
                        } label: {
                            Image(systemName: "arrow.clockwise")
                        }
                        Button {
                            saveToLibrary()
                        } label: {
                            Image(systemName: "square.and.arrow.down")
                        }
                        .disabled(saving)
                    }
                }
            }
        }
        .alert("已存到书架", isPresented: $showSavedAlert) {
            Button("好", role: .cancel) {}
        }
    }

    private func saveToLibrary() {
        guard let webView else { return }
        saving = true
        webView.evaluateJavaScript("document.documentElement.outerHTML") { result, _ in
            saving = false
            guard let html = result as? String, !html.isEmpty else { return }
            let meta = DownloadStore.parseMeta(html: html, sourceURL: url.absoluteString)
            downloadStore.add(html: html, meta: meta)
            showSavedAlert = true
        }
    }
}
