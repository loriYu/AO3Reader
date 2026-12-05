import SwiftUI

private struct OpenTarget: Identifiable {
    let id: String
    let url: URL
    let title: String
}

struct ProbeScreen: View {
    @ObservedObject var store: MirrorStore
    @Environment(\.scenePhase) private var scenePhase
    @State private var query = ""
    @State private var results: [ProbeResult] = []
    @State private var probing = false
    @State private var openTarget: OpenTarget?
    @State private var engine: WebProbeEngine?

    var body: some View {
        List {
            Section("搜索关键词") {
                TextField("书名 / CP / 关键词", text: $query)
                    .autocorrectionDisabled(true)
                    .textInputAutocapitalization(.never)
                Button(probing ? "探测中…" : "探测全部可用镜像") {
                    Task { await runProbe() }
                }
                .disabled(query.trimmingCharacters(in: .whitespaces).isEmpty || probing)
            }

            Section("探测结果（按可用性排序）") {
                if results.isEmpty && !probing {
                    Text("输入关键词后开始探测；启用的镜像才会被检测。").foregroundColor(.secondary)
                }
                ForEach(results.sorted(by: Self.sort)) { result in
                    row(for: result)
                }
            }
        }
        .navigationTitle("镜像探测")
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
        let trimmed = query.trimmingCharacters(in: .whitespaces)
        let res = await engine.probeAll(store.mirrors, query: trimmed)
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

    private func row(for result: ProbeResult) -> some View {
        let mirror = store.mirrors.first(where: { $0.id == result.mirrorId })
        let urlString = URLBuilder.searchURL(mirror: mirror ?? Self.placeholder, query: query)
        let url = URL(string: urlString)

        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(mirror?.name ?? result.mirrorId)
                    .fontWeight(.semibold)
                Spacer()
                Text(statusText(result.status))
                    .font(.caption)
                    .foregroundColor(statusColor(result.status))
            }
            Text("\(result.reason) · \(result.latencyMs) ms")
                .font(.caption)
                .foregroundColor(.secondary)
            if let title = result.firstTitle ?? result.pageTitle {
                Text(title).font(.caption2).lineLimit(1)
            }
            if let mirror, let url, result.status == .good || result.status == .empty || result.status == .verifying {
                Button("在 App 内打开") {
                    openTarget = OpenTarget(id: mirror.id, url: url, title: mirror.name)
                }
                .font(.caption)
            }
        }
        .padding(.vertical, 2)
    }

    private static let placeholder = Mirror.make(name: "-", baseUrl: "")

    private static func sort(_ a: ProbeResult, _ b: ProbeResult) -> Bool {
        rank(a.status) < rank(b.status)
    }

    private static func rank(_ status: ProbeStatus) -> Int {
        switch status {
        case .good: 0
        case .verifying: 1
        case .empty: 2
        case .blocked: 3
        case .failed: 4
        }
    }

    private func statusText(_ status: ProbeStatus) -> String {
        switch status {
        case .good: "有结果"
        case .verifying: "需过 JS 验证"
        case .empty: "可达无结果"
        case .blocked: "被挑战拦截"
        case .failed: "失败"
        }
    }

    private func statusColor(_ status: ProbeStatus) -> Color {
        switch status {
        case .good: .green
        case .verifying: .blue
        case .empty: .orange
        case .blocked: .red
        case .failed: .red
        }
    }
}
