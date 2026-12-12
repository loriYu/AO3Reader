import SwiftUI

struct MirrorEditView: View {
    let mirror: Mirror?
    let onSave: (Mirror) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var baseUrl = ""
    @State private var searchTemplate = ""
    @State private var note = ""

    init(mirror: Mirror?, onSave: @escaping (Mirror) -> Void) {
        self.mirror = mirror
        self.onSave = onSave
        _name = State(initialValue: mirror?.name ?? "")
        _baseUrl = State(initialValue: mirror?.baseUrl ?? "")
        _searchTemplate = State(initialValue: mirror?.searchTemplate ?? "{base}/works/search?work_search[query]={q}")
        _note = State(initialValue: mirror?.note ?? "")
    }

    var body: some View {
        NavigationStack {
            Form {
                TextField("名称", text: $name)
                TextField("基础网址", text: $baseUrl)
                TextField("搜索模板（{base} {q}）", text: $searchTemplate)
                TextField("备注", text: $note)
            }
            .navigationTitle(mirror == nil ? "新增镜像" : "编辑镜像")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") { save() }
                }
            }
        }
    }

    private func save() {
        let base = baseUrl.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !base.isEmpty else { return }

        if let mirror {
            var updated = mirror
            updated.name = name.trimmingCharacters(in: .whitespaces)
            updated.baseUrl = base
            updated.searchTemplate = searchTemplate
            updated.note = note
            onSave(updated)
        } else {
            onSave(Mirror.make(
                name: name.trimmingCharacters(in: .whitespaces).isEmpty ? base : name,
                baseUrl: base,
                note: note
            ))
        }
        dismiss()
    }
}
