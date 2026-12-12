import Foundation

/// 同步侧车元数据 JSON（字段与《设备共享同步对接说明》第 4.2 节一一对应）。
struct SyncSidecar: Codable {
    let uuid: String
    let title: String
    let author: String
    let summary: String
    let completion: String
    let updateSeq: Int
    let versionTags: [String]
    let needsConfirm: Bool
    let confidence: Double
    let kind: String
    let webdavPath: String
    let originName: String
    let uploadTime: String

    enum CodingKeys: String, CodingKey {
        case uuid, title, author, summary, completion
        case updateSeq = "update_seq"
        case versionTags = "version_tags"
        case needsConfirm = "needs_confirm"
        case confidence, kind
        case webdavPath = "webdav_path"
        case originName = "origin_name"
        case uploadTime = "upload_time"
    }
}

/// 单本上传记录（增量判重依据，仅存本机）。
struct SyncRecord: Codable {
    var syncedAt: Date?
    var status: String          // synced / failed
    var lastError: String?
    var originName: String?
}

/// 书名/作者文件名清洗与规范名（说明 3.2：`书名 - 作者.txt`，无作者不带横杠）。
enum SyncName {
    private static let illegal = CharacterSet(charactersIn: "/\\:*?\"<>|")

    static func clean(_ s: String) -> String {
        var t = s.components(separatedBy: illegal).joined(separator: "")
        t = t.replacingOccurrences(of: "\n", with: " ")
        t = t.replacingOccurrences(of: "\r", with: " ")
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 未知作者占位按空作者处理，不留悬空横杠。
    static func isUnknownAuthor(_ author: String) -> Bool {
        let a = author.trimmingCharacters(in: .whitespacesAndNewlines)
        return a.isEmpty || a == "未知作者"
    }

    static func originName(title: String, author: String) -> String {
        var t = clean(title)
        if t.isEmpty { t = "未命名" }
        let a = clean(author)
        if isUnknownAuthor(a) {
            return "\(t).txt"
        }
        return "\(t) - \(a).txt"
    }
}

/// 把我方完结状态映射为说明 4.2 的三选一取值。
func syncCompletion(_ status: String) -> String {
    switch status.trimmingCharacters(in: .whitespacesAndNewlines) {
    case "完结": return "已完结"
    case "连载": return "未完结"
    default: return "未知"
    }
}

final class SyncStore: ObservableObject {
    @Published var config: WebDAVConfig = .empty
    @Published var records: [String: SyncRecord] = [:]
    @Published var isRunning = false
    @Published var doneCount = 0
    @Published var totalCount = 0
    @Published var currentTitle = ""
    @Published var message = ""

