import Foundation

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

    var id: String { mirrorId }
}

final class ProbeEngine {
    private let session: URLSession

    init() {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 8
        cfg.httpAdditionalHeaders = [
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "Accept": "text/html,application/xhtml+xml"
        ]
        session = URLSession(configuration: cfg)
    }

    func probe(_ mirror: Mirror, query: String) async -> ProbeResult {
        let urlString = Self.searchURL(mirror: mirror, query: query)
        guard let url = URL(string: urlString) else {
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "地址无效", latencyMs: 0)
        }

        let start = Date()
        do {
            let (data, response) = try await session.data(from: url)
            let latency = Int(Date().timeIntervalSince(start) * 1000)
            guard let http = response as? HTTPURLResponse else {
                return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "无响应", latencyMs: latency)
            }

            let body = String(data: data, encoding: .utf8) ?? ""

            // 强拦截信号：Cloudflare 挑战、过载、机器人拦截页
            if http.statusCode == 403 || http.statusCode == 429 || http.statusCode == 502 || http.statusCode == 503 || Self.strongBlocked(body) {
                return ProbeResult(mirrorId: mirror.id, status: .blocked, reason: "挑战/过载页", latencyMs: latency)
            }
            if http.statusCode >= 400 {
                return ProbeResult(mirrorId: mirror.id, status: .failed, reason: "HTTP \(http.statusCode)", latencyMs: latency)
            }

            // 可达但卡在 JS 工作量证明 / 人机验证页（浏览器内等待后可进入）
            if Self.isVerificationInterstitial(body) {
                return ProbeResult(mirrorId: mirror.id, status: .verifying, reason: "需过 JS 验证", latencyMs: latency)
            }

            let titles = Self.extractTitles(body: body)
            let hit = titles.contains { $0.localizedCaseInsensitiveContains(query) }

            if titles.isEmpty {
                return ProbeResult(mirrorId: mirror.id, status: .empty, reason: "可达但无结果", latencyMs: latency)
            }
            return ProbeResult(
                mirrorId: mirror.id,
                status: .good,
                reason: hit ? "命中关键词" : "有结果条目",
                latencyMs: latency,
                firstTitle: titles.first
            )
        } catch {
            let latency = Int(Date().timeIntervalSince(start) * 1000)
            return ProbeResult(mirrorId: mirror.id, status: .failed, reason: error.localizedDescription, latencyMs: latency)
        }
    }

    func probeAll(_ mirrors: [Mirror], query: String) async -> [ProbeResult] {
        await withTaskGroup(of: ProbeResult.self) { group in
            for mirror in mirrors where mirror.enabled {
                group.addTask { await self.probe(mirror, query: query) }
            }
            var out: [ProbeResult] = []
            for await result in group {
                out.append(result)
            }
            return out
        }
    }

    static func searchURL(mirror: Mirror, query: String) -> String {
        let q = query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? query
        let base = mirror.baseUrl.hasSuffix("/") ? String(mirror.baseUrl.dropLast()) : mirror.baseUrl
        return mirror.searchTemplate
            .replacingOccurrences(of: "{base}", with: base)
            .replacingOccurrences(of: "{q}", with: q)
    }

    // 只认强拦截信号；不再用裸 "challenge"/"captcha"，避免命中 Cloudflare 的 /cdn-cgi/challenge-platform 脚本路径
    private static func strongBlocked(_ body: String) -> Bool {
        let lower = body.lowercased()
        let markers = ["just a moment", "overloaded", "may be a robot", "bot servers", "access denied"]
        return markers.contains { lower.contains($0) }
    }

    // 自建 JS 验证 / 工作量证明过渡页
    private static func isVerificationInterstitial(_ body: String) -> Bool {
        if body.contains("访问验证") || body.contains("正在验证您的浏览器") || body.contains("WAIT_MS") {
            return true
        }
        return body.contains("noscript") && body.contains("crypto.subtle")
    }

    private static func extractTitles(body: String) -> [String] {
        var titles: [String] = []
        let patterns = [
            #"<h4[^>]*>\s*<a[^>]*>(.*?)</a>"#,
            #"<a[^>]*>\s*<h4[^>]*>(.*?)</h4>"#,
            #"<li[^>]*class="[^"]*work[^"]*"[^>]*>.*?<a[^>]*>(.*?)</a>"#
        ]
        let fullRange = NSRange(location: 0, length: body.utf16.count)
        for pattern in patterns {
            guard let regex = try? NSRegularExpression(pattern: pattern, options: [.dotMatchesLineSeparators]) else { continue }
            regex.enumerateMatches(in: body, range: fullRange) { match, _, _ in
                if let r = match?.range(at: 1), let range = Range(r, in: body) {
                    let t = stripTags(String(body[range]))
                    if !t.isEmpty { titles.append(t) }
                }
            }
        }
        return Array(Set(titles))
    }

    private static func stripTags(_ s: String) -> String {
        s.replacingOccurrences(of: #"<[^>]*>"#, with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
