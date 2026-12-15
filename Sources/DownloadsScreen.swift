import SwiftUI

struct DownloadsScreen: View {
    @EnvironmentObject private var store: DownloadStore
    var onClose: (() -> Void)?
    @State private var selected: DownloadedWork?
    @State private var query = ""
    @State private var statusFilter: StatusFilter = .all
    @State private var sortOrder: SortOrder = .recentDownload
    @State private var showTrash = false
    @State private var dedupeReport: DownloadStore.DedupeReport?
    @State private var confirmDedupe = false
    @State private var dedupeEmpty = false

    static let dateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter
    }()

    enum StatusFilter: String, CaseIterable, Identifiable {
        case all, unread, reading, finished
        var id: String { rawValue }
        var title: String {
            switch self {
            case .all: return "全部"
            case .unread: return "未读"
            case .reading: return "在读"
            case .finished: return "已读"
            }
        }
    }

    enum SortOrder: String, CaseIterable, Identifiable {
        case recentDownload, recentRead, title, wordCount
        var id: String { rawValue }
        var title: String {
            switch self {
            case .recentDownload: return "最近下载"
            case .recentRead: return "最近阅读"
            case .title: return "标题"
            case .wordCount: return "字数"
            }
        }
    }

    private var filtered: [DownloadedWork] {
        var result = store.activeWorks
        if statusFilter != .all {
            result = result.filter { $0.effectiveStatus == statusFilter.rawValue }
        }
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if !q.isEmpty {
            result = result.filter { $0.searchableText.contains(q) }
        }
        switch sortOrder {
        case .recentDownload:
            result.sort { $0.downloadedAt > $1.downloadedAt }
        case .recentRead:
            result.sort { ($0.lastReadAt ?? .distantPast) > ($1.lastReadAt ?? .distantPast) }
        case .title:
            result.sort { $0.title.localizedCaseInsensitiveCompare($1.title) == .orderedAscending }
        case .wordCount:
            result.sort { ($0.wordCount ?? 0) > ($1.wordCount ?? 0) }
        }
        return result
    }

    var body: some View {
        List {
            // 常驻顶部搜索框，不收起进导航栏。
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass")
                    .foregroundColor(.secondary)
                TextField("书名 / 作者 / CP / 圈子 / 标签", text: $query)
                    .textInputAutocapitalization(.never)
                if !query.isEmpty {
                    Button { query = "" } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundColor(.secondary)
                    }
                }
            }
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
            .listRowInsets(EdgeInsets(top: 8, leading: 14, bottom: 8, trailing: 14))

            ForEach(filtered) { work in
                Button {
                    selected = work
                } label: {
                    WorkRow(work: work)
                }
                .swipeActions {
                    Button("移除", role: .destructive) {
                        store.moveToTrash(work)
                    }
                }
            }
        }
        .navigationTitle("下载书架")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                if let onClose {
                    Button("完成") { onClose() }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button {
                        showTrash = true
                    } label: {
                        Label("回收站（\(store.trashedWorks.count)）", systemImage: "trash")
                    }
                    Button {
                        let r = store.dedupeLocal(apply: false)
                        dedupeReport = r
                        if r.removed > 0 { confirmDedupe = true } else { dedupeEmpty = true }
                    } label: {
                        Label("清理重复作品", systemImage: "square.on.square")
                    }
                    Menu("筛选") {
                        ForEach(StatusFilter.allCases) { f in
                            Button {
                                statusFilter = f
                            } label: {
                                if statusFilter == f { Label(f.title, systemImage: "checkmark") }
                                else { Text(f.title) }
                            }
                        }
                    }
                    Menu("排序") {
                        ForEach(SortOrder.allCases) { s in
                            Button {
                                sortOrder = s
                            } label: {
                                if sortOrder == s { Label(s.title, systemImage: "checkmark") }
                                else { Text(s.title) }
                            }
                        }
                    }
                } label: {
                    Image(systemName: "line.3.horizontal.decrease.circle")
                }
            }
        }
        .overlay {
            if store.activeWorks.isEmpty {
                Text("还没有下载作品\n在镜像作品页点下载按钮存入书架")
                    .foregroundColor(.secondary)
                    .multilineTextAlignment(.center)
            } else if filtered.isEmpty {
                Text("没有匹配的作品")
                    .foregroundColor(.secondary)
            }
        }
        .fullScreenCover(item: $selected) { work in
            LocalReaderScreen(work: work)
        }
        .sheet(isPresented: $showTrash) {
            RecycleBinSheet(store: store)
        }
        .alert("清理重复作品？", isPresented: $confirmDedupe) {
            Button("合并删除", role: .destructive) {
                _ = store.dedupeLocal(apply: true)
                dedupeReport = nil
            }
            Button("取消", role: .cancel) { dedupeReport = nil }
        } message: {
            if let r = dedupeReport {
                Text("发现 \(r.groups) 组重复、共 \(r.removed) 条冗余记录。每组保留一份正本，删除冗余本地文件与记录，不可恢复。")
            }
        }
        .alert("没有重复作品", isPresented: $dedupeEmpty) {
            Button("好", role: .cancel) { }
        } message: {
            Text("当前在架作品未发现标题、作者与正文都相同的重复记录。")
        }
    }
}

