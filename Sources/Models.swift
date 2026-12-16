import Foundation

struct Mirror: Identifiable, Codable, Equatable {
    let id: String
    var name: String
    var baseUrl: String
    var searchTemplate: String
    var enabled: Bool
    var note: String
    var successCount: Int
    var failCount: Int
    var lastSuccessAt: Date?
    var lastStatus: String
    var latencyMs: Int

    static func make(name: String, baseUrl: String, note: String = "") -> Mirror {
        Mirror(
            id: UUID().uuidString,
            name: name,
            baseUrl: baseUrl,
            searchTemplate: "{base}/works/search?work_search[query]={q}",
            enabled: true,
            note: note,
            successCount: 0,
            failCount: 0,
            lastSuccessAt: nil,
            lastStatus: "",
            latencyMs: 0
        )
    }
}

/// 镜像发布页/汇总源：本身不能搜书，只在文章外链里列出当前镜像域名。
struct MirrorSource: Identifiable, Codable, Equatable {
    let id: String
    var url: String
    var note: String
    var enabled: Bool

    static func make(url: String, note: String = "") -> MirrorSource {
        MirrorSource(id: UUID().uuidString, url: url, note: note, enabled: true)
    }
}

final class MirrorStore: ObservableObject {
    @Published var mirrors: [Mirror] = []
    @Published var sources: [MirrorSource] = []
    @Published var lastGoodMirrorId: String?

    private let mirrorsKey = "mirrors.v1"
    private let sourcesKey = "mirrorSources.v1"
    private let lastGoodKey = "lastGoodMirrorId.v1"

    init() {
        load()
        if mirrors.isEmpty {
            seedDefaults()
        }
        if sources.isEmpty {
            seedSources()
        }
        save()
    }

    func load() {
        if let data = UserDefaults.standard.data(forKey: mirrorsKey),
           let decoded = try? JSONDecoder().decode([Mirror].self, from: data) {
            mirrors = decoded
        }
        if let data = UserDefaults.standard.data(forKey: sourcesKey),
           let decoded = try? JSONDecoder().decode([MirrorSource].self, from: data) {
            sources = decoded
        }
        lastGoodMirrorId = UserDefaults.standard.string(forKey: lastGoodKey)
    }

    func save() {
        if let data = try? JSONEncoder().encode(mirrors) {
            UserDefaults.standard.set(data, forKey: mirrorsKey)
        }
        if let data = try? JSONEncoder().encode(sources) {
            UserDefaults.standard.set(data, forKey: sourcesKey)
        }
        if let lastGoodMirrorId {
            UserDefaults.standard.set(lastGoodMirrorId, forKey: lastGoodKey)
        } else {
            UserDefaults.standard.removeObject(forKey: lastGoodKey)
        }
    }

    func addSource(_ source: MirrorSource) {
        sources.append(source)
        save()
    }

    func deleteSource(_ source: MirrorSource) {
        sources.removeAll { $0.id == source.id }
        save()
    }

    func add(_ mirror: Mirror) {
        mirrors.append(mirror)
        save()
    }

    func update(_ mirror: Mirror) {
        if let i = mirrors.firstIndex(where: { $0.id == mirror.id }) {
            mirrors[i] = mirror
            save()
        }
    }

    func delete(_ mirror: Mirror) {
        mirrors.removeAll { $0.id == mirror.id }
        save()
    }

    /// 已入库镜像的归一 host 集合，供发布页抽取去重。
    var existingHosts: Set<String> {
        Set(mirrors.compactMap { MirrorSourceFetcher.host(of: $0.baseUrl) })
    }

    /// 备份恢复：整体覆盖镜像站点列表。
    func replace(_ list: [Mirror]) {
        mirrors = list
        save()
    }

    func toggle(_ mirror: Mirror) {
        var m = mirror
        m.enabled.toggle()
        update(m)
    }

    private func seedDefaults() {
        mirrors = [
            Mirror.make(name: "notfun", baseUrl: "https://notfun.one/"),
            Mirror.make(name: "nlzq", baseUrl: "https://nlzq.one/"),
            Mirror.make(name: "ao3-cn", baseUrl: "https://www.ao3-cn.com/"),
            Mirror.make(name: "aoya.moe", baseUrl: "https://aoya.moe/"),
            Mirror.make(name: "mera.moe", baseUrl: "https://mera.moe/"),
            Mirror.make(name: "go3-cn.online", baseUrl: "https://go3-cn.online/"),
            Mirror.make(name: "go3-cn.blog", baseUrl: "https://go3-cn.blog/"),
            Mirror.make(name: "go3-cn.xyz", baseUrl: "https://go3-cn.xyz/"),
            Mirror.make(name: "cn.ao33.site", baseUrl: "https://cn.ao33.site/"),
            Mirror.make(name: "a.ao3mirror.top", baseUrl: "https://a.ao3mirror.top/"),
            Mirror.make(name: "10wen", baseUrl: "https://www.10wen.eu/", note: "拾文下载，安卓直连源站")
        ]
    }

    private func seedSources() {
        sources = [
            MirrorSource.make(url: "https://yamo.me/", note: "AO3 镜像发布页")
        ]
    }
}
