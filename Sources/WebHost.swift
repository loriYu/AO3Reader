import SwiftUI
import WebKit

final class WebHost: NSObject, ObservableObject, WKNavigationDelegate {
    let webView: WKWebView

    @Published var canGoBack = false
    @Published var canGoForward = false
    @Published var progress: Double = 0
    @Published var pageTitle: String = "AO3"
    @Published var currentURL: URL?

    private var progressObservation: NSKeyValueObservation?
    private var style = ReaderStyle(fontSize: 19, lineHeight: 1.75, theme: "dark", readerMode: true)
    private var didLoadHome = false

    override init() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore.default()
        config.allowsInlineMediaPlayback = true
        config.defaultWebpagePreferences.allowsContentJavaScript = true

        webView = WKWebView(frame: .zero, configuration: config)
        super.init()

        webView.allowsBackForwardNavigationGestures = true
        webView.navigationDelegate = self

        progressObservation = webView.observe(\.estimatedProgress, options: [.new]) { [weak self] view, _ in
            let value = view.estimatedProgress
            DispatchQueue.main.async { self?.progress = value }
        }
    }

    func loadHomeIfNeeded() {
        guard !didLoadHome else { return }
        didLoadHome = true
        loadHome()
    }

    func loadHome() {
        if let url = URL(string: "https://archiveofourown.org/") {
            load(url)
        }
    }

    func load(_ url: URL) {
        webView.load(URLRequest(url: url))
    }

    func goBack() { webView.goBack() }
    func goForward() { webView.goForward() }
    func reload() { webView.reload() }

    func apply(_ newStyle: ReaderStyle) {
        style = newStyle
        injectStyle()
    }

    private func injectStyle() {
        guard style.readerMode else {
            clearInjectedStyle()
            return
        }
        // 阅读排版只套在作品 / 章节阅读页；主页、浏览、搜索、标签页保留 AO3 原始样式
        guard let url = webView.url, Self.isWorkPage(url) else {
            clearInjectedStyle()
            return
        }
        let css = Self.css(for: style)
        let literal = css
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: " ")

        let js = """
        var s = document.getElementById('aor-style');
        if (!s) { s = document.createElement('style'); s.id = 'aor-style'; document.head.appendChild(s); }
        s.textContent = "\(literal)";
        """
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    private func clearInjectedStyle() {
        webView.evaluateJavaScript("var s=document.getElementById('aor-style'); if(s){s.remove();}", completionHandler: nil)
    }

    private static func isWorkPage(_ url: URL) -> Bool {
        let path = url.path
        return path.contains("/works/") || path.contains("/chapters/")
    }

    static func css(for style: ReaderStyle) -> String {
        var bg = "#121212"
        var fg = "#cfcfcf"
        var accent = "#e6a3a3"

        switch style.theme {
        case "amoled":
            bg = "#000000"; fg = "#b9b9b9"; accent = "#e59a9a"
        case "paper":
            bg = "#f3f0e8"; fg = "#26221c"; accent = "#8c2b21"
        case "sepia":
            bg = "#f6ecd6"; fg = "#3b3020"; accent = "#8c2b21"
        case "ocean":
            bg = "#0e1a22"; fg = "#c6d4e0"; accent = "#e0a9a9"
        default:
            bg = "#121212"; fg = "#cfcfcf"; accent = "#e6a3a3"
        }

        var css = "body{background:\(bg)!important;color:\(fg)!important;}"
        css += "#header,#footer{display:none!important;}"
        css += ".container,.wrapper,#main,.work,.region-inner,.userstuff{max-width:860px!important;width:auto!important;margin:0 auto!important;padding-left:16px!important;padding-right:16px!important;background:transparent!important;}"
        css += "#workskin,.userstuff,.userstuff p,.userstuff li,.userstuff blockquote{font-size:\(style.fontSize)px!important;line-height:\(style.lineHeight)!important;color:\(fg)!important;}"
        css += ".userstuff p{margin:0 0 1.3em 0!important;}"
        css += "p,li,em,strong,h1,h2,h3,h4,blockquote,figcaption{color:\(fg)!important;}"
        css += "a,a:link,a:visited{color:\(accent)!important;}"
        css += "img{max-width:100%!important;height:auto!important;}"
        return css
    }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        syncState()
        if let title = webView.title, !title.isEmpty {
            pageTitle = title
        }
        injectStyle()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        syncState()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        syncState()
    }

    private func syncState() {
        canGoBack = webView.canGoBack
        canGoForward = webView.canGoForward
        currentURL = webView.url
    }
}

struct BrowserWebView: UIViewRepresentable {
    @ObservedObject var host: WebHost

    func makeUIView(context: Context) -> WKWebView {
        host.webView
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}
}
