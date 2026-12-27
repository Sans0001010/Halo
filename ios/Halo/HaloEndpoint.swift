import Foundation

/// The tray supplies a literal HTTPS address. Reject everything but its canonical form.
/// Do not accept credentials, URLs in query strings, aliases, encoded characters or redirects.
struct HaloEndpoint: Equatable, Sendable {
    let address: String
    let port: Int
    let url: URL

    init?(_ raw: String) {
        let prefix = "https://"
        let suffix = "/phone"
        guard raw.utf8.count <= 40, raw.hasPrefix(prefix), raw.hasSuffix(suffix) else { return nil }
        let authority = raw.dropFirst(prefix.count).dropLast(suffix.count)
        let parts = authority.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[1] == "9865" || parts[1] == "9866",
              let port = Int(parts[1]) else { return nil }

        let ip = String(parts[0])
        let tokens = ip.split(separator: ".", omittingEmptySubsequences: false)
        guard tokens.count == 4 else { return nil }
        var octets: [UInt8] = []
        for token in tokens {
            guard let n = UInt8(token), String(n) == String(token) else { return nil }
            octets.append(n)
        }
        let allow = octets[0] == 10
            || (octets[0] == 172 && (16...31).contains(octets[1]))
            || (octets[0] == 192 && octets[1] == 168)
        guard allow, let url = URL(string: raw),
              url.absoluteString == raw, url.scheme == "https", url.host == ip,
              url.port == port, url.path == suffix, url.query == nil, url.fragment == nil,
              url.user == nil, url.password == nil else { return nil }
        self.address = ip
        self.port = port
        self.url = url
    }

    func acceptsDocument(_ candidate: URL?) -> Bool {
        candidate?.absoluteString == url.absoluteString
    }

    // A tab change is a fragment-only operation in an already loaded document.
    func acceptsNavigation(_ candidate: URL?, from current: URL?) -> Bool {
        if acceptsDocument(candidate) { return true }
        guard let current, let candidate else { return false }
        let base = url.absoluteString
        let tabs = [base + "#listen", base + "#today"]
        return (acceptsDocument(current) || tabs.contains(current.absoluteString))
            && tabs.contains(candidate.absoluteString)
    }

    /// WebKit rules complement (not replace) main-frame policy. The only scripts
    /// loaded are the fixed, same-origin client assets. No native JS bridge exists.
    func rules() throws -> String {
        let approved = [
            "phone", "app.js", "life.js", "halo.js", "speech.js",
            "style.css", "life.css", "halo.css", "halo.png", "valley.svg",
            "manifest.webmanifest", "v1/state", "v1/pair",
            "v1/voice/preview", "v1/playback/stop", "v1/audio/volume",
            "v1/audio/profiles/open", "v1/audio/profiles/closed",
            "v1/audio/profiles/desk", "v1/audio/profiles/night", "v1/work/life"
        ]
        var rules: [[String: Any]] = [
            ["trigger": ["url-filter": ".*"], "action": ["type": "block"]]
        ]
        for resource in approved {
            let literal = "https://\(address):\(port)/\(resource)"
            let escaped = literal.replacingOccurrences(of: ".", with: "[.]")
            let trigger: [String: Any] = [
                "url-filter": "^\(escaped)$", "url-filter-is-case-sensitive": true
            ]
            rules.append(["trigger": trigger, "action": ["type": "ignore-previous-rules"]])
        }
        return String(decoding: try JSONSerialization.data(withJSONObject: rules), as: UTF8.self)
    }
}
