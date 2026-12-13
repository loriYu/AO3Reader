import SwiftUI

/// WebDAV 同步设置与上传进度页。只做上传：TXT 正文 + 元数据 JSON 推到约定目录。
struct WebDAVSyncScreen: View {
    @ObservedObject var syncStore: SyncStore
    let works: [DownloadedWork]

    @State private var draftURL = ""
    @State private var draftUser = ""
    @State private var draftPass = ""
    @State private var saved = false

    private var pending: Int { syncStore.pendingCount(in: works) }
    private var synced: Int { syncStore.syncedCount(in: works) }
    private var failed: Int { syncStore.failedCount() }
    private var recordsEmpty: Bool { syncStore.records.isEmpty }

    var body: some View {
        NavigationStack {
            List {
                Section("WebDAV 连接") {
                    TextField("服务器地址（https://…）", text: $draftURL)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                    TextField("用户名", text: $draftUser)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                    SecureField("密码 / 应用令牌", text: $draftPass)
                    Button(saved ? "已保存" : "保存连接配置") {
                        syncStore.config = WebDAVConfig(
                            serverURL: draftURL,
                            username: draftUser,
                            password: draftPass
                        )
                        syncStore.saveConfig()
                        saved = true
                    }
                    .foregroundColor(saved ? .green : .blue)
                }

                Section("同步状态") {
                    HStack {
                        Text("待上传")
                        Spacer()
                        Text("\(pending)")
                    }
                    HStack {
                        Text("已上传")
                        Spacer()
                        Text("\(synced)")
                    }
                    HStack {
                        Text("失败")
                        Spacer()
                        Text("\(failed)").foregroundColor(failed > 0 ? .red : .primary)
                    }
                    if syncStore.isRunning {
                        ProgressView(value: Double(syncStore.doneCount), total: Double(max(syncStore.totalCount, 1)))
                        Text("正在上传：\(syncStore.currentTitle)")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }
                    if !syncStore.message.isEmpty {
                        Text(syncStore.message).font(.caption).foregroundColor(.secondary)
                    }
                    Button {
                        Task { await syncStore.sync(works: works) }
                    } label: {
                        HStack {
                            Spacer()
                            Text(syncStore.isRunning ? "上传中…" : "开始同步（逐本上传）")
                            Spacer()
                        }
                    }
                    .disabled(syncStore.isRunning || pending == 0)
                    Button(role: .destructive) {
                        syncStore.clearAllRecords()
                    } label: {
                        HStack {
                            Spacer()
                            Text("清除上传记录，允许全部重传")
                            Spacer()
                        }
                    }
                    .disabled(syncStore.isRunning || recordsEmpty)
                }

                Section("上传记录") {
                    if works.isEmpty {
                        Text("书架暂无在架作品").foregroundColor(.secondary)
                    } else {
                        ForEach(works) { work in
                            row(for: work)
                        }
                    }
                }
            }
            .navigationTitle("WebDAV 同步")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                draftURL = syncStore.config.serverURL
                draftUser = syncStore.config.username
                draftPass = syncStore.config.password
                saved = true
            }
            .onChange(of: draftURL) { _ in saved = false }
            .onChange(of: draftUser) { _ in saved = false }
            .onChange(of: draftPass) { _ in saved = false }
        }
    }

    @ViewBuilder
    private func row(for work: DownloadedWork) -> some View {
        let record = syncStore.records[work.id]
        let status = record?.status ?? "待上传"
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 2) {
                Text(work.title).font(.body).lineLimit(1)
                Text(work.author.isEmpty ? "未知作者" : work.author).font(.caption).foregroundColor(.secondary)
                HStack {
                    Text(statusText(status))
                        .font(.caption)
                        .foregroundColor(statusColor(status))
                    if let err = record?.lastError, !err.isEmpty {
                        Text(err).font(.caption2).foregroundColor(.red).lineLimit(2)
                    }
                }
            }
            Spacer()
            if status == "synced" {
                Button("重传") { syncStore.resetRecord(work.id) }
                    .font(.caption)
            }
        }
    }

    private func statusText(_ status: String) -> String {
        switch status {
        case "synced": return "已上传"
        case "failed": return "失败"
        default: return "待上传"
        }
    }

    private func statusColor(_ status: String) -> Color {
        switch status {
        case "synced": return .green
        case "failed": return .red
        default: return .secondary
        }
    }
}
