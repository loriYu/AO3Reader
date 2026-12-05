import SwiftUI
import WebKit

enum ProbeStatus: String {
    case good
    case verifying
    case empty
    case blocked
    case failed
}

struct ProbeResult: Identifiable {
    let mirrorId: String
    var status: ProbeStatus
    var reason: String
    var latencyMs: Int
    var firstTitle: String?
    var pageTitle: String?

    var id: String { mirrorId }
}

private struct Snapshot {
    var workCount: Int
    var firstTitle: String
    var resultCount: Int
    var pageTitle: String
    var hasChallenge: Bool
    var hasVerify: Bool
}

private final class ProbeNavDelegate: NSObject, WKNavigationDelegate {
    var loadError: String?

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadError = error.localizedDescription
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadError = error.localizedDescription
    }
}

private final actor Semaphore {
    private var slots: Int

    init(_ slots: Int) {
        self.slots = slots
    }

    func wait() async {
        while slots <= 0 {
            await Task.yield()
        }
        slots -= 1
    }

    func signal() {
        slots += 1
    }
}

@MainActor
final class WebProbeEngine {
    private let maxConcurrent = 2
    private let probeBudgetTicks = 12
    private let tickIntervalNanos: UInt64 = 1_000_000_000
    private var active: [String: WKWebView] = [:]

    /// 后台/页面消失时主动释放所有后台探测 WebView，降低内存压力。
    func clear() {
        for (_, webView) in active {
            webView.stopLoading()
            webView.removeFromSuperview()
        }
        active.removeAll()
    }

    func probeAll(_ mirrors: [Mirror], query: String) async -> [ProbeResult] {
        let semaphore = Semaphore(maxConcurrent)
        return await withTaskGroup(of: ProbeResult.self) { group in
            for mirror in mirrors where mirror.enabled {
                await semaphore.wait()
                group.addTask { [weak self] in
                    defer { Task { await semaphore.signal() } }
                    guard let self else {
                        return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "引擎已释放", latencyMs: 0)
                    }
                    return await self.probe(mirror: mirror, query: query)
                }
            }
            var out: [ProbeResult] = []
            for await result in group {
                out.append(result)
            }
            return out
        }
    }

    private func probe(mirror: Mirror, query: String) async -> ProbeResult {
        let urlString = URLBuilder.searchURL(mirror: mirror, query: query)
        guard let url = URL(string: urlString) else {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "地址无效", latencyMs: 0)
        }

        let start = Date()

        let config = WKWebViewConfiguration()
        // 探测用非持久存储，不落地缓存/cookie，降低内存占用；阅读页仍用默认持久存储保留登录态。
        config.websiteDataStore = WKWebsiteDataStore.nonPersistent()
        config.defaultWebpagePreferences.allowsContentJavaScript = true

        let webView = WKWebView(frame: .zero, configuration: config)
        let delegate = ProbeNavDelegate()
        webView.navigationDelegate = delegate
        active[mirror.id] = webView
        webView.load(URLRequest(url: url))

        // 加载后先点掉站点常见的提示弹窗（Dismiss Notice / 关闭 / ×），
        // 避免全屏遮罩挡住后续内容渲染。
        try? await Task.sleep(nanoseconds: tickIntervalNanos)
        dismissNotice(webView)

        var snapshot = Snapshot(workCount: 0, firstTitle: "", resultCount: 0, pageTitle: "", hasChallenge: false, hasVerify: false)

        for _ in 0..<probeBudgetTicks {
            try? await Task.sleep(nanoseconds: tickIntervalNanos)
            snapshot = await evaluateSnapshot(webView)
            if snapshot.workCount > 0 || snapshot.resultCount > 0 || snapshot.hasChallenge {
                break
            }
        }

        let latency = Int(Date().timeIntervalSince(start) * 1000)

        webView.stopLoading()
        webView.removeFromSuperview()
        active.removeValue(forKey: mirror.id)

        if snapshot.workCount > 0 || snapshot.resultCount > 0 {
            let hit = snapshot.firstTitle.localizedCaseInsensitiveContains(query)
            return ProbeResult(
                mirrorId: mirror.id,
                status: .good,
                reason: hit ? "命中关键词" : "有结果条目",
                latencyMs: latency,
                firstTitle: snapshot.firstTitle,
                pageTitle: snapshot.pageTitle
            )
        }
        if snapshot.hasChallenge {
            return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "挑战/过载页", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.hasVerify {
            return ProbeResult(mirrorId: mirror.id, status: .verifying, reason: "需过 JS 验证", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if let err = delegate.loadError {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: err, latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        return ProbeResult(mirrorId: mirror.id, status: .empty, reason: "可达但无结果", latencyMs: latency, pageTitle: snapshot.pageTitle)
    }

    private func dismissNotice(_ webView: WKWebView) {
        let js = """
        (function(){
          var candidates = Array.from(document.querySelectorAll(
            'button, a, span, .close, .button, [aria-label="Close"], [aria-label="close"]'
          ));
          var target = candidates.find(function(el){
            var t = (el.textContent || '').trim();
            var tl = t.toLowerCase();
            return tl === 'dismiss notice' || t === '关闭' || t === '×' || t === '✕'
              || el.getAttribute('aria-label') === 'Close';
          });
          if (target) { target.click(); }
        })();
        """
        webView.evaluateJavaScript(js)
    }

    private func evaluateSnapshot(_ webView: WKWebView) async -> Snapshot {
        let js = """
        (function(){
          var titles = [];
          var nodes = document.querySelectorAll('li.work.blurb, li.work, .work a, h4 a, h3 a');
          for (var i = 0; i < nodes.length; i++) {
            var t = (nodes[i].textContent || '').trim();
            if (t) { titles.push(t); }
          }
          var body = document.body ? (document.body.innerText || '') : '';
          var html = document.documentElement ? document.documentElement.innerHTML : '';
          var mEn = body.match(/(\\d+)\\s+Found/);
          var mZh = body.match(/找到\\s*(\\d+)\\s*个/);
          var resultCount = mEn ? parseInt(mEn[1], 10) : (mZh ? parseInt(mZh[1], 10) : 0);
          var pageTitle = document.title || '';
          var hasChallenge = /just a moment|overloaded|may be a robot|bot servers|access denied/i.test(body);
          var hasVerify = /访问验证|正在验证您的浏览器|WAIT_MS|crypto\\.subtle/.test(html);
          return JSON.stringify({workCount: titles.length, firstTitle: titles[0] || '', resultCount: resultCount, pageTitle: pageTitle, hasChallenge: hasChallenge, hasVerify: hasVerify});
        })();
        """

        return await withCheckedContinuation { cont in
            webView.evaluateJavaScript(js) { result, _ in
                var snapshot = Snapshot(workCount: 0, firstTitle: "", resultCount: 0, pageTitle: "", hasChallenge: false, hasVerify: false)
                if let str = result as? String,
                   let data = str.data(using: .utf8),
                   let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    snapshot.workCount = (dict["workCount"] as? Int) ?? 0
                    snapshot.firstTitle = (dict["firstTitle"] as? String) ?? ""
                    snapshot.resultCount = (dict["resultCount"] as? Int) ?? 0
                    snapshot.pageTitle = (dict["pageTitle"] as? String) ?? ""
                    snapshot.hasChallenge = (dict["hasChallenge"] as? Bool) ?? false
                    snapshot.hasVerify = (dict["hasVerify"] as? Bool) ?? false
                }
                cont.resume(returning: snapshot)
            }
        }
    }
}
