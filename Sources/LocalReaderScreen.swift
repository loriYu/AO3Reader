import SwiftUI
import WebKit
import UIKit

private struct ReaderPrefs: Codable {
    var fontSize: Int = 18
    var lineHeight: Double = 1.75
    var theme: String = "light"
    /// 翻页方式：scroll 自然上下滚动 / horizontal 左右横滑翻页 / tap 点按分区翻页
    var pageMode: String = "scroll"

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
    @Environment(\.scenePhase) private var scenePhase
    @EnvironmentObject private var downloadStore: DownloadStore
    @State private var prefs = ReaderPrefs.load()
    @State private var webView: WKWebView?
    @State private var exporting = false
    @State private var exportError: String?
    @State private var swipeHandler: PageSwipeHandler?
    @State private var swipeRecognizers: [UISwipeGestureRecognizer] = []
    @State private var showMeta = false
    @State private var chapters: [TocChapter] = []
    @State private var showToc = false
    @State private var progress: Double = 0
    @State private var scrubbing = false
    @State private var timer: Timer?
    @State private var showPanel = false
    @State private var diagText: String?
    /// 由本地 HTML 抽出的纯文本打包成的临时阅读页（阅读源用 TXT，HTML 留底不删）。
    @State private var readerURL: URL?

    /// 九格点按区：1247 上一页，3689 下一页，5 呼出/收起底部导航。
    private enum Zone: Hashable { case prev, next, toggle }
    private let zoneRows: [[Zone]] = [
        [.prev, .prev, .next],
        [.prev, .toggle, .next],
        [.prev, .next, .next]
    ]

    /// 实测 WebView 框顶到屏幕上沿（压在导航栏/状态栏下）、底到屏幕边缘，
    /// 这里按安全区 + 导航栏高度补上下内边距，把正文抬离状态栏/导航栏与 Home 指示条。
    private func applySafeInset(_ webView: WKWebView) {
        let win = UIApplication.shared.connectedScenes
            .compactMap { ($0 as? UIWindowScene)?.keyWindow }.first
        let topInset = (win?.safeAreaInsets.top ?? 0) + 44
        let bottomInset = (win?.safeAreaInsets.bottom ?? 0) + 12
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        webView.scrollView.contentInset = UIEdgeInsets(top: topInset, left: 0, bottom: bottomInset, right: 0)
        webView.scrollView.scrollIndicatorInsets = webView.scrollView.contentInset
        webView.backgroundColor = UIColor(themeColor)
        webView.scrollView.backgroundColor = .clear
    }

