import SwiftUI

@main
struct AO3MirrorApp: App {
    @StateObject private var mirrorStore = MirrorStore()
    @StateObject private var downloadStore = DownloadStore()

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

                NavigationStack {
                    MirrorManageView(store: mirrorStore)
                }
                .tabItem {
                    Label("镜像", systemImage: "list.bullet")
                }
                .tag(1)

                NavigationStack {
                    DownloadsScreen()
                }
                .tabItem {
                    Label("下载", systemImage: "bookmark")
                }
                .tag(2)

                NavigationStack {
                    FicArchiveScreen()
                }
                .tabItem {
                    Label("书库", systemImage: "books.vertical")
                }
                .tag(3)
            }
            .environmentObject(downloadStore)
        }
    }
}
