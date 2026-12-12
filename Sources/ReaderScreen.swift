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
    @State private var showLibrary = false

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
                            showLibrary = true
                        } label: {
                            Image(systemName: "books.vertical")
                        }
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
        .fullScreenCover(isPresented: $showLibrary) {
            NavigationStack {
                FicArchiveScreen(onDone: { showLibrary = false })
            }
        }
    }

    /// 下载优先级：
    /// 1. 当前页本身已是导出 HTML（/downloads/xxx.html）→ 直接保存当前页面；
    /// 2. 作品页找到站点原生 HTML 导出链接 → 在 WebView 内 fetch 抓那份导出文件；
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
                Task { await fetchExport(url: exportURL) }
            } else {
                // 当前已是导出页，或识别不到导出链接：保留当前已打开的页面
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

    /// 在已经过站点验证的 WebView 内 fetch 导出文件，复用浏览器 cookie 与 TLS 指纹，
    /// 避免 URLSession 被 Cloudflare / 镜像按 UA、指纹拦成 403。
    private func fetchExport(url: URL) async {
        guard let webView else {
            await MainActor.run {
                saving = false
                errorMessage = "WebView 不可用"
            }
            return
        }

        let js = """
        try {
          const r = await fetch(exportURL, { credentials: 'include' });
          if (!r.ok) { return { ok: false, status: r.status, html: '' }; }
          const html = await r.text();
          return { ok: true, status: r.status, html: html };
        } catch (e) {
          return { ok: false, status: 0, html: '' };
        }
        """

        var ok = false
        var status = 0
        var html = ""

        do {
            let value = try await webView.callAsyncJavaScript(
                js,
                arguments: ["exportURL": url.absoluteString],
                in: nil,
                contentWorld: .page
            )
            if let dict = value as? [String: Any] {
                ok = (dict["ok"] as? Bool) ?? false
                status = (dict["status"] as? Int) ?? 0
                html = (dict["html"] as? String) ?? ""
            }
        } catch {
            await MainActor.run {
                saving = false
                errorMessage = "导出请求失败：\(error.localizedDescription)"
            }
            fallbackSaveCurrent()
            return
        }

        guard ok, !html.isEmpty else {
            await MainActor.run {
                saving = false
                errorMessage = "导出链接被拦截（HTTP \(status)）"
            }
            // 指纹级挑战仍过不去时，兜底保留当前已打开页面
            fallbackSaveCurrent()
            return
        }

        let meta = DownloadStore.parseMeta(html: html, sourceURL: url.absoluteString)
        await MainActor.run {
            downloadStore.add(html: html, meta: meta)
            saving = false
            showSavedAlert = true
        }
    }
}
