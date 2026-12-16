import SwiftUI
import WebKit
import UIKit
import UniformTypeIdentifiers

/// 跨 WebView/浮层重建保留的会话级状态：已灌入 FA 的文件名集合。
/// 用引用类型承载，避免 SwiftUI View 结构体每次重建把已灌记录清空。
private final class SessionImport {
    static let shared = SessionImport()
    var files: Set<String> = []
}

/// 书库 WebView 常驻会话：底栏切到探测/镜像时 FicArchiveScreen 会被卸载，
/// 但 WebView 实例与 Coordinator 由本会话持有，不随视图树销毁；切回时摘离挂回，
/// 保留已渲染 DOM 与滚动位置，避免每次重载 fa.html 再读库重绘造成的空白帧。
/// Coordinator 的回调闭包在 FAWebView 每次重新挂载时重绑到当前 Screen。
fileprivate final class LibrarySession {
    static let shared = LibrarySession()
    private init() {}

    /// 常驻的 WebView 实例；nil 表示首次尚未创建。
    var webView: WKWebView?
    /// 与 WebView 配套的桥接协调器；跨 Screen 重建保留，闭包由 FAWebView 每次挂载重绑。
    var coordinator: FAWebView.Coordinator?
    /// 页面是否已加载完成。
    var webReady: Bool = false
    /// 复用实例刚挂回，下一帧需强制对齐容器 frame 并归零横向偏移、重算视口。
    var needsLayoutAlign = false
    /// 摘离前保存的滚动位置，挂回对齐后恢复纵向（横向始终归零）。
    var savedOffset: CGPoint?

    /// 切走书库：暂停前端定时器/后台轮询。
    func suspendFrontend() {
        webView?.evaluateJavaScript("globalThis.__faSuspend && globalThis.__faSuspend()")
    }

    /// 切回书库：恢复前端。
    func resumeFrontend() {
        webView?.evaluateJavaScript("globalThis.__faResume && globalThis.__faResume()")
    }
}

/// 最小嵌入原型：把 FicArchive 单文件加载进 WKWebView，
/// 用于真机验证：渲染 / CSP 是否放行脚本 / IndexedDB 跨重启是否持久。
/// FA 只存元数据不落正文，正文仍在我方沙盒；新下载自动入库，卡片带阅读进度条。
struct FicArchiveScreen: View {
    @EnvironmentObject private var downloadStore: DownloadStore
    @EnvironmentObject private var mirrorStore: MirrorStore
    /// 从镜像网页浮层进入书库时传入：点左上角「完成」关闭书库、回到镜像网页。
    /// 主底栏进入时不传，不显示返回按钮。
    let onDone: (() -> Void)?
    /// 是否为当前可见页。常驻层级里隐藏（切到探测/镜像）时为 false：挂起前端、复位导航栏，
    /// 不参与交互；可见时恢复。浮层场景恒为 true。
    let isActive: Bool

