import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()
    @State private var selected = 2

    init() {
        // 启动时给导航栏一个跟随系统的默认外观，避免任何上一次遗留的固定配色泄漏到其它页。
        let appear = UINavigationBarAppearance()
        appear.configureWithDefaultBackground()
        let proxy = UINavigationBar.appearance()
        proxy.standardAppearance = appear
        proxy.scrollEdgeAppearance = appear
        proxy.compactAppearance = appear
        proxy.tintColor = nil
    }

    var body: some Scene {
        WindowGroup {
            ZStack {
                Group {
                    switch selected {
                    case 0: NavigationStack { ProbeScreen(store: mirrorStore) }
                    case 1: NavigationStack { MirrorManageView(store: mirrorStore) }
                    default: NavigationStack { FicArchiveScreen() }
                    }
                }
                .background(.clear)

                VStack {
                    Spacer()
                    capsuleBar
                }
            }
            .background(Color(red: 246/255, green: 243/255, blue: 237/255))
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

/// 接收从文件 App「分享 / 打开方式」送来的备份文件（文档选择器之外的兜底入口）。
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ app: UIApplication, open url: URL, options: [UIApplication.OpenURLOptionsKey: Any] = [:]) -> Bool {
        if url.isFileURL {
            PendingImport.shared.url = url
            NotificationCenter.default.post(name: .pendingBackupImport, object: nil)
            return true
        }
        return false
    }
}

    /// 自绘胶囊悬浮底栏：背景全透明，只透出壁纸/页面底色，不带系统栏的白色填充；
    /// 用一圈浅色描边维持胶囊轮廓。三按钮等宽、垂直居中对齐，胶囊贴合内容不收满整屏。
    private var capsuleBar: some View {
        HStack(spacing: 12) {
            barButton(index: 1, title: "镜像", icon: "list.bullet")
            barButton(index: 0, title: "探测", icon: "magnifyingglass")
            barButton(index: 2, title: "书库", icon: "books.vertical")
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 12)
        .background(Color.white.opacity(0.65), in: Capsule())
        .overlay(Capsule().stroke(Color.white.opacity(0.5), lineWidth: 1))
        .shadow(color: Color.black.opacity(0.1), radius: 8, y: 2)
        .padding(.bottom, 24)
    }

    private func barButton(index: Int, title: String, icon: String) -> some View {
        Button {
            selected = index
        } label: {
            VStack(spacing: 2) {
                Image(systemName: icon)
                    .font(.system(size: 20, weight: .regular))
                Text(title).font(.caption2)
            }
            .foregroundColor(selected == index ? .blue : Color(red: 50/255, green: 50/255, blue: 50/255))
            .frame(width: 56, height: 44)
        }
    }
}
