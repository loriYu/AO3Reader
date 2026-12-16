import SwiftUI

struct MirrorManageView: View {
    @ObservedObject var store: MirrorStore
    @Environment(\.colorScheme) private var colorScheme
    @State private var editing: Mirror?
    @State private var showAdd = false
    @State private var showAddSource = false
    @State private var sourceUrl = ""
    @State private var openMirror: Mirror?

    private var isDark: Bool { colorScheme == .dark }

    var body: some View {
        List {
            ForEach(store.mirrors) { mirror in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(mirror.name)
                            .fontWeight(.semibold)
                            .foregroundColor(MirrorTheme.title(isDark))
                        Spacer()
                        Toggle("", isOn: Binding(
                            get: { mirror.enabled },
                            set: { _ in store.toggle(mirror) }
                        ))
                        .labelsHidden()
                    }
                    Text(mirror.baseUrl)
                        .font(.caption)
                        .foregroundColor(MirrorTheme.muted(isDark))
                    if !mirror.note.isEmpty {
                        Text(mirror.note)
                            .font(.caption2)
                            .foregroundColor(MirrorTheme.muted(isDark))
                    }
                    Text("成功 \(mirror.successCount) · 失败 \(mirror.failCount) · 最近 \(mirror.latencyMs) ms")
                        .font(.caption2)
                        .foregroundColor(MirrorTheme.muted(isDark))
                    if URL(string: mirror.baseUrl) != nil {
                        Button("在 App 内打开") {
                            openMirror = mirror
                        }
                        .font(.caption)
                    }
                }
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
                .swipeActions {
                    Button("编辑") { editing = mirror }
                        .tint(MirrorTheme.accent(isDark))
                    Button("删除", role: .destructive) { store.delete(mirror) }
                }
            }

            Section("发布页源") {
                if store.sources.isEmpty {
                    Text("暂无发布页；汇总站地址填这里，探测页可从中抽取镜像。")
                        .font(.caption)
                        .foregroundColor(MirrorTheme.muted(isDark))
                }
                ForEach(store.sources) { source in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(source.url)
                            .font(.caption)
                            .foregroundColor(MirrorTheme.title(isDark))
                        if !source.note.isEmpty {
                            Text(source.note)
                                .font(.caption2)
                                .foregroundColor(MirrorTheme.muted(isDark))
                        }
                    }
                    .listRowBackground(Color.clear)
                    .swipeActions {
                        Button("删除", role: .destructive) { store.deleteSource(source) }
                    }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(MirrorTheme.bg(isDark))
        .navigationTitle("镜像管理")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            Button("新增镜像") { showAdd = true }
            Button("新增源") { showAddSource = true }
        }
        .sheet(isPresented: $showAdd) {
            MirrorEditView(mirror: nil) { store.add($0) }
        }
        .sheet(item: $editing) { mirror in
            MirrorEditView(mirror: mirror) { store.update($0) }
        }
        .sheet(isPresented: $showAddSource) {
            NavigationStack {
                Form {
                    TextField("发布页网址", text: $sourceUrl)
                        .keyboardType(.URL)
                        .autocapitalization(.none)
                }
                .navigationTitle("新增发布页源")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("取消") { showAddSource = false }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("保存") { addSource() }
                    }
                }
            }
        }
        .fullScreenCover(item: $openMirror) { mirror in
            if let target = URL(string: mirror.baseUrl) {
                ReaderScreen(url: target, title: mirror.name) {
                    openMirror = nil
                }
            }
        }
    }

    private func addSource() {
        var raw = sourceUrl.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return }
        if !raw.hasPrefix("http://") && !raw.hasPrefix("https://") {
            raw = "https://\(raw)"
        }
        guard let host = MirrorSourceFetcher.host(of: raw) else { return }
        if store.sources.contains(where: { MirrorSourceFetcher.host(of: $0.url) == host }) {
            showAddSource = false
            sourceUrl = ""
            return
        }
        store.addSource(MirrorSource.make(url: raw))
        showAddSource = false
        sourceUrl = ""
    }
}
