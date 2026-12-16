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
    var hasError: Bool
    var isBlank: Bool
}

private final class ProbeNavDelegate: NSObject, WKNavigationDelegate {
    var loadError: String?
    var httpStatus: Int?

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadError = error.localizedDescription
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadError = error.localizedDescription
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = (navigationResponse.response as? HTTPURLResponse) {
            httpStatus = http.statusCode
        }
        decisionHandler(.allow)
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
    // 镜像首屏常先过机器人/JS 挑战，自动通过需要数秒；探测预算给到约 6 秒。
    private let probeBudgetTicks = 12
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

        var snapshot = Snapshot(pageTitle: "", hasChallenge: false, hasVerify: false, hasError: false, isBlank: false)
        var cleanTicks = 0

        for _ in 0..<probeBudgetTicks {
            try? await Task.sleep(nanoseconds: tickIntervalNanos)
            snapshot = await evaluateSnapshot(webView)
            if delegate.loadError != nil { break }
            // 挑战/验证/错误页或暂时空壳都不计干净节拍，继续等后续节拍，让自动验证有时间通过；
            // 只有出现实质内容后才提前退出。
            if snapshot.hasChallenge || snapshot.hasVerify || snapshot.hasError || snapshot.isBlank {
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

        if let err = delegate.loadError {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: err, latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.hasChallenge {
            return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "挑战/过载页", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.hasVerify {
            return ProbeResult(mirrorId: mirror.id, status: .verifying, reason: "机器人验证中，可稍后重试", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if let code = delegate.httpStatus, code >= 400 {
            if code == 429 || (500...599).contains(code) {
                return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "请求过载/配额受限（HTTP \(code)）", latencyMs: latency, pageTitle: snapshot.pageTitle)
            }
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "HTTP \(code) 错误", latencyMs: latency, pageTitle: snapshot.pageTitle)
        }
        if snapshot.hasError {
            return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "过载/错误页，暂不可用", latencyMs: latency, pageTitle: snapshot.pageTitle)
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
          var inputs = document.querySelectorAll('input,form,button,select').length;
          var links = document.querySelectorAll('a[href]').length;
          var text = body.replace(/\\s+/g, '');
          // 封锁/过载壳只认可见文本+标题里的强短语，不扫脚本源码，避免脚本里出现相同单词被误判。
          var shell = body + '\\n' + pageTitle;
          var hasChallenge = /just a moment|overloaded|you have been blocked|access denied|bot servers|may be a robot|attention required/i.test(shell);
          // 强验证容器/脚本标记（CF 挑战、hCaptcha、Turnstile 等），出现在 HTML 结构或脚本里才算。
          var strongVerify = /cf-chl|challenge-platform|h-captcha|turnstile|WAIT_MS|captcha|checking your browser|verify you are/i.test(html);
          // 中文验证提示只认可见文本，且要求是输入/链接极少的壳页，避免厚正文提到“机器人/安全检查”被误判。
          var bodyVerify = /访问验证|正在验证|浏览器验证|注意力验证|安全检查/.test(body);
          var hasVerify = strongVerify || (bodyVerify && inputs <= 2 && links < 3);
          // 服务端错误/过载壳：裸 429 由 HTTP 状态码兜底，这里只认错误页文案/边缘网关特征。
          var hasError = /rate[ _-]?limit|rate_limit_exceeded|quota exceeded|edge function|edgeone|bad gateway|service unavailable|gateway time-?out|\\b50[234]\\b|site visitor|contact the site owner/i.test(shell);
          // 挑战/验证/错误壳本身文字稀少，不计为空白；仅在非拦截前提下才判空壳。
          var isBlank = !hasChallenge && !hasVerify && !hasError && text.length < 15 && inputs === 0 && links < 2;
          return JSON.stringify({ pageTitle: pageTitle, hasChallenge: hasChallenge, hasVerify: hasVerify, hasError: hasError, isBlank: isBlank });
        })();
        """

        return await withCheckedContinuation { cont in
            webView.evaluateJavaScript(js) { result, _ in
                var snapshot = Snapshot(pageTitle: "", hasChallenge: false, hasVerify: false, hasError: false, isBlank: false)
                if let str = result as? String,
                   let data = str.data(using: .utf8),
                   let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    snapshot.pageTitle = (dict["pageTitle"] as? String) ?? ""
                    snapshot.hasChallenge = (dict["hasChallenge"] as? Bool) ?? false
                    snapshot.hasVerify = (dict["hasVerify"] as? Bool) ?? false
                    snapshot.hasError = (dict["hasError"] as? Bool) ?? false
                    snapshot.isBlank = (dict["isBlank"] as? Bool) ?? false
                }
                cont.resume(returning: snapshot)
            }
        }
    }
}
