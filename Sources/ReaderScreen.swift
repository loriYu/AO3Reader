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

    /// 先在页面里找站点原生的 HTML 导出链接（/downloads/<id>/xxx.html），
    /// 再去抓那份导出文件入库；不保存当前渲染后的网页 DOM。
    private func saveToLibrary() {
        guard let webView else { return }
        saving = true

        let js = """
        (function(){
          var a = document.querySelector('a[href*="/downloads/"][href$=".html"]')
               || document.querySelector('a[href*="format=html"]');
          return a ? a.href : '';
        })();
        """

        webView.evaluateJavaScript(js) { result, _ in
            guard let href = result as? String, !href.isEmpty,
                  let exportURL = URL(string: href) else {
                saving = false
                errorMessage = "页面里没找到站点的 HTML 下载链接"
                return
            }
            Task { await downloadExport(url: exportURL) }
        }
    }

    private func downloadExport(url: URL) async {
        var cookies: [HTTPCookie] = []
        await withCheckedContinuation { cont in
            WKWebsiteDataStore.default().httpCookieStore.getAllCookies { all in
                cookies = all
                cont.resume()
            }
        }

        var request = URLRequest(url: url)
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
