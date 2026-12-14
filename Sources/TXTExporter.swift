import Foundation

/// 把本地导出的 HTML 抽成纯文本，用于另存 TXT / 分享给阅读软件。
enum TXTExporter {

    /// 把 HTML 抽成纯文本。
    /// - stripHeader: 仅阅读页置 true，去掉 AO3 头部（标题/作者/标签/简介）；导出/分享/投递保留头部。
    static func plainText(from html: String, stripHeader: Bool = false) -> String {
        var s = html
        if stripHeader {
            s = stripHeader(s)
        }
        s = removeTagBlock("head", in: s)
        s = removeTagBlock("script", in: s)
        s = removeTagBlock("style", in: s)

        // 块级标签转换行
        s = s.replacingOccurrences(of: #"<br\s*/?>"#, with: "\n", options: .regularExpression)
        s = s.replacingOccurrences(
            of: #"</(p|div|h1|h2|h3|h4|h5|li|blockquote|tr|dd)>"#,
            with: "\n",
            options: .regularExpression
        )

        // 去掉剩余标签
        s = s.replacingOccurrences(of: #"<[^>]*>"#, with: "", options: .regularExpression)

        s = decodeEntities(s)

        // 压缩多余空行
        s = s.replacingOccurrences(of: #"\n{3,}"#, with: "\n\n", options: .regularExpression)
        return s.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 生成 `书名-作者.txt`，过滤文件名非法字符。
    static func safeFileName(title: String, author: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|")
        var t = title.components(separatedBy: bad).joined(separator: "")
        var a = author.components(separatedBy: bad).joined(separator: "")
        t = t.trimmingCharacters(in: .whitespacesAndNewlines)
        a = a.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty { t = "未命名" }
        if a.isEmpty { a = "未知作者" }
        return "\(t)-\(a).txt"
    }

    // MARK: - 私有

    /// 砍掉 `#preface` 头部区块，从 `#chapters` 正文容器开始保留；
    /// 没有 `#chapters` 标记的旧格式原样返回，避免误删正文。
    private static func stripHeader(_ s: String) -> String {
        guard let chapRange = s.range(of: "id=\"chapters\"") else { return s }
        let start = s[..<chapRange.lowerBound].lastIndex(of: "<") ?? chapRange.lowerBound
        return String(s[start...])
    }

    private static func removeTagBlock(_ tag: String, in s: String) -> String {
        let pattern = "<\(tag)[^>]*>.*?</\(tag)>"
        guard let regex = try? NSRegularExpression(
            pattern: pattern,
            options: .dotMatchesLineSeparators
        ) else { return s }
        let range = NSRange(s.startIndex..., in: s)
        return regex.stringByReplacingMatches(in: s, range: range, withTemplate: "")
    }

    private static func decodeEntities(_ s: String) -> String {
        var out = s
        let map: [String: String] = [
            "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": "\"",
            "&#39;": "'", "&nbsp;": " ", "&mdash;": "—", "&ndash;": "–"
        ]
        for (key, value) in map {
            out = out.replacingOccurrences(of: key, with: value)
        }

        // 数字实体 &#NNN;
        guard let regex = try? NSRegularExpression(pattern: "&#(\\d+);") else { return out }
        var last = out.startIndex
        var pieces: [String] = []
        regex.enumerateMatches(
            in: out,
            range: NSRange(out.startIndex..., in: out)
        ) { match, _, _ in
            guard let match,
                  let r = Range(match.range(at: 1), in: out),
                  let n = Int(out[r]) else { return }
            pieces.append(String(out[last..<r.lowerBound]))
            pieces.append(String(UnicodeScalar(n) ?? "?"))
            last = r.upperBound
        }
        pieces.append(String(out[last...]))
        return pieces.joined()
    }
}