    init(onDone: (() -> Void)? = nil, isActive: Bool = true) {
        self.onDone = onDone
        self.isActive = isActive
    }

    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.scenePhase) private var scenePhase
    @State private var webView: WKWebView?
    @State private var message: String = "尚未加载"
    @State private var showAlert = false
    @State private var readerWork: DownloadedWork?
    @State private var deleteWork: DownloadedWork?
    @State private var bulkDeleteFiles: [String] = []
    @State private var bulkMergeFiles: [String] = []
    @State private var showTrash = false
    @State private var dedupeReport: DownloadStore.DedupeReport?
    @State private var confirmDedupe = false
    @State private var dedupeEmpty = false
    @State private var webReady = false
    @State private var bgImage: UIImage?
    @State private var showThermal = false
    /// 诊断：上一次 WKWebView 实例指针，比对切回是否复用同一实例。
    private static var lastWebPtr: UInt = 0
    /// v1.56-debug4 诊断：前台性能采样工作项，进后台即取消。
    @State private var perfWork: DispatchWorkItem?
    /// 本次会话已送入 FA 的文件名（FA 侧按哈希去重，重启后以我方书架为准重建）。
    /// 只读访问共享会话集合；增删改走 SessionImport.shared.files。
    private var injectedFiles: Set<String> { SessionImport.shared.files }
    /// 预置皮肤：default / frosted / receipt。
    @AppStorage("fa.skin.v1") private var skinKey: String = "default"
    /// 原生顶栏跟随 App 系统昼夜（与探测/镜像/下载一致），不跟随 FA 内部皮肤。
    private var isDark: Bool { colorScheme == .dark }
    private var navBarScheme: ColorScheme { isDark ? .dark : .light }
    private var navBarBg: Color { isDark ? darkBg : lightBg }
    private var navBarFg: UIColor { isDark ? darkFg : lightFg }

    private let darkBg = Color(red: 32/255, green: 36/255, blue: 33/255)
    private let lightBg = Color(red: 1, green: 1, blue: 1)
    private let darkFg = UIColor(red: 232/255, green: 232/255, blue: 223/255, alpha: 1)
    private let lightFg = UIColor(red: 48/255, green: 46/255, blue: 42/255, alpha: 1)

    /// 写栏时实时读 traitCollection 判定昼夜；不能只靠 SwiftUI 环境快照——冷启动/
    /// 转场早期 colorScheme 可能还是浅色，环境值解析滞后，会把整套浅色写进顶栏。
    private func runtimeDark() -> Bool {
        if let style = liveNavBar()?.traitCollection.userInterfaceStyle {
            if style == .dark { return true }
            if style == .light { return false }
        }
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        for scene in scenes {
            if let win = scene.windows.first(where: { $0.isKeyWindow }) {
                return win.traitCollection.userInterfaceStyle == .dark
            }
        }
        return colorScheme == .dark
    }

    /// 用 UIKit 外观直接给导航栏刷不透明底色（SwiftUI 的 toolbarBackground 在
    /// 内嵌 WebView 的滚动容器里常被透明 scrollEdgeAppearance 盖掉，不生效）。
    private func styleNavBar() {
        let dark = runtimeDark()
        let bg: Color = dark ? darkBg : lightBg
        let fg: UIColor = dark ? darkFg : lightFg
        let appear = UINavigationBarAppearance()
        appear.configureWithOpaqueBackground()
        appear.backgroundColor = UIColor(bg)
        appear.titleTextAttributes = [.foregroundColor: fg]
        appear.shadowColor = .clear
        let proxy = UINavigationBar.appearance()
        proxy.standardAppearance = appear
        proxy.scrollEdgeAppearance = appear
        proxy.compactAppearance = appear
        proxy.tintColor = fg
        // 关键：代理 tintColor/外观只对新建栏生效；当前已存在的 live 栏不会回填，
        // 必须直接写实例，否则按钮/图标仍保留系统蓝 #0091FF、栏仍半透明。
        applyToLiveBar(appear, bg: bg, fg: fg)
    }

    /// 把外观与配色直接写到真机当前可见的导航栏实例上。
    private func applyToLiveBar(_ appear: UINavigationBarAppearance, bg: Color, fg: UIColor) {
        writeLiveBar(appear, bg: bg, fg: fg)
        // SwiftUI 在布局/转场后可能再次回填默认外观，延迟二次写入顶住；
        // 二次写入时重新读 trait 判定，避免沿用早期浅色快照。
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
            let dark = self.runtimeDark()
            let bg2: Color = dark ? self.darkBg : self.lightBg
            let fg2: UIColor = dark ? self.darkFg : self.lightFg
            let appear2 = UINavigationBarAppearance()
            appear2.configureWithOpaqueBackground()
            appear2.backgroundColor = UIColor(bg2)
            appear2.titleTextAttributes = [.foregroundColor: fg2]
            appear2.shadowColor = .clear
            let proxy2 = UINavigationBar.appearance()
            proxy2.standardAppearance = appear2
            proxy2.scrollEdgeAppearance = appear2
            proxy2.compactAppearance = appear2
            proxy2.tintColor = fg2
            self.writeLiveBar(appear2, bg: bg2, fg: fg2)
        }
    }

    private func writeLiveBar(_ appear: UINavigationBarAppearance, bg: Color, fg: UIColor) {
        guard let bar = liveNavBar() else { return }
        bar.standardAppearance = appear
        bar.scrollEdgeAppearance = appear
        bar.compactAppearance = appear
        bar.tintColor = fg
        bar.barTintColor = UIColor(bg)
        bar.backgroundColor = UIColor(bg)
        bar.isTranslucent = false
    }

    /// 离开书库时把全局导航栏外观还原成系统默认，避免书库的固定配色泄漏到探测/镜像/下载等原生页。
    private func resetNavBar() {
        let appear = UINavigationBarAppearance()
        appear.configureWithDefaultBackground()
        let proxy = UINavigationBar.appearance()
        proxy.standardAppearance = appear
        proxy.scrollEdgeAppearance = appear
        proxy.compactAppearance = appear
        proxy.tintColor = UIColor(red: 140/255, green: 166/255, blue: 202/255, alpha: 1)
    }

    /// 顶栏按系统昼夜刷新（FA 内部皮肤不影响原生顶栏）。
    private func syncFaTheme() {
        styleNavBar()
        guard webReady, let wv = webView else { return }
        let dark = runtimeDark()
        // 把系统昼夜推给 WebView；前端已手动锁定主题（__faSysLock）时不覆盖本地选择。
        wv.evaluateJavaScript("globalThis.__faSysDark = \(dark ? "true" : "false"); globalThis.__faRender && globalThis.__faRender();")
    }

    /// 把本地 HTML 转成 TXT，经系统分享面板投递到外部阅读器（Reeden 等）。
    /// 沙盒隔离下无法静默写入外部 App 容器，必须由系统面板选择目标 App。
    private func deliverToReeden(_ work: DownloadedWork) {
        // 已投递过：有回填书号则直达该书，否则拉起 Reeden 书架。
        if work.isDelivered {
            openReeden(work)
            return
        }
        let file = downloadStore.fileURL(for: work)
        guard let html = try? String(contentsOf: file, encoding: .utf8), !html.isEmpty else {
            message = "本地文件读取失败：\(work.title)"
            showAlert = true
            return
        }
        let text = TXTExporter.plainText(from: html)
        let name = TXTExporter.safeFileName(title: work.title, author: work.author)
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent(name)
        do {
            try text.write(to: tmp, atomically: true, encoding: .utf8)
            downloadStore.markDelivered(work)
            lastDeliveredWorkId = work.id
            presentShare(fileURL: tmp)
        } catch {
            message = "投递失败：\(error.localizedDescription)"
            showAlert = true
        }
    }

    private func presentShare(fileURL: URL) {
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
        let root = scene.windows.first(where: { $0.isKeyWindow })?.rootViewController
            ?? scene.windows.first?.rootViewController
        guard var top = root else { return }
        while let presented = top.presentedViewController { top = presented }
        let vc = UIActivityViewController(activityItems: [fileURL], applicationActivities: nil)
        vc.popoverPresentationController?.sourceView = top.view
        top.present(vc, animated: true)
    }

    /// 拉起 Reeden：已回填书号走 `open_book?id=` 直达，否则回落书架。
    /// 注：未列入 LSApplicationQueriesSchemes 时 canOpenURL 恒为 false，故直接 open，失败由系统兜底。
    private func openReeden(_ work: DownloadedWork) {
        let urlString: String
        if let id = DownloadStore.normalizeReedenId(work.reedenIdSafe) {
            let encoded = id.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? id
            urlString = "reeden://open_book?id=\(encoded)"
        } else {
            urlString = "reeden://"
        }
        guard let url = URL(string: urlString) else { return }
        UIApplication.shared.open(url)
    }

    /// 回前台时检查剪贴板：抽到 Reeden 书号后，优先对应到最近投递的书直接询问绑定；
    /// 对应不上再引导进绑定页手动选书。
    private func checkPastedReedenId() {
        guard let raw = UIPasteboard.general.string else { return }
        guard let id = DownloadStore.normalizeReedenId(raw) else { return }
        if id == lastDetectedId { return }
        if downloadStore.works.contains(where: { $0.reedenIdSafe == id }) { return }

        // 最近投递的那本书，且仍未绑定 → 直接弹绑定确认。
        if let wid = lastDeliveredWorkId,
           let work = downloadStore.works.first(where: { $0.id == wid }),
           !work.hasReedenId {
            lastDetectedId = id
            detectedReedenId = id
            pendingBindWork = work
            return
        }

        // 没有可对应的记录：有待绑定的书才引导进绑定页。
        guard downloadStore.works.contains(where: { $0.isDelivered && !$0.hasReedenId }) else { return }
        lastDetectedId = id
        detectedReedenId = id
    }

    // MARK: - 备份导出

    /// 等待 FA 快照回传期间暂存已打包的目录条目。
    @State private var pendingBackupWorks: [BackupWork] = []
    @State private var pendingBackupSkipped = 0
    @State private var showImportPicker = false
    @State private var showSync = false
    @State private var showReedenBind = false
    /// 最近一次经分享面板投递出去的书，用于回前台时把剪贴板书号直接对应到它。
    @State private var lastDeliveredWorkId: String?
    /// 待直接绑定的书（已能和剪贴板书号对应上）。
    @State private var pendingBindWork: DownloadedWork?
    /// 回前台时从剪贴板抽到的 Reeden 书号，待用户选择回填到哪本书。
    @State private var detectedReedenId: String?
    /// 绑定弹窗的显隐绑定（提成属性，避免超长视图表达式触发类型检查超时）。
    private var bindWorkBinding: Binding<Bool> {
        Binding(get: { pendingBindWork != nil }, set: { if !$0 { pendingBindWork = nil } })
    }
    /// 剪贴板书号检测弹窗的显隐绑定。
    private var reedenDetectedBinding: Binding<Bool> {
        Binding(get: { detectedReedenId != nil && pendingBindWork == nil }, set: { if !$0 { detectedReedenId = nil } })
    }
    /// 删除单书弹窗的显隐绑定。
    private var deleteWorkBinding: Binding<Bool> {
        Binding(get: { deleteWork != nil }, set: { if !$0 { deleteWork = nil } })
    }
    /// 批量删除确认弹窗的显隐绑定。
    private var bulkDeleteBinding: Binding<Bool> {
        Binding(get: { !bulkDeleteFiles.isEmpty }, set: { if !$0 { bulkDeleteFiles = [] } })
    }
    /// 合并确认弹窗的显隐绑定。
    private var bulkMergeBinding: Binding<Bool> {
        Binding(get: { !bulkMergeFiles.isEmpty }, set: { if !$0 { bulkMergeFiles = [] } })
    }
    /// 本次会话已提示过的书号，避免反复弹窗。
    @State private var lastDetectedId: String?
    @StateObject private var syncStore = SyncStore()
    @State private var pendingImportCount = 0
    @State private var pendingImportFailed = 0
    @State private var pendingImportFailedEmpty = 0

    /// 生成读取 FA 生效元数据（含人工覆盖）的 JS，返回 JSON 字符串。
    private func faMetaListJS() -> String {
        """
        (function(){
          try {
            var arr = (typeof state !== 'undefined' && state.works) || [];
            var items = arr.map(function(w){
              var m = w;
              try { if (typeof FicArchiveDomain !== 'undefined' && FicArchiveDomain.workMeta) { m = FicArchiveDomain.workMeta(w); } } catch(e){}
              var files = (w.versions||[]).map(function(v){return v.filename||v.path||'';}).filter(Boolean);
              return { file: files[0]||'', allFiles: files,
                       title: m.title||'', authors:(m.authors||[]).join('、') };
            });
            return JSON.stringify(items);
          } catch(e){ return '[]'; }
        })();
        """
    }

    /// 读取 FA 当前私人标记（供备份前同步回原生目录）。
    private func marksListJS() -> String {
        """
        (function(){
          try { return JSON.stringify(window.__faCollectMarks ? window.__faCollectMarks() : []); }
          catch(e){ return '[]'; }
        })();
        """
    }

    /// 打包在库作品：目录元数据 + FA 索引快照 + 原始 HTML 正文，合成单个备份文件。
    /// 回收站作品不进入备份；投递状态不记录。FA 快照取不到时不阻断目录与 TXT 导出。
    private func exportBackup() {
        guard !downloadStore.activeWorks.isEmpty else {
            message = "书架为空，无可备份作品"
            showAlert = true
            return
        }
        // 先把 FA 生效的书名/作者（含人工覆盖）回写我方目录，确保备份里保存的是新名字。
        webView?.evaluateJavaScript(faMetaListJS()) { value, _ in
            if let s = value as? String,
               let data = s.data(using: .utf8),
               let arr = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] {
                for it in arr {
                    let files = (it["allFiles"] as? [String]) ?? [(it["file"] as? String ?? "")]
                    let title = it["title"] as? String ?? ""
                    let authors = it["authors"] as? String ?? ""
                    self.downloadStore.applyFaMeta(files: files, title: title, authors: authors)
                }
            }
            self.finishExportBackup()
        }
    }

    private func finishExportBackup() {
        // 打包前先把 FA 当前私人标记拉回原生目录，保证备份目录条目带最新标记（FA 快照之外的兜底）。
        webView?.evaluateJavaScript(marksListJS()) { value, _ in
            if let s = value as? String,
               let data = s.data(using: .utf8),
               let items = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] {
                self.downloadStore.applyFaMarks(items: items)
            }
            self.finishExportBackupCore()
        }
    }

    private func finishExportBackupCore() {
        let source = downloadStore.activeWorks
        var entries: [BackupWork] = []
        var skipped = 0
        for w in source {
            guard let html = try? String(contentsOf: downloadStore.fileURL(for: w), encoding: .utf8),
                  !html.isEmpty else {
                skipped += 1
                continue
            }
            entries.append(BackupBuilder.makeWork(w, html: html))
        }
        guard !entries.isEmpty else {
            message = "本地正文读取失败，无法备份"
            showAlert = true
            return
        }
        pendingBackupWorks = entries
        pendingBackupSkipped = skipped
        // makeFullBackup 是异步 Promise；evaluateJavaScript 不保证等待 Promise 落定，
        // 故经 faBridge 回调把快照字符串回传，避免直接拿到空值。
        let js = """
        (function(){
          function done(text, err){
            try { window.webkit.messageHandlers.faBridge.postMessage({action:"faBackup", text:text||null, error:err||null}); } catch(e){}
          }
          try {
            if (typeof makeFullBackup !== 'function') { done(null, 'no-fn'); return; }
            makeFullBackup().then(function(t){ done(t); })
              .catch(function(e){ done(null, String(e && e.message || e)); });
          } catch(e){ done(null, String(e && e.message || e)); }
        })();
        """
        webView?.evaluateJavaScript(js)
    }

    /// FA 快照经桥接回传后，与已打包条目合成备份文件。
    private func handleFaBackup(_ fa: String?) {
        writeBackup(works: pendingBackupWorks, faBackup: fa, skipped: pendingBackupSkipped)
    }

    private func writeBackup(works: [BackupWork], faBackup: String?, skipped: Int) {
        guard let data = BackupBuilder.encode(works: works, faBackup: faBackup, mirrors: mirrorStore.mirrors) else {
            message = "备份打包失败"
            showAlert = true
            return
        }
        let name = "AO3备份-\(BackupBuilder.fileStamp()).zip"
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent(name)
        do {
            try data.write(to: tmp, options: .atomic)
            let faNote = faBackup == nil ? "（未含 FA 索引快照）" : ""
            message = "已导出 \(works.count) 部作品\(faNote)" + (skipped > 0 ? "，跳过 \(skipped) 部读取失败" : "")
            presentShare(fileURL: tmp)
        } catch {
            message = "备份写入失败：\(error.localizedDescription)"
            showAlert = true
        }
    }

    // MARK: - 备份导入

    /// 消费经「分享 / 打开方式」送入的备份文件。
    private func consumePendingImport() {
        guard let url = PendingImport.shared.url else { return }
        PendingImport.shared.url = nil
        handleImport(url: url)
    }

    /// 单本 TXT 入库：解析纯文本头部元数据，正文包成 HTML 进入目录，再回灌 FA 卡片。
    private func handleSingleTxt(data: Data, fileName: String) {
        guard let txt = String(data: data, encoding: .utf8),
              !txt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            message = "TXT 内容为空或编码无法识别"
            showAlert = true
            return
        }
        let work = downloadStore.addPlain(txt: txt, sourceURL: fileName, originalFileName: fileName)
        SessionImport.shared.files.removeAll()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            self.syncNew()
            self.pushProgress()
            self.showLibrary()
        }
        message = "已导入《\(work.title)》"
        showAlert = true
    }

    /// ZIP 批量导入：解压包内全部 .txt，逐本走纯文本解析入库。
    private func handleZip(data: Data, fileName: String) {
        let entries: [ZipEntry]
        do {
            entries = try ZipExtractor.extract(zipData: data)
        } catch {
            message = "ZIP 解压失败：\(error.localizedDescription)（\(fileName)）"
            showAlert = true
            return
        }

        var imported = 0
        var failed = 0
        var skipped = 0
        var seen = Set<String>()
        downloadStore.ensureDirectory()

        for entry in entries {
            let base = (entry.name as NSString).lastPathComponent
            let lower = base.lowercased()
            guard lower.hasSuffix(".txt") else { skipped += 1; continue }
            if seen.contains(base) { continue }
            seen.insert(base)
            guard let txt = String(data: entry.data, encoding: .utf8),
                  !txt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                failed += 1
                continue
            }
            // 导入一律按单本入库，不猜合并不误并；同书章节后续在书库里多选手动合并。
            _ = downloadStore.addPlain(txt: txt, sourceURL: base, originalFileName: base)
            imported += 1
        }

        SessionImport.shared.files.removeAll()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            self.syncNew()
            self.pushProgress()
            self.showLibrary()
        }

        if imported == 0 {
            message = "ZIP 内未识别到可导入的 TXT 作品"
                + (failed > 0 ? "（\(failed) 部内容为空或编码无法识别）" : "")
        } else {
            message = "已导入 \(imported) 部作品"
                + (failed > 0 ? "，\(failed) 部读取/解析失败" : "")
                + (skipped > 0 ? "，跳过 \(skipped) 个非 TXT 文件" : "")
        }
        showAlert = true
    }

    private func handleImport(url: URL) {
        let fm = FileManager.default
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }

        // 安全作用域 / 云端文件先拷进沙盒临时目录，避免源 url 权限、云占位或对方临时目录被清理导致读不到。
        var resolved = url
        var permDenied = false
        var copyNote = ""
        let ext = url.pathExtension
        let tmpURL = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent(UUID().uuidString)
            .appendingPathExtension(ext.isEmpty ? "bin" : ext)
        do {
            try fm.copyItem(at: url, to: tmpURL)
            resolved = tmpURL
        } catch {
            let ns = error as NSError
            // 257/258 为无读取权限；侧载容器跨 App 开放 url 常拿不到安全作用域（scoped=false）。
            if ns.code == 257 || ns.code == 258 || !scoped {
                permDenied = true
                copyNote = "；无访问权限 \(ns.code)"
            } else {
                copyNote = "；拷贝失败 \(ns.code) \(error.localizedDescription)"
            }
        }

        // 诊断：标记是否为 iCloud 云端项（未下载到本地时读取可能失败）。
        var diag = ""
        if let vals = try? resolved.resourceValues(forKeys: [.isUbiquitousItemKey]),
           let cloud = vals.isUbiquitousItem, cloud {
            diag = "；文件位于 iCloud 云端"
        }

        func permissionHint() -> String {
            "分享来的文件无访问权限。请先把 TXT/ZIP 存到本机「文件」App，再从书库菜单「导入作品（TXT / ZIP）」选择。（\(url.lastPathComponent)）"
        }

        if !fm.fileExists(atPath: resolved.path) {
            message = permDenied ? permissionHint() : "文件读取失败：源文件不存在\(copyNote)（\(url.lastPathComponent)）"
            showAlert = true
            return
        }

        let data: Data
        do {
            data = try Data(contentsOf: resolved)
        } catch {
            let ns = error as NSError
            if permDenied || ns.code == 257 || ns.code == 258 {
                message = permissionHint()
            } else {
                message = "文件读取失败（错误 \(ns.code)）\(copyNote)\(diag)：\(url.lastPathComponent)"
            }
            showAlert = true
            return
        }
        if data.isEmpty {
            message = "文件内容为空：\(url.lastPathComponent)"
            showAlert = true
            return
        }

        // 单本 TXT（AO3 纯文本导出）：解析纯文本头进我方书库，不走备份信封。
        if url.pathExtension.lowercased() == "txt" {
            handleSingleTxt(data: data, fileName: url.lastPathComponent)
            return
        }
        // ZIP 压缩包：解压后逐本 TXT 入库。
        // 注意：历史备份包沿用 .zip 后缀，但内容其实是裸 JSON 信封；先识别备份信封，
        // 命中走备份恢复，避免被误当 ZIP 解压报 invalidArchive（错误 0）。
        if url.pathExtension.lowercased() == "zip" {
            if BackupBuilder.decode(data: data) == nil {
                handleZip(data: data, fileName: url.lastPathComponent)
                return
            }
        }
        guard let envelope = BackupBuilder.decode(data: data) else {
            message = "备份格式无法识别或已损坏"
            showAlert = true
            return
        }
        var restored: [DownloadedWork] = []
        var failed = 0
        var failedEmpty = 0
        downloadStore.ensureDirectory()
        for b in envelope.works {
            let work = BackupBuilder.toWork(b)
            let file = downloadStore.fileURL(for: work)
            guard !b.html.isEmpty else {
                failed += 1
                failedEmpty += 1
                continue
            }
            do {
                try b.html.write(to: file, atomically: true, encoding: .utf8)
                restored.append(work)
            } catch {
                failed += 1
            }
        }
        downloadStore.restoreWorks(restored)
        if let ms = envelope.mirrors, !ms.isEmpty {
            mirrorStore.replace(ms)
        }
        pendingImportCount = restored.count
        pendingImportFailed = failed
        pendingImportFailedEmpty = failedEmpty
        SessionImport.shared.files.removeAll()

        if let fa = envelope.faBackup, !fa.isEmpty {
            FAWebView.Coordinator.autoConfirmRestore = true
            let js = """
            (function(){
              function postRestore(ok, err){
                try { window.webkit.messageHandlers.faBridge.postMessage({action:"faRestore", ok:!!ok, error:err||null}); } catch(e){}
              }
              function doRestore(){
                // 恢复期间直接放行 FA 内部的 confirm，不依赖原生确认弹窗时序；结束后还原。
                var oldConfirm = window.confirm;
                window.confirm = function(){ return true; };
                function finish(ok, err){
                  try { window.confirm = oldConfirm; } catch(_){}
                  postRestore(ok, err);
                }
                try {
                  if (typeof restoreSnapshot !== 'function') { finish(false, 'no-fn'); return; }
                  restoreSnapshot(\(JSString(fa)))
                    .then(function(ok){ finish(ok, ok ? '' : 'restore-false'); })
                    .catch(function(e){ finish(false, String(e && e.message || e)); });
                } catch(e){ finish(false, String(e && e.message || e)); }
              }
              // FA 正在扫描/待处理导入时，assertEditAvailable 会拒绝写入；等空闲后再恢复，避免被拦。
              var idleTimer = setInterval(function(){
                var busy = (typeof queue !== 'undefined' && queue.running)
                        || (typeof pendingSyncRunning !== 'undefined' && pendingSyncRunning)
                        || (typeof scanning !== 'undefined' && scanning);
                if (busy) return;
                clearInterval(idleTimer);
                doRestore();
              }, 200);
              globalThis.__faIntervals.push(idleTimer);
              setTimeout(function(){ clearInterval(idleTimer); doRestore(); }, 6000);
            })();
            """
            webView?.evaluateJavaScript(js)
        } else {
            finishImport(faRestored: false, faError: "备份未含 FA 快照")
        }
    }

    /// FA 快照恢复完成（或无 FA 快照）后，重新对齐我方目录与书库卡片。
    private func finishImport(faRestored: Bool, faError: String?) {
        FAWebView.Coordinator.autoConfirmRestore = false
        SessionImport.shared.files.removeAll()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            self.syncNew()
            self.pushProgress()
            self.showLibrary()
        }
        let faNote: String
        if faRestored { faNote = "" }
        else if let faError = faError, !faError.isEmpty { faNote = "（FA 快照未恢复：\(faError)）" }
        else { faNote = "（备份未含 FA 快照）" }
        message = "已恢复 \(pendingImportCount) 部作品\(faNote)"
            + (pendingImportFailed > 0 ? "，\(pendingImportFailed) 部正文未落地" : "")
            + (pendingImportFailedEmpty > 0 ? "（其中 \(pendingImportFailedEmpty) 部备份正文为空）" : "")
        showAlert = true
    }


    var body: some View {
        FAWebView(webView: $webView,
                  store: downloadStore,
                  syncStore: syncStore,
                  bgImage: bgImage,
                  initialSkinCSS: initialSkinCSS,
                  onOpen: { work in readerWork = work },
                  onDelete: { work in deleteWork = work },
                  onBulkDelete: { files in bulkDeleteFiles = files },
                  onBulkMerge: { files in bulkMergeFiles = files },
                  onError: { text in message = text; showAlert = true },
                  onDiag: { _ in },
                  onBgImage: { img in bgImage = img },
                  onDeliver: { work in deliverToReeden(work) },
                  onThemeDark: { _ in },
                  onFaBackup: { fa in handleFaBackup(fa) },
                  onFaRestore: { ok, err in finishImport(faRestored: ok, faError: err) }) { wv in
            self.webView = wv
            self.webReady = true
            let ptr = UInt(bitPattern: ObjectIdentifier(wv).hashValue)
            let reused = Self.lastWebPtr != 0 && ptr == Self.lastWebPtr
            ThermalLog.shared.record("webview", "onReady \(reused ? "复用实例" : "新建实例") ptr=\(String(format: "%p", ptr))")
            Self.lastWebPtr = ptr
            consumePendingImport()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                self.pushProgress()
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
                // 关闭期间新下载的作品 FA 持久库里还没有，这里只补灌缺的（FA 按哈希去重）。
                self.syncNew()
                self.readStatus()
                self.pushProgress()
                // 确保落在「全部作品」首页，不留在 FA 的本地导入面板。
                self.showLibrary()
                self.syncFaTheme()
            }
        }
        .background(Color(red: 246/255, green: 243/255, blue: 237/255))
        .ignoresSafeArea(.container, edges: .bottom)
        .navigationTitle("书库")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                HStack(spacing: 14) {
                    if let onDone {
                        Button("完成", action: onDone)
                    }
                    Button("重载") { reloadLibrary() }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    showTrash = true
                } label: {
                    Image(systemName: "trash")
                }
                .badge(downloadStore.trashedWorks.count)
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button { skinKey = "default" } label: {
                        Label("默认外观", systemImage: skinKey == "default" ? "checkmark" : "")
                    }
                    Button { skinKey = "frosted" } label: {
                        Label("磨砂玻璃", systemImage: skinKey == "frosted" ? "checkmark" : "")
                    }
                    Button { skinKey = "receipt" } label: {
                        Label("超市小票", systemImage: skinKey == "receipt" ? "checkmark" : "")
                    }
                } label: {
                    Image(systemName: "paintbrush")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("全部作品") { showLibrary() }
                    Button("导出备份") { exportBackup() }
                    Button("导入备份") { showImportPicker = true }
                    Button("导入作品（TXT / ZIP）") { showImportPicker = true }
                    Button("WebDAV 同步") { pullFaMetaToStore(); showSync = true }
                    Button("绑定 Reeden 书号") { showReedenBind = true }
                    Button("清理重复作品") {
                        let r = downloadStore.dedupeLocal(apply: false)
                        dedupeReport = r
                        if r.removed > 0 { confirmDedupe = true } else { dedupeEmpty = true }
                    }
                    Button("运行日志") {
                        ThermalLog.shared.record("ui", "打开运行日志面板")
                        showThermal = true
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                }
            }
        }
        // 顶栏配色只走 UIKit 外观直写；不再叠加 SwiftUI 的 toolbarBackground/
        // toolbarColorScheme/tint——它们用环境快照在 WebView 容器里会另铺一层背景，
        // 和 UIKit 外观互相覆盖，导致存值正确、渲染却是浅底浅字。
        .onAppear {
            styleNavBar(); consumePendingImport()
            // 兜底：复用常驻实例时从会话回灌 WebView 引用，避免只走 updateUIView 未触发 onReady。
            if let wv = LibrarySession.shared.webView { self.webView = wv; self.webReady = true }
            LibrarySession.shared.resumeFrontend()
            ThermalLog.shared.record("appear", "进入书库 onAppear isActive=\(isActive)")
            startPerfProbe()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { self.applyReconcileIfNeeded() }
        }
        // 常驻层级显隐切换：隐藏（切到探测/镜像）时挂起前端、复位导航栏并停掉性能采样；
        // 可见时恢复。替代原先 onDisappear/onAppear 承担的切页挂起职责。
        .onChange(of: isActive) { active in
            let mb = String(format: "%.1f", ThermalLog.residentMB())
            if active {
                styleNavBar()
                LibrarySession.shared.resumeFrontend()
                probeFrontendStatus()
                startPerfProbe()
                ThermalLog.shared.record("appear", "书库可见 isActive=true · 内存 \(mb) MB")
            } else {
                LibrarySession.shared.suspendFrontend()
                resetNavBar()
                stopPerfProbe()
                ThermalLog.shared.record("appear", "书库隐藏 isActive=false · 内存 \(mb) MB")
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .pendingBackupImport)) { _ in
            consumePendingImport()
        }
        .onChange(of: scenePhase) { phase in
            switch phase {
            case .active:
                checkPastedReedenId()
                ThermalLog.shared.markActive()
                if isActive {
                    LibrarySession.shared.resumeFrontend()
                    probeFrontendStatus()
                    startPerfProbe()
                } else {
                    // 隐藏的常驻页不跑前端定时器与采样，压住后台/离屏发热。
                    LibrarySession.shared.suspendFrontend()
                    stopPerfProbe()
                }
            case .background:
                ThermalLog.shared.markBackground()
                webView?.stopLoading()
                LibrarySession.shared.suspendFrontend()
                stopPerfProbe()
            case .inactive:
                ThermalLog.shared.markInactive()
                stopPerfProbe()
            default: break
            }
        }
        .onDisappear {
            LibrarySession.shared.suspendFrontend()
            resetNavBar()
        }
        .onChange(of: colorScheme) { _ in syncFaTheme() }
        .fullScreenCover(item: $readerWork) { work in
            LocalReaderScreen(work: work)
        }
        .onChange(of: downloadStore.works) { _ in
            guard webReady else { return }
            syncNew()
            pruneMissing()
            pushProgress()
        }
        .onChange(of: skinKey) { _ in applySkin() }
        .alert("原型", isPresented: $showAlert) {
            Button("好", role: .cancel) {}
        } message: {
            Text(message)
        }
        .alert("清理重复作品？", isPresented: $confirmDedupe) {
            Button("合并删除", role: .destructive) {
                _ = downloadStore.dedupeLocal(apply: true)
                dedupeReport = nil
                pruneMissing()
                syncNew()
                pushProgress()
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
        .alert("绑定 Reeden 书号", isPresented: bindWorkBinding) {
            Button("绑定") {
                if let w = pendingBindWork {
                    downloadStore.setReedenId(detectedReedenId, for: w.id)
                }
                lastDeliveredWorkId = nil
                pendingBindWork = nil
                detectedReedenId = nil
            }
            Button("取消", role: .cancel) {
                lastDeliveredWorkId = nil
                pendingBindWork = nil
                detectedReedenId = nil
            }
        } message: {
            Text("是否把书号 \(detectedReedenId ?? "") 绑定到《\(pendingBindWork?.title ?? "")》？")
        }
        .alert("检测到 Reeden 书号", isPresented: reedenDetectedBinding) {
            Button("去绑定") {
                detectedReedenId = nil
                showReedenBind = true
            }
            Button("取消", role: .cancel) { detectedReedenId = nil }
        } message: {
            Text("剪贴板里有书号 \(detectedReedenId ?? "")，打开绑定页选对应那本书回填。")
        }
        .alert("删除这本书？", isPresented: deleteWorkBinding) {
            Button("删除", role: .destructive) {
                guard let work = deleteWork else { return }
                deleteLocal(work)
            }
            Button("取消", role: .cancel) { deleteWork = nil }
        } message: {
            Text("将《\(deleteWork?.title ?? "")》移入回收站，正文文件保留；可在回收站恢复或彻底删除。")
        }
        .sheet(isPresented: $showTrash) {
            RecycleBinSheet(store: downloadStore)
        }
        .sheet(isPresented: $showImportPicker) {
            BackupPicker { url in
                handleImport(url: url)
            }
        }
        .sheet(isPresented: $showSync) {
            WebDAVSyncScreen(syncStore: syncStore, works: downloadStore.activeWorks)
        }
        .sheet(isPresented: $showReedenBind) {
            ReedenBindSheet(store: downloadStore)
        }
        .sheet(isPresented: $showThermal) {
            ThermalLogSheet()
        }
        .alert("批量移入回收站？", isPresented: bulkDeleteBinding) {
            Button("删除", role: .destructive) {
                bulkDeleteLocal()
            }
            Button("取消", role: .cancel) { bulkDeleteFiles = [] }
        } message: {
            Text("将选中的 \(bulkDeleteFiles.count) 部作品移入回收站，正文文件保留；可在回收站恢复或彻底删除。")
        }
        .alert("合并为一本？", isPresented: bulkMergeBinding) {
            Button("合并") {
                bulkMergeLocal()
            }
            Button("取消", role: .cancel) { bulkMergeFiles = [] }
        } message: {
            Text("将选中的 \(bulkMergeFiles.count) 部按章节号排序合并成一本，被合掉的章节本移入回收站（正文保留可恢复）。请确认它们是同一本书的不同章节。")
        }
    }

    // MARK: - 入库桥接

    /// 只把我方书架里 FA 还没见过的新作品送进去。
    private func syncNew() {
        let pending = downloadStore.activeWorks.filter { !injectedFiles.contains($0.fileName) }
        guard !pending.isEmpty else { return }
        importWorks(pending, announce: false)
        SessionImport.shared.files.formUnion(pending.map { $0.fileName })
    }

    /// 移入回收站（保留本地 HTML），并把 FA 侧对应记录一并移除。
    private func deleteLocal(_ work: DownloadedWork) {
        let file = work.fileName
        downloadStore.moveToTrash(work)
        SessionImport.shared.files.remove(file)
        let js = """
        (function(){
          try {
            var pred = function(w){ return !(w.versions||[]).some(function(v){ return (v.filename||v.path||'') === \(JSString(file)); }); };
            if (typeof localStateEdit === 'function') {
              localStateEdit(function(next){ next.works = next.works.filter(pred); })
                .then(function(){ if (typeof render === 'function') render(); })
                .catch(function(){ if (typeof render === 'function') render(); });
            } else if (typeof state !== 'undefined') {
              state.works = state.works.filter(pred);
              if (typeof render === 'function') render();
            }
          } catch (e) {}
        })();
        """
        webView?.evaluateJavaScript(js)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.pushProgress() }
        deleteWork = nil
    }

    /// 批量移入回收站，并把 FA 侧对应记录一并移除。
    private func bulkDeleteLocal() {
        let files = bulkDeleteFiles
        let works = downloadStore.works.filter { files.contains($0.fileName) }
        works.forEach {
            downloadStore.moveToTrash($0)
            SessionImport.shared.files.remove($0.fileName)
        }
        pruneMissing()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.pushProgress() }
        bulkDeleteFiles = []
    }

    /// 多选章节本合并为一本；源章节本移入回收站，FA 卡片由 pruneMissing 清掉，新合并本由 syncNew 灌回。
    private func bulkMergeLocal() {
        let files = bulkMergeFiles
        let result = downloadStore.mergeWorks(fileNames: files)
        result.trashedFiles.forEach { SessionImport.shared.files.remove($0) }
        pruneMissing()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
            self.syncNew()
            self.pushProgress()
        }
        bulkMergeFiles = []
        if let err = result.error {
            message = err
        } else {
            message = "已合并 \(result.merged) 章为一本"
        }
        showAlert = true
    }

    /// 读取预置皮肤 JSON 中的 globalUi CSS（纯模板，无图片/字体素材）。
    private func loadSkinCSS(_ resource: String) -> String? {
        let candidates = [
            Bundle.main.url(forResource: resource, withExtension: "json", subdirectory: "FicArchive/skins"),
            Bundle.main.url(forResource: resource, withExtension: "json")
        ]
        guard let url = candidates.compactMap({ $0 }).first,
              let data = try? Data(contentsOf: url),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let skins = root["skins"] as? [[String: Any]],
              let skin = skins.first,
              let appearance = skin["appearance"] as? [String: Any],
              let extras = appearance["skinExtras"] as? [String: Any],
              let globalUi = extras["globalUi"] as? [String: Any],
              let css = globalUi["source"] as? String else { return nil }
        return css
    }

    /// 侧边/品牌栏还原成与卡片一致的毛玻璃半透：FA 运行时生成的底色规则可能把
    /// .side 盖成实心 paper，这里用 !important 压回半透。只在 .side 铺一层，
    /// .brandbar 是它的子节点，保持透明，避免两层半透叠出重影。
    private let sideGlassCSS = """
    .side{background-color:rgba(255,255,255,0.5) !important;-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);border:0 !important;box-shadow:none !important}
    .brandbar{background:transparent !important}
    body.dark .side{background-color:rgba(32,32,32,0.65) !important}
    body.dark .brandbar{background:transparent !important}
    """

    /// 首帧就要带上的皮肤 CSS（文档起始注入，避免先出默认皮肤再换磨砂导致的闪烁）。
    private var initialSkinCSS: String? {
        let css: String?
        switch skinKey {
        case "frosted": css = loadSkinCSS("FicArchive-Frosted-Glass")
        case "receipt": css = loadSkinCSS("FicArchive-Receipt-Universal")
        default: css = nil
        }
        guard let css = css else { return nil }
        let mapped = css.replacingOccurrences(of: ".fa-card", with: ".a68-skin-target")
        return mapped + sideGlassCSS
    }

    /// 把选定皮肤的 CSS 注入页面（FA 的 `.fa-card` 别名映射到真实卡片节点）。
    private func applySkin() {
        guard let wv = webView else { return }
        let css: String?
        switch skinKey {
        case "frosted": css = loadSkinCSS("FicArchive-Frosted-Glass")
        case "receipt": css = loadSkinCSS("FicArchive-Receipt-Universal")
        default: css = nil
        }
        let js: String
        if let css {
            // FA 选择器别名：.fa-card -> .a68-skin-target（见 fa.html 别名表）。
            let mapped = css.replacingOccurrences(of: ".fa-card", with: ".a68-skin-target") + sideGlassCSS
            js = """
            var s = document.getElementById('fa-native-skin');
            if (!s) { s = document.createElement('style'); s.id = 'fa-native-skin'; document.head.appendChild(s); }
            s.textContent = \(JSString(mapped));
            """
        } else {
            js = "var s = document.getElementById('fa-native-skin'); if (s) s.remove();"
        }
        wv.evaluateJavaScript(js)
    }

    /// 回前台后读取前端探针状态（文档可见性、就绪态、标题），追加到运行日志。
    private func probeFrontendStatus() {
        webView?.evaluateJavaScript("(function(){try{return JSON.stringify(globalThis.__faStatus?__faStatus():{})}catch(e){return '{}'}})()") { result, _ in
            guard let s = result as? String, let data = s.data(using: .utf8),
                  let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            let hidden = dict["hidden"] as? Bool ?? false
            let ready = dict["readyState"] as? String ?? ""
            let title = (dict["title"] as? String ?? "").prefix(24)
            ThermalLog.shared.record("probe", "hidden=\(hidden) ready=\(ready) \(title)")
        }
    }

    // MARK: - v1.56-debug4 诊断：前台性能采样

    /// 启动前台性能采样（每 6s 读一次前端计数器，降频减少 JS 求值开销），进后台停止。
    private func startPerfProbe() {
        stopPerfProbe()
        let work = DispatchWorkItem {
            self.samplePerf()
            self.reschedulePerfProbe()
        }
        perfWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 6.0, execute: work)
    }

    private func reschedulePerfProbe() {
        guard let work = perfWork else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 6.0, execute: work)
    }

    private func stopPerfProbe() {
        perfWork?.cancel()
        perfWork = nil
    }

    /// 读取前端性能计数器（Observer 回调 / applyDisplay / render / rAF 累计次数、突变目标节点频次表与已运行秒数），追加到运行日志。
    private func samplePerf() {
        webView?.evaluateJavaScript("(function(){try{var p=globalThis.__faPerf||{};var n=p.nodes||{};var arr=Object.keys(n).map(function(k){return [k,n[k]]}).sort(function(a,b){return b[1]-a[1]}).slice(0,5).map(function(x){return x[0]+'×'+x[1]}).join(' | ');var rb=p.rafBy||{};var rbArr=Object.keys(rb).map(function(k){return k+':'+rb[k]}).sort().join(',');var cards=document.querySelectorAll('article.work.blurb').length;var dom=document.querySelectorAll('*').length;var ints=(globalThis.__faIntervals||[]).length;return JSON.stringify({mo:p.mo||0,apply:p.apply||0,render:p.render||0,raf:p.raf||0,rafBy:rbArr,tg:p.tg||'',tgn:p.tgn||0,ns:arr,start:p.start||0,up:Math.round((Date.now()-(p.start||Date.now()))/1000),cards:cards,dom:dom,hidden:document.hidden,ints:ints})}catch(e){return '{}'}})()") { result, _ in
            guard let s = result as? String, let data = s.data(using: .utf8),
                  let d = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            let tg = (d["tg"] as? String) ?? "?"
            let ns = (d["ns"] as? String) ?? ""
            let rbArr = (d["rafBy"] as? String) ?? ""
            ThermalLog.shared.record("perf", "raf=\(d["raf"] ?? 0) [\(rbArr)] mo=\(d["mo"] ?? 0) apply=\(d["apply"] ?? 0) render=\(d["render"] ?? 0) 卡片=\(d["cards"] ?? 0) DOM=\(d["dom"] ?? 0) 隐藏=\(d["hidden"] ?? false) 定时器=\(d["ints"] ?? 0) 节点=\(tg) 节点次=\(d["tgn"] ?? 0) 分布=\(ns) 已运行\(d["up"] ?? 0)s")
        }
    }

    /// 把 Swift 字符串安全转成 JS 字符串字面量。
    private func JSString(_ s: String) -> String {
        let esc = s.replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: "\\n")
            .replacingOccurrences(of: "\r", with: "\\r")
        return "\"\(esc)\""
    }

    /// 书架侧被删/回收的书，同步从 FA 卡片里移除（下载页删除、回收也走这条）。
    private func pruneMissing() {
        let active = downloadStore.activeWorks
        // 目录在架为空时不做比对，避免加载中或临时空态把 FA 卡片整批误删。
        guard !active.isEmpty else { return }
        let files = active.map { JSString($0.fileName) }.joined(separator: ",")
        let js = """
        (function(){
          try {
            var keep = [\(files)];
            var stem = function(n){ var i=(n||'').lastIndexOf('.'); return i>0 ? (n||'').slice(0,i) : (n||''); };
            var keepStem = keep.map(stem);
            // 先剔除卡片里已失效的版本路径，再按是否仍有有效版本决定保留整卡。
            var pruneVersions = function(w){
              w.versions = (w.versions||[]).filter(function(v){ return keepStem.indexOf(stem(v.filename||v.path||'')) >= 0; });
              return w.versions.length > 0;
            };
            if (typeof localStateEdit === 'function') {
              localStateEdit(function(next){ next.works = next.works.filter(pruneVersions); })
                .then(function(){ if (typeof render === 'function') render(); })
                .catch(function(){});
            } else if (typeof state !== 'undefined') {
              state.works = state.works.filter(pruneVersions);
              if (typeof render === 'function') render();
            }
          } catch (e) {}
        })();
        """
        webView?.evaluateJavaScript(js)
    }

    /// 目录已把旧 TXT 残留回迁到 HTML 后，清掉 FA 持久库里只挂 .txt 版本的旧卡片，再整体重灌 HTML。
    private func applyReconcileIfNeeded() {
        guard downloadStore.reconciledLegacy, webReady else { return }
        stripLegacyTxtVersions()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            self.injectAll()
            self.pushProgress()
            self.downloadStore.reconciledLegacy = false
        }
    }

    /// 移除 FA 卡片里后缀为 .txt 的旧版本；卡片若只剩 txt 版本则整张移除。
    private func stripLegacyTxtVersions() {
        let js = """
        (function(){
          try {
            var strip = function(w){
              w.versions = (w.versions||[]).filter(function(v){
                var n = v.filename || v.path || '';
                return !/\\.txt$/i.test(n);
              });
              return w.versions.length > 0;
            };
            if (typeof localStateEdit === 'function') {
              localStateEdit(function(next){ next.works = next.works.filter(strip); })
                .then(function(){ if (typeof render === 'function') render(); })
                .catch(function(){});
            } else if (typeof state !== 'undefined') {
              state.works = state.works.filter(strip);
              if (typeof render === 'function') render();
            }
          } catch(e){}
        })();
        """
        webView?.evaluateJavaScript(js)
    }

    /// 手动把书架全部作品重新灌入（FA 按哈希去重，不会重复占卡）。
    private func injectAll() {
        importWorks(downloadStore.activeWorks, announce: true)
        SessionImport.shared.files.formUnion(downloadStore.activeWorks.map { $0.fileName })
    }

    /// 重载页面：复位已灌记录，等桥接注入完成后重新把全部作品灌入。
    private func reloadLibrary() {
        SessionImport.shared.files.removeAll()
        webView?.reload()
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            injectAll()
            pushProgress()
            applySkin()
            showLibrary()
            syncFaTheme()
        }
    }

    /// 读取本地 HTML，构造 File 列表一次性导入。
    /// 注意：importFiles 要求每项是 {file, path} 结构，path 用于扩展名识别。
    private func importWorks(_ works: [DownloadedWork], announce: Bool) {
        guard let wv = webView, !works.isEmpty else {
            if announce { message = "书架为空，先在探测页下载作品"; showAlert = true }
            return
        }
        var entries: [String] = []
        var skipped = 0
        for w in works {
            // 目录指向缺失文件时先修复到同目录现存后缀文件，再读取注入。
            let fixed = downloadStore.resolveWork(named: w.fileName) ?? w
            let file = downloadStore.fileURL(for: fixed)
            guard let html = try? String(contentsOf: file, encoding: .utf8),
                  !html.isEmpty else {
                skipped += 1
                continue
            }
            let b64 = Data(html.utf8).base64EncodedString()
            entries.append("{n:\"\(fixed.fileName)\",b:\"\(b64)\"}")
        }
        guard !entries.isEmpty else {
            if announce { message = "本地文件读取失败"; showAlert = true }
            return
        }
        let list = entries.joined(separator: ",")
        let js = """
        (function(){
          try {
            if (typeof importFiles !== 'function') return 'NO_IMPORT_FN';
            var entries = [\(list)];
            var items = [];
            entries.forEach(function(f){
              var bin = atob(f.b);
              var bytes = new Uint8Array(bin.length);
              for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
              var file = new File([bytes], f.n, {type: "text/html"});
              items.push({file: file, path: f.n});
            });
            importFiles(items);
            // importFiles 内部会把页面切到「本地导入」并留在那里；
            // 等导入队列空闲后，自动切回「全部作品」首页，不卡在导入面板。
            var switchToAll = function(){
                try { if (typeof navigate === 'function') { navigate('all'); return; } } catch(e){}
                var b = document.querySelector('button[data-nav="all"]');
                if (b) b.click();
            };
            var watch = setInterval(function(){
                var q = (typeof queue !== 'undefined') ? queue : null;
                var pending = (typeof pendingSyncRunning !== 'undefined') ? pendingSyncRunning : false;
                var scanning = (typeof scanning !== 'undefined') ? scanning : false;
                if (!q || !q.running) {
                    if (!pending && !scanning) { clearInterval(watch); switchToAll(); }
                }
            }, 200);
            globalThis.__faIntervals.push(watch);
            return 'OK count=' + items.length + ' skipped=' + \(skipped);
          } catch (e) { return 'ERR:' + e.message; }
        })();
        """
        wv.evaluateJavaScript(js) { result, err in
            if announce {
                if let err = err {
                    message = "注入失败：\(err.localizedDescription)"
                } else {
                    message = "注入结果：\(result ?? "")"
                }
                showAlert = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { self.readImportSummary() }
                DispatchQueue.main.asyncAfter(deadline: .now() + 4.0) { self.readImportSummary() }
            }
        }
    }

    // MARK: - 进度同步

    /// 把我方书架的阅读进度/状态/章节/字数推到页面，由注入脚本画到对应卡片上。
    private func pushProgress() {
        let arr = downloadStore.activeWorks.map { w -> String in
            "{f:\"\(w.fileName)\",r:\(w.progressRatioSafe),s:\"\(w.effectiveStatus)\",c:\(w.chapterCount ?? 0),w:\(w.wordCount ?? 0)}"
        }
        let js = """
        window.__faProgress = [\(arr.joined(separator: ","))];
        if (window.__faRenderProgress) window.__faRenderProgress();
        """
        webView?.evaluateJavaScript(js)
    }

    /// 触发前端上报带背景图的元素定位。
    private func diagnoseBg() {
        webView?.evaluateJavaScript("window.__faReportBg && window.__faReportBg()")
    }

    private func hex(_ c: UIColor) -> String {
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        c.getRed(&r, green: &g, blue: &b, alpha: &a)
        return String(format: "#%02X%02X%02X", Int(r * 255), Int(g * 255), Int(b * 255))
    }

    /// 在真机视图层级里找到当前可见的 UINavigationBar，读取它实际生效的颜色。
    private func liveNavBar() -> UINavigationBar? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        for scene in scenes {
            for win in scene.windows where win.isKeyWindow || win.isHidden == false {
                if let bar = Self.findBar(in: win) { return bar }
            }
        }
        return nil
    }

    private static func findBar(in view: UIView) -> UINavigationBar? {
        if let bar = view as? UINavigationBar { return bar }
        for sub in view.subviews {
            if let bar = findBar(in: sub) { return bar }
        }
        return nil
    }

    private func hexOrNil(_ c: UIColor?) -> String {
        guard let c = c else { return "nil" }
        return hex(c)
    }

    /// 导航栏诊断：同时上报「本页预期值」「全局外观代理值」「真机 live 导航栏实际值」，定位颜色到底被谁取走。
    private func diagnoseNavBar() {
        let proxy = UINavigationBar.appearance()
        let appear = proxy.standardAppearance
        let proxyBg = appear.backgroundColor ?? .clear
        let proxyTint = proxy.tintColor ?? .clear
        let proxyTitle = (appear.titleTextAttributes[.foregroundColor] as? UIColor) ?? .clear

        let bar = liveNavBar()
        let traitStyle: String
        if let bar = bar {
            traitStyle = bar.traitCollection.userInterfaceStyle == .dark ? "深色" : (bar.traitCollection.userInterfaceStyle == .light ? "浅色" : "未确定")
        } else {
            traitStyle = "未取到栏"
        }
        let stdBg = bar?.standardAppearance.backgroundColor ?? .clear
        let scrollBg = bar?.scrollEdgeAppearance?.backgroundColor ?? .clear

        let webPart = webView != nil ? "已加载" : "未加载"
        webView?.evaluateJavaScript("(function(){return JSON.stringify({dark: document.body.classList.contains('dark'), bodyClass: document.body.className})})()") { val, _ in
            let web = val as? String ?? "无返回"
            self.message = """
            【本页预期】
            系统 colorScheme: \(self.colorScheme == .dark ? "深色" : "浅色")
            预期深色: \(self.isDark ? "是" : "否")
            运行时判定: \(self.runtimeDark() ? "深色" : "浅色")
            预期底色: \(self.hex(UIColor(self.navBarBg)))
            预期文字/图标: \(self.hex(self.navBarFg))

            【全局外观代理】
            代理底色: \(self.hex(proxyBg))
            代理图标色: \(self.hex(proxyTint))
            代理标题色: \(self.hex(proxyTitle))

            【真机 live 导航栏】
            界面样式: \(traitStyle)
            栏 tintColor: \(self.hexOrNil(bar?.tintColor))
            栏 barTintColor: \(self.hexOrNil(bar?.barTintColor))
            栏 backgroundColor: \(self.hexOrNil(bar?.backgroundColor))
            标准外观底色: \(self.hex(stdBg))
            滚动边缘底色: \(self.hex(scrollBg))
            半透明: \(bar?.isTranslucent == true ? "是" : "否")
            栏标题属性: \(self.hexOrNil((bar?.standardAppearance.titleTextAttributes[.foregroundColor] as? UIColor)))

            【Web】\(webPart) \(web)
            """
            self.showAlert = true
        }
        if webView == nil {
            message = """
            【本页预期】
            系统 colorScheme: \(colorScheme == .dark ? "深色" : "浅色")
            预期深色: \(isDark ? "是" : "否")

            【全局外观代理】
            代理底色: \(hex(proxyBg))
            代理图标色: \(hex(proxyTint))
            代理标题色: \(hex(proxyTitle))

            【真机 live 导航栏】
            栏 tintColor: \(hexOrNil(bar?.tintColor))
            栏 barTintColor: \(hexOrNil(bar?.barTintColor))
            栏 backgroundColor: \(hexOrNil(bar?.backgroundColor))
            标准外观底色: \(hex(stdBg))
            滚动边缘底色: \(hex(scrollBg))
            """
            showAlert = true
        }
    }

    /// 切回「全部作品」视图，卡片只在该视图渲染。
    private func showLibrary() {
        let js = """
        (function(){
          try { if (typeof navigate === 'function') { navigate('all'); return 'navigate'; } } catch(e){}
          var b = document.querySelector('button[data-nav="all"]');
          if (b) b.click();
          return 'click';
        })();
        """
        webView?.evaluateJavaScript(js) { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.readStatus() }
        }
    }

    /// 读取页面卡片数、内部 works 数与导入队列状态，便于定位问题。
    private func pullFaMetaToStore() {
        let js = """
        (function(){
          try {
            var arr = (typeof state !== 'undefined' && state.works) || [];
            var items = arr.map(function(w){
              var m = w;
              try { if (typeof FicArchiveDomain !== 'undefined' && FicArchiveDomain.workMeta) { m = FicArchiveDomain.workMeta(w); } } catch(e){}
              var files = (w.versions||[]).map(function(v){return v.filename||v.path||'';}).filter(Boolean);
              return { file: files[0]||'', allFiles: files,
                       title: m.title||'', authors:(m.authors||[]).join('、') };
            });
            window.webkit.messageHandlers.faBridge.postMessage({action:'faMeta', items:items});
          } catch(e){}
        })();
        """
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    private func readStatus() {
        let js = """
        (function(){
          try {
            var cards = document.querySelectorAll('#view .cards .work, #view .work').length;
            var heading = (document.getElementById('heading') || {}).textContent || '';
            var count = (document.getElementById('work-count') || {}).textContent || '';
            var works = (typeof state !== 'undefined' && state.works) ? state.works.length : -1;
            var first = null;
            var w = (typeof state !== 'undefined' && state.works && state.works[0]) || null;
            if (w) {
              var meta = w;
              try {
                if (typeof FicArchiveDomain !== 'undefined' && FicArchiveDomain.workMeta) {
                  meta = FicArchiveDomain.workMeta(w);
                }
              } catch (e) { meta = w; }
              var vers = w.versions || [];
              first = { title: meta.title, authors: meta.authors,
                        versions: vers.length, hidden: !!w.hidden,
                        files: vers.map(function(v){ return v.filename || v.path || ''; }) };
            }
            var q = null;
            if (typeof queue !== 'undefined' && queue) {
              q = { ok: queue.ok, total: queue.total, done: queue.done,
                     dup: queue.dup, pending: queue.pending,
                     skipped: queue.skipped, fail: queue.fail,
                     errs: (queue.errors || []).slice(0, 3) };
            }
            return JSON.stringify({ cards: cards, heading: heading, count: count,
                                   works: works, first: first, queue: q,
                                   hasImport: typeof importFiles, ready: typeof ficArchiveReady });
          } catch (e) { return 'STAT_ERR:' + e.message; }
        })();
        """
        webView?.evaluateJavaScript(js) { value, _ in
            let frame = self.webView?.frame ?? .zero
            let win = UIApplication.shared.connectedScenes
                .compactMap { ($0 as? UIWindowScene)?.keyWindow }.first
            let m = " frameX=\(Int(frame.origin.x)) frameY=\(Int(frame.origin.y)) frameW=\(Int(frame.width)) frameH=\(Int(frame.height)) winH=\(Int(win?.bounds.height ?? 0)) safeTop=\(Int(win?.safeAreaInsets.top ?? 0)) safeBot=\(Int(win?.safeAreaInsets.bottom ?? 0))"
            message = "状态：\(value ?? "无返回")\(m)"
        }
    }

    /// 读取前端导入队列明细（成功/重复合并/跳过/失败）与卡片、隐藏数，回显到弹窗定位差额。
    private func readImportSummary() {
        let js = """
        (function(){
          try {
            var q = (typeof queue !== 'undefined' && queue) ? queue : null;
            var works = (typeof state !== 'undefined' && state.works) ? state.works : [];
            var cards = document.querySelectorAll('#view .cards .work, #view .work').length;
            var hidden = works.filter(function(w){ return w.hidden; }).length;
            return JSON.stringify({
              cards: cards, works: works.length, hidden: hidden,
              total: q ? q.total : 0, ok: q ? q.ok : 0, dup: q ? q.dup : 0,
              pending: q ? q.pending : 0, skipped: q ? q.skipped : 0, fail: q ? q.fail : 0,
              skips: (q && q.skips) ? q.skips.slice(0, 5) : [],
              errs: (q && q.errors) ? q.errors.slice(0, 5) : []
            });
          } catch (e) { return 'SUM_ERR:' + e.message; }
        })();
        """
        webView?.evaluateJavaScript(js) { value, _ in
            guard let raw = value as? String, let data = raw.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                return
            }
            let num: (String) -> Int = { k in (obj[k] as? Int) ?? 0 }
            var parts = [
                "注入 \(num("total"))",
                "成功 \(num("ok"))",
                "重复合并 \(num("dup"))",
                "待定 \(num("pending"))",
                "跳过 \(num("skipped"))",
                "失败 \(num("fail"))",
                "卡片 \(num("cards"))",
                "库内 \(num("works"))",
                "隐藏 \(num("hidden"))"
            ]
            let skips = (obj["skips"] as? [Any])?.compactMap { $0 as? String } ?? []
            let errs = (obj["errs"] as? [Any])?.compactMap { $0 as? String } ?? []
            if !skips.isEmpty { parts.append("跳过：" + skips.joined(separator: "；")) }
            if !errs.isEmpty { parts.append("失败：" + errs.joined(separator: "；")) }
            DispatchQueue.main.async { self.message = "注入结果：\n" + parts.joined(separator: "　") }
        }
    }
}

