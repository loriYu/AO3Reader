import SwiftUI

/// WebDAV 同步设置与上传进度页。两条线：逐本 TXT 正文 + 元数据 JSON（设备共享目录）；
/// 整包备份到根目录 `AO3Mirror`（HTML 正文，传新删旧）。
struct WebDAVSyncScreen: View {
    @ObservedObject var syncStore: SyncStore
    @ObservedObject var backupStore: BackupSyncStore
    let works: [DownloadedWork]
    /// 整包备份到 WebDAV / 从 WebDAV 恢复（组包依赖书库 WebView，由上层提供）。
    let onBackupWebDav: () -> Void
    let onRestoreWebDav: () -> Void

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

                Section("整包备份（AO3Mirror 目录）") {
                    Toggle("回前台自动备份", isOn: $backupStore.automatic)
                    if let last = backupStore.lastBackupAt {
                        HStack {
                            Text("上次备份")
                            Spacer()
                            Text(Self.timeString(last)).font(.caption)
                        }
                    }
                    Text("整包含原始 HTML 正文与 FA 索引快照；每次只保留最新一份，旧包自动删除。与逐本 TXT 同步互不影响。")
                        .font(.caption).foregroundColor(.secondary)
                    Button {
                        onBackupWebDav()
                    } label: {
                        HStack { Spacer(); Text("立即备份到 WebDAV"); Spacer() }
                    }
                    Button {
                        onRestoreWebDav()
                    } label: {
                        HStack { Spacer(); Text("从 WebDAV 恢复最新备份"); Spacer() }
                    }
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

    private static func timeString(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm"
        return f.string(from: date)
    }
}
