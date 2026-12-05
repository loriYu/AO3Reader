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
    @State private var errorMessage: String?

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
        .alert("下载失败", isPresented: Binding(
            get: { errorMessage != nil },
            set: { if !$0 { errorMessage = nil } }
        )) {
            Button("好", role: .cancel) {}
        } message: {
            Text(errorMessage ?? "")
        }
    }

    /// 下载优先级：
    /// 1. 当前页本身已是导出 HTML（/downloads/xxx.html）→ 直接保存当前页面；
    /// 2. 作品页找到站点原生 HTML 导出链接 → 抓那份导出文件入库；
    /// 3. 都识别不到 → 兜底保存当前打开的页面 HTML。
    private func saveToLibrary() {
        guard let webView else { return }
        saving = true

        let js = """
        (function(){
          var loc = location.href;
          if (/\\/downloads\\//.test(loc) && /\\.html(\\?|$)/.test(loc)) {
            return { mode: 'current', href: '' };
          }
          var links = Array.from(document.querySelectorAll('a'));
          var a = links.find(function(x){
            return /\\/downloads\\//.test(x.href) && /\\.html(\\?|$)/.test(x.href);
          }) || links.find(function(x){
            return x.textContent.trim().toLowerCase() === 'html'
              && /format=html|download/i.test(x.href);
          });
          return a ? { mode: 'export', href: a.href } : { mode: 'none', href: '' };
        })();
        """

        webView.evaluateJavaScript(js) { result, _ in
            let dict = result as? [String: String]
            let mode = dict?["mode"] ?? "none"

            if mode == "export",
               let href = dict?["href"], !href.isEmpty,
               let exportURL = URL(string: href) {
                let referer = webView.url?.absoluteString
                Task { await downloadExport(url: exportURL, referer: referer) }
            } else if mode == "current" {
                fallbackSaveCurrent()
            } else {
                // 兜底：识别不到导出链接，保留当前已打开的页面
                fallbackSaveCurrent()
            }
        }
    }

    /// 兜底：直接取当前页面的 HTML 存进书架。
    private func fallbackSaveCurrent() {
        guard let webView else {
            saving = false
            return
        }
        webView.evaluateJavaScript("document.documentElement.outerHTML") { result, _ in
            saving = false
            guard let html = result as? String, !html.isEmpty else {
                errorMessage = "未能获取页面内容"
                return
            }
            let meta = DownloadStore.parseMeta(
                html: html,
                sourceURL: webView.url?.absoluteString ?? url.absoluteString
            )
            downloadStore.add(html: html, meta: meta)
            showSavedAlert = true
        }
    }

    private func downloadExport(url: URL, referer: String?) async {
        var cookies: [HTTPCookie] = []
        await withCheckedContinuation { cont in
            WKWebsiteDataStore.default().httpCookieStore.getAllCookies { all in
                cookies = all
                cont.resume()
            }
        }

        var request = URLRequest(url: url)
        // 镜像/CDN 会拦非浏览器 UA（默认 URLSession UA 直接 403），补浏览器头与来源页。
        request.setValue(
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            forHTTPHeaderField: "User-Agent"
        )
        request.setValue(
            "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            forHTTPHeaderField: "Accept"
        )
        if let referer, !referer.isEmpty {
            request.setValue(referer, forHTTPHeaderField: "Referer")
        }
        let cookieHeader = cookies.map { "\($0.name)=\($0.value)" }.joined(separator: "; ")
        if !cookieHeader.isEmpty {
            request.setValue(cookieHeader, forHTTPHeaderField: "Cookie")
        }

        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0

            guard status == 200 else {
                await MainActor.run {
                    saving = false
                    errorMessage = "下载失败：HTTP \(status)"
                }
                return
            }
            guard let html = String(data: data, encoding: .utf8), !html.isEmpty else {
                await MainActor.run {
                    saving = false
                    errorMessage = "下载内容为空"
                }
                return
            }

            let meta = DownloadStore.parseMeta(html: html, sourceURL: url.absoluteString)
            await MainActor.run {
                downloadStore.add(html: html, meta: meta)
                saving = false
                showSavedAlert = true
            }
        } catch {
            await MainActor.run {
                saving = false
                errorMessage = error.localizedDescription
            }
        }
    }
}
