import SwiftUI
import WebKit

/// 通用 WebView 包装：镜像在线页 / 本地 HTML 都用它。
struct AppWebView: UIViewRepresentable {
    let url: URL
    var isFile: Bool = false
    var onReady: ((WKWebView) -> Void)?
    var onDidFinish: ((WKWebView) -> Void)?
    /// 导出响应经 WKDownload 落盘完成后回调本地文件 URL，由上层读文件入库。
    var onDownloadedFile: ((URL) -> Void)?

    /// 导航回调：记录远端响应的 mimeType 与状态码，用于确证静态 .html 是否被
    /// 以非 text/html（plain text / nosniff）呈现而导致文档不可脚本化（code=4）。
    final class Delegate: NSObject, WKNavigationDelegate, WKDownloadDelegate {
        /// 缓存最近一次主框架响应的类型/状态/地址，供书签入库时随日志一并读出，
        /// 不必翻加载早期的历史记录。
        static var lastMimeType: String = "?"
        static var lastStatus: Int = 0
        static var lastURL: String = ""

        var onDidFinish: ((WKWebView) -> Void)?
        var onDownloadedFile: ((URL) -> Void)?

        /// 下载目标路径按 download 实例持有；WKDownload 目标属性在当前 SDK 不可直接读。
        private var targetURLs: [WKDownload: URL] = [:]

        /// 判定是否为站点导出文件下载响应（/downloads/ 下的 .html/.txt）。
        private static func isExportDownload(_ url: URL) -> Bool {
            let p = url.path
            guard p.contains("/downloads/") else { return false }
            return p.contains(".html") || p.contains(".txt")
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            if let http = navigationResponse.response as? HTTPURLResponse {
                Self.lastMimeType = http.mimeType ?? "?"
                Self.lastStatus = http.statusCode
                Self.lastURL = http.url?.absoluteString ?? ""
                ThermalLog.shared.record("webview",
                    "响应 mimeType=\(Self.lastMimeType) status=\(Self.lastStatus) · \(Self.lastURL)")
                // 导出文件响应走下载器落盘，复用 WebView 会话的挑战验证态 cookie/指纹，
                // 落盘后由原生读文件入库，不再依赖该文档在 WebView 内可脚本化（code=4）。
                if let respURL = http.url, Self.isExportDownload(respURL) {
                    ThermalLog.shared.record("webview", "导出响应转下载器 · \(Self.lastURL)")
                    decisionHandler(.download)
                    return
                }
            }
            decisionHandler(.allow)
        }

        func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse,
                     didBecome download: WKDownload) {
            download.delegate = self
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            ThermalLog.shared.record("webview",
                "didFinish title=\(webView.title ?? "?") url=\(webView.url?.absoluteString ?? "")")
            onDidFinish?(webView)
        }

        // MARK: - WKDownloadDelegate（导出文件落盘）

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                      suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
            let dir = FileManager.default.temporaryDirectory
                .appendingPathComponent("export-downloads", isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            var name = suggestedFilename
            if name.isEmpty { name = "export.html" }
            var target = dir.appendingPathComponent(name)
            var i = 1
            while FileManager.default.fileExists(atPath: target.path) {
                target = dir.appendingPathComponent("\(i)_\(name)")
                i += 1
            }
            targetURLs[download] = target
            completionHandler(target)
        }

        func downloadDidFinish(_ download: WKDownload) {
            guard let fileURL = targetURLs[download] else {
                ThermalLog.shared.record("webview", "下载完成但目标路径为空")
                return
            }
            targetURLs[download] = nil
            ThermalLog.shared.record("webview", "下载落盘 \(fileURL.lastPathComponent) · \(fileURL.path)")
            onDownloadedFile?(fileURL)
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            targetURLs[download] = nil
            ThermalLog.shared.record("webview", "下载失败 \(error.localizedDescription)")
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
        context.coordinator.onDownloadedFile = onDownloadedFile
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
