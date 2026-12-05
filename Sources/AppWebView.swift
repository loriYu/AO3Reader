import SwiftUI
import WebKit

/// 通用 WebView 包装：镜像在线页 / 本地 HTML 都用它。
struct AppWebView: UIViewRepresentable {
    let url: URL
    var isFile: Bool = false
    var onReady: ((WKWebView) -> Void)?

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = isFile ? WKWebsiteDataStore.nonPersistent() : WKWebsiteDataStore.default()
        cfg.defaultWebpagePreferences.allowsContentJavaScript = true

        let webView = WKWebView(frame: .zero, configuration: cfg)
        webView.allowsBackForwardNavigationGestures = true

        if isFile {
            webView.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        } else {
            webView.load(URLRequest(url: url))
        }

        onReady?(webView)
        return webView
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}
}
