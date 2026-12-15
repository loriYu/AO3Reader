import SwiftUI
import UIKit

private struct ReaderPrefs: Codable {
    var fontSize: Int = 18
    var lineHeight: Double = 1.75
    var paragraphSpacing: Double = 10
    var margin: Int = 16
    var theme: String = "light"

    private static let key = "reader.prefs.v1"

    static func load() -> ReaderPrefs {
        guard let data = UserDefaults.standard.data(forKey: key),
              let prefs = try? JSONDecoder().decode(ReaderPrefs.self, from: data) else {
            return ReaderPrefs()
        }
        return prefs
    }

    func save() {
        if let data = try? JSONEncoder().encode(self) {
            UserDefaults.standard.set(data, forKey: Self.key)
        }
    }
}

struct LocalReaderScreen: View {
    let work: DownloadedWork

    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var downloadStore: DownloadStore

    @State private var prefs = ReaderPrefs.load()
    @State private var plainText: String = ""
    @State private var loaded = false
    @State private var exporting = false
    @State private var exportError: String?
    @State private var showMeta = false
    @State private var diagText: String?
    @State private var progress: Double = 0
    @State private var pageIndex: Int = 0
    @State private var pageCount: Int = 1
    @State private var scrubbing = false
    @State private var showPanel = false
    @State private var readerVC: PagedReaderVC?
    @State private var chapters: [ReaderChapter] = []
    @State private var showToc = false
    @State private var bookmarks: [ReaderBookmark] = []
    @State private var excluded: Set<Int> = []
    @State private var bookmarkToast = false

    private var themeColors: (bg: UIColor, fg: UIColor) {
        ReaderTheme.colors(prefs.theme)
    }

    private var themeColor: Color { Color(themeColors.bg) }

    var body: some View {
        NavigationStack {
            ZStack {
                themeColor
                if loaded {
                    NativeReader(
                        text: plainText,
                        fontSize: prefs.fontSize,
                        lineHeight: prefs.lineHeight,
                        paragraphSpacing: prefs.paragraphSpacing,
                        margin: CGFloat(prefs.margin),
                        foreground: themeColors.fg,
                        background: themeColors.bg,
                        startRatio: work.progressRatioSafe,
                        bookmarks: bookmarks,
                        excluded: excluded,
                        onPageChange: { idx, count in
                            pageIndex = idx
                            pageCount = count
                            progress = count > 1 ? Double(idx) / Double(count - 1) : 1
                            downloadStore.updateProgress(id: work.id, ratio: progress)
                        },
                        onTogglePanel: { showPanel.toggle() },
                        onChapters: { if chapters != $0 { chapters = $0 } },
                        onPersistAdd: { title, location in
                            ReaderBookmarkStore.add(work.id, title: title, location: location)
                            let fresh = ReaderBookmarkStore.load(work.id)
                            if fresh != bookmarks { bookmarks = fresh }
                            showBookmarkToast()
                        },
                        onPersistExclude: { location in
                            ReaderBookmarkStore.addExcluded(work.id, location: location)
                            let fresh = ReaderBookmarkStore.loadExcluded(work.id)
                            if fresh != excluded { excluded = fresh }
                        },
                        onReady: { readerVC = $0 }
                    )
                }
                VStack {
                    Spacer()
                    if showPanel {
                        bottomPanel
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }
                if bookmarkToast {
                    Text("已加入目录")
                        .font(.system(size: 15))
                        .padding(.horizontal, 18)
                        .padding(.vertical, 10)
                        .background(.ultraThinMaterial)
                        .clipShape(Capsule())
                        .transition(.opacity)
                        .allowsHitTesting(false)
                }
            }
            .background(themeColor.ignoresSafeArea(.container, edges: .bottom))
            .navigationTitle(work.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("完成") { dismiss() }
                }
            }
        }
        .animation(.easeInOut(duration: 0.2), value: showPanel)
        .alert("导出", isPresented: Binding(
            get: { exportError != nil },
            set: { if !$0 { exportError = nil } }
        )) {
            Button("好", role: .cancel) {}
        } message: {
            Text(exportError ?? "")
        }
        .sheet(isPresented: $showMeta) {
            MetaSheet(work: work, diagnostic: diagText)
        }
        .sheet(isPresented: $showToc) {
            TocSheet(chapters: chapters) { ch in
                showPanel = false
                readerVC?.jumpToLocation(ch.location)
            } onDelete: { ch in
                if ch.custom {
                    ReaderBookmarkStore.remove(work.id, location: ch.location)
                    let fresh = ReaderBookmarkStore.load(work.id)
                    if fresh != bookmarks { bookmarks = fresh }
                    readerVC?.removeBookmark(location: ch.location)
                } else {
                    // 误判的自动章节：加入排除集合，持久化与状态刷新走 VC 回调
                    readerVC?.excludeChapter(location: ch.location)
                }
            }
        }
        .onAppear {
            prepareText()
            bookmarks = ReaderBookmarkStore.load(work.id)
            excluded = ReaderBookmarkStore.loadExcluded(work.id)
            downloadStore.markReading(id: work.id)
            UIApplication.shared.isIdleTimerDisabled = true
        }
        .onDisappear {
            persistProgress()
            UIApplication.shared.isIdleTimerDisabled = false
        }
    }

