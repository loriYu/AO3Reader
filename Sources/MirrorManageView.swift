import SwiftUI

struct MirrorManageView: View {
    @ObservedObject var store: MirrorStore
    @Environment(\.colorScheme) private var colorScheme
    @State private var editing: Mirror?
    @State private var showAdd = false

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
                }
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
                .swipeActions {
                    Button("编辑") { editing = mirror }
                        .tint(MirrorTheme.accent(isDark))
                    Button("删除", role: .destructive) { store.delete(mirror) }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(MirrorTheme.bg(isDark))
        .navigationTitle("镜像管理")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            Button("新增") { showAdd = true }
        }
        .sheet(isPresented: $showAdd) {
            MirrorEditView(mirror: nil) { store.add($0) }
        }
        .sheet(item: $editing) { mirror in
            MirrorEditView(mirror: mirror) { store.update($0) }
        }
    }
}
