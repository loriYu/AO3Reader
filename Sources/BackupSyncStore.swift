import Foundation
import SwiftUI

/// 整包备份到 WebDAV（独立于逐本 TXT 同步那条线）。
/// 备份目录固定为根目录 `AO3Mirror`，包里仍是原始 HTML 正文，与本机「导出备份」文件同格式。
/// 每次上传只保留最新一份：传完后删除目录里其余旧包。
final class BackupSyncStore: ObservableObject {
    /// 与 SyncStore 共用同一份 WebDAV 连接配置（同一 UserDefaults key），两条线不重复填地址。
    private let configKey = "webdav.config.v1"
    private let backupDir = "AO3Mirror"
    private let namePrefix = "AO3备份-"

    @Published var config: WebDAVConfig = .empty
    @Published var isRunning = false
    @Published var message = ""
    /// 上次成功备份时间（本地记录，用于自动备份节流）。
    @Published var lastBackupAt: Date?
    /// 回前台自动备份开关。
    @AppStorage("backup.automatic.v1") var automatic: Bool = false

    private let lastKey = "backup.lastAt.v1"
    /// 距上次备份不足该间隔则不重复自动备份（30 分钟）。
    private let autoInterval: TimeInterval = 30 * 60

    init() {
        loadConfig()
        loadLast()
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

    private func loadLast() {
        guard let ts = UserDefaults.standard.object(forKey: lastKey) as? Double else { return }
        lastBackupAt = Date(timeIntervalSince1970: ts)
    }

    private func saveLast(_ date: Date) {
        lastBackupAt = date
        UserDefaults.standard.set(date.timeIntervalSince1970, forKey: lastKey)
    }

    // MARK: - 上传（传新删旧）

    /// 上传整包备份；成功后删除 `AO3Mirror` 目录里除最新一份外的旧包。
    func uploadBackup(data: Data) async throws {
        guard config.isValid else { throw SyncError.message("请先填写有效的服务器地址、用户名和密码") }
        let client = WebDAVClient(config: config)
        try await client.ensureBackupDirectory()

        let stamp = BackupBuilder.fileStamp()
        let fileName = "\(namePrefix)\(stamp).zip"
        let rel = "\(backupDir)/\(fileName)"
        try await client.put(relPath: rel, data: data, contentType: "application/zip; charset=utf-8")

        // 只留最新：列出目录内备份包，保留时间戳最大的一个，其余删除。
        let names = try await client.list(relPath: backupDir)
            .filter { $0.hasPrefix(namePrefix) }
        let old = names.sorted().dropLast()
        for name in old {
            try await client.delete(relPath: "\(backupDir)/\(name)")
        }
        saveLast(Date())
    }

    /// 拉取 `AO3Mirror` 目录里最新一份备份包；目录为空返回 nil。
    func latestBackupData() async throws -> Data? {
        guard config.isValid else { throw SyncError.message("请先填写有效的服务器地址、用户名和密码") }
        let client = WebDAVClient(config: config)
        let names = try await client.list(relPath: backupDir)
            .filter { $0.hasPrefix(namePrefix) }
        guard let latest = names.sorted().last else { return nil }
        return try await client.get(relPath: "\(backupDir)/\(latest)")
    }

    /// 是否满足自动备份条件：开关开、有连接配置、距上次备份超过节流间隔。
    func shouldAutoBackup() -> Bool {
        guard automatic, config.isValid else { return false }
        guard let last = lastBackupAt else { return true }
        return Date().timeIntervalSince(last) >= autoInterval
    }
}