    // MARK: - 文本准备

    private func prepareText() {
        let file = downloadStore.fileURL(for: work)
        guard let raw = try? String(contentsOf: file, encoding: .utf8), !raw.isEmpty else {
            exportError = "本地文件读取失败"
            return
        }
        plainText = work.fileName.lowercased().hasSuffix(".txt") ? raw : TXTExporter.plainText(from: raw, dropHeader: false)
        loaded = true
    }

    private func persistProgress() {
        downloadStore.updateProgress(id: work.id, ratio: progress)
    }

    private func showBookmarkToast() {
        bookmarkToast = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) {
            bookmarkToast = false
        }
    }

    private func commit() {
        prefs.save()
    }

    // MARK: - 底栏

    private var bottomPanel: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                Text("\(pageIndex + 1)/\(pageCount)")
                    .font(.caption)
                    .monospacedDigit()
                    .frame(width: 52)
                Slider(
                    value: Binding(get: { progress }, set: { progress = $0 }),
                    in: 0...1,
                    onEditingChanged: { editing in
                        scrubbing = editing
                        if !editing {
                            let idx = pageCount > 1
                                ? Int(round(progress * Double(pageCount - 1))) : 0
                            readerVC?.goToPage(idx)
                        }
                    }
                )
                Text("\(Int(progress * 100))%")
                    .font(.caption)
                    .monospacedDigit()
                    .frame(width: 40)
            }
            HStack(spacing: 8) {
                Button {
                    prefs.fontSize = max(13, prefs.fontSize - 1)
                    commit()
                } label: {
                    Image(systemName: "textformat.size.smaller")
                }
                Slider(value: fontSizeBinding, in: 13...44, step: 1)
                Button {
                    prefs.fontSize = min(44, prefs.fontSize + 1)
                    commit()
                } label: {
                    Image(systemName: "textformat.size.larger")
                }
            }
            HStack(spacing: 12) {
                Text("行距").font(.caption).frame(width: 28)
                Slider(value: lineHeightBinding, in: 1.2...2.4, step: 0.05)
                Text("段距").font(.caption).frame(width: 28)
                Slider(value: paraBinding, in: 4...28, step: 1)
                Text("边距").font(.caption).frame(width: 28)
                Slider(value: marginBinding, in: 10...36, step: 1)
            }
            HStack(spacing: 4) {
                panelButton(icon: "list.bullet", disabled: chapters.isEmpty) { showToc = true }
                panelButton(icon: "paintbrush") {
                    prefs.theme = nextTheme(prefs.theme)
                    commit()
                }
                panelButton(icon: "info.circle") { showMeta = true }
                panelButton(icon: "square.and.arrow.up", disabled: exporting) { exportTXT() }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(.ultraThinMaterial)
    }

    private var fontSizeBinding: Binding<Double> {
        Binding(
            get: { Double(prefs.fontSize) },
            set: { prefs.fontSize = Int($0); commit() }
        )
    }

    private var lineHeightBinding: Binding<Double> {
        Binding(
            get: { prefs.lineHeight },
            set: { prefs.lineHeight = $0; commit() }
        )
    }

    private var paraBinding: Binding<Double> {
        Binding(
            get: { prefs.paragraphSpacing },
            set: { prefs.paragraphSpacing = $0; commit() }
        )
    }

    private var marginBinding: Binding<Double> {
        Binding(
            get: { Double(prefs.margin) },
            set: { prefs.margin = Int($0); commit() }
        )
    }

    private func panelButton(icon: String, disabled: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: 18))
                .frame(maxWidth: .infinity, minHeight: 38)
        }
        .disabled(disabled)
    }

    private func nextTheme(_ theme: String) -> String {
        switch theme {
        case "light": return "sepia"
        case "sepia": return "sage"
        case "sage": return "receipt"
        case "receipt": return "forest"
        case "forest": return "dark"
        default: return "light"
        }
    }

    // MARK: - 导出 TXT

    private func exportTXT() {
        let file = downloadStore.fileURL(for: work)
        guard let raw = try? String(contentsOf: file, encoding: .utf8), !raw.isEmpty else {
            exportError = "本地文件读取失败"
            return
        }
        exporting = true
        let text = work.fileName.lowercased().hasSuffix(".txt") ? raw : TXTExporter.plainText(from: raw)
        let name = TXTExporter.safeFileName(title: work.title, author: work.author)
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent(name)
        do {
            try text.write(to: tmp, atomically: true, encoding: .utf8)
            presentShare(fileURL: tmp)
        } catch {
            exportError = "导出失败：\(error.localizedDescription)"
        }
        exporting = false
    }

    private func presentShare(fileURL: URL) {
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else {
            return
        }
        let root = scene.windows.first(where: { $0.isKeyWindow })?.rootViewController
            ?? scene.windows.first?.rootViewController
        guard var top = root else { return }
        while let presented = top.presentedViewController {
            top = presented
        }
        let vc = UIActivityViewController(activityItems: [fileURL], applicationActivities: nil)
        vc.popoverPresentationController?.sourceView = top.view
        top.present(vc, animated: true)
    }
}