    var themeColor: Color {
        switch prefs.theme {
        case "dark": return Color(red: 0.07, green: 0.07, blue: 0.07)
        case "sepia": return Color(red: 0.965, green: 0.925, blue: 0.839)
        case "sage": return Color(red: 1.0, green: 0.99, blue: 0.97)
        case "forest": return Color(red: 0.16, green: 0.18, blue: 0.16)
        case "receipt": return Color(red: 0.984, green: 0.98, blue: 0.961)
        default: return Color.white
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                if let readerURL {
                    AppWebView(url: readerURL, isFile: true) { webView in
                        self.webView = webView
                        updateSwipeGestures()
                        applySafeInset(webView)
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                            applyStyle()
                            applySafeInset(webView)
                            updateSwipeGestures()
                        }
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.65) {
                            restoreProgress()
                            loadChapters()
                            readProgress()
                            updateSwipeGestures()
                        }
                    }
                } else {
                    themeColor
                }
                // 点按模式铺 3×3 点按区；自然滚动/横滑模式只保留居中的轻触切换区，
                // 不遮挡上下滑动与左右手势。
                if prefs.pageMode == "tap" {
                    zoneGrid
                } else {
                    centerToggle
                }
                VStack {
                    Spacer()
                    if showPanel {
                        bottomPanel
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }
            }
            .background(themeColor)
            .navigationTitle(work.title)
            .navigationBarTitleDisplayMode(.inline)
            .tint(Color(uiColor: .secondaryLabel))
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
            TocSheet(chapters: chapters) { index in
                showToc = false
                jumpToChapter(index)
            }
        }
        .onAppear {
            prepareReader()
            downloadStore.markReading(id: work.id)
            startProgressTimer()
        }
        .onDisappear {
            persistProgress()
            stopProgressTimer()
        }
        .onChange(of: scenePhase) { phase in
            // 从后台切回时重新套一次排版，尽量避免长时间空白。
            if phase == .active {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
                    applyStyle()
                }
            } else {
                persistProgress()
            }
        }
    }

    private func updateSwipeGestures() {
        guard let webView else { return }
        for recognizer in swipeRecognizers {
            webView.scrollView.removeGestureRecognizer(recognizer)
        }
        swipeRecognizers.removeAll()
        swipeHandler = nil

        guard prefs.pageMode == "horizontal" else { return }

        let handler = PageSwipeHandler()
        handler.onSwipe = { dir in
            let js = "window.scrollBy(0, \(dir) * window.innerHeight * 0.92);"
            webView.evaluateJavaScript(js, completionHandler: nil)
        }
        let left = UISwipeGestureRecognizer(target: handler, action: #selector(PageSwipeHandler.handle(_:)))
        left.direction = .left
        left.cancelsTouchesInView = false
        let right = UISwipeGestureRecognizer(target: handler, action: #selector(PageSwipeHandler.handle(_:)))
        right.direction = .right
        right.cancelsTouchesInView = false
        webView.scrollView.addGestureRecognizer(left)
        webView.scrollView.addGestureRecognizer(right)
        swipeRecognizers = [left, right]
        swipeHandler = handler
    }

    private func cyclePageMode() {
        switch prefs.pageMode {
        case "scroll": prefs.pageMode = "horizontal"
        case "horizontal": prefs.pageMode = "tap"
        default: prefs.pageMode = "scroll"
        }
        commit()
        updateSwipeGestures()
    }

    private var pageModeIcon: String {
        switch prefs.pageMode {
        case "scroll": return "hand.draw"
        case "horizontal": return "arrow.left.arrow.right"
        default: return "hand.tap"
        }
    }

    private var zoneGrid: some View {
        VStack(spacing: 0) {
            ForEach(zoneRows, id: \.self) { row in
                HStack(spacing: 0) {
                    ForEach(row, id: \.self) { zone in
                        zoneCell(zone)
                    }
                }
            }
        }
    }

    /// 非点按模式下，居中一小块轻触区域用于呼出/收起底栏；只识别轻触，不拦截滑动手势。
    private var centerToggle: some View {
        Color.clear
            .frame(width: 160, height: 160)
            .contentShape(Rectangle())
            .onTapGesture { showPanel.toggle() }
    }

    private func zoneCell(_ zone: Zone) -> some View {
        Button {
            handleZone(zone)
        } label: {
            Color.clear
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
    }

    private func handleZone(_ zone: Zone) {
        // 面板已展开时，点导航栏外任何区域先收回面板。
        if showPanel {
            showPanel = false
            return
        }
        switch zone {
        case .prev: goPage(-1)
        case .next: goPage(1)
        case .toggle: showPanel = true
        }
    }

    private var bottomPanel: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                Text("\(Int(progress * 100))%")
                    .font(.caption)
                    .monospacedDigit()
                    .frame(width: 44)
                Slider(
                    value: Binding(get: { progress }, set: { progress = $0 }),
                    in: 0...1,
                    onEditingChanged: { editing in
                        scrubbing = editing
                        if !editing { jumpToRatio(progress) }
                    }
                )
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
            HStack(spacing: 4) {
                panelButton(icon: pageModeIcon) { cyclePageMode() }
                panelButton(icon: "paintbrush") {
                    prefs.theme = nextTheme(prefs.theme)
                    commit()
                }
                panelButton(icon: "list.bullet") { showToc = true }
                panelButton(icon: "info.circle") { readDiagnostic(); showMeta = true }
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

    private func panelButton(icon: String, disabled: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: 18))
                .frame(maxWidth: .infinity, minHeight: 38)
        }
        .disabled(disabled)
    }

    private func goPage(_ dir: Int) {
        guard let webView else { return }
        // 按整行翻页：行数取整盖满整屏，再把目标滚动位置吸附到行高网格上，
        // 避免落点压在半行中间造成上下边缘切字。
        let js = """
        (function(){
          var lh = parseFloat(getComputedStyle(document.body).lineHeight) || 31.5;
          var rows = Math.max(1, Math.floor(window.innerHeight / lh));
          var target = window.scrollY + \(dir) * rows * lh;
          target = Math.round(target / lh) * lh;
          window.scrollTo(0, Math.max(0, target));
        })();
        """
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    private func commit() {
        prefs.save()
        applyStyle()
    }

    // MARK: - 进度记忆

    /// 按保存的相对位置还原滚动。
    private func restoreProgress() {
        guard let webView else { return }
        let ratio = work.progressRatioSafe
        guard ratio > 0.01 else { return }
        let js = "window.scrollTo(0, \(ratio) * Math.max(1, document.body.scrollHeight - window.innerHeight));"
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    /// 读取当前滚动比例并写回书架。
    private func persistProgress() {
        guard let webView else { return }
        let js = "Math.round((window.scrollY / Math.max(1, document.body.scrollHeight - window.innerHeight)) * 10000) / 10000"
        webView.evaluateJavaScript(js) { value, _ in
            let ratio = (value as? NSNumber)?.doubleValue ?? 0
            self.downloadStore.updateProgress(id: self.work.id, ratio: ratio)
        }
    }

    // MARK: - 目录与进度跳转

    private var chapterSelector: String {
        "#chapters h2.heading, #chapters h2, #chapters h3.heading, .chapter-title"
    }

    /// 抽取章节标题，生成目录。
    private func loadChapters() {
        guard let webView else { return }
        let js = """
        (function(){
          var heads = [...document.querySelectorAll("\(chapterSelector)")];
          return JSON.stringify(heads.map(function(h,i){
            return { i:i, t:(h.textContent||'').trim().replace(/\\s+/g,' ').slice(0,80) };
          }));
        })();
        """
        webView.evaluateJavaScript(js) { value, _ in
            guard let s = value as? String,
                  let data = s.data(using: .utf8),
                  let arr = try? JSONDecoder().decode([TocChapter].self, from: data) else { return }
            self.chapters = arr
        }
    }

    /// 定位到指定章节。
    private func jumpToChapter(_ index: Int) {
        guard let webView else { return }
        let js = """
        (function(){
          var heads = [...document.querySelectorAll("\(chapterSelector)")];
          var h = heads[\(index)];
          if (!h) return;
          var top = h.getBoundingClientRect().top + window.scrollY;
          window.scrollTo(0, Math.max(0, top - 12));
        })();
        """
        webView.evaluateJavaScript(js) { _, _ in
            self.persistProgress()
            self.readProgress()
        }
    }

    /// 读取布局诊断值，定位右侧溢出是哪一层撑宽。
    private func readDiagnostic() {
        guard let webView else { return }
        let js = """
        (function(){
          var widest = null, ww = 0;
          document.querySelectorAll('body *').forEach(function(n){
            if (n.scrollWidth > ww) { ww = n.scrollWidth; widest = n; }
          });
          var e = document.querySelector('p') || document.body;
          var r = e.getBoundingClientRect();
          var cs = getComputedStyle(e);
          var par = e.parentElement;
          var pcs = par ? getComputedStyle(par) : null;
          var info = widest ? (widest.tagName + '.' + (widest.className || '') + ' cssW=' + getComputedStyle(widest).width + ' sw=' + widest.scrollWidth) : '';
          return JSON.stringify({
            innerW: window.innerWidth, clientW: document.documentElement.clientWidth,
            bodyW: document.body.scrollWidth, screenW: window.screen.width,
            innerH: window.innerHeight, clientH: document.documentElement.clientHeight,
            bodyH: document.body.scrollHeight, scrollY: Math.round(window.scrollY),
            pW: getComputedStyle(e).width,
            pLeft: Math.round(r.left), pRight: Math.round(window.innerWidth - r.right),
            pPadL: cs.paddingLeft, pPadR: cs.paddingRight, pMarL: cs.marginLeft, pMarR: cs.marginRight,
            par: par ? (par.tagName + '.' + (par.className || '')) : '',
            parPadL: pcs ? pcs.paddingLeft : '', parPadR: pcs ? pcs.paddingRight : '',
            parMarL: pcs ? pcs.marginLeft : '', parMarR: pcs ? pcs.marginRight : '',
            widest: info
          });
        })();
        """
        webView.evaluateJavaScript(js) { value, _ in
            let frame = webView.frame
            let win = UIApplication.shared.connectedScenes
                .compactMap { ($0 as? UIWindowScene)?.keyWindow }.first
            let wb = win?.bounds ?? .zero
            let extra = " frameX=\(Int(frame.origin.x)) frameY=\(Int(frame.origin.y)) frameW=\(Int(frame.width)) frameH=\(Int(frame.height)) winW=\(Int(wb.width)) winH=\(Int(wb.height)) safeTop=\(Int(win?.safeAreaInsets.top ?? 0)) safeBot=\(Int(win?.safeAreaInsets.bottom ?? 0))"
            self.diagText = (value as? String ?? "无返回") + extra
        }
    }

    /// 读取当前滚动比例到进度条（拖动期间不覆盖）。
    private func readProgress() {
        guard let webView, !scrubbing else { return }
        let js = "Math.round((window.scrollY / Math.max(1, document.body.scrollHeight - window.innerHeight))*10000)/10000"
        webView.evaluateJavaScript(js) { value, _ in
            let r = min(1, max(0, (value as? NSNumber)?.doubleValue ?? 0))
            self.progress = r
        }
    }

    /// 拖动进度条跳转到指定比例。
    private func jumpToRatio(_ ratio: Double) {
        guard let webView else { return }
        let clamped = min(1, max(0, ratio))
        let js = "window.scrollTo(0, \(clamped) * Math.max(1, document.body.scrollHeight - window.innerHeight));"
        webView.evaluateJavaScript(js) { _, _ in
            self.persistProgress()
            self.readProgress()
        }
    }

    private func startProgressTimer() {
        stopProgressTimer()
        timer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { _ in
            readProgress()
        }
    }

    private func stopProgressTimer() {
        timer?.invalidate()
        timer = nil
    }

    /// 把本地 HTML 抽成纯文本，打包成极简 TXT 阅读页（临时文件），供 WebView 加载。
    private func prepareReader() {
        let file = downloadStore.fileURL(for: work)
        guard let html = try? String(contentsOf: file, encoding: .utf8), !html.isEmpty else {
            exportError = "本地文件读取失败"
            return
        }
        let text = TXTExporter.plainText(from: html)
        let page = Self.txtPageHTML(text: text)
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("\(work.id)-reader.html")
        do {
            try page.write(to: tmp, atomically: true, encoding: .utf8)
            readerURL = tmp
        } catch {
            exportError = "阅读页生成失败：\(error.localizedDescription)"
        }
    }

    private static func escapeText(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
            .replacingOccurrences(of: "\"", with: "&quot;")
    }

    /// 纯文本 → 单段落一个 <p> 的极简阅读页；不保留源站标签/嵌套样式。
    private static func txtPageHTML(text: String) -> String {
        let paras = text.components(separatedBy: "\n").map { line -> String in
            let t = line.trimmingCharacters(in: .whitespacesAndNewlines)
            return t.isEmpty ? "" : "<p>\(escapeText(t))</p>"
        }.filter { !$0.isEmpty }.joined(separator: "\n")
        return "<!doctype html><html><head><meta charset=\"utf-8\">"
            + "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no\">"
            + "</head><body>\(paras)</body></html>"
    }

    /// 把当前作品抽成纯文本，生成 `书名-作者.txt`，弹系统分享/保存面板。
    private func exportTXT() {
        let file = downloadStore.fileURL(for: work)
        guard let html = try? String(contentsOf: file, encoding: .utf8), !html.isEmpty else {
            exportError = "本地文件读取失败"
            return
        }
        exporting = true
        let text = TXTExporter.plainText(from: html)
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
        // 沿 presented 链找到最上层控制器，避免被全屏阅读页挡住。
        while let presented = top.presentedViewController {
            top = presented
        }
        let vc = UIActivityViewController(activityItems: [fileURL], applicationActivities: nil)
        vc.popoverPresentationController?.sourceView = top.view
        top.present(vc, animated: true)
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

    private func applyStyle() {
        guard let webView else { return }
        let css = Self.css(for: prefs)
        let literal = css
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
        let fs = prefs.fontSize
        // 用屏幕真实点宽做宽度上限；无 viewport 元数据时 innerWidth 可能是 980 布局宽，不能拿来用。
        let vwScreen = UIScreen.main.bounds.width
        let js = """
        (function(){
          var m = document.querySelector('meta[name="viewport"]');
          if (!m) { m = document.createElement('meta'); m.name = 'viewport'; document.head.appendChild(m); }
          m.setAttribute('content', 'width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no');
          var fs = '\(fs)px';
          var vw = \(vwScreen);
          document.body.style.setProperty('font-size', fs, 'important');
          document.body.style.setProperty('max-width', vw + 'px', 'important');
          document.body.style.setProperty('width', '100%', 'important');
          document.body.style.setProperty('white-space', 'normal', 'important');
          document.querySelectorAll('body *').forEach(function(e){
            e.style.setProperty('font-size', fs, 'important');
            e.style.setProperty('max-width', vw + 'px', 'important');
            e.style.setProperty('width', 'auto', 'important');
            e.style.setProperty('white-space', 'normal', 'important');
          });
          // 清理段落首尾空白（含全角空格），避免首行被额外顶出一块、看起来左右不对称。
          document.querySelectorAll('p,li,blockquote,h1,h2,h3,h4').forEach(function(e){
            e.childNodes.forEach(function(n){
              if(n.nodeType === 3){
                n.textContent = n.textContent.replace(/^[\\s\\u3000]+|[\\s\\u3000]+$/g, '');
              }
            });
          });
          // 隐藏源站遗留的侧边浮动挂件（fixed/absolute），避免压住右侧阅读区。
          document.querySelectorAll('body *').forEach(function(e){
            var pos = getComputedStyle(e).position;
            if(pos === 'fixed' || pos === 'absolute'){ e.style.display = 'none'; }
          });
          var s = document.getElementById('local-reader-style');
          if (!s) { s = document.createElement('style'); s.id = 'local-reader-style'; document.head.appendChild(s); }
          s.textContent = "\(literal)";
        })();
        """
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    private static func css(for prefs: ReaderPrefs) -> String {
        var bg = "#ffffff"
        var fg = "#222222"
        var accent = "#8c2b21"
        var extra = ""
        switch prefs.theme {
        case "dark":
            bg = "#121212"; fg = "#d5d5d5"; accent = "#e6a3a3"
        case "sepia":
            bg = "#f6ecd6"; fg = "#3b3020"; accent = "#8c2b21"
        // 配色借鉴 FicArchive 基础主题（PolyForm Noncommercial 1.0.0）
        case "sage":
            bg = "#fffdf8"; fg = "#302e2a"; accent = "#657b70"
        case "forest":
            bg = "#292e2a"; fg = "#e8e8df"; accent = "#a3c4af"
        case "receipt":
            bg = "#fbfaf5"; fg = "#1b1b1b"; accent = "#1b1b1b"
            extra = "h2{border-bottom:1px dashed #999!important;padding-bottom:4px!important;}"
                + "body{font-variant-numeric:tabular-nums!important;}"
        default:
            break
        }
        return "html,body{width:100%!important;max-width:100%!important;box-sizing:border-box!important;overflow-x:hidden!important;}"
            + "body{background:\(bg)!important;color:\(fg)!important;font-size:\(prefs.fontSize)px!important;line-height:\(prefs.lineHeight)!important;margin:0!important;padding:16px 14px 44px 14px!important;word-break:break-word!important;overflow-wrap:break-word!important;text-align:justify!important;text-justify:inter-ideograph!important;}"
            + "body *{max-width:100%!important;min-width:0!important;box-sizing:border-box!important;white-space:normal!important;overflow-wrap:break-word!important;word-break:break-word!important;padding-left:0!important;padding-right:0!important;margin-left:0!important;margin-right:0!important;text-indent:0!important;}"
            + "div,section,article,blockquote,ul,ol,td,th,label,span,.userstuff,#chapters{width:auto!important;}"
            + "img,table,pre{max-width:100%!important;}"
            + ".userstuff,#chapters{padding:0!important;margin:0!important;}"
            + "p{margin:0 0 1em 0!important;}"
            + "h1,h2,h3,h4{color:\(fg)!important;text-align:center!important;text-indent:0!important;}"
            + "a{color:\(accent)!important;}"
            + "img{max-width:100%!important;height:auto!important;}"
            + ".toc-heading{display:none!important;}"
            + extra
    }
}

/// 章节目录弹层。
private struct TocSheet: View {
    let chapters: [TocChapter]
    let onPick: (Int) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                if chapters.isEmpty {
                    Text("未识别到章节标题").foregroundColor(.secondary)
                } else {
                    ForEach(chapters) { c in
                        Button {
                            onPick(c.i)
                        } label: {
                            Text(c.t.isEmpty ? "第 \(c.i + 1) 章" : c.t)
                                .multilineTextAlignment(.leading)
                        }
                    }
                }
            }
            .navigationTitle(chapters.isEmpty ? "目录" : "目录 · \(chapters.count)")
            .toolbar {
                Button("完成") { dismiss() }
            }
        }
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

/// 目录章节项。
private struct TocChapter: Identifiable, Codable {
    let i: Int
    let t: String
    var id: Int { i }
}

/// 横向滑动翻页手势：左滑（右→左）下一屏，右滑（左→右）上一屏。
private final class PageSwipeHandler: NSObject {
    var onSwipe: ((Int) -> Void)?

    @objc func handle(_ gesture: UISwipeGestureRecognizer) {
        onSwipe?(gesture.direction == .left ? 1 : -1)
    }
}
