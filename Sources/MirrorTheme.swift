import SwiftUI

/// 镜像/探测原生页配色，与书库档案卡 / 全局底同一套深浅口径。
/// 浅色：暖米白底、深蓝灰标题、灰青次要文字；深色：深墨底、浅米色标题、灰绿次要文字。
enum MirrorTheme {
    static let lightBg = Color(red: 246/255, green: 243/255, blue: 237/255)   // #f6f3ed
    static let darkBg = Color(red: 32/255, green: 36/255, blue: 33/255)     // #202421

    static let lightTitle = Color(red: 44/255, green: 62/255, blue: 80/255)  // #2C3E50
    static let darkTitle = Color(red: 231/255, green: 227/255, blue: 216/255) // #e7e3d8

    static let lightMuted = Color(red: 84/255, green: 110/255, blue: 122/255) // #546e7a
    static let darkMuted = Color(red: 167/255, green: 192/255, blue: 181/255)  // #a7c0b5

    static func bg(_ dark: Bool) -> Color { dark ? darkBg : lightBg }
    static func title(_ dark: Bool) -> Color { dark ? darkTitle : lightTitle }
    static func muted(_ dark: Bool) -> Color { dark ? darkMuted : lightMuted }

    /// 选中/可点按钮点缀色，取花枝线描同色：浅色轮廓蓝，深色皮肤青绿。
    static func accent(_ dark: Bool) -> Color {
        dark
            ? Color(red: 143/255, green: 198/255, blue: 181/255)  // #8fc6b5
            : Color(red: 140/255, green: 166/255, blue: 202/255)  // #8ca6ca
    }
}

/// 列表内可点按钮：描边胶囊（次要）或实心胶囊（主操作）。纯静态视图，无动画/图片。
struct MirrorActionButton: View {
    let title: String
    let dark: Bool
    var filled: Bool = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.caption)
                .fontWeight(.medium)
                .foregroundColor(filled ? MirrorTheme.bg(dark) : MirrorTheme.accent(dark))
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(filled ? MirrorTheme.accent(dark) : MirrorTheme.accent(dark).opacity(0.12))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(MirrorTheme.accent(dark).opacity(filled ? 0 : 0.55), lineWidth: 1)
                )
        }
        .buttonStyle(.plain)
    }
}

