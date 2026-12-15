import SwiftUI
import UIKit
import CoreText

/// 阅读主题配色（与原 Web 阅读页主题保持一致）。
enum ReaderTheme {
    static func colors(_ name: String) -> (bg: UIColor, fg: UIColor) {
        switch name {
        case "dark":
            // 档案卡深色套：深绿底 + 浅米字。
            return (UIColor(red: 0.165, green: 0.231, blue: 0.204, alpha: 1),
                    UIColor(red: 0.906, green: 0.890, blue: 0.847, alpha: 1))
        case "sepia":
            return (UIColor(red: 0.965, green: 0.925, blue: 0.839, alpha: 1),
                    UIColor(red: 0.231, green: 0.188, blue: 0.125, alpha: 1))
        case "sage":
            return (UIColor(red: 1.0, green: 0.99, blue: 0.97, alpha: 1),
                    UIColor(red: 0.188, green: 0.18, blue: 0.165, alpha: 1))
        case "forest":
            return (UIColor(red: 0.16, green: 0.18, blue: 0.16, alpha: 1),
                    UIColor(red: 0.91, green: 0.91, blue: 0.875, alpha: 1))
        case "receipt":
            return (UIColor(red: 0.984, green: 0.98, blue: 0.961, alpha: 1),
                    UIColor(red: 0.106, green: 0.106, blue: 0.106, alpha: 1))
        default:
            // 档案卡浅色套：暖米底 + 深蓝灰字。
            return (UIColor(red: 0.980, green: 0.969, blue: 0.941, alpha: 1),
                    UIColor(red: 0.173, green: 0.243, blue: 0.314, alpha: 1))
        }
    }
}

/// 目录章节项：title 为标题，location 为其在整段属性文本中的字符起点。
/// custom 为 true 表示用户手动添加的目录项（可删除），false 为自动识别。
struct ReaderChapter: Identifiable, Equatable {
    let title: String
    let location: Int
    var custom: Bool
    var id: Int { location }

    init(title: String, location: Int, custom: Bool = false) {
        self.title = title
        self.location = location
        self.custom = custom
    }

    static func == (lhs: ReaderChapter, rhs: ReaderChapter) -> Bool {
        lhs.title == rhs.title && lhs.location == rhs.location && lhs.custom == rhs.custom
    }
}

/// 原生分页引擎：CoreText 按可视范围把整段属性文本切成一页一页的字符区间，并识别章节标题。
enum ReaderEngine {

    struct BuiltDoc {
        let attributed: NSAttributedString
        let chapters: [ReaderChapter]
    }

    /// 章节标题识别正则（参考常见 TXT 阅读器与 Legado 目录规则）。
    private static let headingRegexes: [NSRegularExpression] = {
        let patterns = [
            // 第X章/节/卷/集/部/篇（数字或中文数字）
            #"^\s*第\s{0,4}[\d〇零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟]+\s{0,4}(?:章|节|卷|集|部|篇)"#,
            // 固定章节名
            #"^\s*(?:序章|楔子|终章|后记|尾声|番外|前言|简介|文案|正文)"#,
            // Chapter / Section / Part / Episode / No. 序号
            #"^\s*(?:Chapter|Ch|Section|Part|Episode|No\.?)\s*\d+"#,
            // Day n 章节眉题（如 Day0 曲径通幽处）
            #"^\s*Day\s*\d+"#,
            // 纯中文数字 + 章
            #"^\s*[零一二三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟]{1,8}章"#
        ]
        return patterns.compactMap { try? NSRegularExpression(pattern: $0, options: .caseInsensitive) }
    }()

