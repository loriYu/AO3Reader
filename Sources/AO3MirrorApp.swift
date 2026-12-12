import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()
    @State private var selected = 3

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
                persistedStack(0) { ProbeScreen(store: mirrorStore) }
                persistedStack(1) { MirrorManageView(store: mirrorStore) }
                persistedStack(2) { DownloadsScreen() }
                persistedStack(3) { FicArchiveScreen(active: selected == 3) }
            }
            .background(Color(red: 246/255, green: 243/255, blue: 237/255))
            .environmentObject(downloadStore)

            VStack {
                Spacer()
                capsuleBar
            }
        }
    }

    /// 四个页都常驻在层级里，切 tab 只显隐、不重建，书库 WebView 不会每次重新解析 HTML。
    private func persistedStack<Content: View>(_ index: Int, @ViewBuilder content: () -> Content) -> some View {
        NavigationStack { content() }
            .opacity(selected == index ? 1 : 0)
            .zIndex(selected == index ? 1 : 0)
            .disabled(selected != index)
    }

    /// 自绘胶囊悬浮底栏：背景全透明，只透出壁纸/页面底色，不带系统栏的白色填充；
    /// 用一圈浅色描边维持胶囊轮廓。
    private var capsuleBar: some View {
        HStack(spacing: 0) {
            barButton(index: 0, title: "探测", icon: "magnifyingglass")
            barButton(index: 1, title: "镜像", icon: "list.bullet")
            barButton(index: 2, title: "下载", icon: "bookmark")
            barButton(index: 3, title: "书库", icon: "books.vertical")
        }
        .padding(.vertical, 10)
        .background(Color.white.opacity(0.65), in: Capsule())
        .overlay(Capsule().stroke(Color.white.opacity(0.5), lineWidth: 1))
        .shadow(color: Color.black.opacity(0.1), radius: 8, y: 2)
        .padding(.horizontal, 28)
        .padding(.bottom, 24)
    }

    private func barButton(index: Int, title: String, icon: String) -> some View {
        Button {
            selected = index
        } label: {
            VStack(spacing: 4) {
                Image(systemName: icon)
                Text(title).font(.caption)
            }
            .foregroundColor(selected == index ? .blue : Color(red: 50/255, green: 50/255, blue: 50/255))
            .frame(maxWidth: .infinity)
        }
    }
}
