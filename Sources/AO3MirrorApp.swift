import SwiftUI

@main
struct AO3MirrorApp: App {
    @StateObject private var store = MirrorStore()

    var body: some Scene {
        WindowGroup {
            TabView {
                NavigationStack {
                    ProbeScreen(store: store)
                }
                .tabItem {
                    Label("探测", systemImage: "magnifyingglass")
                }
                .tag(0)

                NavigationStack {
                    MirrorManageView(store: store)
                }
                .tabItem {
                    Label("镜像", systemImage: "list.bullet")
                }
                .tag(1)
            }
        }
    }
}