    /// 纯小节编号（如 02、08.1、00+01）：只是作者内部序号，不构成章节标题。
    private static let pureCodeRegex: NSRegularExpression = {
        try! NSRegularExpression(pattern: #"^\s*[\d+\-.，、:：]+$"#)
    }()

    /// 判断一行是否为章节标题（长度受限，避免误判正文长句）。
    static func isHeading(_ line: String) -> Bool {
        let t = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, t.count <= 60 else { return false }
        let range = NSRange(location: 0, length: t.utf16.count)
        // 裸数字/小数/带加号的小节号不进目录（如 02、08.1、00+01）。
        if pureCodeRegex.firstMatch(in: t, range: range) != nil { return false }
        return headingRegexes.contains { $0.firstMatch(in: t, range: range) != nil }
    }

    /// 标题归一化：剥掉章节前缀词、编号与标点，用于识别相邻重复的同一标题。
    private static func headingKey(_ t: String) -> String {
        var k = t.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        k = k.replacingOccurrences(of: #"chapter|ch|section|part|episode|no\.?|第[〇零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟\d]+[章节卷集部篇]"#, with: "", options: .regularExpression)
        k = k.replacingOccurrences(of: #"[\s\d+\-.，、:：《》()（）【】\[\]"'“”‘’]"#, with: "", options: .regularExpression)
        return k
    }

    /// 构建属性文本，同时记录每个章节标题在整段文本中的字符位置。
    static func build(text: String,
                      fontSize: CGFloat,
                      lineHeight: Double,
                      paragraphSpacing: CGFloat,
                      margin: CGFloat,
                      foreground: UIColor) -> BuiltDoc {
        let paragraphs = text.components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }

        let baseStyle = NSMutableParagraphStyle()
        baseStyle.lineHeightMultiple = CGFloat(lineHeight)
        baseStyle.lineSpacing = 0
        baseStyle.paragraphSpacing = paragraphSpacing
        baseStyle.alignment = .justified
        baseStyle.lineBreakMode = .byCharWrapping
        baseStyle.headIndent = margin
        baseStyle.tailIndent = -margin
        baseStyle.firstLineHeadIndent = margin + ceil(fontSize * 2)

        let headingStyle = NSMutableParagraphStyle()
        headingStyle.lineHeightMultiple = CGFloat(lineHeight)
        headingStyle.alignment = .center
        headingStyle.lineBreakMode = .byCharWrapping
        headingStyle.headIndent = margin
        headingStyle.tailIndent = -margin
        headingStyle.firstLineHeadIndent = 0
        headingStyle.paragraphSpacingBefore = ceil(fontSize * 0.8)
        headingStyle.paragraphSpacing = paragraphSpacing + ceil(fontSize * 0.6)

        let bodyFont = UIFont.systemFont(ofSize: fontSize)
        let headingFont = UIFont.boldSystemFont(ofSize: fontSize)

        let result = NSMutableAttributedString()
        var chapters: [ReaderChapter] = []
        var lastHeadingKey: String?

        for para in paragraphs {
            let location = result.length
            var heading = isHeading(para)
            // 相邻两行是同一标题的重复眉题（归一化后互相包含），第二行降为正文，不重复入目录。
            if heading {
                let key = Self.headingKey(para)
                if let last = lastHeadingKey, key.count >= 2,
                   (last.contains(key) || key.contains(last)) {
                    heading = false
                    lastHeadingKey = nil
                } else {
                    lastHeadingKey = key
                }
            } else {
                lastHeadingKey = nil
            }
            let attrs: [NSAttributedString.Key: Any] = [
                .font: heading ? headingFont : bodyFont,
                .paragraphStyle: heading ? headingStyle : baseStyle,
                .foregroundColor: foreground
            ]
            result.append(NSAttributedString(string: para, attributes: attrs))
            if heading {
                chapters.append(ReaderChapter(title: para, location: location))
            }
            if para != paragraphs.last {
                result.append(NSAttributedString(string: "\n", attributes: attrs))
            }
        }

        if result.length == 0 {
            result.append(NSAttributedString(string: " ", attributes: [
                .font: bodyFont, .paragraphStyle: baseStyle, .foregroundColor: foreground
            ]))
        }
        return BuiltDoc(attributed: result, chapters: chapters)
    }

    /// 按给定矩形把属性文本分页，返回每一页在整段文本中的 NSRange。
    /// breaks 为章节标题起始偏移；命中章节时强制另起一页，标题置顶。
    static func paginate(attributed: NSAttributedString,
                         rect: CGRect,
                         breaks: [Int]) -> [NSRange] {
        var ranges: [NSRange] = []
        let length = attributed.length
        guard length > 0, rect.width > 0, rect.height > 0 else {
            if length > 0 { ranges.append(NSMakeRange(0, length)) }
            return ranges
        }

        let framesetter = CTFramesetterCreateWithAttributedString(attributed as CFAttributedString)
        let path = CGPath(rect: rect, transform: nil)
        let sortedBreaks = breaks.sorted()
        var offset = 0

        while offset < length {
            let frame = CTFramesetterCreateFrame(framesetter, CFRangeMake(offset, 0), path, nil)
            let visible = CTFrameGetVisibleStringRange(frame)
            var len = visible.length
            if len <= 0 { len = length - offset }

            // 当前页范围内若包含章节标题起点，截断到标题之前，让标题落到下一页顶部。
            var cut: Int?
            for b in sortedBreaks where b > offset && b < offset + len {
                cut = b
                break
            }
            if let cut { len = cut - offset }

            ranges.append(NSMakeRange(offset, len))
            offset += len
            if len <= 0 { break }
        }
        return ranges
    }
}

/// 单页 CoreText 绘制视图：翻转上下文后直接画 CTFrame。
private final class CTPageView: UIView {
    var frameRef: CTFrame? {
        didSet { setNeedsDisplay() }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isOpaque = false
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func draw(_ rect: CGRect) {
        guard let ctx = UIGraphicsGetCurrentContext(), let frameRef else { return }
        ctx.textMatrix = .identity
        ctx.translateBy(x: 0, y: bounds.height)
        ctx.scaleBy(x: 1.0, y: -1.0)
        CTFrameDraw(frameRef, ctx)
    }
}

/// 单页控制器：持有一页属性文本，布局后生成 CTFrame。
private final class ReaderPageVC: UIViewController {
    var attributed: NSAttributedString?
    var pageIndex: Int = 0
    var contentInset: UIEdgeInsets = .zero
    var background: UIColor = .white
    /// 本页在整段属性文本中的全局字符区间。
    var globalRange = NSRange(location: 0, length: 0)
    /// 长按命中段落后回调：标题、全局字符起点。
    var onPickBookmark: ((String, Int) -> Void)?

    private let pageView = CTPageView()
    private let roseTL = UIImageView()
    private let roseBR = UIImageView()

    private static func roseImage(_ name: String) -> UIImage? {
        // xcodegen 把 Resources 子目录平铺到 bundle 根，先根目录再子目录兜底。
        for dir in [nil, "FicArchive/rose"] {
            if let p = Bundle.main.path(forResource: name, ofType: "png", inDirectory: dir) {
                return UIImage(contentsOfFile: p)
            }
        }
        return nil
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = background
        pageView.backgroundColor = .clear
        pageView.isOpaque = false

        roseTL.contentMode = .scaleAspectFit
        roseBR.contentMode = .scaleAspectFit
        roseTL.isUserInteractionEnabled = false
        roseBR.isUserInteractionEnabled = false
        roseTL.image = Self.roseImage("rose-tl")
        roseBR.image = Self.roseImage("rose-br")
        view.addSubview(roseTL)
        view.addSubview(roseBR)
        view.addSubview(pageView)

        let longPress = UILongPressGestureRecognizer(target: self, action: #selector(handleLongPress(_:)))
        longPress.minimumPressDuration = 0.5
        pageView.addGestureRecognizer(longPress)
    }

    @objc private func handleLongPress(_ gesture: UILongPressGestureRecognizer) {
        guard gesture.state == .began else { return }
        let point = gesture.location(in: pageView)
        guard let (title, location) = paragraph(at: point) else { return }
        onPickBookmark?(title, location)
    }

    /// 命中长按点所在段落，返回（段落标题, 全局字符起点）；未命中返回 nil。
    private func paragraph(at point: CGPoint) -> (String, Int)? {
        guard let attributed, let frame = pageView.frameRef, !pageView.bounds.isEmpty else { return nil }
        let ns = attributed.string as NSString
        guard ns.length > 0 else { return nil }

        let cfLines = CTFrameGetLines(frame)
        let count = CFArrayGetCount(cfLines)
        var lineIndex = 0
        if count > 0 {
            var origins = [CGPoint](repeating: .zero, count: count)
            CTFrameGetLineOrigins(frame, CFRangeMake(0, count), &origins)
            let ctY = pageView.bounds.height - point.y
            for i in 0..<count {
                guard let raw = CFArrayGetValueAtIndex(cfLines, i) else { continue }
                let line = unsafeBitCast(raw, to: CTLine.self)
                var asc: CGFloat = 0, desc: CGFloat = 0, lead: CGFloat = 0
                CTLineGetTypographicBounds(line, &asc, &desc, &lead)
                let o = origins[i]
                if ctY <= o.y + asc && ctY >= o.y - desc { lineIndex = i; break }
            }
            guard let raw = CFArrayGetValueAtIndex(cfLines, lineIndex) else { return nil }
            let line = unsafeBitCast(raw, to: CTLine.self)
            lineIndex = CTLineGetStringRange(line).location
        }
        let idx = min(lineIndex, ns.length - 1)

        var start = 0
        let before = ns.range(of: "\n", options: .backwards, range: NSRange(location: 0, length: idx))
        if before.location != NSNotFound { start = before.location + 1 }
        var end = ns.length
        let after = ns.range(of: "\n", range: NSRange(location: idx, length: ns.length - idx))
        if after.location != NSNotFound { end = after.location }
        guard start < end else { return nil }

        let para = ns.substring(with: NSRange(location: start, length: end - start))
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !para.isEmpty else { return nil }
        let title = String(para.prefix(30))
        return (title, globalRange.location + start)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        pageView.frame = view.bounds.inset(by: contentInset)
        let w: CGFloat = 72
        if let im = roseTL.image {
            let h = w * im.size.height / max(1, im.size.width)
            roseTL.frame = CGRect(x: 0, y: 0, width: w, height: h)
        }
        if let im = roseBR.image {
            let h = w * im.size.height / max(1, im.size.width)
            roseBR.frame = CGRect(x: view.bounds.width - w, y: view.bounds.height - h, width: w, height: h)
        }
        rebuildFrame()
    }

    private func rebuildFrame() {
        guard let attributed, !pageView.bounds.isEmpty else { return }
        let framesetter = CTFramesetterCreateWithAttributedString(attributed as CFAttributedString)
        let path = CGPath(rect: pageView.bounds, transform: nil)
        pageView.frameRef = CTFramesetterCreateFrame(framesetter, CFRangeMake(0, 0), path, nil)
    }
}

/// 翻页控制器：UIPageViewController 左右横滑翻页 + 左右点按分区，中间点按呼出底栏。
final class PagedReaderVC: UIPageViewController, UIPageViewControllerDataSource, UIPageViewControllerDelegate {

    private var pages: [NSAttributedString] = []
    private var ranges: [NSRange] = []
    private var autoChapters: [ReaderChapter] = []
    private var chapters: [ReaderChapter] = []
    private var bookmarks: [ReaderBookmark] = []
    /// 被用户排除的自动识别章节位置。
    private var excluded: Set<Int> = []
    private var currentIndex = 0

    /// 当前文本与排版参数（由外部写入，变化时重新分页）。
    private var plainText = ""
    private var fontSize: Int = 18
    private var lineHeight: Double = 1.75
    private var paragraphSpacing: CGFloat = 10
    private var margin: CGFloat = 16
    private var foreground: UIColor = .darkText
    private var background: UIColor = .white
    private var startRatio: Double = 0
    private var didFirstLayout = false
    private var lastRect: CGRect = .zero

    var onPageChange: ((Int, Int) -> Void)?
    var onTogglePanel: (() -> Void)?
    var onChapters: (([ReaderChapter]) -> Void)?
    /// 长按新增手动目录项后通知上层持久化落盘。
    var onPersistAdd: ((String, Int) -> Void)?
    /// 删除自动识别章节后通知上层持久化排除。
    var onPersistExclude: ((Int) -> Void)?

    override init(transitionStyle: UIPageViewController.TransitionStyle,
                  navigationOrientation: UIPageViewController.NavigationOrientation,
                  options: [UIPageViewController.OptionsKey: Any]? = nil) {
        super.init(transitionStyle: .scroll, navigationOrientation: .horizontal, options: nil)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        dataSource = self
        delegate = self
        edgesForExtendedLayout = .all
        extendedLayoutIncludesOpaqueBars = true
        view.backgroundColor = background
        paintBackground(view, color: background)

        let tap = UITapGestureRecognizer(target: self, action: #selector(handleTap(_:)))
        tap.cancelsTouchesInView = false
        view.addGestureRecognizer(tap)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        let rect = contentRect()
        if !didFirstLayout {
            didFirstLayout = true
            lastRect = rect
            rebuild(preserveRatio: false)
        } else if rect != lastRect {
            lastRect = rect
            rebuild(preserveRatio: true)
        }
    }

    /// 外部更新文本 / 排版；首次按 startRatio 定位，之后保持当前比例。
    func update(text: String, fontSize: Int, lineHeight: Double,
                paragraphSpacing: CGFloat, margin: CGFloat,
                foreground: UIColor, background: UIColor, startRatio: Double) {
        let changed = plainText != text || fontSize != self.fontSize
            || abs(lineHeight - self.lineHeight) > 0.001
            || abs(paragraphSpacing - self.paragraphSpacing) > 0.001
            || abs(margin - self.margin) > 0.001
            || !foreground.isEqual(self.foreground)
            || !background.isEqual(self.background)
        self.plainText = text
        self.fontSize = fontSize
        self.lineHeight = lineHeight
        self.paragraphSpacing = paragraphSpacing
        self.margin = margin
        self.foreground = foreground
        self.background = background
        self.startRatio = startRatio
        view.backgroundColor = background
        // 铺底到所有子视图（含内部滚动视图），杜绝底部/侧边透出系统白/黑。
        paintBackground(view, color: background)

        guard didFirstLayout else { return }
        // 文本 / 排版 / 配色都没变时，不重新分页，避免底栏开关等重绘造成闪页。
        guard changed else { return }
        rebuild(preserveRatio: true)
    }

    // MARK: - 目录（自动章节 + 手动书签）

    /// 跨页续段：去掉本页第一段的首行缩进，保留其余段落样式。
    private static func stripFirstLineIndent(_ attr: NSAttributedString) -> NSMutableAttributedString {
        let m = NSMutableAttributedString(attributedString: attr)
        var end = m.length
        let ns = m.string as NSString
        let nl = ns.range(of: "\n")
        if nl.location != NSNotFound { end = nl.location }
        guard end > 0 else { return m }
        let style = m.attribute(.paragraphStyle, at: 0, effectiveRange: nil) as? NSParagraphStyle
        let newStyle = (style?.mutableCopy() as? NSMutableParagraphStyle) ?? NSMutableParagraphStyle()
        // 续段首行不缩进两字，但要与段落其余非首行对齐到 headIndent，不能顶到画布最左。
        newStyle.firstLineHeadIndent = newStyle.headIndent
        m.addAttribute(.paragraphStyle, value: newStyle, range: NSRange(location: 0, length: end))
        return m
    }

    /// 合并自动章节（剔除被排除项）与书签；按位置排序。
    private func merged() -> [ReaderChapter] {
        var items = autoChapters.filter { !excluded.contains($0.location) }
        var seen = Set(items.map { $0.location })
        for b in bookmarks {
            guard !seen.contains(b.location) else { continue }
            seen.insert(b.location)
            items.append(ReaderChapter(title: b.title, location: b.location, custom: true))
        }
        return items.sorted { $0.location < $1.location }
    }

    /// 合并目录；结果无变化则不回灌，避免状态反复写回造成主线程繁忙。
    private func recomputeChapters() {
        let next = merged()
        if next == chapters { return }
        chapters = next
        onChapters?(chapters)
    }

    /// 外部同步持久化书签（打开/删除后刷新目录），不重分页。
    func setBookmarks(_ items: [ReaderBookmark]) {
        guard items != bookmarks else { return }
        bookmarks = items
        recomputeChapters()
    }

    /// 外部同步被排除的自动章节位置。
    func setExcluded(_ items: Set<Int>) {
        guard items != excluded else { return }
        excluded = items
        recomputeChapters()
    }

    /// 长按命中后内部加入并回灌目录，同时通知上层落盘。
    func addBookmark(title: String, location: Int) {
        if chapters.contains(where: { $0.location == location }) { return }
        bookmarks.removeAll { $0.location == location }
        bookmarks.append(ReaderBookmark(title: title, location: location))
        bookmarks.sort { $0.location < $1.location }
        recomputeChapters()
        onPersistAdd?(title, location)
    }

    func removeBookmark(location: Int) {
        guard bookmarks.contains(where: { $0.location == location }) else { return }
        bookmarks.removeAll { $0.location == location }
        recomputeChapters()
    }

    /// 删除一个自动识别章节：加入排除集合并回灌，通知上层持久化。
    func excludeChapter(location: Int) {
        guard !excluded.contains(location) else { return }
        excluded.insert(location)
        recomputeChapters()
        onPersistExclude?(location)
    }

    // MARK: - 分页与导航

    private var contentInset: UIEdgeInsets {
        UIEdgeInsets(top: 16, left: margin,
                     bottom: 12 + view.safeAreaInsets.bottom, right: margin)
    }

    private func contentRect() -> CGRect {
        view.bounds.inset(by: contentInset)
    }

    /// 递归把背景铺到所有层级，盖住 UIPageViewController 内部滚动视图的默认底色。
    /// 文本页保持透明，让底层四角花枝透出。
    private func paintBackground(_ v: UIView, color: UIColor) {
        if v is CTPageView { return }
        v.backgroundColor = color
        v.subviews.forEach { paintBackground($0, color: color) }
    }

    private func currentRatio() -> Double {
        guard pages.count > 1 else { return 0 }
        return Double(currentIndex) / Double(pages.count - 1)
    }

    private func rebuild(preserveRatio: Bool) {
        let rect = contentRect()
        guard rect.width > 0, rect.height > 0 else { return }

        let doc = ReaderEngine.build(
            text: plainText,
            fontSize: CGFloat(fontSize),
            lineHeight: lineHeight,
            paragraphSpacing: paragraphSpacing,
            margin: margin,
            foreground: foreground
        )
        let breakOffsets = doc.chapters.map { $0.location }
        let ranges = ReaderEngine.paginate(attributed: doc.attributed, rect: rect, breaks: breakOffsets)
        let wholeText = doc.attributed.string as NSString
        pages = ranges.map { range in
            let sub = doc.attributed.attributedSubstring(from: range)
            // 跨页续段：本页起点位于上一段落中间（前一字符不是换行），首行不再缩进。
            let prevCode = range.location > 0 ? wholeText.character(at: range.location - 1) : 10
            let isContinuation = range.location > 0 && prevCode != 10
            return isContinuation ? Self.stripFirstLineIndent(sub) : sub
        }
        self.ranges = ranges
        self.autoChapters = doc.chapters
        recomputeChapters()

        let ratio = preserveRatio ? currentRatio() : startRatio
        let count = pages.count
        let index: Int
        if count <= 1 {
            index = 0
        } else {
            index = min(count - 1, max(0, Int(round(ratio * Double(count - 1)))))
        }
        currentIndex = index
        setViewControllers([makeVC(index)], direction: .forward, animated: false, completion: nil)
        onPageChange?(currentIndex, count)
    }

    private func makeVC(_ index: Int) -> ReaderPageVC {
        let vc = ReaderPageVC()
        vc.attributed = pages[index]
        vc.pageIndex = index
        vc.contentInset = contentInset
        vc.background = background
        vc.globalRange = ranges[index]
        vc.onPickBookmark = { [weak self] title, location in
            self?.addBookmark(title: title, location: location)
        }
        vc.view.backgroundColor = background
        return vc
    }

    private func goNext() {
        guard currentIndex < pages.count - 1 else { return }
        currentIndex += 1
        setViewControllers([makeVC(currentIndex)], direction: .forward, animated: false)
        onPageChange?(currentIndex, pages.count)
    }

    private func goPrev() {
        guard currentIndex > 0 else { return }
        currentIndex -= 1
        setViewControllers([makeVC(currentIndex)], direction: .reverse, animated: false)
        onPageChange?(currentIndex, pages.count)
    }

    /// 跳到包含指定字符位置的页（目录跳转用），无动画。
    func jumpToLocation(_ location: Int) {
        guard !ranges.isEmpty else { return }
        var target = 0
        for (i, r) in ranges.enumerated() {
            if location < r.location + r.length { target = i; break }
            target = i
        }
        goToPage(target)
    }

    /// 进度条跳转：直接定位到指定页。
    func goToPage(_ index: Int) {
        guard !pages.isEmpty else { return }
        let target = min(pages.count - 1, max(0, index))
        guard target != currentIndex else { return }
        let direction: UIPageViewController.NavigationDirection = target > currentIndex ? .forward : .reverse
        currentIndex = target
        setViewControllers([makeVC(target)], direction: direction, animated: false)
        onPageChange?(currentIndex, pages.count)
    }

    @objc private func handleTap(_ gesture: UITapGestureRecognizer) {
        let point = gesture.location(in: view)
        let x = point.x / max(1, view.bounds.width)
        if x < 0.33 {
            goPrev()
        } else if x > 0.67 {
            goNext()
        } else {
            onTogglePanel?()
        }
    }

    // MARK: - UIPageViewControllerDataSource

    func pageViewController(_ pageViewController: UIPageViewController,
                            viewControllerBefore viewController: UIViewController) -> UIViewController? {
        guard let vc = viewController as? ReaderPageVC, vc.pageIndex > 0 else { return nil }
        return makeVC(vc.pageIndex - 1)
    }

    func pageViewController(_ pageViewController: UIPageViewController,
                            viewControllerAfter viewController: UIViewController) -> UIViewController? {
        guard let vc = viewController as? ReaderPageVC, vc.pageIndex < pages.count - 1 else { return nil }
        return makeVC(vc.pageIndex + 1)
    }

    func pageViewController(_ pageViewController: UIPageViewController,
                            didFinishAnimating finished: Bool,
                            previousViewControllers: [UIViewController],
                            transitionCompleted completed: Bool) {
        guard completed,
              let current = viewControllers?.first as? ReaderPageVC else { return }
        currentIndex = current.pageIndex
        onPageChange?(currentIndex, pages.count)
    }
}

/// SwiftUI 包装。
struct NativeReader: UIViewControllerRepresentable {
    let text: String
    let fontSize: Int
    let lineHeight: Double
    let paragraphSpacing: CGFloat
    let margin: CGFloat
    let foreground: UIColor
    let background: UIColor
    let startRatio: Double
    var bookmarks: [ReaderBookmark] = []
    var excluded: Set<Int> = []
    var onPageChange: ((Int, Int) -> Void)?
    var onTogglePanel: (() -> Void)?
    var onChapters: (([ReaderChapter]) -> Void)?
    var onPersistAdd: ((String, Int) -> Void)?
    var onPersistExclude: ((Int) -> Void)?
    var onReady: ((PagedReaderVC) -> Void)?

    func makeUIViewController(context: Context) -> PagedReaderVC {
        let vc = PagedReaderVC(transitionStyle: .scroll, navigationOrientation: .horizontal)
        vc.onPageChange = onPageChange
        vc.onTogglePanel = onTogglePanel
        vc.onChapters = onChapters
        vc.onPersistAdd = onPersistAdd
        vc.onPersistExclude = onPersistExclude
        vc.setBookmarks(bookmarks)
        vc.setExcluded(excluded)
        onReady?(vc)
        return vc
    }

    func updateUIViewController(_ uiViewController: PagedReaderVC, context: Context) {
        uiViewController.onPageChange = onPageChange
        uiViewController.onTogglePanel = onTogglePanel
        uiViewController.onChapters = onChapters
        uiViewController.onPersistAdd = onPersistAdd
        uiViewController.onPersistExclude = onPersistExclude
        uiViewController.setBookmarks(bookmarks)
        uiViewController.setExcluded(excluded)
        uiViewController.update(text: text, fontSize: fontSize, lineHeight: lineHeight,
                                paragraphSpacing: paragraphSpacing, margin: margin,
                                foreground: foreground, background: background, startRatio: startRatio)
    }
}
