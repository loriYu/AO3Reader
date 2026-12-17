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
    /// 详情页阶段提前抓下的纯文本（innerText），用于在导出文档不可脚本化时
    /// 走 TXT 解析链路入库；键为当时的详情页 URL，导航链跳转后旧文本作废。
    @State private var cachedPlain: String?
    @State private var cachedPlainURL: String?

    var body: some View {
        NavigationStack {
            AppWebView(url: url) { webView in
                self.webView = webView
            } onDidFinish: { wv in
                Task { await capturePlainText(wv) }
            } onDownloadedFile: { fileURL, sourceURL in
                Task { await importDownloadedFile(fileURL, sourceURL: sourceURL) }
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
                // 主动导航到导出链接，由导航响应转下载器落盘；落盘回调读文件入库。
                ThermalLog.shared.record("export", "导航触发导出下载 · \(href)")
                webView.load(URLRequest(url: exportURL))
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
            // 记录当前 WebView 文档状态与最近响应类型，便于定位文档不可脚本化（code=4）。
            ThermalLog.shared.record("export",
                "书签触发 url=\(webView.url?.absoluteString ?? url.absoluteString) title=\(webView.title ?? "?") mimeType=\(AppWebView.Delegate.lastMimeType) status=\(AppWebView.Delegate.lastStatus)")

            // 优先用详情页阶段缓存的纯文本，走 TXT 解析入库：导出文档不可脚本化（code=4）
            // 或原生只能拿到挑战壳时，详情页已渲染的正文仍是可用文本。
            if let plain = cachedPlain, !plain.isEmpty,
               !DownloadStore.isChallengeStub(html: plain, title: webView.title ?? "") {
                await MainActor.run {
                    saving = false
                    let sourceURL = cachedPlainURL ?? webView.url?.absoluteString ?? url.absoluteString
                    downloadStore.addPlain(txt: plain, sourceURL: sourceURL,
                                           originalFileName: webView.title ?? "")
                    showSavedAlert = true
                    ThermalLog.shared.record("export", "详情页纯文本 TXT 入库 · \(sourceURL)")
                }
                return
            }

            // 第一级：在脚本世界读取 DOM。
            let read = await readCurrentHTML(webView)
            var html = read.html
            let evalError = read.error
            if let evalError {
                ThermalLog.shared.record("export", "DOM 读取失败 \(Self.describeError(evalError))")
            }
            // 第二级：文档被 WebView 判为不可脚本化（如静态导出 HTML 以 plain text / nosniff 呈现），
            // 读 DOM 必然失败；改用原生 URLSession 直接下载当前页 HTML 文本，不再经过 WebView 文档。
            if html.isEmpty {
                let target = webView.url ?? url
                let native = await fetchHTMLNative(target, webView: webView)
                // 状态码非 2xx，或返回体不是正文 HTML（挑战/错误 JSON），一律不入库，避免脏记录打崩书库。
                let ok = (200..<300).contains(native.status) && Self.plausibleHTML(native.html)
                if !ok {
                    await MainActor.run {
                        saving = false
                        let detail = Self.describeError(evalError) + " · 原生下载 status=\(native.status) \(native.error?.localizedDescription ?? "")"
                        errorMessage = "未能获取页面内容：\(detail)"
                        ThermalLog.shared.record("export", "取页面 HTML 失败 \(detail) · \(target.absoluteString)")
                    }
                    return
                }
                html = native.html
                ThermalLog.shared.record("export", "原生下载兜底成功 status=\(native.status) · \(target.absoluteString)")
            }
            guard Self.plausibleHTML(html) else {
                await MainActor.run {
                    saving = false
                    errorMessage = "未能获取页面内容：页面不是有效作品正文"
                    ThermalLog.shared.record("export", "取页面 HTML 无效（非正文结构）· \(webView.url?.absoluteString ?? url.absoluteString)")
                }
                return
            }
            guard !DownloadStore.isChallengeStub(html: html) else {
                await MainActor.run {
                    saving = false
                    errorMessage = "页面是反爬挑战占位（需启用 JS 绕过），未入库"
                    ThermalLog.shared.record("export", "取到挑战占位页（JS 未渲染），拒收 · \(webView.url?.absoluteString ?? url.absoluteString)")
                }
                return
            }
            await MainActor.run {
                saving = false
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

    /// 判断返回体是否像一份真实作品 HTML：含常见正文结构标签且有一定长度；错误 JSON / 挑战页不满足。
    private static func plausibleHTML(_ html: String) -> Bool {
        guard html.count > 40 else { return false }
        let lower = html.lowercased()
        let markers = ["<html", "<body", "<div", "<article", "<p>", "<h1", "<dl", "<blockquote", "<section"]
        return markers.contains { lower.contains($0) }
    }

    /// 浏览器 UA：裸 URLSession 默认 UA 常被镜像网关按非浏览器请求拦成 400。
    private static let browserUA =
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"

    /// 把 WebView cookie store 的回调式 getAllCookies 包成异步取全量 cookie。
    private func allCookies(of webView: WKWebView) async -> [HTTPCookie] {
        let store = webView.configuration.websiteDataStore.httpCookieStore
        return await withCheckedContinuation { cont in
            store.getAllCookies { cookies in
                cont.resume(returning: cookies)
            }
        }
    }

    /// 原生下载当前页 HTML 文本；带上浏览器 UA，并把 WebView 里过挑战态下发的 cookie
    /// 同步给原生会话，避免裸请求被网关判为 invalid 拦截。失败时回传状态码与错误。
    private func fetchHTMLNative(_ target: URL, webView: WKWebView) async -> (html: String, status: Int, error: Error?) {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.httpAdditionalHeaders = [
            "User-Agent": Self.browserUA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": target.absoluteString,
        ]
        // 同步 WebView cookie（含挑战/验证态）到原生会话。
        let cookies = await allCookies(of: webView)
        if let storage = cfg.httpCookieStorage {
            for c in cookies { storage.setCookie(c) }
        }
        let session = URLSession(configuration: cfg)
        do {
            var req = URLRequest(url: target)
            req.httpShouldHandleCookies = true
            let (data, resp) = try await session.data(for: req)
            let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
            let html = String(data: data, encoding: .utf8) ?? ""
            return (html, status, nil)
        } catch {
            return ("", 0, error)
        }
    }

    /// 在脚本世界读取当前文档 HTML，外层取 documentElement.outerHTML，空则退取 body.innerHTML；
    /// 脚本世界被隔离/不可执行（code=4）时，再走 page world 通道读已渲染 DOM。
    private func readCurrentHTML(_ webView: WKWebView) async -> (html: String, error: Error?) {
        let scriptResult: (html: String, error: Error?) = await withCheckedContinuation { cont in
            webView.evaluateJavaScript("document.documentElement.outerHTML") { result, error in
                if let s = result as? String, !s.isEmpty {
                    cont.resume(returning: (html: s, error: nil as Error?))
                    return
                }
                webView.evaluateJavaScript("document.body ? document.body.innerHTML : ''") { r2, e2 in
                    cont.resume(returning: (html: (r2 as? String) ?? "", error: error ?? e2))
                }
            }
        }
        if !scriptResult.html.isEmpty { return scriptResult }

        // 第二通道：page world。脚本世界抛 code=4 时，page world 仍可能直接访问已渲染文档。
        do {
            let value = try await webView.callAsyncJavaScript(
                "(function(){ return document.documentElement.outerHTML; })()",
                arguments: [:],
                in: nil,
                contentWorld: .page
            )
            if let s = value as? String, !s.isEmpty {
                return (html: s, error: nil as Error?)
            }
            return (html: "", error: scriptResult.error)
        } catch {
            return (html: "", error: error)
        }
    }

    /// 判定 URL 是否为作品详情页（/works/ 下、非导出下载目录、非搜索）。
    private static func isWorkDetail(_ urlString: String) -> Bool {
        guard let u = URL(string: urlString) else { return false }
        let p = u.path
        return p.contains("/works/") && !p.contains("/downloads/") && !p.contains("/search")
    }

    /// 详情页加载完成后提前抓下纯文本缓存；非详情页或抓取失败则清空旧缓存，避免串到别的作品。
    private func capturePlainText(_ webView: WKWebView) async {
        let cur = webView.url?.absoluteString ?? url.absoluteString
        guard Self.isWorkDetail(cur) else {
            cachedPlain = nil
            cachedPlainURL = nil
            return
        }
        let text = await readPlainText(webView)
        guard !text.isEmpty else {
            cachedPlain = nil
            cachedPlainURL = nil
            return
        }
        if DownloadStore.isChallengeStub(html: text, title: webView.title ?? "") {
            ThermalLog.shared.record("export", "详情页抓到挑战占位，拒收缓存 · \(cur)")
            cachedPlain = nil
            cachedPlainURL = nil
            return
        }
        cachedPlain = text
        cachedPlainURL = cur
        ThermalLog.shared.record("export", "详情页纯文本已缓存 \(text.count) 字 · \(cur)")
    }

    /// 双通道读取文档纯文本：脚本世界 innerText，失败再走 page world。
    private func readPlainText(_ webView: WKWebView) async -> String {
        let first: String = await withCheckedContinuation { cont in
            webView.evaluateJavaScript("document.body ? (document.body.innerText || document.body.textContent) : ''") { result, _ in
                cont.resume(returning: (result as? String) ?? "")
            }
        }
        if !first.isEmpty { return first }
        do {
            let value = try await webView.callAsyncJavaScript(
                "(function(){ return document.body ? (document.body.innerText || document.body.textContent) : ''; })()",
                arguments: [:],
                in: nil,
                contentWorld: .page
            )
            return value as? String ?? ""
        } catch {
            return ""
        }
    }

    /// 导出文件经下载器落盘后读文件入库：复用 WebView 会话验证态拿到正本，
    /// 入库解析在原生层，不依赖该文档在 WebView 内可脚本化（code=4）。
    /// Delegate 层已按作品路径去重，入库层 upsert 按标题+作者覆盖兜底。
    private func importDownloadedFile(_ fileURL: URL, sourceURL: URL) async {
        // 正本已由入库层写入持久 Library，tmp 这份只是中转副本，无论成功/失败用完即删，不堆积。
        defer { try? FileManager.default.removeItem(at: fileURL) }
        guard let data = try? Data(contentsOf: fileURL),
              let html = String(data: data, encoding: .utf8), !html.isEmpty else {
            await MainActor.run {
                saving = false
                errorMessage = "下载文件读取失败"
            }
            ThermalLog.shared.record("export", "落盘文件读取失败 · \(fileURL.path)")
            return
        }
        guard Self.plausibleHTML(html) else {
            await MainActor.run {
                saving = false
                errorMessage = "下载文件不是有效作品正文"
            }
            ThermalLog.shared.record("export", "落盘文件非有效 HTML · \(sourceURL.absoluteString)")
            return
        }
        guard !DownloadStore.isChallengeStub(html: html, title: "") else {
            await MainActor.run {
                saving = false
                errorMessage = "页面是反爬挑战占位（需启用 JS 绕过），未入库"
            }
            ThermalLog.shared.record("export", "落盘文件为挑战占位，拒收 · \(sourceURL.absoluteString)")
            return
        }
        let meta = DownloadStore.parseMeta(html: html, sourceURL: sourceURL.absoluteString)
        await MainActor.run {
            saving = false
            downloadStore.add(html: html, meta: meta)
            showSavedAlert = true
            ThermalLog.shared.record("export", "下载落盘正本入库 · \(meta.title) · \(sourceURL.absoluteString)")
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