private struct WorkRow: View {
    let work: DownloadedWork

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(work.title)
                    .fontWeight(.semibold)
                    .lineLimit(2)
                statusBadge
            }
            Text(work.author)
                .font(.caption)
                .foregroundColor(.secondary)

            let metaLine = secondaryLine
            if !metaLine.isEmpty {
                Text(metaLine)
                    .font(.caption2)
                    .foregroundColor(.secondary)
                    .lineLimit(1)
            }

            let stats = statsLine
            if !stats.isEmpty {
                Text(stats)
                    .font(.caption2)
                    .foregroundColor(.secondary)
            }

            if work.effectiveStatus == "reading" && work.progressRatioSafe > 0.01 {
                ProgressView(value: min(1, max(0, work.progressRatioSafe)))
                    .padding(.top, 2)
            }
        }
        .padding(.vertical, 2)
    }

    private var statusBadge: some View {
        let (text, color): (String, Color) = {
            switch work.effectiveStatus {
            case "reading": return ("在读", .accentColor)
            case "finished": return ("已读", .green)
            default: return ("未读", .secondary)
            }
        }()
        return Text(text)
            .font(.caption2)
            .foregroundColor(color)
    }

    private var secondaryLine: String {
        var parts: [String] = []
        if !work.relationshipsSafe.isEmpty { parts.append(work.relationshipsSafe.joined(separator: "、")) }
        if !work.fandomsSafe.isEmpty { parts.append(work.fandomsSafe.joined(separator: "、")) }
        return parts.joined(separator: " · ")
    }

    private var statsLine: String {
        var parts: [String] = []
        if let words = work.wordCount {
            parts.append("\(Self.formatWords(words)) 字")
        }
        if let chapters = work.chapterCount {
            parts.append("\(chapters) 章")
        }
        if !work.statusSafe.isEmpty {
            parts.append(work.statusSafe)
        }
        parts.append(DownloadsScreen.dateFormatter.string(from: work.downloadedAt))
        return parts.joined(separator: " · ")
    }

    private static func formatWords(_ n: Int) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        return formatter.string(from: NSNumber(value: n)) ?? "\(n)"
    }
}

/// 回收站：恢复或彻底删除已移入回收站的作品。
struct RecycleBinSheet: View {
    @ObservedObject var store: DownloadStore
    @Environment(\.dismiss) private var dismiss
    @State private var purgeTarget: DownloadedWork?
    @State private var confirmPurgeAll = false

    var body: some View {
        NavigationStack {
            List {
                if store.trashedWorks.isEmpty {
                    Text("回收站是空的").foregroundColor(.secondary)
                } else {
                    ForEach(store.trashedWorks) { work in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(work.title).fontWeight(.semibold).lineLimit(2)
                            Text(work.author).font(.caption).foregroundColor(.secondary)
                            if let at = work.trashedAt {
                                Text("移除于 \(DownloadsScreen.dateFormatter.string(from: at))")
                                    .font(.caption2).foregroundColor(.secondary)
                            }
                            HStack(spacing: 12) {
                                Button("恢复") { store.restore(work) }
                                Button("彻底删除", role: .destructive) { purgeTarget = work }
                            }
                            .padding(.top, 2)
                        }
                    }
                }
            }
            .navigationTitle("回收站")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if !store.trashedWorks.isEmpty {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("恢复全部") { store.restoreAll() }
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button(role: .destructive) { confirmPurgeAll = true } label: {
                            Label("清空回收站", systemImage: "trash")
                        }
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .alert("彻底删除？", isPresented: Binding(get: { purgeTarget != nil }, set: { if !$0 { purgeTarget = nil } })) {
                Button("彻底删除", role: .destructive) {
                    if let work = purgeTarget { store.purge(work) }
                    purgeTarget = nil
                }
                Button("取消", role: .cancel) { purgeTarget = nil }
            } message: {
                Text("将永久删除《\(purgeTarget?.title ?? "")》的本地文件，不可恢复。")
            }
            .alert("清空回收站？", isPresented: $confirmPurgeAll) {
                Button("全部删除", role: .destructive) { store.purgeAllTrash() }
                Button("取消", role: .cancel) { }
            } message: {
                Text("将永久删除回收站里全部 \(store.trashedWorks.count) 部作品的本地文件，不可恢复。")
            }
        }
    }
}
