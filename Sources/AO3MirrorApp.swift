import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()

    init() {
        // 启动时给导航栏一个跟随系统的默认外观，避免任何上一次遗留的固定配色泄漏到其它页。
        let appear = UINavigationBarAppearance()
        appear.configureWithDefaultBackground()
        let proxy = UINavigationBar.appearance()
        proxy.standardAppearance = appear
        proxy.scrollEdgeAppearance = appear
        proxy.compactAppearance = appear
        // 兜底用花枝轮廓蓝，避免原生栏切入瞬间先用系统亮蓝；各屏进入后会按昼夜覆写。
        proxy.tintColor = UIColor(red: 140/255, green: 166/255, blue: 202/255, alpha: 1)
    }

    var body: some Scene {
        WindowGroup {
            AppRoot()
                .environmentObject(downloadStore)
                .environmentObject(mirrorStore)
                .onOpenURL { url in
                    if url.isFileURL {
                        PendingImport.shared.url = url
                        NotificationCenter.default.post(name: .pendingBackupImport, object: nil)
                    }
                }
        }
    }
}

/// 根视图：读取系统昼夜，统一全局背景与悬浮胶囊配色，镜像/探测原生页与书库保持同一套深浅翻转。
private struct AppRoot: View {
    @Environment(\.colorScheme) private var colorScheme
    @EnvironmentObject var mirrorStore: MirrorStore
    @State private var selected = 2

    // 与书库 WebView/原生顶栏同一套深浅底色。
    private let lightBg = Color(red: 246/255, green: 243/255, blue: 237/255)
    private let darkBg = Color(red: 32/255, green: 36/255, blue: 33/255)
    private let lightFg = UIColor(red: 48/255, green: 46/255, blue: 42/255, alpha: 1)
    private let darkFg = UIColor(red: 232/255, green: 232/255, blue: 223/255, alpha: 1)

    private var isDark: Bool { colorScheme == .dark }
    private var appBg: Color { isDark ? darkBg : lightBg }

    var body: some View {
        ZStack {
            // 探测 / 镜像：仍按选中卸载，避免多页常驻竞争导航栏。
            if selected != 2 {
                NavigationStack {
                    Group {
                        switch selected {
                        case 0: ProbeScreen(store: mirrorStore)
                        case 1: MirrorManageView(store: mirrorStore)
                        default: EmptyView()
                        }
                    }
                }
            }

            // 书库常驻层级：切页只隐藏不卸载，WebView 全程留在层级里、不摘离，
            // 避免摘离再挂回导致 WebKit 首帧合成延迟露出底色（空白帧）。
            NavigationStack {
                FicArchiveScreen(isActive: selected == 2)
            }
            .opacity(selected == 2 ? 1 : 0)
            .zIndex(selected == 2 ? 1 : 0)
            .allowsHitTesting(selected == 2)
            .disabled(selected != 2)

            VStack {
                Spacer()
                capsuleBar
            }
            .zIndex(2)
        }
        .background(appBg)
        // 全局收口：所有默认 Button / toolbar / Menu / Link 走花枝色，不再闪系统亮蓝。
        .tint(accentColor)
    }

    /// 自绘胶囊悬浮底栏：背景全透明，只透出壁纸/页面底色；深浅两套底、描边与字色随系统翻转。
    private var capsuleBar: some View {
        HStack(spacing: 12) {
            barButton(index: 1, title: "镜像", icon: "list.bullet")
            barButton(index: 0, title: "探测", icon: "magnifyingglass")
            barButton(index: 2, title: "书库", icon: "books.vertical")
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 12)
        .background(isDark ? Color.white.opacity(0.10) : Color.white.opacity(0.65), in: Capsule())
        .overlay(Capsule().stroke(isDark ? Color.white.opacity(0.18) : Color.white.opacity(0.5), lineWidth: 1))
        .shadow(color: Color.black.opacity(0.1), radius: 8, y: 2)
        .padding(.bottom, 24)
    }

    private func barButton(index: Int, title: String, icon: String) -> some View {
        Button {
            selected = index
        } label: {
            VStack(spacing: 2) {
                Image(systemName: icon)
                    .font(.system(size: 20, weight: selected == index ? .semibold : .regular))
                Text(title).font(.caption2)
            }
            .foregroundColor(selected == index ? accentColor : inactiveColor)
            .frame(width: 56, height: 44)
        }
    }

    private var inactiveColor: Color {
        Color(isDark ? darkFg : lightFg)
    }

    /// 选中态点缀色，取花枝线描同色：浅色花枝轮廓蓝，深色皮肤青绿。
    private var accentColor: Color {
        MirrorTheme.accent(isDark)
    }
}

/// 接收从文件 App「分享 / 打开方式」送来的备份文件（文档选择器之外的兜底入口）。
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        if url.isFileURL {
            PendingImport.shared.url = url
            NotificationCenter.default.post(name: .pendingBackupImport, object: nil)
        }
        return true
    }
}
