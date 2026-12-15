import Foundation

/// 用户手动添加的目录项（书签）：title 为目录标题，location 为整段纯文本字符起点。
struct ReaderBookmark: Codable, Equatable {
    var title: String
    var location: Int
}

/// 按书持久化手动目录项；独立于作品元数据存档，避免影响备份结构。
enum ReaderBookmarkStore {
    private static let key = "reader.customChapters.v1"

    private static func loadDict() -> [String: [ReaderBookmark]] {
        guard let data = UserDefaults.standard.data(forKey: key),
              let dict = try? JSONDecoder().decode([String: [ReaderBookmark]].self, from: data)
        else { return [:] }
        return dict
    }

    static func load(_ workId: String) -> [ReaderBookmark] {
        loadDict()[workId] ?? []
    }

    private static func save(_ dict: [String: [ReaderBookmark]]) {
        if let data = try? JSONEncoder().encode(dict) {
            UserDefaults.standard.set(data, forKey: key)
        }
    }

    static func add(_ workId: String, title: String, location: Int) {
        var dict = loadDict()
        var items = dict[workId] ?? []
        items.removeAll { $0.location == location }
        items.append(ReaderBookmark(title: title, location: location))
        items.sort { $0.location < $1.location }
        dict[workId] = items
        save(dict)
    }

    static func remove(_ workId: String, location: Int) {
        var dict = loadDict()
        guard var items = dict[workId] else { return }
        items.removeAll { $0.location == location }
        dict[workId] = items
        save(dict)
    }
}
