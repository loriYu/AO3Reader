import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()

    init() {
        // 底部标签栏透明，去掉悬浮栏下方的白色背景，透出页面底色。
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
                .tabItem {
                    Label("探测", systemImage: "magnifyingglass")
                }
                .tag(0)
                .toolbarBackground(.hidden, for: .tabBar)
                .background(.clear)

                NavigationStack {
                    MirrorManageView(store: mirrorStore)
                }
                .tabItem {
                    Label("镜像", systemImage: "list.bullet")
                }
                .tag(1)
                .toolbarBackground(.hidden, for: .tabBar)
                .background(.clear)

                NavigationStack {
                    DownloadsScreen()
                }
                .tabItem {
                    Label("下载", systemImage: "bookmark")
                }
                .tag(2)
                .toolbarBackground(.hidden, for: .tabBar)
                .background(.clear)

                NavigationStack {
                    FicArchiveScreen()
                }
                .tabItem {
                    Label("书库", systemImage: "books.vertical")
                }
                .tag(3)
                .toolbarBackground(.hidden, for: .tabBar)
                .background(.clear)
            }
            .environmentObject(downloadStore)
            .toolbarBackground(.hidden, for: .tabBar)
            .background(.clear)
        }
    }
}
