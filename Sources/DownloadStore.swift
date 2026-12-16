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

    // MARK: 补充元数据（可选字段，兼容旧 v1 存档）
    var fandoms: [String]?
    var relationships: [String]?
    var characters: [String]?
    var generalTags: [String]?
    var rating: String?
    var warnings: [String]?
    var category: [String]?
    var language: String?
    var summary: String?
    var series: String?
    /// 完结 / 连载
    var status: String?

    // MARK: 阅读进度
    /// unread / reading / finished
    var readingStatus: String?
    /// 0...1，相对滚动位置，字号变化后仍可大致还原
    var progressRatio: Double?
    var lastReadAt: Date?
    /// 软删除时间；非 nil 表示在回收站，正文 HTML 保留，可恢复。
    var trashedAt: Date?
    /// 已投递到外部阅读器（Reeden 等）的时间；仅记录我方是否投递过，深链直达取决于外部 App。
    var deliveredAt: Date?
    /// Reeden 侧导入后自分配的内部书号（32 位大写十六进制）。我方无法反推，
    /// 首次投递后由用户回填；回填后直达 `reeden://open_book?id=<id>`，未回填则回落书架。
    var reedenId: String?

    // MARK: FA 私人标记（双份保存：FA 本地库为主，目录这份兜底进备份）
    var fav: Bool?
    var loved: Bool?
    var reread: Bool?
    var hidden: Bool?
    var mainPairOverride: String?
    var customTags: [String]?
    var note: String?
    var ending: String?

    // MARK: 便捷取值
    var fandomsSafe: [String] { fandoms ?? [] }
    var relationshipsSafe: [String] { relationships ?? [] }
    var charactersSafe: [String] { characters ?? [] }
    var generalTagsSafe: [String] { generalTags ?? [] }
    var warningsSafe: [String] { warnings ?? [] }
    var categorySafe: [String] { category ?? [] }
    var ratingSafe: String { rating ?? "" }
    var languageSafe: String { language ?? "" }
    var summarySafe: String { summary ?? "" }
    var seriesSafe: String { series ?? "" }
    var statusSafe: String { status ?? "" }
    var readingStatusSafe: String { readingStatus ?? "unread" }
    var progressRatioSafe: Double { progressRatio ?? 0 }
    var isTrashed: Bool { trashedAt != nil }
    var isDelivered: Bool { deliveredAt != nil }
    var reedenIdSafe: String { reedenId ?? "" }
    var hasReedenId: Bool { !reedenIdSafe.isEmpty }
    var favSafe: Bool { fav ?? false }
    var lovedSafe: Bool { loved ?? false }
    var rereadSafe: Bool { reread ?? false }
    var hiddenSafe: Bool { hidden ?? false }
    var customTagsSafe: [String] { customTags ?? [] }

    /// 展示用阅读状态：有进度但状态仍记未读时，按进度推导为在读/已读。
    var effectiveStatus: String {
        let ratio = progressRatioSafe
        if ratio > 0.97 { return "finished" }
        if ratio > 0.01 && readingStatusSafe == "unread" { return "reading" }
        return readingStatusSafe
    }

    /// 参与书架检索的全部文本
    var searchableText: String {
        [title, author, fandomsSafe.joined(separator: " "),
         relationshipsSafe.joined(separator: " "),
         charactersSafe.joined(separator: " "),
         generalTagsSafe.joined(separator: " "),
         summarySafe]
            .joined(separator: " ")
            .lowercased()
    }
}

struct WorkMeta {
    var title: String
    var author: String
    var sourceMirror: String
    var sourceURL: String
    var wordCount: Int?
    var chapterCount: Int?
    var fandoms: [String]
    var relationships: [String]
    var characters: [String]
    var generalTags: [String]
    var rating: String
    var warnings: [String]
    var category: [String]
    var language: String
    var summary: String
    var series: String
    var status: String
}

final class DownloadStore: ObservableObject {
    @Published var works: [DownloadedWork] = []
    /// 本轮启动是否发生过「旧 TXT 残留 → 回迁 HTML」的修复（供界面触发一次重灌）。
    @Published var reconciledLegacy = false

    private let key = "downloaded.works.v1"
    private let dirName = "Downloads"

    init() {
        ensureDirectory()
        load()
        reconcileLegacyTxt()
        backfillMissingMeta()
        purgeInvalidWorks()
    }

    /// 启动自愈：清理早期兜底误入库的坏记录（站点拦截/错误响应体被当成正文，
    /// 本地文件极短且不含任何 HTML 结构标记）。只清在架作品；回收站保留不动。
    /// 判定口径与 ReaderScreen.plausibleHTML 一致：长度 >40 且含任一正文标记。
    private func purgeInvalidWorks() {
        let markers = ["<html", "<body", "<div", "<article", "<p>", "<h1", "<dl", "<blockquote", "<section"]
        var purged = 0
        for w in activeWorks {
            let url = dirURL.appendingPathComponent(w.fileName)
            guard let html = try? String(contentsOf: url, encoding: .utf8) else {
                // 文件缺失暂保留目录项，交给 repairIfNeeded 修复，避免误删悬挂记录。
                continue
            }
            let lower = html.lowercased()
            let looksHtml = html.count > 40 && markers.contains { lower.contains($0) }
            let stub = DownloadStore.isChallengeStub(html: html, title: w.title)
            if !looksHtml || stub {
                purge(w)
                purged += 1
            }
        }
        if purged > 0 {
            ThermalLog.shared.record("store", "启动自愈清理 \(purged) 条坏记录（非正文/挑战占位/文件缺失）")
        }
    }

