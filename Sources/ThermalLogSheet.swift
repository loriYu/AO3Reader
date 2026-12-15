import SwiftUI
import UIKit

/// 运行日志面板：查看/复制/清除前后台埋点，供真机对照后台驻留发热。
struct ThermalLogSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var text: String = ThermalLog.shared.text()
    @State private var copied = false

    var body: some View {
        NavigationStack {
            ScrollView {
                Text(text)
                    .font(.system(.footnote, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
            }
            .onAppear { text = ThermalLog.shared.text() }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("关闭") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button(copied ? "已复制" : "复制") {
                        UIPasteboard.general.string = ThermalLog.shared.text()
                        copied = true
                    }
                }
                ToolbarItem(placement: .bottomBar) {
                    Button("清除日志", role: .destructive) {
                        ThermalLog.shared.clear()
                        text = ThermalLog.shared.text()
                        copied = false
                    }
                }
            }
        }
    }
}
