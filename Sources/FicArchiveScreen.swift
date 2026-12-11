import SwiftUI
import WebKit
import UIKit

/// 最小嵌入原型：把 FicArchive 单文件加载进 WKWebView，
/// 用于真机验证：渲染 / CSP 是否放行脚本 / IndexedDB 重启后是否持久。
/// 现有探测、下载、阅读流程不受影响。
struct FicArchiveScreen: View {
    @EnvironmentObject private var downloadStore: DownloadStore
    @State private var webView: WKWebView?
    @State private var message: String = "尚未加载"
    @State private var showAlert = false

    var body: some View {
        VStack(spacing: 0) {
            FAWebView(webView: $webView) { wv in
                self.webView = wv
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { readStatus() }
            }
            Text(message)
                .font(.caption)
                .padding(6)
                .foregroundColor(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .navigationTitle("书库原型")
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button("重载") { webView?.reload() }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("全部作品") { showLibrary() }
                    Button("诊断状态") { readStatus() }
                    Button("注入全部下载") { injectAll() }
                } label: {
                    Image(systemName: "ellipsis.circle")
                }
            }
        }
        .alert("原型", isPresented: $showAlert) {
            Button("好", role: .cancel) {}
        } message: {
            Text(message)
        }
    }

    /// 把下载书架里的全部本地 HTML 批量读出，在网页侧构造 File 列表一次性导入。
    /// 注意：importFiles 要求每项是 {file, path} 结构，path 用于扩展名识别。
    private func injectAll() {
        let works = downloadStore.works
        guard !works.isEmpty else {
            message = "书架为空，先在探测页下载作品"
            showAlert = true
            return
        }
        var entries: [String] = []
        var skipped = 0
        for w in works {
            guard let html = try? String(contentsOf: downloadStore.fileURL(for: w), encoding: .utf8),
                  !html.isEmpty else {
                skipped += 1
                continue
            }
            let b64 = Data(html.utf8).base64EncodedString()
            let name = w.fileName
            entries.append("{n:\"\(name)\",b:\"\(b64)\"}")
        }
        guard !entries.isEmpty else {
            message = "本地文件读取失败"
            showAlert = true
            return
        }
        let list = entries.joined(separator: ",")
        let js = """
        (function(){
          try {
            if (typeof importFiles !== 'function') return 'NO_IMPORT_FN';
            var entries = [\(list)];
            var items = [];
            entries.forEach(function(f){
              var bin = atob(f.b);
              var bytes = new Uint8Array(bin.length);
              for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
              var file = new File([bytes], f.n, {type: "text/html"});
              items.push({file: file, path: f.n});
            });
            importFiles(items);
            return 'OK count=' + items.length + ' skipped=' + \(skipped);
          } catch (e) { return 'ERR:' + e.message; }
        })();
        """
        webView?.evaluateJavaScript(js) { result, err in
            if let err = err {
                message = "注入失败：\(err.localizedDescription)"
            } else {
                message = "注入结果：\(result ?? "")"
            }
            showAlert = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { self.readStatus() }
            DispatchQueue.main.asyncAfter(deadline: .now() + 4.0) { self.readStatus() }
            DispatchQueue.main.asyncAfter(deadline: .now() + 7.0) { self.readStatus() }
        }
    }

    /// 切回「全部作品」视图，卡片只在该视图渲染。
    private func showLibrary() {
        let js = """
        (function(){
          var b = document.querySelector('button[data-nav="all"]');
          if (b) b.click();
          return 'OK';
        })();
        """
        webView?.evaluateJavaScript(js) { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.readStatus() }
        }
    }

    /// 读取页面卡片数、内部 works 数与导入队列状态，便于定位问题。
    private func readStatus() {
        let js = """
        (function(){
          try {
            var nav = document.querySelector('button[data-nav="all"]');
            if (nav) nav.click();
            var cards = document.querySelectorAll('#view .cards .work, #view .work').length;
            var heading = (document.getElementById('heading') || {}).textContent || '';
            var count = (document.getElementById('work-count') || {}).textContent || '';
            var works = (typeof state !== 'undefined' && state.works) ? state.works.length : -1;
            var first = null;
            var w = (typeof state !== 'undefined' && state.works && state.works[0]) || null;
            if (w) {
              var meta = w;
              try {
                if (typeof FicArchiveDomain !== 'undefined' && FicArchiveDomain.workMeta) {
                  meta = FicArchiveDomain.workMeta(w);
                }
              } catch (e) { meta = w; }
              var vers = w.versions || [];
              first = { title: meta.title, authors: meta.authors,
                        versions: vers.length, hidden: !!w.hidden,
                        files: vers.map(function(v){ return v.filename || v.path || ''; }) };
            }
            var q = null;
            if (typeof queue !== 'undefined' && queue) {
              q = { ok: queue.ok, total: queue.total, done: queue.done,
                     errs: (queue.errors || []).slice(0, 3) };
            }
            return JSON.stringify({ cards: cards, heading: heading, count: count,
                                   works: works, first: first, queue: q,
                                   hasImport: typeof importFiles, ready: typeof ficArchiveReady });
          } catch (e) { return 'STAT_ERR:' + e.message; }
        })();
        """
        webView?.evaluateJavaScript(js) { value, _ in
            message = "状态：\(value ?? "无返回")"
        }
    }
}

private struct FAWebView: UIViewRepresentable {
    @Binding var webView: WKWebView?
    var onReady: ((WKWebView) -> Void)?

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        // 默认持久存储，用于验证 IndexedDB 跨重启是否保留。
        cfg.websiteDataStore = .default()
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = context.coordinator
        wv.uiDelegate = context.coordinator

        let url = Bundle.main.url(forResource: "fa", withExtension: "html")
            ?? Bundle.main.url(forResource: "fa", withExtension: "html", subdirectory: "FicArchive")
        if let url {
            wv.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        } else {
            DispatchQueue.main.async {
                self.onReady?(wv)
                self.webView = wv
            }
            return wv
        }
        DispatchQueue.main.async {
            self.onReady?(wv)
            self.webView = wv
        }
        return wv
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        // 拦截 target=_blank，避免在 WKWebView 里开新窗口。
        func webView(_ webView: WKWebView,
                     createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction,
                     windowFeatures: WKWindowFeatures) -> WKWebView? {
            return nil
        }
    }
}
