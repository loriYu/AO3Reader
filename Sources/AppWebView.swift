import SwiftUI
import WebKit

/// 通用 WebView 包装：镜像在线页 / 本地 HTML 都用它。
struct AppWebView: UIViewRepresentable {
    let url: URL
    var isFile: Bool = false
    var onReady: ((WKWebView) -> Void)?

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        // 保留持久存储，避免后台被清理后切回重新解析整页。
        cfg.websiteDataStore = .default()
        cfg.defaultWebpagePreferences.allowsContentJavaScript = true

        let webView = WKWebView(frame: .zero, configuration: cfg)
        webView.allowsBackForwardNavigationGestures = true
        webView.scrollView.alwaysBounceHorizontal = false
        webView.scrollView.showsHorizontalScrollIndicator = false
        // 不自动调整安全区内边距，保留我们在阅读页设置的底部内边距，避免末行被切。
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        // 去白底：WebView 与滚动视图都透明，透出外层主题底色，避免底部安全区垫白。
        webView.isOpaque = false
        webView.backgroundColor = .clear
        webView.scrollView.backgroundColor = .clear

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