private struct FAWebView: UIViewRepresentable {
    @Binding var webView: WKWebView?
    let store: DownloadStore
    let syncStore: SyncStore
    var bgImage: UIImage?
    var initialSkinCSS: String?
    var onOpen: ((DownloadedWork) -> Void)?
    var onDelete: ((DownloadedWork) -> Void)?
    var onBulkDelete: (([String]) -> Void)?
    var onBulkMerge: (([String]) -> Void)?
    var onError: ((String) -> Void)?
    var onDiag: ((String) -> Void)?
    var onBgImage: ((UIImage?) -> Void)?
    var onDeliver: ((DownloadedWork) -> Void)?
    var onThemeDark: ((Bool) -> Void)?
    var onFaBackup: ((String?) -> Void)?
    var onFaRestore: ((Bool, String?) -> Void)?
    var onReady: ((WKWebView) -> Void)?

    func makeUIView(context: Context) -> UIView {
        let session = LibrarySession.shared

        // 复用常驻实例：从旧父视图摘下挂回新容器，重绑当前 Screen 的回调闭包；
        // 不重建配置、不重载 fa.html，保留已渲染 DOM 与滚动位置。
        if let existing = session.webView, let coord = session.coordinator {
            session.savedOffset = existing.scrollView.contentOffset
            existing.removeFromSuperview()
            let container = UIView()
            container.backgroundColor = UIColor(red: 246/255, green: 243/255, blue: 237/255, alpha: 1)
            let bgImageView = UIImageView()
            bgImageView.contentMode = .scaleAspectFill
            bgImageView.clipsToBounds = true
            bgImageView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            bgImageView.image = Coordinator.cachedWallpaper
            container.addSubview(bgImageView)
            existing.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            container.addSubview(existing)
            coord.bgImageView = bgImageView
            coord.store = store
            coord.syncStore = syncStore
            coord.onOpen = onOpen
            coord.onDelete = onDelete
            coord.onBulkDelete = onBulkDelete
            coord.onBulkMerge = onBulkMerge
            coord.onError = onError
            coord.onDiag = onDiag
            coord.onBgImage = onBgImage
            coord.onDeliver = onDeliver
            coord.onThemeDark = onThemeDark
            coord.onFaBackup = onFaBackup
            coord.onFaRestore = onFaRestore
            coord.webViewRef = existing
            session.needsLayoutAlign = true
            let ptr = UInt(bitPattern: ObjectIdentifier(existing).hashValue)
            ThermalLog.shared.record("webview", "复用实例挂回 ptr=\(String(format: "%p", ptr))")
            DispatchQueue.main.async {
                self.onReady?(existing)
                self.webView = existing
            }
            return container
        }

        // 首次创建：完整配置脚本、协调器并加载 fa.html。
        let coord = Coordinator()
        coord.bootStart = Date()
        ThermalLog.shared.record("webview", "makeUIView 挂载（representable 新建分支）")
        let cfg = WKWebViewConfiguration()
        // 默认持久存储，用于验证 IndexedDB 跨重启是否保留。
        cfg.websiteDataStore = .default()
        cfg.userContentController.add(coord, name: "faBridge")

        // 文档起始注入基础样式 + 当前皮肤：首帧就是目标外观，避免先出 FA 默认主题、
        // 再在 didFinish/延迟回调里一层层改透明底和磨砂皮肤造成的连闪。
        let baseCSS = """
        .fa-progress{margin:8px 0 2px}
        .fa-progress-row{font-size:12px;color:var(--muted,#77776f);margin-bottom:3px}
        .fa-progress-track{height:5px;border-radius:3px;background:var(--line,#e9e4da);overflow:hidden}
        .fa-progress-fill{height:5px;border-radius:3px;background:var(--accent,#657b70)}
        .fa-meta{font-size:12px;color:var(--muted,#77776f);margin:2px 0 4px}
        .fa-del{color:#b3403a;border:0;background:none;font-size:13px;padding:4px 8px;cursor:pointer}
        .fa-deliver{color:#3f6f5f;border:0;background:none;font-size:13px;padding:4px 8px;cursor:pointer}
        body{background:transparent !important;-webkit-text-size-adjust:100%;text-size-adjust:100%}
        .shell,main,#view{background:transparent !important}
        /* 为底部悬浮胶囊预留底部空间：末卡按键不被胶囊遮挡（与 scrollView 底部内边距一致）。 */
        #view{padding-bottom:112px !important}
        body.dark{background:#202421 !important;color:#e8e8df !important}
        body.dark .shell,body.dark main,body.dark #view{background:#202421 !important}
        body.dark .side,body.dark header.top{background:#292e2a !important}
        body.dark .work{background:#292e2a !important}
        body.dark input,body.dark select,body.dark textarea{background:#202421 !important;color:#e8e8df !important}
        /* 输入框字号 ≥16px，避免 iOS 聚焦输入框时自动放大页面；页面保持固定缩放。 */
        input,select,textarea{font-size:16px !important}
        .fic-wallpaper,.fic-wallpaper-layer,.fic-wallpaper-fill{display:none !important}
        body[data-a69-bg-system]::before{background-image:none !important}
        /* FA 自带开屏壳（书本图标+标语+进度条）：初始化期间盖在壁纸上面会闪一下，
           直接隐藏，初始化期间透我们垫的原生壁纸；shell 显隐仍交给 FA 的 loaded()。 */
        #fic-startup{display:none !important}
        /* 挂起态（切到探测/镜像或进后台）：压住残留 CSS 动画与过渡，避免隐藏页持续重绘。 */
        body.fa-suspended *, body.fa-suspended *::before, body.fa-suspended *::after{animation:none !important;transition:none !important}
        """
        let startCSS = baseCSS + (initialSkinCSS ?? "")
        let startJS = """
        (function(){
          try {
          // 前后台探针：供原生侧读取可见性/就绪态；挂起/恢复钩子（前端无常驻自跑轮询，预留定时器登记位）。
          var __faSuspended = false;
          globalThis.__faIntervals = [];
          // v1.56-debug4 诊断：性能计数器（Observer 回调 / applyDisplay / render / rAF 次数 + 突变目标节点频次表），供原生前台采样定位反复改动的 DOM 节点。
          globalThis.__faPerf = { mo: 0, apply: 0, render: 0, raf: 0, rafBy: {}, start: Date.now(), nodes: {} };
          (function () {
            try {
              var _raf = window.requestAnimationFrame && window.requestAnimationFrame.bind(window);
              if (_raf) {
                window.requestAnimationFrame = function (cb) { return _raf(function (t) { try { globalThis.__faPerf.raf++; } catch (_) {} cb(t); }); };
                globalThis.__faRaf = function (tag, cb) {
                  try { globalThis.__faPerf.raf++; globalThis.__faPerf.rafBy[tag] = (globalThis.__faPerf.rafBy[tag] || 0) + 1; } catch (_) {}
                  return _raf(cb);
                };
              }
            } catch (_) {}
          })();
          globalThis.__faStatus = function(){
            return { hidden: document.hidden, readyState: document.readyState, title: document.title || '', suspended: __faSuspended, intervals: globalThis.__faIntervals.length };
          };
          globalThis.__faSuspend = function(){
            __faSuspended = true;
            for (var i = 0; i < globalThis.__faIntervals.length; i++) { try { clearInterval(globalThis.__faIntervals[i]); } catch (_) {} }
            globalThis.__faIntervals = [];
            try { document.body && document.body.classList.add('fa-suspended'); } catch(_){}
          };
          globalThis.__faResume = function(){
            __faSuspended = false;
            try { document.body && document.body.classList.remove('fa-suspended'); } catch(_){}
          };
          var head = document.head || document.documentElement;
          var st = document.createElement('style');
          st.id = 'fa-native-css';
          st.textContent = \(Self.jsString(startCSS));
          head.appendChild(st);
          // 视口禁缩放：聚焦搜索框不再自动放大，页面固定一个尺寸。
          var m = document.querySelector('meta[name="viewport"]');
          if (!m) { m = document.createElement('meta'); m.name = 'viewport'; head.appendChild(m); }
          m.setAttribute('content', 'width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover');

          // 在 FA 脚本执行前挂错误与未捕获拒绝监听，早期报错也能回传原生侧。
          if (!window.__faErrHooked) {
            window.__faErrHooked = true;
            function __faPostErr(d) {
              try { window.webkit.messageHandlers.faBridge.postMessage({ action: 'error', message: d.message, detail: d }); } catch (_) {}
            }
            function __faReason(r) {
              var o = { message: '', name: '', stack: '' };
              if (r == null) return o;
              if (r instanceof Error) { o.message = String(r.message || ''); o.name = String(r.name || ''); o.stack = String(r.stack || ''); }
              else if (typeof r === 'string') { o.message = r; }
              else { try { o.message = JSON.stringify(r); } catch (_) { o.message = String(r); } }
              return o;
            }
            function __faCollect(ev) {
              var e = ev.error || {};
              var t = ev.target || {};
              var tinfo = t.tagName ? String(t.tagName) : '';
              if (t.src) tinfo += ' src=' + String(t.src).slice(0, 140);
              if (t.href) tinfo += ' href=' + String(t.href).slice(0, 140);
              return { target: tinfo,
                filename: String(ev.filename || e.fileName || ''),
                line: ev.lineno || e.lineNumber || 0, col: ev.colno || e.columnNumber || 0,
                name: String(e.name || ''), stack: String(e.stack || '') };
            }
            window.addEventListener('error', function(ev){
              var c = __faCollect(ev);
              __faPostErr({ source: 'error',
                message: String(ev.message || (ev.error && ev.error.message) || 'error'),
                name: c.name, target: c.target, filename: c.filename,
                line: c.line, col: c.col, stack: c.stack });
            });
            window.addEventListener('unhandledrejection', function(ev){
              var i = __faReason(ev.reason);
              __faPostErr({ source: 'rejection', message: i.message || '未捕获的 Promise 拒绝', name: i.name, target: '', filename: '', line: 0, col: 0, stack: i.stack });
            });
            // window.onerror 兜底：部分 WebKit 场景 error 事件不冒泡，只走 onerror。
            window.onerror = function(msg, src, line, col, err) {
              var e = err || {};
              __faPostErr({ source: 'onerror', message: String(msg || e.message || 'error'),
                name: String(e.name || ''), target: '', filename: String(src || ''),
                line: line || 0, col: col || 0, stack: String(e.stack || '') });
            };
            // 劫持 console.error/warn，WebKit 剥除未捕获异常细节时，控制台日志常保留真实信息。
            ['error', 'warn'].forEach(function(k){
              var orig = console[k];
              console[k] = function() {
                try {
                  var parts = Array.prototype.map.call(arguments, function(a){
                    return (a instanceof Error) ? (a.name + ': ' + a.message + (a.stack ? ' | ' + a.stack : '')) : String(a);
                  });
                  __faPostErr({ source: 'console-' + k, message: parts.slice(0, 6).join(' '), name: '', target: '', filename: '', line: 0, col: 0, stack: '' });
                } catch (_) {}
                if (orig) orig.apply(console, arguments);
              };
            });
          }
          } catch(sb){ try{window.webkit.messageHandlers.faBridge.postMessage({action:'error',message:'startJS: '+(sb&&sb.message),detail:{source:'startJS',name:(sb&&sb.name)||'',stack:(sb&&sb.stack)||'',target:'',filename:'',line:0,col:0}});}catch(_){} }
        })();
        """
        cfg.userContentController.addUserScript(
            WKUserScript(source: startJS, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        )

        // 文档结束再把同一份样式追加为 head 里的最后一个 <style>：
        // FA 内嵌样式解析晚于文档起始注入，级联上会盖掉起始注入；最后追加可在首次
        // 交互绘制前压过 FA 默认皮肤，避免先出默认外观、再跳到磨砂玻璃。
        let endJS = """
        (function(){
          try {
          var old = document.getElementById('fa-native-css-end');
          if (old) old.remove();
          var st = document.createElement('style');
          st.id = 'fa-native-css-end';
          st.textContent = \(Self.jsString(startCSS));
          (document.head || document.documentElement).appendChild(st);
          // 文档结束时 FA 的静态 viewport meta 已解析，再覆盖一次，避免被它顶回可缩放。
          var m = document.querySelector('meta[name="viewport"]');
          if (!m) { m = document.createElement('meta'); m.name = 'viewport'; (document.head || document.documentElement).appendChild(m); }
          m.setAttribute('content', 'width=device-width,initial-scale=1,maximum-scale=1,minimum-scale=1,user-scalable=no,viewport-fit=cover');
          // 内联 16px 字号，绕过 FA 自身约 13px 的搜索框样式，确保不触发 iOS 聚焦放大阈值。
          var fixInputs = function(){
            document.querySelectorAll('input,select,textarea').forEach(function(el){
              el.style.fontSize = '16px';
            });
          };
          fixInputs();
          try {
            var mo = new MutationObserver(fixInputs);
            mo.observe(document.documentElement, { childList: true, subtree: true });
          } catch(e){}
          } catch(sb){ try{window.webkit.messageHandlers.faBridge.postMessage({action:'error',message:'endJS: '+(sb&&sb.message),detail:{source:'endJS',name:(sb&&sb.name)||'',stack:(sb&&sb.stack)||'',target:'',filename:'',line:0,col:0}});}catch(_){} }
        })();
        """
        cfg.userContentController.addUserScript(
            WKUserScript(source: endJS, injectionTime: .atDocumentEnd, forMainFrameOnly: true)
        )

        let container = UIView()
        // 首帧垫一层与主题一致的底色，HTML 解析期间不透出白色，避免进书库白闪。
        container.backgroundColor = UIColor(red: 246/255, green: 243/255, blue: 237/255, alpha: 1)
        // 原生固定壁纸层：放在 WebView 后方，WebKit 内 fixed 壁纸在滚动容器里会跟随内容滚，故用原生层钉死。
        let bgImageView = UIImageView()
        bgImageView.contentMode = .scaleAspectFill
        bgImageView.clipsToBounds = true
        bgImageView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        // 会话内缓存上一次提取到的壁纸：WebView 重建/重载时先垫上，避免壁纸层空着、
        // 等 FA 读库再提取一轮才补上造成的背景跳变。
        if let cached = Coordinator.cachedWallpaper { bgImageView.image = cached }
        container.addSubview(bgImageView)

        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = coord
        wv.uiDelegate = coord
        // WebView 透明，透出后方原生壁纸；关闭导航栏自动顶部滚动 inset，避免标题下出现白条。
        wv.isOpaque = false
        wv.backgroundColor = .clear
        wv.scrollView.backgroundColor = .clear
        wv.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.scrollView.contentInset = .zero
        wv.scrollView.verticalScrollIndicatorInsets = .zero
        // 锁定缩放比例：禁止双指/聚焦自动放大页面，搜索框输入时保持固定尺寸。
        wv.scrollView.minimumZoomScale = 1
        wv.scrollView.maximumZoomScale = 1
        // 方向锁定：竖滑时只走纵向主轴，避免斜向滑动带动横向橡皮筋搓动。
        wv.scrollView.isDirectionalLockEnabled = true
        wv.scrollView.showsHorizontalScrollIndicator = false
        // 底部悬浮胶囊的底部空间由注入 CSS（#view padding-bottom:112px）预留，
        // 这里不再叠加 scrollView 底部内边距，避免底部留出双倍空白。
        wv.scrollView.contentInset.bottom = 0
        wv.scrollView.scrollIndicatorInsets.bottom = 0
        container.addSubview(wv)

        coord.bgImageView = bgImageView
        coord.webViewRef = wv
        coord.store = store
        coord.syncStore = syncStore
        coord.onOpen = onOpen
        coord.onDelete = onDelete
        coord.onBulkDelete = onBulkDelete
        coord.onBulkMerge = onBulkMerge
        coord.onError = onError
        coord.onDiag = onDiag
        coord.onBgImage = onBgImage
        coord.onDeliver = onDeliver
        coord.onThemeDark = onThemeDark
        coord.onFaBackup = onFaBackup
        coord.onFaRestore = onFaRestore
        session.webView = wv
        session.coordinator = coord

        let url = Bundle.main.url(forResource: "fa", withExtension: "html")
            ?? Bundle.main.url(forResource: "fa", withExtension: "html", subdirectory: "FicArchive")
        if let url {
            wv.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
        } else {
            DispatchQueue.main.async {
                coord.onError?("[v1.56-debug4] 未找到 fa.html 资源")
            }
        }
        DispatchQueue.main.async {
            self.onReady?(wv)
            self.webView = wv
        }
        return container
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        let session = LibrarySession.shared
        // 有新壁纸就换；没有就保留 makeUIView 里垫上的会话缓存，不要把它覆盖成空。
        guard let coord = session.coordinator else { return }
        if let bgImage {
            coord.bgImageView?.image = bgImage
        } else if coord.bgImageView?.image == nil {
            coord.bgImageView?.image = Coordinator.cachedWallpaper
        }
        // 复用实例挂回：下一帧强制对齐容器尺寸、归零横向偏移并派发 resize，
        // 逼 WebKit 按竖屏宽度重建视口，避免摘离后误判宽屏双栏、内容横向偏移累积；
        // 同时恢复摘离前的纵向滚动位置，只把横向偏移锁回 0。
        if session.needsLayoutAlign, let wv = session.webView {
            session.needsLayoutAlign = false
            let saved = session.savedOffset
            session.savedOffset = nil
            let restore = CGPoint(x: 0, y: max(0, saved?.y ?? 0))
            DispatchQueue.main.async {
                wv.frame = uiView.bounds
                wv.setNeedsLayout()
                wv.layoutIfNeeded()
                wv.scrollView.setContentOffset(restore, animated: false)
                wv.evaluateJavaScript("window.dispatchEvent(new Event('resize'))")
                // 内容高度首帧可能尚未就绪，被 clamp 回顶；稍后再兜底恢复一次纵向位置。
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                    wv.scrollView.setContentOffset(restore, animated: false)
                }
                wv.evaluateJavaScript("(function(){try{return JSON.stringify({w:window.innerWidth,cw:document.documentElement.clientWidth,y:window.scrollY})}catch(e){return '{}'}})()") { v, _ in
                    ThermalLog.shared.record("webview", "挂回视口 \(v ?? "")")
                }
            }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    private static func jsString(_ s: String) -> String {
        let esc = s.replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: "\\n")
            .replacingOccurrences(of: "\r", with: "\\r")
        return "\"\(esc)\""
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        /// 会话内复用的壁纸图，跨 WebView 重建保留。
        static var cachedWallpaper: UIImage?
        var store: DownloadStore?
        var syncStore: SyncStore?
        var onOpen: ((DownloadedWork) -> Void)?
        var onDelete: ((DownloadedWork) -> Void)?
        var onBulkDelete: (([String]) -> Void)?
    var onBulkMerge: (([String]) -> Void)?
        var onError: ((String) -> Void)?
        var onDiag: ((String) -> Void)?
        var onBgImage: ((UIImage?) -> Void)?
        var onDeliver: ((DownloadedWork) -> Void)?
        var onThemeDark: ((Bool) -> Void)?
        var onFaBackup: ((String?) -> Void)?
        var onFaRestore: ((Bool, String?) -> Void)?
        /// 备份恢复期间自动同意 FA 内部的恢复确认弹窗。
        static var autoConfirmRestore = false
        weak var bgImageView: UIImageView?
        weak var webViewRef: WKWebView?
        /// 诊断：representable 挂载时刻，用于算 fa.html 加载耗时。
        var bootStart: Date?

        static func decodeDataURL(_ s: String) -> UIImage? {
            guard let comma = s.firstIndex(of: ",") else { return nil }
            let b64 = String(s[comma...].dropFirst())
            guard let d = Data(base64Encoded: b64) else { return nil }
            return UIImage(data: d)
        }

        // 拦截 target=_blank，避免在 WKWebView 里开新窗口。
        func webView(_ webView: WKWebView,
                     createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction,
                     windowFeatures: WKWindowFeatures) -> WKWebView? {
            return nil
        }

        // FA 完整恢复前会弹 JS confirm；恢复流程中自动同意，其余弹窗弹原生确认框，
        // 按用户选择回传真实结果（此前除恢复外一律默认拒绝，导致批量修改等确认被否、不写入）。
        func webView(_ webView: WKWebView,
                     runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping (Bool) -> Void) {
            if Coordinator.autoConfirmRestore {
                completionHandler(true)
                return
            }
            let msg = message.isEmpty ? "确认执行此操作？" : message
            DispatchQueue.main.async {
                guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else {
                    completionHandler(false)
                    return
                }
                var top = scene.windows.first(where: { $0.isKeyWindow })?.rootViewController
                    ?? scene.windows.first?.rootViewController
                while let presented = top?.presentedViewController { top = presented }
                guard let host = top else { completionHandler(false); return }
                let alert = UIAlertController(title: "确认", message: msg, preferredStyle: .alert)
                alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
                alert.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler(true) })
                host.present(alert, animated: true)
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            if let s = bootStart {
                let ms = Date().timeIntervalSince(s) * 1000
                ThermalLog.shared.record("webview", "didFinish 加载完成 \(Int(ms))ms")
            }
            injectNativeBridge(into: webView)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let ns = error as NSError
            DispatchQueue.main.async { self.onError?("[v1.56-debug4] 页面加载失败(预备): \(ns.code) \(error.localizedDescription)") }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            let ns = error as NSError
            DispatchQueue.main.async { self.onError?("[v1.56-debug4] 页面加载失败: \(ns.code) \(error.localizedDescription)") }
        }

        func userContentController(_ userContentController: WKUserContentController,
                                   didReceive message: WKScriptMessage) {
            guard message.name == "faBridge",
                  let body = message.body as? [String: Any],
                  let action = body["action"] as? String else { return }
            if action == "error" {
                let text = body["message"] as? String ?? "未知错误"
                var detail = ""
                if let d = body["detail"] as? [String: Any] {
                    let source = d["source"] as? String ?? ""
                    let name = d["name"] as? String ?? ""
                    let target = d["target"] as? String ?? ""
                    let file = d["filename"] as? String ?? ""
                    let line = d["line"] as? Int ?? 0
                    let col = d["col"] as? Int ?? 0
                    let stack = d["stack"] as? String ?? ""
                    var loc = ""
                    if !file.isEmpty { loc = "\(file):\(line):\(col)" }
                    var parts = [text]
                    if !source.isEmpty { parts.append(source == "rejection" ? "Promise 未捕获拒绝" : source) }
                    if !name.isEmpty { parts.append(name) }
                    if !target.isEmpty { parts.append("target:\(target)") }
                    if !loc.isEmpty { parts.append(loc) }
                    if !stack.isEmpty { parts.append(stack) }
                    detail = parts.joined(separator: "\n")
                } else {
                    detail = text
                }
                DispatchQueue.main.async {
                    self.onError?("[v1.56-debug4] JS 错误：\(detail)")
                }
                return
            }
            if action == "bulkDelete" {
                let files = body["files"] as? [String] ?? []
                DispatchQueue.main.async { self.onBulkDelete?(files) }
                return
            }
            if action == "bulkMerge" {
                let files = body["files"] as? [String] ?? []
                DispatchQueue.main.async { self.onBulkMerge?(files) }
                return
            }
            if action == "diag" {
                let text = body["message"] as? String ?? "（无诊断内容）"
                DispatchQueue.main.async { self.onDiag?("[v1.56-debug4] \(text)") }
                return
            }
            if action == "faMeta" {
                let items = body["items"] as? [[String: Any]] ?? []
                var changed: [String] = []
                for it in items {
                    let files = (it["allFiles"] as? [String]) ?? [(it["file"] as? String ?? "")]
                    let title = it["title"] as? String ?? ""
                    let authors = it["authors"] as? String ?? ""
                    if let store = self.store {
                        changed += store.applyFaMeta(files: files, title: title, authors: authors)
                    }
                }
                DispatchQueue.main.async {
                    changed.forEach { self.syncStore?.resetRecord($0) }
                }
                return
            }
            if action == "marksSync" {
                let items = body["items"] as? [[String: Any]] ?? []
                DispatchQueue.main.async { self.store?.applyFaMarks(items: items) }
                return
            }
            if action == "bgImage" {
                let dataUrl = body["data"] as? String ?? ""
                let img = Self.decodeDataURL(dataUrl)
                if img != nil { Self.cachedWallpaper = img }
                DispatchQueue.main.async { self.onBgImage?(img) }
                return
            }
            if action == "deliver" {
                let file = body["file"] as? String ?? ""
                guard let work = store?.resolveWork(named: file) else {
                    DispatchQueue.main.async { self.onError?("未匹配到本地文件：\(file)") }
                    return
                }
                DispatchQueue.main.async { self.onDeliver?(work) }
                return
            }
            if action == "theme" {
                let dark = body["dark"] as? Bool ?? false
                DispatchQueue.main.async { self.onThemeDark?(dark) }
                return
            }
            if action == "faBackup" {
                let text = body["text"] as? String
                DispatchQueue.main.async { self.onFaBackup?(text) }
                return
            }
            if action == "faRestore" {
                let ok = body["ok"] as? Bool ?? false
                let err = body["error"] as? String
                DispatchQueue.main.async { self.onFaRestore?(ok, err) }
                return
            }
            guard action == "open" || action == "delete" else { return }
            let file = body["file"] as? String ?? ""
            guard let work = store?.resolveWork(named: file) else {
                DispatchQueue.main.async { self.onError?("未匹配到本地文件：\(file)") }
                return
            }
            DispatchQueue.main.async {
                if action == "delete" { self.onDelete?(work) } else { self.onOpen?(work) }
            }
        }

        /// 注入：读原文按钮、卡片进度条、隐藏用不到的管理类导航。
        /// 每次页面加载（含重载）都执行；JS 侧用 __faNativeInjected 防重复。
        private func injectNativeBridge(into webView: WKWebView) {
            let js = """
            (function(){
              if (window.__faNativeInjected) return;
              window.__faNativeInjected = true;
            try {

              // 收集 FA 私人标记并回传原生目录，做双份保存（备份时目录这份兜底）。
              window.__faCollectMarks = function(){
                var out = [];
                var works = (typeof state !== 'undefined' && state.works) || [];
                works.forEach(function(w){
                  var vs = w.versions||[];
                  var f = vs[0] ? (vs[0].filename||vs[0].path||'') : '';
                  out.push({ f:f,
                    fav: !!w.favorite, loved: !!w.loved, reread: !!w.reread, hidden: !!w.hidden,
                    mainPair: typeof w.mainPairOverride==='string' ? w.mainPairOverride : '',
                    tags: (w.customTags||[]).slice(),
                    note: w.note||'', ending: w.ending||'',
                    complete: (function(){ var ov=w.override||{}; return ov.complete===true?true:ov.complete===false?false:null; })() });
                });
                return out;
              };
              window.__faPostMarks = function(){
                try { window.webkit.messageHandlers.faBridge.postMessage({action:'marksSync', items: window.__faCollectMarks()}); } catch(e){}
              };

              var style = document.createElement('style');
              style.textContent =
                '.fa-progress{margin:8px 0 2px}' +
                '.fa-progress-row{font-size:12px;color:var(--muted,#77776f);margin-bottom:3px}' +
                '.fa-progress-track{height:5px;border-radius:3px;background:var(--line,#e9e4da);overflow:hidden}' +
                '.fa-progress-fill{height:100%;background:var(--accent,#657b70);border-radius:3px}' +
                '.fa-meta{font-size:12px;color:var(--muted,#77776f);margin:2px 0 4px}' +
                '.fa-del{color:#b3403a;border:0;background:none;font-size:13px;padding:4px 8px;cursor:pointer}' +
                '.fa-deliver{color:#3f6f5f;border:0;background:none;font-size:13px;padding:4px 8px;cursor:pointer}' +
                'body{background:transparent !important}' +
                '.shell,main,#view{background:transparent !important}' +
                // 夜间模式保留 FA 深色底：透明底会透出浅色原生壁纸，导致白字看不清。
                'body.dark{background:#202421 !important;color:#e8e8df !important}' +
                'body.dark .shell,body.dark main,body.dark #view{background:#202421 !important}' +
                'body.dark .side,body.dark header.top{background:#292e2a !important}' +
                'body.dark .work{background:#292e2a !important}' +
                'body.dark input,body.dark select,body.dark textarea{background:#202421 !important;color:#e8e8df !important}' +
                // WebKit 内 fixed 壁纸会跟随内容滚动，整体隐藏，改由 WebView 后方原生固定层铺壁纸。
                '.fic-wallpaper,.fic-wallpaper-layer,.fic-wallpaper-fill{display:none !important}' +
                'body[data-a69-bg-system]::before{background-image:none !important}' +
                '#fic-startup{display:none !important}';
              document.head.appendChild(style);

              // 把当前壁纸 data URL 提给 Swift，铺到 WebView 后方的原生固定层（只发一次）。
              var __faBgSent = false, __faBgTries = 0, __faBgTimer = null;
              function __faBgStop(){ if (__faBgTimer) { clearInterval(__faBgTimer); __faBgTimer = null; } }
              function __faExtractBg(im){
                if (!im || im.indexOf('data:image') < 0) return null;
                var m = im.match(/url\\("?(data:[^")]+)"?\\)/);
                return m ? m[1] : null;
              }
              function sendBgImage(){
                if (__faBgSent) return;
                var nodes = document.querySelectorAll('.fic-wallpaper-layer,.fic-wallpaper-fill,#fic-system-background,body');
                for (var i = 0; i < nodes.length; i++) {
                  var d = __faExtractBg(getComputedStyle(nodes[i]).backgroundImage);
                  if (d) { __faBgSent = true; __faBgStop(); window.webkit.messageHandlers.faBridge.postMessage({ action: 'bgImage', data: d }); return; }
                }
                var d2 = __faExtractBg(getComputedStyle(document.body, '::before').backgroundImage);
                if (d2) { __faBgSent = true; __faBgStop(); window.webkit.messageHandlers.faBridge.postMessage({ action: 'bgImage', data: d2 }); }
              }
              sendBgImage();
              // 未取到壁纸时限次重试（约 6.4 秒），之后停止轮询，避免常驻 getComputedStyle 占用主线程发热。
              __faBgTimer = setInterval(function(){
                if (__faBgSent || ++__faBgTries >= 8) { __faBgStop(); return; }
                sendBgImage();
              }, 800);
              globalThis.__faIntervals.push(__faBgTimer);

              // 隐藏用不到的导航：译文管理整组；CP/原作/角色/标签/系列等筛选目录保留。
              // 「管理工具」组不整组隐藏，只按按钮隐藏，保留其中的「设置」入口（主题切换 + 界面美化链接）。
              var hiddenNav = { translationLinks:1, translationCenter:1, duplicates:1, aliases:1, health:1, missing:1, import:1, beauty:1, backup:1, hidden:1, localSource:1, formats:1, originalLanguages:1 };
              var hiddenGroupLabels = ['译文'];
              function hideNav(){
                // 头部「＋ 导入」按钮（导入已走我方桥接，不需要）。
                var gi = document.querySelector('.global-import');
                if (gi) gi.style.display = 'none';
                // 书库工具栏的在线翻译紧凑条（「查看原文/显示译文」），我方不走 FA 翻译，无实际作用。
                document.querySelectorAll('.a51-compact-translation').forEach(function(t){ t.style.display = 'none'; });
                document.querySelectorAll('#nav details.a51-nav-group').forEach(function(d){
                  var label = (d.querySelector('summary') || {}).textContent || '';
                  var groupHidden = hiddenGroupLabels.some(function(g){ return label.indexOf(g) >= 0; });
                  if (groupHidden) { d.style.display = 'none'; return; }
                  d.querySelectorAll('button[data-nav]').forEach(function(b){
                    if (hiddenNav[b.dataset.nav]) b.style.display = 'none';
                  });
                  d.querySelectorAll('button[data-facet="translationInventory"]').forEach(function(b){ b.style.display = 'none'; });
                  var visible = d.querySelectorAll('button:not([style*="none"])').length;
                  if (visible === 0) d.style.display = 'none';
                });
                // 旧版平铺导航兜底
                document.querySelectorAll('#nav button[data-nav]').forEach(function(b){
                  if (hiddenNav[b.dataset.nav]) b.style.display = 'none';
                });
              }

              function cardFile(w){
                var v = (w.versions || [])[0] || {};
                return v.filename || v.path || '';
              }

              // 诊断：输出壁纸层几何/定位/变换与背景来源，定位 fixed 为何失效。
              window.__faReportBg = function(){
                var out = [];
                function chain(el){
                  var n = el, hits = [];
                  while (n && n !== document.documentElement) {
                    var cs = getComputedStyle(n);
                    var bad = (cs.transform && cs.transform !== 'none') ||
                              (cs.filter && cs.filter !== 'none') ||
                              (cs.backdropFilter && cs.backdropFilter !== 'none') ||
                              (cs.perspective && cs.perspective !== 'none');
                    if (bad) hits.push(n.tagName + '.' + (n.className || '').toString().slice(0, 12));
                    n = n.parentElement;
                  }
                  return hits.join('>') || '-';
                }
                // body::before 系统背景层（伪元素单独取）
                var bb = getComputedStyle(document.body, '::before');
                var bbImg = bb.backgroundImage;
                out.push('body::before pos=' + bb.position + ' :: ' + (bbImg && bbImg !== 'none' ? bbImg.slice(0, 14) : 'none'));
                var all = document.querySelectorAll('body,.shell,#view,main,#app,.fic-wallpaper,.fic-wallpaper-fill,.fic-wallpaper-layer,div,article,section');
                all.forEach(function(el){
                  var cs = getComputedStyle(el);
                  var im = cs.backgroundImage;
                  if (im && im !== 'none') {
                    var cls = (el.className || '').toString().slice(0, 16);
                    out.push(el.tagName + '.' + cls + ' pos=' + cs.position +
                             ' tr=' + (cs.transform || '').slice(0, 8) + ' anc=' + chain(el) +
                             ' :: ' + im.slice(0, 14));
                  }
                });
                var sc = document.scrollingElement || document.documentElement;
                out.push('scroll=' + sc.tagName + ' bodyOH=' + getComputedStyle(document.body).overflow);
                window.webkit.messageHandlers.faBridge.postMessage({
                  action: 'diag', message: out.slice(0, 18).join(' || ') || '未找到背景图'
                });
              };

                // 监听 body.dark 切换，通知原生顶栏跟随 FA 的深浅模式。
                var __faLastDark = document.body.classList.contains('dark');
                new MutationObserver(function(){
                  var d = document.body.classList.contains('dark');
                  if (d !== __faLastDark) {
                    __faLastDark = d;
                    window.webkit.messageHandlers.faBridge.postMessage({ action: 'theme', dark: d });
                  }
                }).observe(document.body, { attributes: true, attributeFilter: ['class'] });

              // 精简卡片：去掉用不到的原作/语言/章节/译本库存信息，长度条只留字数。
              var invLabels = { '待核对':1, '尚无中文译本':1, '仅有中文版':1, '已翻译':1, '中文原作':1, '未翻译':1 };
              var statusLabels = { '未读':1, '想读':1, '在读':1, '已读':1, '弃文':1 };
              function decorateCard(art){
                var strip = art.querySelector('.length-strip');
                if (strip) {
                  var main = strip.querySelector('.length-main');
                  if (main) main.style.display = 'none';
                  strip.querySelectorAll('span').forEach(function(sp){
                    var t = sp.textContent || '';
                    var idx = t.indexOf('：');
                    if (idx >= 0) sp.textContent = t.slice(idx + 1);
                  });
                  if (!(strip.textContent || '').replace(/\\s/g, '')) strip.style.display = 'none';
                }
                art.querySelectorAll('.a69-status .chip').forEach(function(ch){
                  var t = (ch.textContent || '').trim();
                  if (t.indexOf('原作：') === 0 || t.indexOf('可用：') === 0) { ch.style.display = 'none'; return; }
                  if (t.indexOf('章') >= 0) { ch.style.display = 'none'; return; }
                  if (invLabels[t] || statusLabels[t]) { ch.style.display = 'none'; return; }
                });
              }

              // 把 FA 批量管理里的「删除作品」接管到我方回收站链条。
              function hookBulkDelete(){
                document.querySelectorAll('button').forEach(function(b){
                  if (b.dataset.bulkHooked) return;
                  if (b.hasAttribute('data-del-native')) return;
                  if (!/删除所选作品|删除作品/.test(b.textContent || '')) return;
                  b.dataset.bulkHooked = '1';
                  b.onclick = null;
                  b.addEventListener('click', function(ev){
                    ev.preventDefault(); ev.stopPropagation();
                    var ids = [];
                    try { if (typeof bulkSelected !== 'undefined' && bulkSelected) ids = Array.from(bulkSelected); } catch (_) {}
                    var arr = (typeof state !== 'undefined' && state.works) || [];
                    var files = arr.filter(function(w){ return ids.indexOf(w.id) >= 0; }).map(cardFile).filter(Boolean);
                    if (files.length) {
                      window.webkit.messageHandlers.faBridge.postMessage({ action: 'bulkDelete', files: files });
                    }
                  }, true);
                });
              }

              // 在 FA 批量工具条注入「合并为一本」按钮，把勾选的章节本回传原生手动合并。
              // 仅在批量模式开启时挂到批量工具条内部；非批量模式一律移除，不落到外层书库工具条常驻。
              function hookBulkMerge(){
                var inBulk = (typeof bulkMode !== 'undefined' && bulkMode);
                var existing = document.querySelector('[data-merge-native]');
                if (!inBulk) { if (existing) existing.remove(); return; }
                var host = document.querySelector('.bulk-toolbar.a712-bulk .a712-bulk-tools') ||
                           (document.getElementById('bulktoggle') && document.getElementById('bulktoggle').closest('.bulk-toolbar'));
                if (!host) { if (existing) existing.remove(); return; }
                if (existing && existing.parentNode === host) return;
                if (existing) existing.remove();
                var b = document.createElement('button');
                b.setAttribute('data-merge-native', '1');
                b.textContent = '合并为一本';
                b.addEventListener('click', function(ev){
                  ev.preventDefault(); ev.stopPropagation();
                  var ids = [];
                  try { if (typeof bulkSelected !== 'undefined' && bulkSelected) ids = Array.from(bulkSelected); } catch (_) {}
                  var arr = (typeof state !== 'undefined' && state.works) || [];
                  var files = arr.filter(function(w){ return ids.indexOf(w.id) >= 0; }).map(cardFile).filter(Boolean);
                  if (files.length) {
                    window.webkit.messageHandlers.faBridge.postMessage({ action: 'bulkMerge', files: files });
                  }
                }, true);
                host.appendChild(b);
              }

              function scan(){
                // 把我方样式节点重新排到 head 末尾，保持级联压过 FA 运行时注入的默认皮肤。
                ['fa-native-css','fa-native-css-end'].forEach(function(id){
                  var s = document.getElementById(id);
                  if (s && s.parentNode) document.head.appendChild(s);
                });
                document.querySelectorAll('article.work').forEach(function(art){
                  if (art.querySelector('[data-read-native]')) return;
                  var id = art.getAttribute('data-a65-work') || '';
                  var foot = art.querySelector('.workfooter');
                  if (!foot) return;
                  decorateCard(art);
                  var btn = document.createElement('button');
                  btn.setAttribute('data-read-native', '1');
                  btn.setAttribute('data-fa-id', id);
                  btn.textContent = '读原文';
                  foot.prepend(btn);
                  var del = document.createElement('button');
                  del.setAttribute('data-del-native', '1');
                  del.setAttribute('data-fa-id', id);
                  del.className = 'fa-del';
                  del.textContent = '删除';
                  foot.append(del);
                  var send = document.createElement('button');
                  send.setAttribute('data-deliver-native', '1');
                  send.setAttribute('data-fa-id', id);
                  send.className = 'fa-deliver';
                  send.textContent = '投递';
                  foot.append(send);
                });
                hideNav();
                hookBulkDelete();
                hookBulkMerge();
                window.__faRenderProgress && window.__faRenderProgress();
              }

              window.__faRenderProgress = function(){
                var SKEL_SIG = 'skeleton',
                    SKEL_HTML = '<div class="fa-progress-row"><span>…</span></div>' +
                      '<div class="fa-progress-track"><div class="fa-progress-fill" style="width:0%"></div></div>';
                var map = {};
                (window.__faProgress || []).forEach(function(p){ map[p.f] = p; });
                var works = (typeof state !== 'undefined' && state.works) || [];
                document.querySelectorAll('article.work').forEach(function(art){
                  var id = art.getAttribute('data-a65-work') || '';
                  var w = works.find(function(x){ return x.id === id; });
                  var old = art.querySelector('.fa-progress');
                  var oldMeta = art.querySelector('.fa-meta');
                  if (!w) { if (old) old.remove(); if (oldMeta) oldMeta.remove(); return; }
                  var p = map[cardFile(w)];

                  // 进度/章节字数数据还没回灌：章字行与进度条都先占骨架，
                  // 避免真实内容稍后新挂载在卡片上冒出来一下。
                  if (!p) {
                    if (!oldMeta) {
                      oldMeta = document.createElement('div');
                      oldMeta.className = 'fa-meta';
                      var mFoot0 = art.querySelector('.workfooter');
                      if (mFoot0) mFoot0.before(oldMeta); else art.appendChild(oldMeta);
                    }
                    if (oldMeta.dataset.sig !== SKEL_SIG) {
                      oldMeta.dataset.sig = SKEL_SIG;
                      oldMeta.textContent = '…';
                    }
                    if (!old) {
                      old = document.createElement('div');
                      old.className = 'fa-progress';
                      var foot0 = art.querySelector('.workfooter');
                      if (foot0) foot0.before(old); else art.appendChild(old);
                    }
                    if (old.dataset.sig !== SKEL_SIG) {
                      old.dataset.sig = SKEL_SIG;
                      old.innerHTML = SKEL_HTML;
                    }
                    return;
                  }

                  // 把我方推导的阅读状态回写到 FA 作品的 status：在读/已读，
                  // 否则 FA 状态分组（在读 N / 已读 N）和卡片状态标签都会停在默认「未读」。
                  var faStatusLabel = function(code){
                    if (code === 'finished') return '已读';
                    if (code === 'reading') return '在读';
                    if (code === 'want' || code === 'wantread') return '想读';
                    if (code === 'dropped' || code === 'abandoned') return '弃文';
                    return '未读';
                  };
                  var targetStatus = faStatusLabel(p.s);
                  var currentStatus = w.status || '未读';
                  if (currentStatus !== targetStatus) {
                    if (!window.__faStatusDone) window.__faStatusDone = {};
                    if (!window.__faStatusDone[w.id]) {
                      window.__faStatusDone[w.id] = true;
                      var applyStatus = function(){ w.status = targetStatus; };
                      if (typeof persistWorkPatch === 'function') {
                        persistWorkPatch(w, {status: targetStatus})
                          .then(function(){ if (typeof render === 'function') render(); })
                          .catch(function(){ applyStatus(); });
                      } else { applyStatus(); }
                    }
                  }

                  // 我方真实章节数 / 字数
                  var metaParts = [];
                  if (p.c > 0) metaParts.push(p.c + ' 章');
                  if (p.w > 0) metaParts.push(p.w.toLocaleString() + ' 字');
                  if (metaParts.length) {
                    if (!oldMeta) {
                      oldMeta = document.createElement('div');
                      oldMeta.className = 'fa-meta';
                      var mFoot = art.querySelector('.workfooter');
                      if (mFoot) mFoot.before(oldMeta); else art.appendChild(oldMeta);
                    }
                    var metaSig = metaParts.join(' · ');
                    if (oldMeta.dataset.sig !== metaSig) {
                      oldMeta.dataset.sig = metaSig;
                      oldMeta.textContent = metaSig;
                    }
                  } else if (oldMeta) { oldMeta.remove(); }

                  if (!(p.r > 0.005)) {
                    // 进度数据还没回灌（或未读）：先占一条中性空轨骨架，
                    // 避免真实进度条稍后新挂载在卡片上冒出来一下。
                    if (!old) {
                      old = document.createElement('div');
                      old.className = 'fa-progress';
                      var foot0 = art.querySelector('.workfooter');
                      if (foot0) foot0.before(old); else art.appendChild(old);
                    }
                    if (old.dataset.sig !== SKEL_SIG) {
                      old.dataset.sig = SKEL_SIG;
                      old.innerHTML = SKEL_HTML;
                    }
                    return;
                  }
                  if (!old) {
                    old = document.createElement('div');
                    old.className = 'fa-progress';
                    var foot = art.querySelector('.workfooter');
                    if (foot) foot.before(old); else art.appendChild(old);
                  }
                  var pct = Math.round(p.r * 100);
                  var label = p.s === 'finished' ? '已读完' : (p.s === 'reading' ? '在读' : '未读');
                  var sig = label + '|' + pct;
                  if (old.dataset.sig !== sig) {
                    old.dataset.sig = sig;
                    old.innerHTML =
                      '<div class="fa-progress-row"><span>' + label + ' ' + pct + '%</span></div>' +
                      '<div class="fa-progress-track"><div class="fa-progress-fill" style="width:' +
                      (p.r * 100) + '%"></div></div>';
                  }
                });
              };

              var host = document.getElementById('view') || document.body;
              var raf = 0;
              function schedule(){
                cancelAnimationFrame(raf);
                raf = requestAnimationFrame(scan);
              }
              var obs = new MutationObserver(schedule);
              obs.observe(host, { childList: true, subtree: true });
              scan();
              window.scrollTo(0, 0);

              document.addEventListener('click', function(e){
                var openBtn = e.target.closest('[data-read-native]');
                var delBtn = e.target.closest('[data-del-native]');
                var deliverBtn = e.target.closest('[data-deliver-native]');
                var titleEl = e.target.closest('.workhead h3, .workhead h2, .workhead .title');
                var art = e.target.closest('article.work');
                var titleClick = !openBtn && !delBtn && !deliverBtn && titleEl && art;
                if (!openBtn && !delBtn && !deliverBtn && !titleClick) return;
                e.preventDefault(); e.stopPropagation();
                var id = (openBtn || delBtn || deliverBtn)
                    ? (openBtn || delBtn || deliverBtn).getAttribute('data-fa-id')
                    : (art ? art.getAttribute('data-a65-work') : '');
                var arr = (typeof state !== 'undefined' && state.works) || [];
                var w = arr.find(function(x){ return x.id === id; });
                if (!w) return;
                var meta = {};
                try {
                  if (typeof FicArchiveDomain !== 'undefined' && FicArchiveDomain.workMeta) {
                    meta = FicArchiveDomain.workMeta(w);
                  }
                } catch (_) {}
                var action = deliverBtn ? 'deliver' : ((openBtn || titleClick) ? 'open' : 'delete');
                window.webkit.messageHandlers.faBridge.postMessage({
                  action: action,
                  file: cardFile(w),
                  title: meta.title || ''
                });
              }, true);
            } catch(nb) { try{window.webkit.messageHandlers.faBridge.postMessage({action:'error',message:'bridge: '+(nb&&nb.message),detail:{source:'bridge',name:(nb&&nb.name)||'',stack:(nb&&nb.stack)||'',target:'',filename:'',line:0,col:0}});}catch(_){} }
            })();
            """
        webView.evaluateJavaScript(js)
        }
    }
}

