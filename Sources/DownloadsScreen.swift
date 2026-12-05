import SwiftUI

struct DownloadsScreen: View {
    @EnvironmentObject private var store: DownloadStore
    var onClose: (() -> Void)?
    @State private var selected: DownloadedWork?

    private static let dateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter
    }()

    var body: some View {
        List {
            ForEach(store.works) { work in
                Button {
                    selected = work
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(work.title)
                            .fontWeight(.semibold)
                        Text(work.author)
                            .font(.caption)
                            .foregroundColor(.secondary)
                        Text("\(Self.dateFormatter.string(from: work.downloadedAt)) · \(work.format.uppercased())")
                            .font(.caption2)
                            .foregroundColor(.secondary)
                    }
                }
                .swipeActions {
                    Button("删除", role: .destructive) {
                        store.delete(work)
                    }
                }
            }
        }
        .navigationTitle("下载书架")
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                if let onClose {
                    Button("完成") { onClose() }
                }
            }
        }
        .overlay {
            if store.works.isEmpty {
                Text("还没有下载作品\n在镜像作品页点下载按钮存入书架")
                    .foregroundColor(.secondary)
                    .multilineTextAlignment(.center)
            }
        }
        .fullScreenCover(item: $selected) { work in
            LocalReaderScreen(work: work)
        }
    }
}