    /// 确保正文目录存在。`write(to:)` 不会自动创建父目录，全新设备恢复备份前必须先建目录，
    /// 否则正文写入会整批失败、目录记录也落不下来。
    func ensureDirectory() {
        try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)
    }

    /// 旧版入库的作品只存了标题/作者/字数；启动时扫本地 HTML 重新解析，
    /// 补齐圈子/CP/标签/简介等元数据，不覆盖已有阅读进度与状态。
    private func backfillMissingMeta() {
        var changed = false
        for i in works.indices {
            let w = works[i]
            // 任一标签类字段缺失即补一轮；附加标签单独为空时也重新解析。
            let needBackfill = w.fandomsSafe.isEmpty || w.relationshipsSafe.isEmpty ||
                w.summarySafe.isEmpty || w.generalTagsSafe.isEmpty
            guard needBackfill else {
                continue
            }
            let url = dirURL.appendingPathComponent(w.fileName)
            guard let html = try? String(contentsOf: url, encoding: .utf8), !html.isEmpty else {
                continue
            }
            let meta = DownloadStore.parseMeta(html: html, sourceURL: w.sourceURL)
            works[i].fandoms = meta.fandoms
            works[i].relationships = meta.relationships
            works[i].characters = meta.characters
            if works[i].generalTagsSafe.isEmpty { works[i].generalTags = meta.generalTags }
            works[i].rating = meta.rating
            works[i].warnings = meta.warnings
            works[i].category = meta.category
            works[i].language = meta.language
            works[i].summary = meta.summary
            works[i].series = meta.series
            if works[i].statusSafe.isEmpty { works[i].status = meta.status }
            if works[i].wordCount == nil { works[i].wordCount = meta.wordCount }
            if works[i].chapterCount == nil { works[i].chapterCount = meta.chapterCount }
            changed = true
        }
        if changed { save() }
    }

    /// 旧版本备份/导入曾把正文落成 .txt（纯文本无 AO3 头部，FA 解析不出元数据）。
    /// 同编号的原始 HTML 仍在沙盒时：目录回迁到 HTML、按 HTML 头部重解析元数据，
    /// 并物理删除同主干的 .txt 残留。阅读进度/状态/回收站/投递记录保留不动。
    private func reconcileLegacyTxt() {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(at: dirURL, includingPropertiesForKeys: nil) else { return }
        let names = entries.map { $0.lastPathComponent }
        var changed = false
        for i in works.indices {
            let w = works[i]
            let s = stem(w.fileName)
            let same = names.filter { stem($0) == s }
            guard let htmlName = same.first(where: { $0.lowercased().hasSuffix(".html") }) else { continue }
            let txtName = same.first(where: { $0.lowercased().hasSuffix(".txt") })
            // 删除同主干的 txt 残留。
            if let txtName = txtName, txtName != htmlName {
                try? fm.removeItem(at: dirURL.appendingPathComponent(txtName))
            }
            guard w.fileName != htmlName else { continue }
            let htmlURL = dirURL.appendingPathComponent(htmlName)
            guard let html = try? String(contentsOf: htmlURL, encoding: .utf8), !html.isEmpty else { continue }
            let meta = DownloadStore.parseMeta(html: html, sourceURL: w.sourceURL)
            works[i].fileName = htmlName
            works[i].format = "html"
            if meta.title != "未命名作品" { works[i].title = meta.title }
            if meta.author != "未知作者" { works[i].author = meta.author }
            works[i].fandoms = meta.fandoms
            works[i].relationships = meta.relationships
            works[i].characters = meta.characters
            works[i].generalTags = meta.generalTags
            works[i].rating = meta.rating
            works[i].warnings = meta.warnings
            works[i].category = meta.category
            works[i].language = meta.language
            works[i].summary = meta.summary
            works[i].series = meta.series
            if works[i].statusSafe.isEmpty { works[i].status = meta.status }
            if let wc = meta.wordCount { works[i].wordCount = wc }
            if let cc = meta.chapterCount { works[i].chapterCount = cc }
            changed = true
        }
        reconciledLegacy = changed
        if changed { save() }
    }

    private var dirURL: URL {
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return docs.appendingPathComponent(dirName, isDirectory: true)
    }

    func fileURL(for work: DownloadedWork) -> URL {
        dirURL.appendingPathComponent(work.fileName)
    }

    private func stem(_ name: String) -> String {
        (name as NSString).deletingPathExtension
    }

    /// 目录指向的文件缺失时，若同目录存在同主干（去掉扩展名）的另一后缀文件，自动把目录指过去并回存。
    @discardableResult
    private func repairIfNeeded(_ work: DownloadedWork) -> DownloadedWork {
        let url = fileURL(for: work)
        if FileManager.default.fileExists(atPath: url.path) { return work }
        let s = stem(work.fileName)
        guard let entries = try? FileManager.default.contentsOfDirectory(at: dirURL, includingPropertiesForKeys: nil),
              let sibURL = entries.first(where: { stem($0.lastPathComponent) == s }),
              let i = works.firstIndex(where: { $0.id == work.id }) else { return work }
        let sib = sibURL.lastPathComponent
        works[i].fileName = sib
        save()
        return works[i]
    }

    /// 本地端文件名定位作品；先精确匹配，再按去掉扩展名的主干匹配；并在指向缺失文件时自动修复到现存同主干文件。
    func resolveWork(named file: String) -> DownloadedWork? {
        if let m = works.first(where: { $0.fileName == file }) { return repairIfNeeded(m) }
        let s = stem(file)
        guard let m = works.first(where: { stem($0.fileName) == s }) else { return nil }
        return repairIfNeeded(m)
    }

    /// 把 FA 库里生效的展示书名/作者（含人工 override）回写到我方目录。
    /// 按版本文件名精确或主干匹配；只覆盖非空值，返回被改动的作品 id。
    @discardableResult
    func applyFaMeta(files: [String], title: String, authors: String) -> [String] {
        let t = title.trimmingCharacters(in: .whitespacesAndNewlines)
        let a = authors.trimmingCharacters(in: .whitespacesAndNewlines)
        var changed: [String] = []
        for f in files {
            let s = stem(f)
            guard let i = works.firstIndex(where: { $0.fileName == f || stem($0.fileName) == s }) else { continue }
            var did = false
            if !t.isEmpty && t != "未命名作品" && works[i].title != t { works[i].title = t; did = true }
            if !a.isEmpty && works[i].author != a { works[i].author = a; did = true }
            if did && !changed.contains(works[i].id) { changed.append(works[i].id) }
        }
        if !changed.isEmpty { save() }
        return changed
    }

    /// 接收 FA 前端回传的私人标记，按版本文件名精确/主干匹配合并，用于目录双份保存。
    /// 字典键：f 文件名；fav/loved/reread/hidden 布尔；mainPair 主 CP 覆盖；tags 自定义标签；note 读后感；ending 结局。
    func applyFaMarks(items: [[String: Any]]) {
        var changed = false
        for it in items {
            let file = (it["f"] as? String) ?? ""
            guard !file.isEmpty else { continue }
            let s = stem(file)
            guard let i = works.firstIndex(where: { $0.fileName == file || stem($0.fileName) == s }) else { continue }
            if let v = it["fav"] as? Bool { works[i].fav = v; changed = true }
            if let v = it["loved"] as? Bool { works[i].loved = v; changed = true }
            if let v = it["reread"] as? Bool { works[i].reread = v; changed = true }
            if let v = it["hidden"] as? Bool { works[i].hidden = v; changed = true }
            if let v = it["mainPair"] as? String { works[i].mainPairOverride = v; changed = true }
            if let v = it["tags"] as? [String] { works[i].customTags = v; changed = true }
            if let v = it["note"] as? String { works[i].note = v; changed = true }
            if let v = it["ending"] as? String { works[i].ending = v; changed = true }
            if let cv = it["complete"] {
                if let b = cv as? Bool { works[i].status = b ? "完结" : "连载"; changed = true }
                else if cv is NSNull { works[i].status = nil; changed = true }
            }
        }
        if changed { save() }
    }

    @discardableResult
    func add(html: String, meta: WorkMeta) -> DownloadedWork {
        upsert(html: html, meta: meta, fallbackTitle: nil)
    }

    // MARK: - 导入去重（按标题+作者命中旧条目，覆盖正文并保留手工标记）

    /// 规范化书名/作者用于匹配：去空白、去括号后缀（如"原著向"）、小写。
    private static func normKey(_ s: String) -> String {
        var t = s.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        t = t.replacingOccurrences(of: #"\s+"#, with: "", options: .regularExpression)
        t = t.replacingOccurrences(of: #"[（(][^）)]*[）)]"#, with: "", options: .regularExpression)
        return t
    }

    /// 在架（非回收站）条目里按规范化标题+作者查找；作者缺失时只按标题匹配。
    private func findExisting(title: String, author: String) -> Int? {
        let nt = Self.normKey(title)
        guard nt.count >= 2 else { return nil }
        let na = Self.normKey(author)
        let hasAuthor = !na.isEmpty && na != Self.normKey("未知作者")
        return works.firstIndex { w in
            guard w.trashedAt == nil else { return false }
            if Self.normKey(w.title) != nt { return false }
            if hasAuthor { return Self.normKey(w.author) == na }
            return true
        }
    }

    /// 共用入库：命中旧条目则覆盖正文文件、刷新元数据，保留手工标记与阅读状态；未命中才新建。
    @discardableResult
    private func upsert(html: String, meta: WorkMeta, fallbackTitle: String?) -> DownloadedWork {
        try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)
        let id = UUID().uuidString
        let fileName = "\(id).html"
        let fileURL = dirURL.appendingPathComponent(fileName)
        try? html.write(to: fileURL, atomically: true, encoding: .utf8)

        var title = meta.title
        if title == "未命名作品", let fb = fallbackTitle, !fb.isEmpty { title = fb }
        let author = meta.author

        if let i = findExisting(title: title, author: author) {
            var w = works[i]
            // 清掉旧正文文件，目录指向新文件
            try? FileManager.default.removeItem(at: dirURL.appendingPathComponent(w.fileName))
            // 覆盖元数据
            w.title = title
            w.author = author
            w.sourceMirror = meta.sourceMirror
            w.sourceURL = meta.sourceURL
            w.format = "html"
            w.downloadedAt = Date()
            w.wordCount = meta.wordCount
            w.chapterCount = meta.chapterCount
            w.fandoms = meta.fandoms
            w.relationships = meta.relationships
            w.characters = meta.characters
            w.generalTags = meta.generalTags
            w.rating = meta.rating
            w.warnings = meta.warnings
            w.category = meta.category
            w.language = meta.language
            w.summary = meta.summary
            w.series = meta.series
            w.status = meta.status
            w.fileName = fileName
            // 刻意保留：mainPairOverride / customTags / note / ending / fav / loved /
            // reread / hidden / readingStatus / progressRatio / lastReadAt / reedenId / deliveredAt
            works[i] = w
            save()
            return w
        }

        let work = DownloadedWork(
            id: id,
            title: title,
            author: author,
            sourceMirror: meta.sourceMirror,
            sourceURL: meta.sourceURL,
            format: "html",
            fileName: fileName,
            downloadedAt: Date(),
            wordCount: meta.wordCount,
            chapterCount: meta.chapterCount,
            fandoms: meta.fandoms,
            relationships: meta.relationships,
            characters: meta.characters,
            generalTags: meta.generalTags,
            rating: meta.rating,
            warnings: meta.warnings,
            category: meta.category,
            language: meta.language,
            summary: meta.summary,
            series: meta.series,
            status: meta.status,
            readingStatus: "unread",
            progressRatio: nil,
            lastReadAt: nil
        )
        works.insert(work, at: 0)
        save()
        return work
    }

    /// 在架作品（回收站之外）。
    var activeWorks: [DownloadedWork] { works.filter { $0.trashedAt == nil } }
    /// 回收站作品，按删除时间倒序。
    var trashedWorks: [DownloadedWork] {
        works.filter { $0.trashedAt != nil }
            .sorted { ($0.trashedAt ?? .distantPast) > ($1.trashedAt ?? .distantPast) }
    }

    /// 软删除：移入回收站，保留本地 HTML，可恢复。
    func moveToTrash(_ work: DownloadedWork) {
        guard let i = works.firstIndex(where: { $0.id == work.id }) else { return }
        works[i].trashedAt = Date()
        save()
    }

    /// 记录已投递到外部阅读器（由我方触发投递时调用；外部 App 是否真正收录不在我方回执范围）。
    func markDelivered(_ work: DownloadedWork) {
        guard let i = works.firstIndex(where: { $0.id == work.id }) else { return }
        works[i].deliveredAt = Date()
        save()
    }

    /// 回填 / 清除 Reeden 内部书号。空串视为清除；自动从粘贴的完整链接里抽取 32 位十六进制。
    func setReedenId(_ raw: String?, for workId: String) {
        guard let i = works.firstIndex(where: { $0.id == workId }) else { return }
        works[i].reedenId = DownloadStore.normalizeReedenId(raw)
        save()
    }

    /// 归一化 Reeden 书号：优先匹配 32 位十六进制（兼容整段 `reeden://open_book?id=...` 链接），
    /// 找不到则原样去空白并大写；空串返回 nil。
    static func normalizeReedenId(_ raw: String?) -> String? {
        let trimmed = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        if let range = trimmed.range(of: #"[0-9A-Fa-f]{32}"#, options: .regularExpression) {
            return String(trimmed[range]).uppercased()
        }
        return trimmed.uppercased()
    }

    /// 从回收站恢复到书架。
    func restore(_ work: DownloadedWork) {
        guard let i = works.firstIndex(where: { $0.id == work.id }) else { return }
        works[i].trashedAt = nil
        works = works
        save()
    }

    /// 一键恢复回收站全部作品。
    func restoreAll() {
        for i in works.indices { works[i].trashedAt = nil }
        works = works
        save()
    }

    /// 彻底删除：清掉本地 HTML 并移除记录，不可恢复。
    func purge(_ work: DownloadedWork) {
        let fileURL = dirURL.appendingPathComponent(work.fileName)
        try? FileManager.default.removeItem(at: fileURL)
        works.removeAll { $0.id == work.id }
        save()
    }

    /// 一键清空回收站：永久删除回收站全部作品的本地文件与记录。
    func purgeAllTrash() {
        for w in works where w.trashedAt != nil {
            try? FileManager.default.removeItem(at: dirURL.appendingPathComponent(w.fileName))
        }
        works.removeAll { $0.trashedAt != nil }
        save()
    }

    /// 兼容旧调用：等价于彻底删除。
    func delete(_ work: DownloadedWork) { purge(work) }

    // MARK: - 本地重复记录归并

    /// 重复归并报告。
    struct DedupeReport: Equatable {
        var groups: Int            // 命中的重复组数
        var removed: Int           // 移除的冗余记录数
        var removedTitles: [String]
    }

    /// 正本优先级：HTML 优先、元数据更全、字数更多、有进度/最近阅读、下载更晚。
    private static func dupScore(_ w: DownloadedWork) -> Int {
        var score = 0
        if w.format.lowercased() == "html" { score += 100 }
        score += w.fandomsSafe.count + w.relationshipsSafe.count + w.charactersSafe.count
        score += w.summarySafe.isEmpty ? 0 : 5
        score += w.wordCount ?? 0
        if w.progressRatioSafe > 0.01 { score += 20 }
        if w.lastReadAt != nil { score += 10 }
        if w.downloadedAt > .distantPast { score += 1 }
        return score
    }

    /// 把冗余副本上的手工标记/进度回填到正本（正本已有值不覆盖）。
    private static func mergeMarks(into kept: inout DownloadedWork, from extra: DownloadedWork) {
        if (kept.mainPairOverride ?? "").isEmpty { kept.mainPairOverride = extra.mainPairOverride }
        if kept.customTagsSafe.isEmpty, !extra.customTagsSafe.isEmpty { kept.customTags = extra.customTags }
        if (kept.note ?? "").isEmpty { kept.note = extra.note }
        if (kept.ending ?? "").isEmpty { kept.ending = extra.ending }
        if extra.favSafe { kept.fav = true }
        if extra.lovedSafe { kept.loved = true }
        if extra.rereadSafe { kept.reread = true }
        if extra.hiddenSafe { kept.hidden = true }
        if (kept.progressRatio ?? 0) < (extra.progressRatio ?? 0) { kept.progressRatio = extra.progressRatio }
        if (kept.lastReadAt ?? .distantPast) < (extra.lastReadAt ?? .distantPast) { kept.lastReadAt = extra.lastReadAt }
        if !kept.hasReedenId, extra.hasReedenId { kept.reedenId = extra.reedenId }
        if kept.deliveredAt == nil, extra.deliveredAt != nil { kept.deliveredAt = extra.deliveredAt }
    }

    /// 扫描在架重复/多版本记录：规范化标题+作者同组即视为同一作品，只留一份正本，
    /// 其余版本记录与本地文件一并删除。作者缺失时只按标题分组。
    /// apply=false 只统计命中；apply=true 归并正本、删除冗余与孤儿文件。
    @discardableResult
    func dedupeLocal(apply: Bool) -> DedupeReport {
        let act = activeWorks
        var byKey: [String: [DownloadedWork]] = [:]
        for w in act {
            let nt = Self.normKey(w.title)
            guard nt.count >= 2 else { continue }
            let na = Self.normKey(w.author)
            let hasAuthor = !na.isEmpty && na != Self.normKey("未知作者")
            let key = nt + "|" + (hasAuthor ? na : "")
            byKey[key, default: []].append(w)
        }

        var groups = 0
        var removableIds = Set<String>()
        var removedTitles: [String] = []
        var keptById: [String: DownloadedWork] = [:]

        for items in byKey.values where items.count > 1 {
            let sorted = items.sorted { Self.dupScore($0) > Self.dupScore($1) }
            var merged = sorted[0]
            for extra in sorted.dropFirst() {
                Self.mergeMarks(into: &merged, from: extra)
                removableIds.insert(extra.id)
                removedTitles.append(extra.title)
            }
            keptById[merged.id] = merged
            groups += 1
        }

        guard apply, !removableIds.isEmpty else {
            return DedupeReport(groups: groups, removed: removableIds.count, removedTitles: removedTitles)
        }

        for (id, merged) in keptById {
            if let i = works.firstIndex(where: { $0.id == id }) { works[i] = merged }
        }
        for w in works where removableIds.contains(w.id) {
            try? FileManager.default.removeItem(at: dirURL.appendingPathComponent(w.fileName))
        }
        works.removeAll { removableIds.contains($0.id) }
        save()
        purgeOrphanFiles()
        return DedupeReport(groups: groups, removed: removableIds.count, removedTitles: removedTitles)
    }

    /// 删除 Downloads 目录里没有任何在架/回收站记录引用的残留文件（不含子目录）。
    private func purgeOrphanFiles() {
        let referenced = Set(works.map { $0.fileName })
        guard let entries = try? FileManager.default.contentsOfDirectory(at: dirURL, includingPropertiesForKeys: nil) else { return }
        for url in entries {
            var isDir: ObjCBool = false
            FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir)
            guard !isDir.boolValue, !referenced.contains(url.lastPathComponent) else { continue }
            try? FileManager.default.removeItem(at: url)
        }
    }


    /// 备份恢复：按 id  upsert 在库作品；不恢复回收站与投递状态。
    func restoreWorks(_ works: [DownloadedWork]) {
        ensureDirectory()
        for w in works {
            if let i = self.works.firstIndex(where: { $0.id == w.id }) {
                self.works[i] = w
            } else {
                self.works.append(w)
            }
        }
        save()
    }

    // MARK: - 阅读进度

    /// 打开作品时：未读 → 在读。
    func markReading(id: String) {
        guard let i = works.firstIndex(where: { $0.id == id }) else { return }
        if works[i].readingStatusSafe == "unread" {
            works[i].readingStatus = "reading"
            works[i].lastReadAt = Date()
            save()
        }
    }

    /// 记录滚动进度；ratio > 0.97 视为读完。
    func updateProgress(id: String, ratio: Double) {
        guard let i = works.firstIndex(where: { $0.id == id }) else { return }
        let clamped = min(1, max(0, ratio))
        works[i].progressRatio = clamped
        works[i].lastReadAt = Date()
        let current = works[i].readingStatusSafe
        if clamped > 0.97 {
            works[i].readingStatus = "finished"
        } else if current == "unread" {
            works[i].readingStatus = "reading"
        }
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

    /// 识别反爬/挑战占位页：正文需浏览器执行 JS 绕过挑战后才注入，
    /// 拿到的只是「请启用 JavaScript 并刷新此页面」这类壳，不含作品正文与元数据。
    /// 命中即视为非正文，不应入库；启动自愈也据此清掉误存的伪记录。
    static func isChallengeStub(html: String, title: String = "") -> Bool {
        let lower = html.lowercased()
        let stubMarkers = [
            "请启用 javascript", "启用 javascript", "enable javascript",
            "javascript is disabled", "刷新此页面", "refresh this page",
            "请启用浏览器", "please enable javascript",
        ]
        if stubMarkers.contains(where: { lower.contains($0) }) { return true }
        let t = title.lowercased()
        if t.contains("请启用 javascript") || t.contains("enable javascript") || t.contains("刷新此页面") { return true }
        return false
    }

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

        var chapterCount: Int?
        var chapterTotal: Int?
        if let regex = try? NSRegularExpression(pattern: #"Chapters:\s*(\d+)\s*/\s*(\d+)"#),
           let match = regex.firstMatch(in: html, range: NSRange(location: 0, length: html.utf16.count)),
           let r1 = Range(match.range(at: 1), in: html),
           let r2 = Range(match.range(at: 2), in: html) {
            chapterCount = Int(html[r1])
            chapterTotal = Int(html[r2])
        } else if let c = firstMatch(pattern: #"Chapters:\s*([\d/]+)"#, in: html) {
            chapterCount = Int(c.split(separator: "/").first ?? "")
        }

        // ---- 标签 dl ----
        var fandoms: [String] = []
        var relationships: [String] = []
        var characters: [String] = []
        var generalTags: [String] = []
        var rating = ""
        var warnings: [String] = []
        var category: [String] = []
        var language = ""
        var series = ""
        var completedDate: String?

        if let block = firstMatch(pattern: #"<dl class="tags">(.*?)</dl>"#, in: html) {
            let pairRegex = try? NSRegularExpression(
                pattern: #"<dt>\s*([^:]+):\s*</dt>\s*<dd>(.*?)</dd>"#,
                options: [.dotMatchesLineSeparators]
            )
            let range = NSRange(location: 0, length: block.utf16.count)
            pairRegex?.enumerateMatches(in: block, range: range) { match, _, _ in
                guard let match,
                      let labelR = Range(match.range(at: 1), in: block),
                      let ddR = Range(match.range(at: 2), in: block) else { return }
                let label = block[labelR].trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                let dd = String(block[ddR])
                let items = ddItems(dd)
                switch label {
                case "rating":
                    rating = items.first ?? ""
                case "archive warning", "warnings", "warning":
                    warnings = items
                case "category", "categories":
                    category = items
                case "fandom", "fandoms":
                    fandoms = items.map { $0.replacingOccurrences(of: #"\s*-\s*Fandom$"#, with: "", options: .regularExpression) }
                case "relationships", "relationship":
                    relationships = items
                case "characters", "character":
                    characters = items
                case "tags", "additional tags", "freeform tags", "freeforms":
                    generalTags = items
                case "language":
                    language = stripTags(dd)
                case "series":
                    series = items.first ?? stripTags(dd)
                case "stats":
                    completedDate = firstMatch(pattern: #"Completed:\s*([^\n<]+)"#, in: dd)
                default:
                    break
                }
            }
        }

        // ---- 简介：#chapters 之前的第一个 blockquote（userstuff / summary 块）----
        // 兼容导出文件块 userstuff 与详情页块 userstuff summary / summary 等附加 class。
        let summaryPattern = #"<blockquote class="(?:userstuff|summary)[^"]*">(.*?)</blockquote>"#
        var summary = ""
        if let chapterIdx = html.range(of: #"id="chapters""#, options: .regularExpression) {
            let prefix = String(html[..<chapterIdx.lowerBound])
            summary = stripTags(firstMatch(pattern: summaryPattern, in: prefix) ?? "")
        }
        if summary.isEmpty {
            summary = stripTags(firstMatch(pattern: summaryPattern, in: html) ?? "")
        }

        // ---- 完结状态 ----
        var status = "连载"
        if completedDate != nil {
            status = "完结"
        } else if let cur = chapterCount, let total = chapterTotal, cur >= total {
            status = "完结"
        } else if stripTags(title).contains("完结") {
            status = "完结"
        }

        let mirror = URL(string: sourceURL)?.host ?? sourceURL

        return WorkMeta(
            title: stripTags(title),
            author: stripTags(author),
            sourceMirror: mirror,
            sourceURL: sourceURL,
            wordCount: wordCount,
            chapterCount: chapterCount,
            fandoms: fandoms,
            relationships: relationships,
            characters: characters,
            generalTags: generalTags,
            rating: rating,
            warnings: warnings,
            category: category,
            language: language,
            summary: summary,
            series: series,
            status: status
        )
    }

    // MARK: - TXT（AO3 纯文本导出）元数据解析

    /// AO3 导出的 .txt 是纯文本头：标签行后跟值行，如 `Rating:` 下一行 `Mature`。
    /// 本解析器只认这套固定排版，提取出与 HTML 头一致的 WorkMeta；提取不到的字段留空/兜底。
    static func parseMeta(txt: String, sourceURL: String) -> WorkMeta {
        let lines = txt.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }

        var title = ""
        var author = ""
        var finalSourceURL = sourceURL
        var rating = ""
        var warnings: [String] = []
        var category: [String] = []
        var fandoms: [String] = []
        var relationships: [String] = []
        var characters: [String] = []
        var generalTags: [String] = []
        var language = ""
        var series = ""
        var summary = ""
        var wordCount: Int?
        var chapterCount: Int?
        var chapterTotal: Int?

        if let url = firstMatch(pattern: #"(https?://[^\s]+)"#, in: txt) {
            finalSourceURL = url
        }

        var cnSummaryLines: [String] = []
        var enSummaryLines: [String] = []
        // "" 不在摘要内；"cn" 中文头段；"en" 英文 Summary 段。
        var summaryKind = ""
        var titleCandidate = ""

        func appendSummary(_ text: String) {
            let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty else { return }
            if summaryKind == "en" { enSummaryLines.append(t) }
            else if summaryKind == "cn" { cnSummaryLines.append(t) }
        }

        for (index, line) in lines.enumerated() {
            // 作者行：`by <name>`，出现时把作者行之前的候选固化为标题（避免被文末页脚行覆盖）。
            if let am = firstMatch(pattern: #"^by\s+(.+)$"#, in: line) {
                author = am
                if title.isEmpty { title = titleCandidate }
                summaryKind = ""
                continue
            }

            // 拆出标签与同行值；兼容半角 `:` 与全角 `：`，兼容 `Rating:` 换行取值 与 `Words: 89,180` 同行取值。
            let label: String
            let inlineValue: String
            if let colon = line.firstIndex(of: ":") ?? line.firstIndex(of: "：") {
                label = String(line[..<colon])
                inlineValue = String(line[line.index(after: colon)...])
                    .trimmingCharacters(in: .whitespacesAndNewlines)
            } else {
                label = line
                inlineValue = ""
            }
            let trimmedLabel = label.trimmingCharacters(in: .whitespacesAndNewlines)
            let labelKey = trimmedLabel.lowercased()

            // 中文整理头（部分 TXT 在 AO3 英文头前另附一段中文书目信息）。
            switch trimmedLabel {
            case "书名", "标题", "作品名":
                title = inlineValue
                titleCandidate = inlineValue
                summaryKind = ""
                continue
            case "作者", "作者名":
                author = inlineValue
                summaryKind = ""
                continue
            case "简介", "内容简介", "文案":
                if summaryKind == "" { summaryKind = "cn" }
                appendSummary(inlineValue)
                continue
            case "预警", "警告", "避雷":
                appendSummary("\(trimmedLabel)：\(inlineValue)")
                continue
            case "标签", "标签名", "附加标签":
                generalTags = splitItems(inlineValue)
                summaryKind = ""
                continue
            default:
                break
            }
            if line == "【简介】" || line == "[简介]" {
                summaryKind = "cn"
                continue
            }

            // 命中标签行：同行冒号后有值用同行，否则取紧随其后的非空行（摘要例外，按多行收集）。
            if let key = txtLabelKey(labelKey) {
                let nextValue = lines.dropFirst(index + 1).first ?? ""
                let value = !inlineValue.isEmpty ? inlineValue : nextValue
                switch key {
                case "rating":
                    rating = value
                case "archive warning", "warnings", "warning":
                    warnings = splitItems(value)
                case "category", "categories":
                    category = splitItems(value)
                case "fandom", "fandoms":
                    fandoms = splitItems(value).map { stripFandomSuffix($0) }
                case "relationship", "relationships":
                    relationships = splitItems(value).map { stripRelationshipSuffix($0) }
                case "character", "characters":
                    characters = splitItems(value).map { stripCharacterSuffix($0) }
                case "additional tags", "freeform tags", "tags", "freeforms":
                    generalTags = splitItems(value).map { stripFreeformSuffix($0) }
                case "language":
                    language = value
                case "series":
                    series = value
                case "words":
                    if let w = firstMatch(pattern: #"([\d,]+)"#, in: value) {
                        wordCount = Int(w.replacingOccurrences(of: ",", with: ""))
                    }
                case "chapters":
                    let nums = splitChapters(value)
                    chapterCount = nums.0
                    chapterTotal = nums.1
                case "summary":
                    summaryKind = "en"
                default:
                    break
                }
                // 除 Summary 外，其它标签键行结束当前摘要段。
                if key != "summary" { summaryKind = "" }
                continue
            }

            if summaryKind != "" {
                // 摘要收集到章节/备注/下一个标签为止。
                if txtIsSectionBreak(line) {
                    summaryKind = ""
                } else if txtIsStructural(line) || line == title || line == titleCandidate {
                    // 标题重复行、署名、链接等结构行不进摘要。
                    summaryKind = ""
                } else if summaryKind == "en", !cnSummaryLines.isEmpty {
                    // 英文简介以中文简介为基准收口：出现第一行不属于中文简介的内容即视为正文，停止收集。
                    let cnSet = Set(cnSummaryLines.map { normalizeSummaryLine($0) })
                    if cnSet.contains(normalizeSummaryLine(line)) {
                        appendSummary(line)
                    } else {
                        summaryKind = ""
                    }
                } else {
                    appendSummary(line)
                }
                continue
            }

            // 标题候选：跳过 Preface、源链接、标签值之外的结构性词。
            if !txtIsStructural(line) {
                titleCandidate = line
            }
        }

        let enSummary = enSummaryLines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        let cnSummary = cnSummaryLines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        summary = enSummary.isEmpty ? cnSummary : enSummary
        if title.isEmpty { title = titleCandidate }

        // 兜底：Stats 合并行（`Published: ... Words: 10,928 Chapters: 1/1`）标签不是 Words/Chapters，
        // 循环内未命中时，对整段文本再正则提取一次字数与章节。
        if wordCount == nil,
           let w = firstMatch(pattern: #"Words:\s*([\d,]+)"#, in: txt) {
            wordCount = Int(w.replacingOccurrences(of: ",", with: ""))
        }
        if chapterCount == nil,
           let c = firstMatch(pattern: #"Chapters:\s*(\d+)\s*/\s*(\d+|\?)"#, in: txt) {
            let nums = splitChapters(c)
            chapterCount = nums.0
            chapterTotal = nums.1
        }

        var status = "连载"
        if let total = chapterTotal, let cur = chapterCount, cur >= total {
            status = "完结"
        }

        let mirror = URL(string: finalSourceURL)?.host ?? finalSourceURL

        return WorkMeta(
            title: title.isEmpty ? "未命名作品" : title,
            author: author.isEmpty ? "未知作者" : author,
            sourceMirror: mirror,
            sourceURL: finalSourceURL,
            wordCount: wordCount,
            chapterCount: chapterCount,
            fandoms: fandoms,
            relationships: relationships,
            characters: characters,
            generalTags: generalTags,
            rating: rating,
            warnings: warnings,
            category: category,
            language: language,
            summary: summary,
            series: series,
            status: status
        )
    }

    /// 把纯文本标签行归一到内部键；不识别返回 nil。
    private static func txtLabelKey(_ label: String) -> String? {
        switch label {
        case "rating", "archive warning", "archive warnings", "warnings", "warning",
             "category", "categories", "fandom", "fandoms",
             "relationship", "relationships", "character", "characters",
             "additional tags", "freeform tags", "tags", "freeforms",
             "language", "series", "words", "chapters", "summary", "stats",
             "published", "updated", "notes", "status":
            return label
        default:
            return nil
        }
    }

    /// 逗号拆分标签，去空白与空项。
    private static func splitItems(_ value: String) -> [String] {
        value.components(separatedBy: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
    }

    /// 摘要行归一化：去掉所有空白，便于中英简介行比对。
    private static func normalizeSummaryLine(_ s: String) -> String {
        s.components(separatedBy: .whitespacesAndNewlines).joined()
    }

    /// 去掉 AO3 标签值里的 ` - Fandom` 后缀。
    private static func stripFandomSuffix(_ s: String) -> String {
        s.replacingOccurrences(of: #"\s*-\s*Fandom$"#, with: "", options: .regularExpression)
    }

    /// 去掉 AO3 标签值里的 ` - Relationship` 后缀。
    private static func stripRelationshipSuffix(_ s: String) -> String {
        s.replacingOccurrences(of: #"\s*-\s*Relationship$"#, with: "", options: .regularExpression)
    }

    /// 去掉 AO3 标签值里的 ` - Character` 后缀。
    private static func stripCharacterSuffix(_ s: String) -> String {
        s.replacingOccurrences(of: #"\s*-\s*Character$"#, with: "", options: .regularExpression)
    }

    /// 去掉 AO3 附加标签值里的 ` - Freeform` 后缀。
    private static func stripFreeformSuffix(_ s: String) -> String {
        s.replacingOccurrences(of: #"\s*-\s*Freeform$"#, with: "", options: .regularExpression)
    }

    /// 解析 `Chapters: 20/?` 这类值；分母为 ? 时返回 nil。
    private static func splitChapters(_ value: String) -> (Int?, Int?) {
        let cur = firstMatch(pattern: #"^(\d+)"#, in: value).flatMap { Int($0) }
        var total: Int?
        if let m = firstMatch(pattern: #"/\s*(\d+)"#, in: value) { total = Int(m) }
        return (cur, total)
    }

    /// 摘要段落结束的结构性行（章节、备注、统计、标签）。
    private static func txtIsSectionBreak(_ line: String) -> Bool {
        let lower = line.lowercased()
        if lower.hasPrefix("chapter ") || lower == "notes" || lower.hasPrefix("notes") { return true }
        if lower.hasPrefix("published:") || lower.hasPrefix("updated:") || lower.hasPrefix("words:") { return true }
        return txtLabelKey(lower.replacingOccurrences(of: ":", with: "")) != nil
    }

    /// 标题候选需要跳过的结构性/非作品名行。
    private static func txtIsStructural(_ line: String) -> Bool {
        let lower = line.lowercased()
        if lower == "preface" { return true }
        if lower.hasPrefix("posted originally") { return true }
        if lower.hasPrefix("http") { return true }
        if lower == "summary" || lower == "notes" { return true }
        if txtLabelKey(lower.replacingOccurrences(of: ":", with: "")) != nil { return true }
        return false
    }

    /// HTML 文本转义。
    private static func esc(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }

    /// 用解析出的元数据拼一段 AO3 风格 `#preface` 头（标题/作者/标签/简介/字数章节），
    /// 让 FA 阅读器按网页下载同一套选择器解析出卡片，而不是回退到文件名。
    private static func prefaceHtml(_ m: WorkMeta) -> String {
        var dt: [String] = []
        func add(_ k: String, _ v: String) {
            let vv = v.trimmingCharacters(in: .whitespacesAndNewlines)
            if !vv.isEmpty { dt.append("<dt>\(esc(k)):</dt><dd>\(esc(vv))</dd>") }
        }
        add("Rating", m.rating)
        add("Archive Warning", m.warnings.joined(separator: ", "))
        add("Category", m.category.joined(separator: ", "))
        add("Fandom", m.fandoms.joined(separator: ", "))
        add("Relationship", m.relationships.joined(separator: ", "))
        add("Characters", m.characters.joined(separator: ", "))
        add("Additional Tags", m.generalTags.joined(separator: ", "))
        add("Language", m.language)
        var stats = ""
        if let w = m.wordCount { stats += "Words: \(w)" }
        if let c = m.chapterCount {
            stats += (stats.isEmpty ? "" : " ") + "Chapters: \(c)"
        }
        if !stats.isEmpty { add("Stats", stats) }

        let tags = dt.isEmpty ? "" : "<dl class=\"tags\">\(dt.joined(separator: ""))</dl>"
        let byline = (m.author.isEmpty || m.author == "未知作者")
            ? "" : "<p class=\"byline\">by \(esc(m.author))</p>"
        let summary = m.summary.isEmpty ? "" : "<div class=\"summary\"><p>\(esc(m.summary))</p></div>"
        let title = m.title.isEmpty ? "未命名作品" : m.title
        return "<div id=\"preface\"><h1 class=\"title\">\(esc(title))</h1>\(byline)\(tags)\(summary)</div>"
    }

    /// 判断一行是否属于头部结构（标签键/署名/链接/书名作者简介等），不应进入正文。
    private static func isHeaderLine(_ line: String, title: String = "") -> Bool {
        let lower = line.lowercased()
        if lower.hasPrefix("by ") { return true }
        if lower.hasPrefix("posted originally") { return true }
        if lower.hasPrefix("please drop by the archive") { return true }
        if lower.hasPrefix("http") { return true }
        if lower == "preface" || lower == "summary" || lower == "notes" || lower == "end notes" { return true }
        if line == "【简介】" || line == "[简介]" { return true }
        if !title.isEmpty && line == title { return true }
        if let colon = line.firstIndex(of: ":") ?? line.firstIndex(of: "：") {
            let key = String(line[..<colon]).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if txtLabelKey(key) != nil { return true }
            switch key {
            case "书名", "标题", "作品名", "作者", "作者名", "简介", "内容简介", "文案", "预警", "警告", "避雷", "标签", "标签名", "附加标签":
                return true
            default:
                break
            }
        }
        return false
    }

    /// 正文起点锚点：前部结构行（署名/标签/标题/简介/备注），不含页脚与链接行。
    private static func isAnchorHeader(_ line: String, title: String) -> Bool {
        let lower = line.lowercased()
        if lower.hasPrefix("by ") { return true }
        if lower.hasPrefix("posted originally") { return true }
        if lower == "preface" || lower == "summary" || lower == "notes" || lower == "end notes" { return true }
        if line == "【简介】" || line == "[简介]" { return true }
        if !title.isEmpty && line == title { return true }
        if let colon = line.firstIndex(of: ":") ?? line.firstIndex(of: "：") {
            let key = String(line[..<colon]).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if txtLabelKey(key) != nil { return true }
            switch key {
            case "书名", "标题", "作品名", "作者", "作者名", "简介", "内容简介", "文案", "预警", "警告", "避雷", "标签", "标签名", "附加标签":
                return true
            default:
                break
            }
        }
        return false
    }

    /// `Chapter 1` / `Chapter 12` 这类带序号的章节标题；不匹配 `Chapter Summary` 等摘要行。
    private static let chapterNumberRegex = try? NSRegularExpression(
        pattern: #"^chapter\s+\d{1,4}"#, options: .caseInsensitive)

    /// 从纯文本里截取正文行：跳过 AO3 头部（标签/署名/简介/备注），定位章节起点。
    /// 全量保留非空行：标题/作者/标签/摘要/正文一律不裁剪、不隐藏。
    private static func bodyLines(_ txt: String, title: String, summaryLines: Set<String>) -> [String] {
        txt.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
    }

    /// 纯文本转成带 AO3 头结构的 HTML：preface 元数据 + chapters 正文段落。
    static func txtToHtml(meta: WorkMeta, txt: String) -> String {
        let summaryLines = Set(meta.summary.components(separatedBy: .newlines).map { normalizeSummaryLine($0) })
        let paras = bodyLines(txt, title: meta.title, summaryLines: summaryLines).map { "<p>\(esc($0))</p>" }
        let body = "<div id=\"chapters\"><div class=\"chapter\"><div class=\"userstuff\">\(paras.joined(separator: "\n"))</div></div></div>"
        return "<!doctype html><html><head><meta charset=\"utf-8\"></head><body>"
            + prefaceHtml(meta) + body + "</body></html>"
    }

    /// 单本 TXT 入库：解析纯文本头得到元数据，正文包成 HTML 落盘并进入目录。
    @discardableResult
    func addPlain(txt: String, sourceURL: String, originalFileName: String) -> DownloadedWork {
        let meta = DownloadStore.parseMeta(txt: txt, sourceURL: sourceURL)
        let html = DownloadStore.txtToHtml(meta: meta, txt: txt)
        let fallbackTitle = (originalFileName as NSString).deletingPathExtension
        return upsert(html: html, meta: meta, fallbackTitle: fallbackTitle)
    }

    // MARK: - 多章节手动合并为一本

    struct MergeResult {
        let kept: DownloadedWork?
        let merged: Int
        let trashedFiles: [String]
        let error: String?
    }

    /// 把选中的多本（同一本书的各章节单本）按章节号排序合并成一本入库；
    /// 源章节本移入回收站（正文文件保留可恢复）。至少选择 2 本。
    @discardableResult
    func mergeWorks(fileNames: [String]) -> MergeResult {
        let targets = activeWorks.filter { fileNames.contains($0.fileName) }
        guard targets.count >= 2 else {
            return MergeResult(kept: nil, merged: 0, trashedFiles: [], error: "至少选择 2 本再合并")
        }

        var sources: [(work: DownloadedWork, order: Int?, body: String, raw: String)] = []
        for w in targets {
            guard let raw = try? String(contentsOf: fileURL(for: w), encoding: .utf8), !raw.isEmpty else { continue }
            sources.append((w, Self.chapterOrder(w), Self.extractChapterBody(html: raw), raw))
        }
        guard sources.count >= 2 else {
            return MergeResult(kept: nil, merged: 0, trashedFiles: [], error: "正文读取失败，无法合并")
        }

        let sorted = sources.enumerated().sorted { a, b in
            switch (a.element.order, b.element.order) {
            case let (oa?, ob?): return oa == ob ? a.offset < b.offset : oa < ob
            case (nil, _): return false
            default: return true
            }
        }.map { $0.element }

        let base = sorted.max(by: { $0.body.count < $1.body.count })!
        var meta = Self.parseMeta(html: base.raw, sourceURL: base.work.fileName)
        meta.chapterCount = sorted.count
        let baseTitle = Self.displayBase(base.work.title)
        if meta.title.isEmpty || meta.title == "未命名作品" {
            meta.title = baseTitle
        } else {
            let cleaned = Self.displayBase(meta.title)
            meta.title = cleaned.isEmpty ? meta.title : cleaned
        }

        let blocks = sorted.map { $0.body }
        let body = "<div id=\"chapters\">\(blocks.joined(separator: "\n"))</div>"
        let html = "<!doctype html><html><head><meta charset=\"utf-8\"></head><body>"
            + Self.prefaceHtml(meta) + body + "</body></html>"

        let kept = upsert(html: html, meta: meta, fallbackTitle: baseTitle)
        var trashed: [String] = []
        for s in sorted where s.work.id != kept.id {
            moveToTrash(s.work)
            trashed.append(s.work.fileName)
        }
        return MergeResult(kept: kept, merged: sorted.count, trashedFiles: trashed, error: nil)
    }

    /// 章节号排序键：先书名标题，取不到再文件名。
    private static func chapterOrder(_ work: DownloadedWork) -> Int? {
        if let o = chapterSplit(work.title).order { return o }
        let stem = (work.fileName as NSString).deletingPathExtension
        return chapterSplit(stem).order
    }

    /// 从正本 HTML 抽出章节正文块（#chapters 容器内容），保留原有 chapter 包裹。
    private static func extractChapterBody(html: String) -> String {
        let anchor = #"id="chapters""#
        if let r = html.range(of: anchor, options: .regularExpression) {
            let rest = html[r.upperBound...]
            if let end = rest.range(of: "</body>", options: .caseInsensitive) {
                return String(rest[..<end.lowerBound])
            }
            return String(rest)
        }
        if let pre = html.range(of: #"id="preface""#, options: .regularExpression) {
            return String(html[pre.upperBound...])
        }
        return html
    }

    /// 解析文件名/标题里的章节序号；返回主干、序号（缺省 nil）与章节标题。
    private static func chapterSplit(_ stem: String) -> (base: String, order: Int?, label: String) {
        let cleaned = stem.trimmingCharacters(in: .whitespacesAndNewlines)

        let patterns: [(String, (String, String) -> (Int, String)?)] = [
            // 第N章 / 第N节 / 第N部 / 第N回 / 第N卷（支持中文数字）
            (#"^第\s*([0-9零一二三四五六七八九十百千]+)\s*[章节部回卷]\s*(.*)$"#, { num, rest in Self.cnInt(num).map { n in (n, rest) } }),
            (#"^Chapter\s+(\d{1,4})\b[\s:：-]*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^Ch\.?\s*(\d{1,4})\b[\s:：-]*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^Part\s+(\d{1,4})\b[\s:：-]*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^Day\s+(\d{1,4})\b[\s:：-]*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^[【\[（(]\s*(\d{1,4})\s*[】\]）)]\s*[-_—.\s]*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^(\d{1,4})\s*[-_—.\s]\s*(.*)$"#, { num, rest in Int(num).map { n in (n, rest) } }),
            (#"^(.*?)[-_—.\s](\d{1,3})$"#, { rest, num in Int(num).map { n in (n, rest) } }),
        ]

        for (pattern, parse) in patterns {
            guard let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { continue }
            let range = NSRange(cleaned.startIndex..., in: cleaned)
            guard let match = regex.firstMatch(in: cleaned, range: range),
                  match.numberOfRanges >= 3,
                  let numR = Range(match.range(at: 1), in: cleaned),
                  let restR = Range(match.range(at: 2), in: cleaned),
                  let parsed = parse(String(cleaned[numR]), String(cleaned[restR])) else { continue }
            let rest = String(cleaned[restR]).trimmingCharacters(in: .whitespacesAndNewlines)
            let label = rest.isEmpty ? "第\(parsed.0)章" : rest
            let base = rest.isEmpty ? String(cleaned[numR]) : rest
            return (base, parsed.0, label)
        }
        return (cleaned, nil, cleaned)
    }

    /// 用于展示的书名兜底：去掉扩展名与尾部章节序号片段。
    private static func displayBase(_ name: String) -> String {
        let stem = (name as NSString).deletingPathExtension
        let split = chapterSplit(stem)
        return split.base.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? stem : split.base
    }

    /// 中文/阿拉伯数字转 Int（含十/百进位）。
    private static func cnInt(_ s: String) -> Int? {
        if let n = Int(s) { return n }
        let digits: [Character: Int] = ["零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
                                        "六": 6, "七": 7, "八": 8, "九": 9]
        var result = 0
        var current = 0
        for ch in s {
            if ch == "十" {
                current = (current == 0 ? 1 : current) * 10
                result += current; current = 0
            } else if ch == "百" {
                current = (current == 0 ? 1 : current) * 100
                result += current; current = 0
            } else if let v = digits[ch] {
                current = v
            } else {
                return nil
            }
        }
        return result + current
    }

    /// 从一个 dd 块里取出链接文字列表；无链接时退回整段纯文本。
    private static func ddItems(_ dd: String) -> [String] {
        var items: [String] = []
        let linkRegex = try? NSRegularExpression(
            pattern: #"<a[^>]*>(.*?)</a>"#,
            options: [.dotMatchesLineSeparators]
        )
        let range = NSRange(location: 0, length: dd.utf16.count)
        linkRegex?.enumerateMatches(in: dd, range: range) { match, _, _ in
            guard let match, let r = Range(match.range(at: 1), in: dd) else { return }
            let text = stripTags(String(dd[r]))
            if !text.isEmpty { items.append(text) }
        }
        if items.isEmpty {
            let text = stripTags(dd)
            if !text.isEmpty { items.append(text) }
        }
        return items
    }

    private static func firstMatch(pattern: String, in html: String) -> String? {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.dotMatchesLineSeparators]) else {
            return nil
        }
        let range = NSRange(location: 0, length: html.utf16.count)
        guard let match = regex.firstMatch(in: html, range: range) else { return nil }
        // 正则可能没有捕获组（numberOfRanges == 1），此时回退取整段匹配，避免 range(at:1) 越界崩溃。
        if match.numberOfRanges > 1, let r = Range(match.range(at: 1), in: html) {
            return String(html[r])
        }
        guard let r0 = Range(match.range(at: 0), in: html) else { return nil }
        return String(html[r0])
    }

    private static func stripTags(_ s: String) -> String {
        var out = s.replacingOccurrences(of: #"<[^>]*>"#, with: "", options: .regularExpression)
        let map: [String: String] = [
            "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": "\"",
            "&#39;": "'", "&nbsp;": " ", "&mdash;": "—", "&ndash;": "–"
        ]
        for (k, v) in map { out = out.replacingOccurrences(of: k, with: v) }
        // 数字实体 &#NNN; / &#xNNN;
        if let regex = try? NSRegularExpression(pattern: "&#(x?)([0-9a-fA-F]+);") {
            var last = out.startIndex
            var pieces: [String] = []
            regex.enumerateMatches(in: out, range: NSRange(out.startIndex..., in: out)) { match, _, _ in
                guard let match,
                      let hx = Range(match.range(at: 1), in: out),
                      let numR = Range(match.range(at: 2), in: out) else { return }
                let isHex = out[hx] == "x"
                let n = isHex ? Int(out[numR], radix: 16) : Int(out[numR])
                guard let n else { return }
                pieces.append(String(out[last..<numR.lowerBound]))
                pieces.append(String(UnicodeScalar(n) ?? "?"))
                last = numR.upperBound
            }
            pieces.append(String(out[last...]))
            out = pieces.joined()
        }
        return out.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
