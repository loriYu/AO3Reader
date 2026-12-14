import SwiftUI
import WebKit

enum ProbeStatus: String {
    case good
    case verifying
    case blocked
    case failed
}

struct ProbeResult: Identifiable {
    let mirrorId: String
    var status: ProbeStatus
    var reason: String
    var latencyMs: Int
    var pageTitle: String?

    var id: String { mirrorId }
}

private struct Snapshot {
    var pageTitle: String
    var hasChallenge: Bool
    var hasVerify: Bool
    var isBlank: Bool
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
    private let maxConcurrent = 3
    private let probeBudgetTicks = 6
    private let tickIntervalNanos: UInt64 = 500_000_000
    private var active: [String: WKWebView] = [:]

    /// 后台/页面消失时主动释放所有后台探测 WebView，降低内存压力。
    func clear() {
        for (_, webView) in active {
            webView.stopLoading()
            webView.removeFromSuperview()
        }
        active.removeAll()
    }

    func probeAll(_ mirrors: [Mirror]) async -> [ProbeResult] {
        let semaphore = Semaphore(maxConcurrent)
        return await withTaskGroup(of: ProbeResult.self) { group in
            for mirror in mirrors where mirror.enabled {
                await semaphore.wait()
                group.addTask { [weak self] in
                    defer { Task { await semaphore.signal() } }
                    guard let self else {
                        return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "引擎已释放", latencyMs: 0)
                    }
                    return await self.probe(mirror: mirror)
                }
            }
            var out: [ProbeResult] = []
            for await result in group {
                out.append(result)
            }
            return out
        }
    }

    private func probe(mirror: Mirror) async -> ProbeResult {
        guard let url = URL(string: mirror.baseUrl) else {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "地址无效", latencyMs: 0)
        }

        let start = Date()
        let config = WKWebViewConfiguration()
        // 探测用非持久存储，不落地缓存/cookie；阅读页仍用默认持久存储保留登录态。
        config.websiteDataStore = WKWebsiteDataStore.nonPersistent()
        config.defaultWebpagePreferences.allowsContentJavaScript = true

        let webView = WKWebView(frame: .zero, configuration: config)
        let delegate = ProbeNavDelegate()
        webView.navigationDelegate = delegate
        active[mirror.id] = webView
        webView.load(URLRequest(url: url))

        var snapshot = Snapshot(pageTitle: "", hasChallenge: false, hasVerify: false, isBlank: false)
        var cleanTicks = 0

        for _ in 0..<probeBudgetTicks {
            try? await Task.sleep(nanoseconds: tickIntervalNanos)
            snapshot = await evaluateSnapshot(webView)
            if snapshot.hasChallenge || snapshot.hasVerify || delegate.loadError != nil {
                break
            }
            // 页面还是空壳（JS 未渲染完）时不计干净节拍，继续等后面的节拍；
            // 仅当出现实质内容/搜索入口/链接后才提前退出。
            if snapshot.isBlank {
                cleanTicks = 0
                continue
            }
            cleanTicks += 1
            // 连续两个节拍无挑战/无验证/无错误且有内容，即判可连接，提前退出不空等。
            if cleanTicks >= 2 {
                break
            }
        }

        let latency = Int(Date().timeIntervalSince(start) * 1000)

        webView.stopLoading()
        webView.removeFromSuperview()
        active.removeValue(forKey: mirror.id)

        if snapshot.hasChallenge {
            return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "挑战/过载页", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.hasVerify {
            return ProbeResult(mirrorId: mirror.id, status: .verifying, reason: "需过 JS 验证", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if let err = delegate.loadError {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: err, latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.isBlank {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "页面空白，未渲染出内容", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        return ProbeResult(mirrorId: mirror.id, status: .good, reason: "可连接", latencyMs: latency, pageTitle: snapshot.pageTitle)
    }

    private func evaluateSnapshot(_ webView: WKWebView) async -> Snapshot {
        let js = """
        (function(){
          var body = document.body ? (document.body.innerText || '') : '';
          var html = document.documentElement ? document.documentElement.innerHTML : '';
          var pageTitle = document.title || '';
          var hasChallenge = /just a moment|overloaded|may be a robot|bot servers|access denied/i.test(body);
          var hasVerify = /访问验证|正在验证您的浏览器|WAIT_MS|crypto\\.subtle/.test(html);
          var text = body.replace(/\\s+/g, '');
          var inputs = document.querySelectorAll('input,form,button,select').length;
          var links = document.querySelectorAll('a[href]').length;
          // 文本极少、又没有搜索入口/按钮、也几乎没有链接，视为空壳页面（JS 未渲染或站点失效）。
          var isBlank = text.length < 15 && inputs === 0 && links < 2;
          return JSON.stringify({ pageTitle: pageTitle, hasChallenge: hasChallenge, hasVerify: hasVerify, isBlank: isBlank });
        })();
        """

        return await withCheckedContinuation { cont in
            webView.evaluateJavaScript(js) { result, _ in
                var snapshot = Snapshot(pageTitle: "", hasChallenge: false, hasVerify: false, isBlank: false)
                if let str = result as? String,
                   let data = str.data(using: .utf8),
                   let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    snapshot.pageTitle = (dict["pageTitle"] as? String) ?? ""
                    snapshot.hasChallenge = (dict["hasChallenge"] as? Bool) ?? false
                    snapshot.hasVerify = (dict["hasVerify"] as? Bool) ?? false
                    snapshot.isBlank = (dict["isBlank"] as? Bool) ?? false
                }
                cont.resume(returning: snapshot)
            }
        }
    }
}
