import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()
    @State private var selected = 3

    init() {
        // 系统 TabView 的胶囊悬浮栏：背景做成透明/无填充，透出壁纸与页面底色，
        // 保留原生胶囊外形与高亮态。
        let appearance = UITabBarAppearance()
        appearance.configureWithTransparentBackground()
        appearance.backgroundColor = .clear
        appearance.backgroundEffect = nil
        appearance.backgroundImage = UIImage()
        appearance.shadowImage = UIImage()
        appearance.shadowColor = .clear
        UITabBar.appearance().standardAppearance = appearance
        UITabBar.appearance().scrollEdgeAppearance = appearance
        UITabBar.appearance().backgroundColor = .clear
    }

    var body: some Scene {
        WindowGroup {
            TabView {
                NavigationStack {
                    ProbeScreen(store: mirrorStore)
                }
                .tabItem { Label("探测", systemImage: "magnifyingglass") }
                .tag(0)

                NavigationStack {
                    MirrorManageView(store: mirrorStore)
                }
                .tabItem { Label("镜像", systemImage: "list.bullet") }
                .tag(1)

                NavigationStack {
                    DownloadsScreen()
                }
                .tabItem { Label("下载", systemImage: "bookmark") }
                .tag(2)

                NavigationStack {
                    FicArchiveScreen()
                }
                .tabItem { Label("书库", systemImage: "books.vertical") }
                .tag(3)
            }
            .environmentObject(downloadStore)
        }
    }
}