    private let configKey = "webdav.config.v1"
    private let recordsKey = "webdav.sync.v1"
    private let docsDir = FileManager.default
        .urls(for: .documentDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Downloads", isDirectory: true)

    init() {
        loadConfig()
        loadRecords()
    }

    // MARK: - 持久化

    func saveConfig() {
        if let data = try? JSONEncoder().encode(config) {
            UserDefaults.standard.set(data, forKey: configKey)
        }
    }

    private func loadConfig() {
        guard let data = UserDefaults.standard.data(forKey: configKey),
              let decoded = try? JSONDecoder().decode(WebDAVConfig.self, from: data) else { return }
        config = decoded
    }

    private func saveRecords() {
        if let data = try? JSONEncoder().encode(records) {
            UserDefaults.standard.set(data, forKey: recordsKey)
        }
    }

    private func loadRecords() {
        guard let data = UserDefaults.standard.data(forKey: recordsKey),
              let decoded = try? JSONDecoder().decode([String: SyncRecord].self, from: data) else { return }
        records = decoded
    }

    // MARK: - 统计

    func syncedCount(in works: [DownloadedWork]) -> Int {
        works.filter { records[$0.id]?.status == "synced" }.count
    }

    func failedCount() -> Int {
        records.values.filter { $0.status == "failed" }.count
    }

    func pendingCount(in works: [DownloadedWork]) -> Int {
        works.filter { !$0.isTrashed && records[$0.id]?.status != "synced" }.count
    }

    func resetRecord(_ id: String) {
        records.removeValue(forKey: id)
        saveRecords()
    }

    /// 清空本机全部上传记录，下一次同步重新推送所有在架书（不删本地正文）。
    func clearAllRecords() {
        records.removeAll()
        saveRecords()
    }

    // MARK: - 同步（只上传，逐本顺序执行，单本失败不中断其余）

    func sync(works: [DownloadedWork]) async {
        guard !isRunning else { return }
        guard config.isValid else {
            message = "请先填写有效的服务器地址、用户名和密码"
            return
        }

        let pending = works.filter { !$0.isTrashed && records[$0.id]?.status != "synced" }
        guard !pending.isEmpty else {
            message = "没有待上传的作品"
            return
        }

        isRunning = true
        defer {
            isRunning = false
            saveRecords()
        }

        totalCount = pending.count
        doneCount = 0
        var runFailed = 0
        message = ""

        let client = WebDAVClient(config: config)
        do {
            try await client.ensureDirectories()
        } catch {
            message = "目录创建失败：\(error.localizedDescription)"
            return
        }

        for work in pending {
            currentTitle = work.title
            do {
                try await uploadOne(work, client: client)
                records[work.id] = SyncRecord(
                    syncedAt: Date(),
                    status: "synced",
                    lastError: nil,
                    originName: SyncName.originName(title: work.title, author: work.author)
                )
            } catch {
                runFailed += 1
                records[work.id] = SyncRecord(
                    syncedAt: records[work.id]?.syncedAt,
                    status: "failed",
                    lastError: error.localizedDescription,
                    originName: nil
                )
            }
            doneCount += 1
            saveRecords()
        }
        currentTitle = ""
        message = "同步完成：成功 \(pending.count - runFailed)，失败 \(runFailed)"
    }

    private func uploadOne(_ work: DownloadedWork, client: WebDAVClient) async throws {
        let file = docsDir.appendingPathComponent(work.fileName)
        let html = try String(contentsOf: file, encoding: .utf8)
        guard !html.isEmpty else { throw SyncError.message("本地正文为空") }

        let originName = SyncName.originName(title: work.title, author: work.author)
        let txt = TXTExporter.plainText(from: html)
        guard let txtData = txt.data(using: .utf8) else {
            throw SyncError.message("TXT 编码失败")
        }

        let unknownAuthor = SyncName.isUnknownAuthor(work.author)
        let sidecar = SyncSidecar(
            uuid: work.id,
            title: String(work.title.prefix(120)),
            author: unknownAuthor ? "" : String(work.author.prefix(60)),
            summary: String(work.summarySafe.prefix(2000)),
            completion: syncCompletion(work.statusSafe),
            updateSeq: 0,
            versionTags: [],
            needsConfirm: false,
            confidence: 1.0,
            kind: "main",
            webdavPath: "\(SyncPaths.bodyDir)/\(originName)",
            originName: originName,
            uploadTime: Self.uploadTimeString()
        )
        guard let jsonData = try? JSONEncoder().encode(sidecar) else {
            throw SyncError.message("元数据 JSON 编码失败")
        }

        // 说明 6：建议先传 JSON，再传正文。
        let jsonRel = "\(SyncPaths.queueDir)/\(work.id).json"
        try await client.put(relPath: jsonRel, data: jsonData, contentType: "application/json; charset=utf-8")
        let bodyRel = "\(SyncPaths.bodyDir)/\(originName)"
        try await client.put(relPath: bodyRel, data: txtData, contentType: "text/plain; charset=utf-8")
    }

    private static func uploadTimeString() -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        formatter.timeZone = TimeZone.current
        return formatter.string(from: Date())
    }
}
