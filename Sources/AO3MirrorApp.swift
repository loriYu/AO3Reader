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
                    capsuleBar
                }
            }
            .background(Color(red: 246/255, green: 243/255, blue: 237/255))
            .environmentObject(downloadStore)
        }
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
        .padding(.vertical, 8)
        .background(.ultraThinMaterial, in: Capsule())
        .background(Color.white.opacity(0.35), in: Capsule())
        .overlay(Capsule().stroke(Color.secondary.opacity(0.2), lineWidth: 1))
        .shadow(color: Color.black.opacity(0.12), radius: 8, y: 2)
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
            .foregroundColor(selected == index ? .blue : .secondary)
            .frame(maxWidth: .infinity)
        }
    }
}