/// 原生文档选择器：以拷贝方式把备份文件带入沙盒，规避 SwiftUI fileImporter 的 UTI / 跨沙盒置灰问题。
struct BackupPicker: UIViewControllerRepresentable {
    let onPick: (URL) -> Void

    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)
        picker.delegate = context.coordinator
        picker.allowsMultipleSelection = false
        return picker
    }

    func updateUIViewController(_ vc: UIDocumentPickerViewController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onPick: onPick) }

    final class Coordinator: NSObject, UIDocumentPickerDelegate {
        let onPick: (URL) -> Void
        init(onPick: @escaping (URL) -> Void) { self.onPick = onPick }

        func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
            if let url = urls.first { onPick(url) }
        }
    }
}

/// 回填 Reeden 内部书号的列表页：首次投递进 Reeden 后，把该书号（或整段链接）粘贴到对应条目。
struct ReedenBindSheet: View {
    @ObservedObject var store: DownloadStore
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("首次投递进 Reeden 后，把该书在 Reeden 内的书号（或整段链接）粘到对应条目回填；之后点投递按钮直达该书，未回填则打开 Reeden 书架。")
                        .font(.caption)
                        .foregroundColor(.secondary)
                }
                if store.activeWorks.isEmpty {
                    Text("书架为空").foregroundColor(.secondary)
                } else {
                    ForEach(store.activeWorks) { work in
                        ReedenBindRow(store: store, work: work)
                    }
                }
            }
            .navigationTitle("绑定 Reeden 书号")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }
}

