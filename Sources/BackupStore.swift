import Foundation

/// 经系统「分享 / 打开方式」送入的备份文件地址，由书库页消费。
final class PendingImport {
    static let shared = PendingImport()
    var url: URL?
    private init() {}
}

extension Notification.Name {
    /// 有新的待导入备份文件送入。
    static let pendingBackupImport = Notification.Name("aomirror.pendingBackupImport")
}

/// 备份包内的单条作品记录：只保留在库作品的元数据 + 原始 HTML 正文。
/// 不保存 HTML 原始正文；投递状态、回收站标记不进入备份。
struct BackupWork: Codable {
    let id: String
    let title: String
    let author: String
    let sourceMirror: String
    let sourceURL: String
    let language: String?
    let summary: String?
    let series: String?
    let status: String?
    let rating: String?
    let fandoms: [String]?
    let relationships: [String]?
    let characters: [String]?
    let generalTags: [String]?
    let warnings: [String]?
    let category: [String]?
    let wordCount: Int?
    let chapterCount: Int?
    let readingStatus: String?
    let progressRatio: Double?
    let downloadedAt: Date?
    let lastReadAt: Date?
    /// FA 私人标记（双份保存；FA 快照为主，目录这份兜底）。
    let fav: Bool?
    let loved: Bool?
    let reread: Bool?
    let hidden: Bool?
    let mainPairOverride: String?
    let customTags: [String]?
    let note: String?
    let ending: String?
    /// 正文原始 HTML（保留 AO3 头部，便于 FA 重新解析元数据；WebDAV 同步阶段才另出 TXT）。
    let html: String
}

/// 备份包外层信封：目录清单 + FA 索引快照 + 原始 HTML 正文 + 镜像站点列表，单文件 JSON（v1 未打 ZIP）。
struct BackupEnvelope: Codable {
    let format: String
    let version: Int
    let exportedAt: String
    let count: Int
    /// FA（FicArchive）完整本地备份字符串；取不到时为 nil，恢复时只还原我方目录与正文。
    let faBackup: String?
    /// 镜像站点列表；旧包没有该字段时为 nil，恢复时保留本机现有列表。
    let mirrors: [Mirror]?
    let works: [BackupWork]
}

enum BackupBuilder {
    static let format = "aomirror-backup"
    static let version = 1

    static func makeWork(_ work: DownloadedWork, html: String) -> BackupWork {
        BackupWork(
            id: work.id,
            title: work.title,
            author: work.author,
            sourceMirror: work.sourceMirror,
            sourceURL: work.sourceURL,
            language: work.languageSafe.isEmpty ? nil : work.languageSafe,
            summary: work.summarySafe.isEmpty ? nil : work.summarySafe,
            series: work.seriesSafe.isEmpty ? nil : work.seriesSafe,
            status: work.statusSafe.isEmpty ? nil : work.statusSafe,
            rating: work.ratingSafe.isEmpty ? nil : work.ratingSafe,
            fandoms: work.fandomsSafe.isEmpty ? nil : work.fandomsSafe,
            relationships: work.relationshipsSafe.isEmpty ? nil : work.relationshipsSafe,
            characters: work.charactersSafe.isEmpty ? nil : work.charactersSafe,
            generalTags: work.generalTagsSafe.isEmpty ? nil : work.generalTagsSafe,
            warnings: work.warningsSafe.isEmpty ? nil : work.warningsSafe,
            category: work.categorySafe.isEmpty ? nil : work.categorySafe,
            wordCount: work.wordCount,
            chapterCount: work.chapterCount,
            readingStatus: work.readingStatusSafe,
            progressRatio: work.progressRatio,
            downloadedAt: work.downloadedAt,
            lastReadAt: work.lastReadAt,
            fav: work.fav,
            loved: work.loved,
            reread: work.reread,
            hidden: work.hidden,
            mainPairOverride: work.mainPairOverride,
            customTags: work.customTags,
            note: work.note,
            ending: work.ending,
            html: html
        )
    }

    static func encode(works: [BackupWork], faBackup: String?, mirrors: [Mirror]?) -> Data? {
        let formatter = ISO8601DateFormatter()
        let envelope = BackupEnvelope(
            format: format,
            version: version,
            exportedAt: formatter.string(from: Date()),
            count: works.count,
            faBackup: faBackup,
            mirrors: mirrors,
            works: works
        )
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        return try? encoder.encode(envelope)
    }

    /// 备份包文件名时间戳：yyyyMMdd-HHmm。
    static func fileStamp() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyyMMdd-HHmm"
        return f.string(from: Date())
    }

    /// 解析备份包；格式/版本不符或损坏时返回 nil。
    static func decode(data: Data) -> BackupEnvelope? {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let envelope = try? decoder.decode(BackupEnvelope.self, from: data),
              envelope.format == format, envelope.version == version,
              envelope.works.count == envelope.count else {
            return nil
        }
        return envelope
    }

    /// 备份条目还原为本地目录记录（正文后缀 .html，不携带回收站/投递状态）。
    static func toWork(_ b: BackupWork) -> DownloadedWork {
        DownloadedWork(
            id: b.id,
            title: b.title,
            author: b.author,
            sourceMirror: b.sourceMirror,
            sourceURL: b.sourceURL,
            format: "html",
            fileName: "\(b.id).html",
            downloadedAt: b.downloadedAt ?? Date(),
            wordCount: b.wordCount,
            chapterCount: b.chapterCount,
            fandoms: b.fandoms,
            relationships: b.relationships,
            characters: b.characters,
            generalTags: b.generalTags,
            rating: b.rating,
            warnings: b.warnings,
            category: b.category,
            language: b.language,
            summary: b.summary,
            series: b.series,
            status: b.status,
            readingStatus: b.readingStatus,
            progressRatio: b.progressRatio,
            lastReadAt: b.lastReadAt,
            trashedAt: nil,
            deliveredAt: nil,
            reedenId: nil,
            fav: b.fav,
            loved: b.loved,
            reread: b.reread,
            hidden: b.hidden,
            mainPairOverride: b.mainPairOverride,
            customTags: b.customTags,
            note: b.note,
            ending: b.ending
        )
    }
}
