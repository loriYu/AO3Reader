import Foundation
import UIKit
import Darwin

/// 轻量前后台 / 性能埋点：环形内存数组 + UserDefaults 持久化，供真机导出定位后台驻留发热。
/// 只记录本进程可见的事件与内存，不读其他 App 或系统温度（iOS 沙盒不允许）。
final class ThermalLog {
    static let shared = ThermalLog()

    private let defaultsKey = "fa.thermallog.v1"
    private let maxEntries = 160

    private struct Entry: Codable {
        let ts: Date
        let phase: String
        let detail: String
    }

    private var entries: [Entry] = []
    private var lastBackgroundAt: Date?

    private init() {
        load()
    }

    /// 记录一条事件。
    func record(_ phase: String, _ detail: String = "") {
        entries.append(Entry(ts: Date(), phase: phase, detail: detail))
        if entries.count > maxEntries {
            entries.removeFirst(entries.count - maxEntries)
        }
        persist()
    }

    /// 进入后台：记录时刻并返回当前常驻内存（MB）。
    @discardableResult
    func markBackground() -> Double {
        lastBackgroundAt = Date()
        let mb = Self.residentMB()
        record("background", "内存 \(String(format: "%.1f", mb)) MB")
        return mb
    }

    /// 回到前台：记录距上次后台的停留秒数与内存，返回后台停留秒数（首次为 nil）。
    @discardableResult
    func markActive() -> TimeInterval? {
        let now = Date()
        var away: TimeInterval?
        if let last = lastBackgroundAt {
            away = now.timeIntervalSince(last)
        }
        lastBackgroundAt = nil
        let mb = Self.residentMB()
        let awayText = away.map { "后台停留 \(String(format: "%.0f", $0))s" } ?? "前台恢复"
        record("active", "\(awayText) · 内存 \(String(format: "%.1f", mb)) MB")
        return away
    }

    func markInactive() {
        record("inactive")
    }

    /// 导出为纯文本，便于贴出对照。
    func text() -> String {
        let fmt = DateFormatter()
        fmt.dateFormat = "HH:mm:ss"
        let lines = entries.map { e -> String in
            let time = fmt.string(from: e.ts)
            let detail = e.detail.isEmpty ? "" : " · \(e.detail)"
            return "\(time) [\(e.phase)]\(detail)"
        }
        return "运行日志（最近 \(entries.count) 条）\n" + lines.joined(separator: "\n")
    }

    func clear() {
        entries.removeAll()
        lastBackgroundAt = nil
        persist()
    }

    // MARK: - 持久化

    private func load() {
        guard let data = UserDefaults.standard.data(forKey: defaultsKey),
              let decoded = try? JSONDecoder().decode([Entry].self, from: data) else { return }
        entries = decoded
    }

    private func persist() {
        guard let data = try? JSONEncoder().encode(entries) else { return }
        UserDefaults.standard.set(data, forKey: defaultsKey)
    }

    // MARK: - 内存占用（本进程常驻物理内存）

    static func residentMB() -> Double {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        let kernelReturn = withUnsafeMutablePointer(to: &info) { ptr in
            ptr.withMemoryRebound(to: integer_t.self, capacity: 1) { rebound in
                task_info(mach_task_self_,
                          task_flavor_t(MACH_TASK_BASIC_INFO),
                          rebound, &count)
            }
        }
        guard kernelReturn == KERN_SUCCESS else { return 0 }
        return Double(info.resident_size) / 1024.0 / 1024.0
    }
}
