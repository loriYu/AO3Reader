import Foundation

/// WebDAV 连接配置（本机保存，不随备份/同步上传）。
struct WebDAVConfig: Codable, Equatable {
    var serverURL: String
    var username: String
    var password: String

    static let empty = WebDAVConfig(serverURL: "", username: "", password: "")

    var isValid: Bool {
        URL(string: serverURL.trimmingCharacters(in: .whitespacesAndNewlines)) != nil
            && !username.isEmpty
    }
}

/// 同步固定目录（与《设备共享同步对接说明》第 2 节对齐，不可改名）。
enum SyncPaths {
    /// 正文文件目录（只扫这一层）。
    static let bodyDir = "小说书库/设备共享"
    /// 元数据 JSON 目录。
    static let queueDir = "sync_queue"
}

enum SyncError: LocalizedError {
    case message(String)

    var errorDescription: String? {
        switch self {
        case .message(let m): return m
        }
    }
}

/// 极简 WebDAV 客户端：只做建目录（MKCOL）与上传（PUT），不做 PROPFIND/下载/判重。
final class WebDAVClient {
    private let config: WebDAVConfig
    private let session: URLSession

    init(config: WebDAVConfig) {
        self.config = config
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 30
        cfg.timeoutIntervalForResource = 120
        self.session = URLSession(configuration: cfg)
    }

    /// 确保固定目录存在：自上而下建父级，已存在（405/409）视为成功。
    func ensureDirectories() async throws {
        try await mkcol("小说书库")
        try await mkcol(SyncPaths.bodyDir)
        try await mkcol(SyncPaths.queueDir)
    }

    /// 上传一个文件到相对 WebDAV 路径。
    func put(relPath: String, data: Data, contentType: String) async throws {
        var request = try makeRequest(relPath: relPath, method: "PUT")
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        request.httpBody = data
        let (_, response) = try await session.data(for: request)
        try Self.checkSuccess(response: response, path: relPath)
    }

    // MARK: - 私有

    private func mkcol(_ rel: String) async throws {
        let request = try makeRequest(relPath: rel, method: "MKCOL")
        let (_, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw SyncError.message("目录「\(rel)」返回无效响应")
        }
        // 201 新建；200 已存在；405 服务器不允许重复创建；409 已存在/冲突，均按可接受处理。
        if ![200, 201, 405, 409].contains(http.statusCode) {
            throw SyncError.message("目录「\(rel)」创建失败：HTTP \(http.statusCode)")
        }
    }

    private func makeRequest(relPath: String, method: String) throws -> URLRequest {
        let trimmed = config.serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var url = URL(string: trimmed) else {
            throw SyncError.message("服务器地址无效")
        }
        url.appendPathComponent(relPath)
        var request = URLRequest(url: url)
        request.httpMethod = method
        let auth = Data("\(config.username):\(config.password)".utf8).base64EncodedString()
        request.setValue("Basic \(auth)", forHTTPHeaderField: "Authorization")
        return request
    }

    private static func checkSuccess(response: URLResponse, path: String) throws {
        guard let http = response as? HTTPURLResponse else {
            throw SyncError.message("「\(path)」返回无效响应")
        }
        switch http.statusCode {
        case 200, 201, 204, 207:
            return
        case 401, 403:
            throw SyncError.message("鉴权失败（HTTP \(http.statusCode)），请检查用户名/密码")
        case 404:
            throw SyncError.message("路径不存在（HTTP 404）：\(path)")
        default:
            throw SyncError.message("上传失败：HTTP \(http.statusCode) · \(path)")
        }
    }
}
