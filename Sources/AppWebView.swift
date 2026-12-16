import SwiftUI
import WebKit

/// 通用 WebView 包装：镜像在线页 / 本地 HTML 都用它。
struct AppWebView: UIViewRepresentable {
    let url: URL
    var isFile: Bool = false
    var onReady: ((WKWebView) -> Void)?
    var onDidFinish: ((WKWebView) -> Void)?

    /// 导航回调：记录远端响应的 mimeType 与状态码，用于确证静态 .html 是否被
    /// 以非 text/html（plain text / nosniff）呈现而导致文档不可脚本化（code=4）。
    final class Delegate: NSObject, WKNavigationDelegate {
        /// 缓存最近一次主框架响应的类型/状态/地址，供书签入库时随日志一并读出，
        /// 不必翻加载早期的历史记录。
        static var lastMimeType: String = "?"
        static var lastStatus: Int = 0
        static var lastURL: String = ""

        var onDidFinish: ((WKWebView) -> Void)?

        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            if let http = navigationResponse.response as? HTTPURLResponse {
                Self.lastMimeType = http.mimeType ?? "?"
                Self.lastStatus = http.statusCode
                Self.lastURL = http.url?.absoluteString ?? ""
                ThermalLog.shared.record("webview",
                    "响应 mimeType=\(Self.lastMimeType) status=\(Self.lastStatus) · \(Self.lastURL)")
            }
            decisionHandler(.allow)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            ThermalLog.shared.record("webview",
                "didFinish title=\(webView.title ?? "?") url=\(webView.url?.absoluteString ?? "")")
            onDidFinish?(webView)
        }
    }

    func makeCoordinator() -> Delegate { Delegate() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        // 保留持久存储，避免后台被清理后切回重新解析整页。
        cfg.websiteDataStore = .default()
        cfg.defaultWebpagePreferences.allowsContentJavaScript = true

        let webView = WKWebView(frame: .zero, configuration: cfg)
        webView.navigationDelegate = context.coordinator
        context.coordinator.onDidFinish = onDidFinish
        webView.allowsBackForwardNavigationGestures = true
        webView.scrollView.alwaysBounceHorizontal = false
        webView.scrollView.showsHorizontalScrollIndicator = false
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
