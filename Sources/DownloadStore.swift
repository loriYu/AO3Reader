import Foundation

struct DownloadedWork: Identifiable, Codable, Equatable {
    let id: String
    var title: String
    var author: String
    var sourceMirror: String
    var sourceURL: String
    var format: String
    var fileName: String
    var downloadedAt: Date
    var wordCount: Int?
    var chapterCount: Int?
}

struct WorkMeta {
    var title: String
    var author: String
    var sourceMirror: String
    var sourceURL: String
    var wordCount: Int?
    var chapterCount: Int?
}

final class DownloadStore: ObservableObject {
    @Published var works: [DownloadedWork] = []

    private let key = "downloaded.works.v1"
    private let dirName = "Downloads"

    init() {
        load()
    }

    private var dirURL: URL {
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return docs.appendingPathComponent(dirName, isDirectory: true)
    }

    func fileURL(for work: DownloadedWork) -> URL {
        dirURL.appendingPathComponent(work.fileName)
    }

    @discardableResult
    func add(html: String, meta: WorkMeta) -> DownloadedWork {
        let id = UUID().uuidString
        let fileName = "\(id).html"
        let fileURL = dirURL.appendingPathComponent(fileName)
        try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)
        try? html.write(to: fileURL, atomically: true, encoding: .utf8)

        let work = DownloadedWork(
            id: id,
            title: meta.title,
            author: meta.author,
            sourceMirror: meta.sourceMirror,
            sourceURL: meta.sourceURL,
            format: "html",
            fileName: fileName,
            downloadedAt: Date(),
            wordCount: meta.wordCount,
            chapterCount: meta.chapterCount
        )
        works.insert(work, at: 0)
        save()
        return work
    }

    func delete(_ work: DownloadedWork) {
        let fileURL = dirURL.appendingPathComponent(work.fileName)
        try? FileManager.default.removeItem(at: fileURL)
        works.removeAll { $0.id == work.id }
        save()
    }

    private func load() {
        guard let data = UserDefaults.standard.data(forKey: key),
              let decoded = try? JSONDecoder().decode([DownloadedWork].self, from: data) else {
            return
        }
        works = decoded
    }

    private func save() {
        if let data = try? JSONEncoder().encode(works) {
            UserDefaults.standard.set(data, forKey: key)
        }
    }

    // MARK: - HTML 元数据解析

    static func parseMeta(html: String, sourceURL: String) -> WorkMeta {
        let title = firstMatch(pattern: #"<h1[^>]*>(.*?)</h1>"#, in: html)
            ?? firstMatch(pattern: #"<title>(.*?)</title>"#, in: html)
            ?? "未命名作品"

        let author = firstMatch(pattern: #"rel="author"[^>]*>(.*?)</a>"#, in: html)
            ?? firstMatch(pattern: #"byline.*?<a[^>]*>(.*?)</a>"#, in: html)
            ?? "未知作者"

        let wordCount: Int? = {
            guard let w = firstMatch(pattern: #"Words:\s*([\d,]+)"#, in: html) else { return nil }
            return Int(w.replacingOccurrences(of: ",", with: ""))
        }()

        let chapterCount: Int? = {
            guard let c = firstMatch(pattern: #"Chapters:\s*([\d/]+)"#, in: html) else { return nil }
            return Int(c.split(separator: "/").first ?? "")
        }()

        let mirror = URL(string: sourceURL)?.host ?? sourceURL

        return WorkMeta(
            title: stripTags(title),
            author: stripTags(author),
            sourceMirror: mirror,
            sourceURL: sourceURL,
            wordCount: wordCount,
            chapterCount: chapterCount
        )
    }

    private static func firstMatch(pattern: String, in html: String) -> String? {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.dotMatchesLineSeparators]) else {
            return nil
        }
        let range = NSRange(location: 0, length: html.utf16.count)
        guard let match = regex.firstMatch(in: html, range: range) else { return nil }
        guard let r = Range(match.range(at: 1), in: html) else { return nil }
        return String(html[r])
    }

    private static func stripTags(_ s: String) -> String {
        s.replacingOccurrences(of: #"<[^>]*>"#, with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
