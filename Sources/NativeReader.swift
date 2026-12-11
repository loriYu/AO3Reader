import SwiftUI
import UIKit
import CoreText

/// 阅读主题配色（与原 Web 阅读页主题保持一致）。
enum ReaderTheme {
    static func colors(_ name: String) -> (bg: UIColor, fg: UIColor) {
        switch name {
        case "dark":
            return (UIColor(red: 0.07, green: 0.07, blue: 0.07, alpha: 1),
                    UIColor(red: 0.835, green: 0.835, blue: 0.835, alpha: 1))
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
            return (UIColor.white, UIColor(red: 0.133, green: 0.133, blue: 0.133, alpha: 1))
        }
    }
}

/// 原生分页引擎：CoreText 按可视范围把整段属性文本切成一页一页的字符区间。
enum ReaderEngine {

    /// 由纯文本构建属性文本；段落间保留空行，段间距由段落样式控制。
    static func makeAttributed(text: String,
                               fontSize: CGFloat,
                               lineHeight: Double,
                               foreground: UIColor) -> NSAttributedString {
        let paragraphs = text.components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }

        let paragraphStyle = NSMutableParagraphStyle()
        paragraphStyle.lineHeightMultiple = CGFloat(lineHeight)
        paragraphStyle.lineSpacing = 0
        paragraphStyle.paragraphSpacing = ceil(fontSize * 0.5)
        paragraphStyle.alignment = .justified
        paragraphStyle.lineBreakMode = .byCharWrapping
        // 中文小说惯例：首行缩进 2 个字。
        paragraphStyle.firstLineHeadIndent = ceil(fontSize * 2)

        let font = UIFont.systemFont(ofSize: fontSize)
        let base: [NSAttributedString.Key: Any] = [
            .font: font,
            .paragraphStyle: paragraphStyle,
            .foregroundColor: foreground
        ]

        let result = NSMutableAttributedString()
        for (i, para) in paragraphs.enumerated() {
            let run = NSAttributedString(string: para, attributes: base)
            result.append(run)
            if i < paragraphs.count - 1 {
                result.append(NSAttributedString(string: "\n", attributes: base))
            }
        }
        if result.length == 0 {
            result.append(NSAttributedString(string: " ", attributes: base))
        }
        return result
    }

    /// 按给定矩形把属性文本分页，返回每一页在整段文本中的 NSRange。
    static func paginate(attributed: NSAttributedString, rect: CGRect) -> [NSRange] {
        var ranges: [NSRange] = []
        let length = attributed.length
        guard length > 0, rect.width > 0, rect.height > 0 else {
            if length > 0 { ranges.append(NSMakeRange(0, length)) }
            return ranges
        }

        let framesetter = CTFramesetterCreateWithAttributedString(attributed as CFAttributedString)
        let path = CGPath(rect: rect, transform: nil)
        var offset = 0

        while offset < length {
            let frame = CTFramesetterCreateFrame(framesetter, CFRangeMake(offset, 0), path, nil)
            let visible = CTFrameGetVisibleStringRange(frame)
            var len = visible.length
            if len <= 0 { len = length - offset }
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

    private let pageView = CTPageView()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .clear
        view.addSubview(pageView)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        pageView.frame = view.bounds.inset(by: contentInset)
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
    private var currentIndex = 0

    /// 当前文本与排版参数（由外部写入，变化时重新分页）。
    private var plainText = ""
    private var fontSize: Int = 18
    private var lineHeight: Double = 1.75
    private var foreground: UIColor = .darkText
    private var background: UIColor = .white
    private var startRatio: Double = 0
    private var didFirstLayout = false
    private var lastRect: CGRect = .zero

    var onPageChange: ((Int, Int) -> Void)?
    var onTogglePanel: (() -> Void)?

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
        view.backgroundColor = .clear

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
                foreground: UIColor, background: UIColor, startRatio: Double) {
        let changed = plainText != text || fontSize != self.fontSize
            || abs(lineHeight - self.lineHeight) > 0.001
            || !foreground.isEqual(self.foreground)
            || !background.isEqual(self.background)
        self.plainText = text
        self.fontSize = fontSize
        self.lineHeight = lineHeight
        self.foreground = foreground
        self.background = background
        self.startRatio = startRatio
        view.backgroundColor = background

        guard didFirstLayout else { return }
        // 文本 / 排版 / 配色都没变时，不重新分页，避免底栏开关等重绘造成闪页。
        guard changed else { return }
        rebuild(preserveRatio: true)
    }

    // MARK: - 分页与导航

    private var contentInset: UIEdgeInsets {
        UIEdgeInsets(top: 16, left: 14,
                     bottom: 12 + view.safeAreaInsets.bottom, right: 14)
    }

    private func contentRect() -> CGRect {
        view.bounds.inset(by: contentInset)
    }

    private func currentRatio() -> Double {
        guard pages.count > 1 else { return 0 }
        return Double(currentIndex) / Double(pages.count - 1)
    }

    private func rebuild(preserveRatio: Bool) {
        let rect = contentRect()
        guard rect.width > 0, rect.height > 0 else { return }

        let attributed = ReaderEngine.makeAttributed(
            text: plainText,
            fontSize: CGFloat(fontSize),
            lineHeight: lineHeight,
            foreground: foreground
        )
        let ranges = ReaderEngine.paginate(attributed: attributed, rect: rect)
        pages = ranges.map { attributed.attributedSubstring(from: $0) }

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
        return vc
    }

    private func goNext() {
        guard currentIndex < pages.count - 1 else { return }
        currentIndex += 1
        setViewControllers([makeVC(currentIndex)], direction: .forward, animated: true)
        onPageChange?(currentIndex, pages.count)
    }

    private func goPrev() {
        guard currentIndex > 0 else { return }
        currentIndex -= 1
        setViewControllers([makeVC(currentIndex)], direction: .reverse, animated: true)
        onPageChange?(currentIndex, pages.count)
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
    let foreground: UIColor
    let background: UIColor
    let startRatio: Double
    var onPageChange: ((Int, Int) -> Void)?
    var onTogglePanel: (() -> Void)?
    var onReady: ((PagedReaderVC) -> Void)?

    func makeUIViewController(context: Context) -> PagedReaderVC {
        let vc = PagedReaderVC(transitionStyle: .scroll, navigationOrientation: .horizontal)
        vc.onPageChange = onPageChange
        vc.onTogglePanel = onTogglePanel
        onReady?(vc)
        return vc
    }

    func updateUIViewController(_ uiViewController: PagedReaderVC, context: Context) {
        uiViewController.onPageChange = onPageChange
        uiViewController.onTogglePanel = onTogglePanel
        uiViewController.update(text: text, fontSize: fontSize, lineHeight: lineHeight,
                                foreground: foreground, background: background, startRatio: startRatio)
    }
}