/// 作品元数据详情弹层。
private struct MetaSheet: View {
    let work: DownloadedWork
    var diagnostic: String?
    @Environment(\.dismiss) private var dismiss

    private static let dateFormatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    var body: some View {
        NavigationStack {
            List {
                if let diagnostic {
                    Section("布局诊断") {
                        Text(diagnostic).font(.caption).monospaced()
                    }
                }
                Section("作品") {
                    row("标题", work.title)
                    row("作者", work.author)
                    if !work.statusSafe.isEmpty { row("状态", work.statusSafe) }
                    if let words = work.wordCount { row("字数", Self.formatWords(words)) }
                    if let chapters = work.chapterCount { row("章节", "\(chapters)") }
                    if !work.languageSafe.isEmpty { row("语言", work.languageSafe) }
                    if !work.seriesSafe.isEmpty { row("系列", work.seriesSafe) }
                }
                if !work.fandomsSafe.isEmpty {
                    rowSection("圈子", work.fandomsSafe)
                }
                if !work.relationshipsSafe.isEmpty {
                    rowSection("CP", work.relationshipsSafe)
                }
                if !work.charactersSafe.isEmpty {
                    rowSection("角色", work.charactersSafe)
                }
                if !work.categorySafe.isEmpty {
                    rowSection("分类", work.categorySafe)
                }
                if !work.ratingSafe.isEmpty {
                    row("评级", work.ratingSafe)
                }
                if !work.warningsSafe.isEmpty {
                    rowSection("警告", work.warningsSafe)
                }
                if !work.generalTagsSafe.isEmpty {
                    rowSection("标签", work.generalTagsSafe)
                }
                if !work.summarySafe.isEmpty {
                    Section("简介") {
                        Text(work.summarySafe)
                            .font(.body)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Section("来源") {
                    row("镜像", work.sourceMirror)
                    row("入库", Self.dateFormatter.string(from: work.downloadedAt))
                }
            }
            .navigationTitle("作品信息")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack(alignment: .top) {
            Text(label).foregroundColor(.secondary)
            Spacer(minLength: 12)
            Text(value).multilineTextAlignment(.trailing)
        }
    }

    private func rowSection(_ label: String, _ items: [String]) -> some View {
        Section(label) {
            Text(items.joined(separator: "、"))
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private static func formatWords(_ n: Int) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        return formatter.string(from: NSNumber(value: n)) ?? "\(n)"
    }
}

/// 章节目录弹层：点击章节跳到对应页；每行右侧常驻删除按钮（手动项删书签，自动项排除）。
private struct TocSheet: View {
    let chapters: [ReaderChapter]
    let onJump: (ReaderChapter) -> Void
    let onDelete: (ReaderChapter) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List(chapters) { ch in
                HStack {
                    Text(ch.title)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentShape(Rectangle())
                        .onTapGesture {
                            onJump(ch)
                            dismiss()
                        }
                    Spacer(minLength: 12)
                    Button(role: .destructive) {
                        onDelete(ch)
                    } label: {
                        Image(systemName: "trash")
                            .font(.system(size: 16))
                    }
                    .buttonStyle(.borderless)
                }
            }
            .navigationTitle("目录")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }
}
