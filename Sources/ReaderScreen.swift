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
                    HStack(spacing: 12) {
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
                            Image(systemName: "bookmark.fill")
                        }
                        .disabled(saving)
                        .accessibilityLabel("加入书架")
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
          // 当前页是否已是作品正文/导出页：含标签表、简介块，或标题+作者署名。
          var isWork = document.querySelector('dl.tags, blockquote.userstuff, blockquote.summary')
            || (document.querySelector('h1') && /by\\s+<a/i.test(document.body.innerHTML));
          if (a) { return { mode: 'export', href: a.href }; }
          return isWork ? { mode: 'current', href: '' } : { mode: 'none', href: '' };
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
                // 当前已是导出页（正本），或识别不到导出链接（兜底存当前页）
                fallbackSaveCurrent(fallback: mode != "current")
            }
        }
    }

    /// 兜底：直接取当前页面的 HTML 存进书架。
    /// - Parameter fallback: true 表示导出未成功、保留当前作品页；false 表示当前页本身就是导出正本。
    private func fallbackSaveCurrent(fallback: Bool) {
        guard let webView else {
            saving = false
            return
        }
        Task {
            // 在脚本世界（与上方 mode 判断同一世界）读取 DOM，避免 page world 被页面脚本/挑战页限制而抛 JS 异常。
            let read = await readCurrentHTML(webView)
            var html = read.html
            let evalError = read.error
            await MainActor.run {
                saving = false
                guard !html.isEmpty else {
                    let detail = Self.describeError(evalError)
                    errorMessage = "未能获取页面内容：\(detail)"
                    ThermalLog.shared.record("export", "取页面 HTML 失败 \(detail) · \(webView.url?.absoluteString ?? url.absoluteString)")
                    return
                }
                let meta = DownloadStore.parseMeta(
                    html: html,
                    sourceURL: webView.url?.absoluteString ?? url.absoluteString
                )
                downloadStore.add(html: html, meta: meta)
                // 兜底场景静默存当前页，失败原因由 errorMessage 弹窗说明，避免两个弹窗互相覆盖。
                if !fallback { showSavedAlert = true }
                if fallback {
                    ThermalLog.shared.record("export", "兜底存当前作品页 · \(meta.title) · \(webView.url?.absoluteString ?? url.absoluteString)")
                } else {
                    ThermalLog.shared.record("export", "当前导出页已存 · \(webView.url?.absoluteString ?? url.absoluteString)")
                }
            }
        }
    }

    /// 在脚本世界读取当前文档 HTML，外层取 documentElement.outerHTML，空则退取 body.innerHTML。
    private func readCurrentHTML(_ webView: WKWebView) async -> (html: String, error: Error?) {
        await withCheckedContinuation { cont in
            webView.evaluateJavaScript("document.documentElement.outerHTML") { result, error in
                if let s = result as? String, !s.isEmpty {
                    cont.resume(returning: (s, nil))
                    return
                }
                webView.evaluateJavaScript("document.body ? document.body.innerHTML : ''") { r2, e2 in
                    cont.resume(returning: ((r2 as? String) ?? "", error ?? e2))
                }
            }
        }
    }

    /// 把 WKError 的错误码与 JS 异常消息拼成可读描述，便于在运行日志里定位。
    private static func describeError(_ error: Error?) -> String {
        guard let error else { return "页面文档为空" }
        var parts = [error.localizedDescription]
        let ns = error as NSError
        if ns.domain == WKErrorDomain {
            parts.append("code=\(ns.code)")
        }
        for key in ["WKJavaScriptExceptionMessage", "WKJavaScriptExceptionLineNumber", "NSLocalizedDescription"] {
            if let v = ns.userInfo[key] { parts.append("\(key)=\(v)") }
        }
        return parts.joined(separator: " · ")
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
          if (!r.ok) { return { ok: false, status: r.status, html: '', href: exportURL, host: location.host, sameOrigin: new URL(exportURL).host === location.host }; }
          const html = await r.text();
          return { ok: true, status: r.status, html: html, href: exportURL, host: location.host, sameOrigin: new URL(exportURL).host === location.host };
        } catch (e) {
          return { ok: false, status: 0, html: '', errName: e && e.name ? e.name : 'Unknown', errMsg: e && e.message ? e.message : '', href: exportURL, host: location.host, sameOrigin: (function(){ try { return new URL(exportURL).host === location.host; } catch(_) { return false; } })() };
        }
        """

        var ok = false
        var status = 0
        var html = ""
        var errName = ""
        var errMsg = ""
        var href = ""
        var sameOrigin = false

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
                errName = (dict["errName"] as? String) ?? ""
                errMsg = (dict["errMsg"] as? String) ?? ""
                href = (dict["href"] as? String) ?? ""
                sameOrigin = (dict["sameOrigin"] as? Bool) ?? false
            }
        } catch {
            await MainActor.run {
                saving = false
                errorMessage = "导出请求失败：\(error.localizedDescription)；已保留当前作品页到书架"
                ThermalLog.shared.record("export", "请求抛错 \(error.localizedDescription) · \(url.absoluteString)")
            }
            fallbackSaveCurrent(fallback: true)
            return
        }

        guard ok, !html.isEmpty else {
            // 区分报错：429 站子限流；0 多为跨域/网络/挑战拦截；其余为 HTTP 错误码。
            let reason: String
            if status == 429 {
                reason = "站子限流（429），换其他镜像或稍后再试"
            } else if status == 0 {
                reason = sameOrigin
                    ? "导出链接被浏览器拦截（网络/挑战）"
                    : "导出链接跨域被拦截（链接指向其他域名）"
            } else {
                reason = "导出链接被拦截（HTTP \(status)）"
            }
            await MainActor.run {
                saving = false
                errorMessage = reason + "；已保留当前作品页到书架"
                ThermalLog.shared.record("export", "导出失败 \(reason) · status=\(status) sameOrigin=\(sameOrigin) err=\(errName) \(errMsg) · \(href)")
            }
            // 指纹级挑战仍过不去时，兜底保留当前已打开页面
            fallbackSaveCurrent(fallback: true)
            return
        }

        let meta = DownloadStore.parseMeta(html: html, sourceURL: url.absoluteString)
        await MainActor.run {
            downloadStore.add(html: html, meta: meta)
            saving = false
            showSavedAlert = true
            ThermalLog.shared.record("export", "导出正本已存 · \(url.absoluteString)")
        }
    }
}
