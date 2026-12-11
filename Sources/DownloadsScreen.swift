import SwiftUI

struct DownloadsScreen: View {
    @EnvironmentObject private var store: DownloadStore
    var onClose: (() -> Void)?
    @State private var selected: DownloadedWork?
    @State private var query = ""
    @State private var statusFilter: StatusFilter = .all
    @State private var sortOrder: SortOrder = .recentDownload

    private static let dateFormatter: DateFormatter = {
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
        var result = store.works
        if statusFilter != .all {
            result = result.filter { $0.readingStatusSafe == statusFilter.rawValue }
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
            ForEach(filtered) { work in
                Button {
                    selected = work
                } label: {
                    WorkRow(work: work)
                }
                .swipeActions {
                    Button("删除", role: .destructive) {
                        store.delete(work)
                    }
                }
            }
        }
        .searchable(text: $query, prompt: "书名 / 作者 / CP / 圈子 / 标签")
        .navigationTitle("下载书架")
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                if let onClose {
                    Button("完成") { onClose() }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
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
            if store.works.isEmpty {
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

            if work.readingStatusSafe == "reading" && work.progressRatioSafe > 0.01 {
                ProgressView(value: min(1, max(0, work.progressRatioSafe)))
                    .padding(.top, 2)
            }
        }
        .padding(.vertical, 2)
    }

    private var statusBadge: some View {
        let (text, color): (String, Color) = {
            switch work.readingStatusSafe {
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
