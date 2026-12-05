import Foundation

enum URLBuilder {
    static func searchURL(mirror: Mirror, query: String) -> String {
        let q = query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? query
        let base = mirror.baseUrl.hasSuffix("/") ? String(mirror.baseUrl.dropLast()) : mirror.baseUrl
        return mirror.searchTemplate
            .replacingOccurrences(of: "{base}", with: base)
            .replacingOccurrences(of: "{q}", with: q)
    }
}
