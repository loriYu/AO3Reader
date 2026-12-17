import SwiftUI

private struct OpenTarget: Identifiable {
    let id: String
    let url: URL
    let title: String
}

struct ProbeScreen: View {
    @ObservedObject var store: MirrorStore
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.scenePhase) private var scenePhase
    @State private var results: [ProbeResult] = []
    @State private var probing = false
    @State private var openTarget: OpenTarget?
    @State private var engine: WebProbeEngine?
    @State private var candidates: [MirrorCandidate] = []
    @State private var fetchingSources = false
    @State private var fetchMessage: String?

    private var isDark: Bool { colorScheme == .dark }

    var body: some View {
        List {
            Section("镜像可用性") {
                MirrorActionButton(title: probing ? "检测中…" : "检测全部镜像", dark: isDark, filled: true) {
                    Task { await runProbe() }
                }
                .disabled(probing)
                Text("只检测镜像能否连上；进入站点后在站内自行搜索。")
                    .font(.caption)
                    .foregroundColor(MirrorTheme.muted(isDark))
            }
            .listRowBackground(Color.clear)

            Section("发布页候选") {
                MirrorActionButton(title: fetchingSources ? "更新中…" : "从发布页更新", dark: isDark, filled: true) {
                    Task { await refreshCandidates() }
                }
                .disabled(fetchingSources || probing)
                if let fetchMessage {
                    Text(fetchMessage)
                        .font(.caption)
                        .foregroundColor(MirrorTheme.muted(isDark))
                }
                ForEach(candidates) { candidate in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(candidate.host)
                                .fontWeight(.semibold)
                                .foregroundColor(MirrorTheme.title(isDark))
                            Text("来自 \(candidate.sourceName)")
                                .font(.caption2)
                                .foregroundColor(MirrorTheme.muted(isDark))
                        }
                        Spacer()
                        if let url = URL(string: candidate.url) {
                            MirrorActionButton(title: "打开", dark: isDark) {
                                openTarget = OpenTarget(id: candidate.id, url: url, title: candidate.host)
                            }
                        }
                        MirrorActionButton(title: "加入", dark: isDark, filled: true) {
                            addCandidate(candidate)
                        }
                    }
                    .listRowBackground(Color.clear)
                }
            }
            .listRowBackground(Color.clear)

            Section("探测结果（按可用性排序）") {
                if results.isEmpty && !probing && pendingMirrors.isEmpty {
                    Text("点「检测全部镜像」；启用的镜像才会被检测。")
                        .foregroundColor(MirrorTheme.muted(isDark))
                }
                ForEach(results.sorted(by: Self.sort)) { result in
                    row(for: result)
                        .listRowBackground(Color.clear)
                }
                ForEach(pendingMirrors) { mirror in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(mirror.name)
                                .fontWeight(.semibold)
                                .foregroundColor(MirrorTheme.title(isDark))
                            Spacer()
                            Text("未检测")
                                .font(.caption)
                                .foregroundColor(MirrorTheme.muted(isDark))
                        }
                        Text(mirror.baseUrl)
                            .font(.caption2)
                            .foregroundColor(MirrorTheme.muted(isDark))
                        if let url = URL(string: mirror.baseUrl) {
                            MirrorActionButton(title: "在 App 内打开", dark: isDark) {
                                openTarget = OpenTarget(id: mirror.id, url: url, title: mirror.name)
                            }
                        }
                    }
                    .listRowBackground(Color.clear)
                }
            }
            .listRowBackground(Color.clear)
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(MirrorTheme.bg(isDark))
        .navigationTitle("镜像探测")
        .navigationBarTitleDisplayMode(.inline)
        .fullScreenCover(item: $openTarget) { target in
            ReaderScreen(url: target.url, title: target.title) {
                openTarget = nil
            }
        }
        .onChange(of: scenePhase) { phase in
            if phase == .background {
                engine?.clear()
            }
        }
        .onDisappear {
            engine?.clear()
        }
    }

    private func runProbe() async {
        probing = true
        let engine = WebProbeEngine()
        self.engine = engine
        let res = await engine.probeAll(store.mirrors)
        results = res

        for result in res {
            guard let i = store.mirrors.firstIndex(where: { $0.id == result.mirrorId }) else { continue }
            var m = store.mirrors[i]
            m.lastStatus = result.status.rawValue
            m.latencyMs = result.latencyMs
            if result.status == .good {
                m.successCount += 1
                m.lastSuccessAt = Date()
            } else if result.status == .blocked || result.status == .failed {
                m.failCount += 1
            }
            // .verifying 为过渡验证页，不计成功也不计失败
            store.mirrors[i] = m
        }
        store.save()

        if let good = res.first(where: { $0.status == .good }) {
            store.lastGoodMirrorId = good.mirrorId
            store.save()
        }
        probing = false
    }

    private func refreshCandidates() async {
        fetchingSources = true
        fetchMessage = nil
        let activeSources = store.sources.filter { $0.enabled }
        if activeSources.isEmpty {
            candidates = []
            fetchMessage = "未配置发布页"
            fetchingSources = false
            return
        }
        let list = await MirrorSourceFetcher.shared.fetchCandidates(
            sources: activeSources,
            existingHosts: store.existingHosts
        )
        candidates = list
        fetchMessage = list.isEmpty ? "未发现新镜像（发布页可能被阻断或暂无更新）" : nil
        fetchingSources = false
    }

    private func addCandidate(_ candidate: MirrorCandidate) {
        store.add(Mirror.make(
            name: candidate.host,
            baseUrl: candidate.url,
            note: "来自发布页 \(candidate.sourceName)"
        ))
        candidates.removeAll { $0.id == candidate.id }
    }

    /// 尚未出现在检测结果里的镜像：无需检测即可直接在 App 内打开。
    private var pendingMirrors: [Mirror] {
        let done = Set(results.map { $0.mirrorId })
        return store.mirrors.filter { !done.contains($0.id) }
    }

    private func row(for result: ProbeResult) -> some View {
        let mirror = store.mirrors.first(where: { $0.id == result.mirrorId })
        let url = URL(string: mirror?.baseUrl ?? "")

        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(mirror?.name ?? result.mirrorId)
                    .fontWeight(.semibold)
                    .foregroundColor(MirrorTheme.title(isDark))
                Spacer()
                Text(statusText(result.status))
                    .font(.caption)
                    .foregroundColor(statusColor(result.status))
            }
            Text("\(result.reason) · \(result.latencyMs) ms")
                .font(.caption)
                .foregroundColor(MirrorTheme.muted(isDark))
            if let mirror, let url {
                MirrorActionButton(title: "在 App 内打开", dark: isDark) {
                    openTarget = OpenTarget(id: mirror.id, url: url, title: mirror.name)
                }
            }
        }
        .padding(.vertical, 2)
    }

    private static func sort(_ a: ProbeResult, _ b: ProbeResult) -> Bool {
        rank(a.status) < rank(b.status)
    }

    private static func rank(_ status: ProbeStatus) -> Int {
        switch status {
        case .good: 0
        case .verifying: 1
        case .blocked: 2
        case .failed: 3
        }
    }

    private func statusText(_ status: ProbeStatus) -> String {
        switch status {
        case .good: "可连接"
        case .verifying: "验证中"
        case .blocked: "被挑战拦截"
        case .failed: "连接失败"
        }
    }

    private func statusColor(_ status: ProbeStatus) -> Color {
        switch status {
        case .good: .green
        case .verifying: .blue
        case .blocked: .red
        case .failed: .red
        }
    }
}
