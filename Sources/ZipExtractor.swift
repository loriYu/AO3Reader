import Foundation
import zlib

/// 解压结果条目：保留包内原始文件名与解压后的正文数据。
struct ZipEntry {
    let name: String
    let data: Data
    let isDirectory: Bool
}

enum ZipError: Error {
    case invalidArchive
    case decompressFailed
}

/// 极简 ZIP 解压：解析中央目录定位每条目，支持 stored(0) 与 deflate(8)。
/// 不引第三方依赖，deflate 走系统 libz 的 raw inflate。
enum ZipExtractor {

    static func extract(zipData: Data) throws -> [ZipEntry] {
        let bytes = [UInt8](zipData)
        guard let eocd = findEOCD(bytes: bytes) else { throw ZipError.invalidArchive }

        let cdCount = Int(readU16(bytes, eocd + 10))
        let cdOffset = Int(readU32(bytes, eocd + 16))
        guard cdOffset + 46 <= bytes.count else { throw ZipError.invalidArchive }

        var offset = cdOffset
        var entries: [ZipEntry] = []
        for _ in 0..<cdCount {
            guard offset + 46 <= bytes.count else { break }
            // 中央目录头签名 0x02014b50
            guard readU32(bytes, offset) == 0x02014B50 else { break }

            let flag = readU16(bytes, offset + 8)
            let method = Int(readU16(bytes, offset + 10))
            let csize = Int(readU32(bytes, offset + 20))
            let usize = Int(readU32(bytes, offset + 24))
            let fnLen = Int(readU16(bytes, offset + 28))
            let extraLen = Int(readU16(bytes, offset + 30))
            let commentLen = Int(readU16(bytes, offset + 32))
            let localOffset = Int(readU32(bytes, offset + 42))

            let fnStart = offset + 46
            guard fnStart + fnLen <= bytes.count else { break }
            let name = decodeName(bytes[fnStart..<(fnStart + fnLen)], utf8Flag: (flag & 0x0800) != 0)

            // 从本地头计算正文起始偏移（中央目录里的偏移才是准的）。
            guard localOffset + 30 <= bytes.count,
                  readU32(bytes, localOffset) == 0x04034B50 else {
                offset += 46 + fnLen + extraLen + commentLen
                continue
            }
            let localFnLen = Int(readU16(bytes, localOffset + 26))
            let localExtraLen = Int(readU16(bytes, localOffset + 28))
            let dataStart = localOffset + 30 + localFnLen + localExtraLen
            guard dataStart + csize <= bytes.count else {
                offset += 46 + fnLen + extraLen + commentLen
                continue
            }
            let rawData = Data(bytes[dataStart..<(dataStart + csize)])

            let isDir = name.hasSuffix("/")
            var data: Data = .init()
            if !isDir {
                switch method {
                case 0:
                    data = rawData
                case 8:
                    do {
                        data = try inflateRaw(raw: rawData, size: usize)
                    } catch {
                        offset += 46 + fnLen + extraLen + commentLen
                        continue
                    }
                default:
                    offset += 46 + fnLen + extraLen + commentLen
                    continue
                }
            }
            entries.append(ZipEntry(name: name, data: data, isDirectory: isDir))
            offset += 46 + fnLen + extraLen + commentLen
        }
        return entries
    }

    // MARK: - 私有

    /// 用系统 libz 的 raw inflate（wbits=-15）解 ZIP method 8 的 raw deflate 数据。
    private static func inflateRaw(raw: Data, size: Int) throws -> Data {
        guard size > 0 else { return Data() }
        var strm = z_stream()
        let src = [UInt8](raw)
        var dst = [UInt8](repeating: 0, count: size)

        src.withUnsafeBufferPointer { inBuf in
            strm.next_in = UnsafeMutablePointer(mutating: inBuf.baseAddress)
            strm.avail_in = uInt(src.count)
        }
        // ZLIB_VERSION 宏在 Swift 桥接不一定可见，直接用 zlibVersion() 返回的版本串。
        let initRet = inflateInit2_(&strm, -15, zlibVersion(), Int32(MemoryLayout<z_stream>.size))
        guard initRet == 0 /* Z_OK */ else { throw ZipError.decompressFailed }
        defer { inflateEnd(&strm) }

        dst.withUnsafeMutableBufferPointer { outBuf in
            strm.next_out = outBuf.baseAddress
            strm.avail_out = uInt(size)
        }
        let ret = inflate(&strm, 0 /* Z_NO_FLUSH */)
        guard ret == 1 /* Z_STREAM_END */, strm.total_out == size else {
            throw ZipError.decompressFailed
        }
        return Data(dst)
    }

    /// 在尾部最多 64KB 范围内定位 EOCD 记录签名 0x06054b50，返回其偏移。
    private static func findEOCD(bytes: [UInt8]) -> Int? {
        let minStart = max(0, bytes.count - 65557)
        var i = bytes.count - 22
        while i >= minStart {
            guard readU32(bytes, i) == 0x06054B50 else { i -= 1; continue }
            return i
        }
        return nil
    }

    private static func decodeName(_ slice: ArraySlice<UInt8>, utf8Flag: Bool) -> String {
        let raw = Data(Array(slice))
        if utf8Flag, let s = String(data: raw, encoding: .utf8) { return s }
        if let s = String(data: raw, encoding: .utf8) { return s }
        // 非 UTF-8（常见 GBK）iOS 无内置解码，按 latin1 保留字节，避免乱码崩溃。
        return String(data: raw, encoding: .isoLatin1) ?? "未命名"
    }

    private static func readU16(_ b: [UInt8], _ off: Int) -> UInt16 {
        guard off + 2 <= b.count else { return 0 }
        return UInt16(b[off]) | (UInt16(b[off + 1]) << 8)
    }

    private static func readU32(_ b: [UInt8], _ off: Int) -> UInt32 {
        guard off + 4 <= b.count else { return 0 }
        return UInt32(b[off]) | (UInt32(b[off + 1]) << 8) | (UInt32(b[off + 2]) << 16) | (UInt32(b[off + 3]) << 24)
    }
}