private struct ReedenBindRow: View {
    @ObservedObject var store: DownloadStore
    let work: DownloadedWork
    @State private var text: String

    init(store: DownloadStore, work: DownloadedWork) {
        self.store = store
        self.work = work
        _text = State(initialValue: work.reedenIdSafe)
    }

    private var live: DownloadedWork? { store.works.first(where: { $0.id == work.id }) }
    private var bound: Bool { live?.hasReedenId ?? false }
    private var delivered: Bool { live?.isDelivered ?? work.isDelivered }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(work.title).fontWeight(.semibold).lineLimit(2)
            Text(work.author).font(.caption).foregroundColor(.secondary)
            HStack(spacing: 8) {
                TextField("Reeden 书号 / 链接", text: $text)
                    .font(.caption)
                    .disableAutocorrection(true)
                    .textInputAutocapitalization(.characters)
                Button("粘贴") {
                    if let s = UIPasteboard.general.string { text = s }
                }
                .font(.caption)
            }
            HStack(spacing: 12) {
                Button("保存") {
                    store.setReedenId(text, for: work.id)
                }
                .font(.caption)
                if bound {
                    Button("清除", role: .destructive) {
                        text = ""
                        store.setReedenId(nil, for: work.id)
                    }
                    .font(.caption)
                }
                Spacer()
                Text(bound ? "直达" : (delivered ? "回落书架" : "未投递"))
                    .font(.caption2)
                    .foregroundColor(bound ? .green : .secondary)
            }
        }
        .padding(.vertical, 2)
    }
}
