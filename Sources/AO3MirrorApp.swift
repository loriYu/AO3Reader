import SwiftUI
import UIKit

@main
struct AO3MirrorApp: App {
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()
    @State private var selected = 3

    var body: some Scene {
        WindowGroup {
            ZStack {
                Group {
                    switch selected {
                    case 0: NavigationStack { ProbeScreen(store: mirrorStore) }
                    case 1: NavigationStack { MirrorManageView(store: mirrorStore) }
                    case 2: NavigationStack { DownloadsScreen() }
                    default: NavigationStack { FicArchiveScreen() }
                    }
                }
                .background(.clear)

                VStack {
                    Spacer()
                    customBar
                }
            }
            .environmentObject(downloadStore)
        }
    }

    /// 自定义底部栏：系统 TabView 在本机型上的悬浮胶囊背景无法彻底隐藏，
    /// 这里用纯 SwiftUI 按钮自绘，背景全透明，只透出页面/壁纸底色。
    private var customBar: some View {
        HStack {
            barButton(index: 0, title: "探测", icon: "magnifyingglass")
            barButton(index: 1, title: "镜像", icon: "list.bullet")
            barButton(index: 2, title: "下载", icon: "bookmark")
            barButton(index: 3, title: "书库", icon: "books.vertical")
        }
        .padding(.vertical, 10)
        .padding(.bottom, 6)
        .background(.clear)
    }

    private func barButton(index: Int, title: String, icon: String) -> some View {
        Button {
            selected = index
        } label: {
            VStack(spacing: 4) {
                Image(systemName: icon)
                Text(title).font(.caption)
            }
            .foregroundColor(selected == index ? .blue : .secondary)
            .frame(maxWidth: .infinity)
        }
    }
}
