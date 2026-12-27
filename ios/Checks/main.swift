import Foundation

// Pure Foundation invariants for a Mac with the Swift toolchain. No network requests.
let allowed = [
    "https://10.1.2.3:9865/phone",
    "https://172.16.80.9:9866/phone",
    "https://172.31.254.1:9865/phone",
    "https://192.168.100.2:9866/phone"
]
let denied = [
    "https://172.15.2.3:9865/phone", "https://172.32.2.3:9865/phone",
    "https://127.0.0.1:9865/phone", "https://169.254.1.1:9865/phone",
    "https://192.168.001.2:9865/phone", "https://192.168.1.2:9865/phone#today",
    "http://192.168.1.2:9865/phone", "https://192.168.1.2:8865/phone",
    "https://192.168.1.2:9865/", "https://192.168.1.2:9865/phone/",
    "https://192.168.1.2:9865/phone?mode=user", "https://example.com:9865/phone",
    "https://guest@192.168.1.2:9865/phone", "https://[::1]:9865/phone",
    "https://192.168.1.2:09865/phone", "file:///private/path",
    "javascript:void(0)", "https://192.168.1.2:9865/%70hone"
]
for candidate in denied { precondition(HaloEndpoint(candidate) == nil) }
for candidate in allowed {
    guard let target = HaloEndpoint(candidate) else { fatalError("Private endpoint rejected") }
    precondition(target.acceptsDocument(URL(string: candidate)))
    let next = URL(string: candidate + "#today")
    precondition(!target.acceptsNavigation(next, from: nil))
    precondition(target.acceptsNavigation(next, from: target.url))
    precondition(!target.acceptsNavigation(URL(string: candidate + "#controls"), from: target.url))
    let text = try target.rules()
    guard let rules = try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [[String: Any]] else {
        fatalError("Unexpected content rules")
    }
    let patterns = rules.dropFirst().compactMap { ($0["trigger"] as? [String: Any])?["url-filter"] as? String }
    func canRequest(_ url: String) -> Bool {
        patterns.contains { url.range(of: $0, options: .regularExpression) != nil }
    }
    let origin = String(candidate.dropLast("/phone".count))
    precondition(canRequest(candidate))
    precondition(canRequest(origin + "/app.js"))
    precondition(canRequest(origin + "/v1/work/life"))
    precondition(!canRequest(origin + "/v1/work/speech"))
    precondition(!canRequest(origin + "/v1/host/stop"))
    precondition(!canRequest(origin + "/app.js?foo"))
    precondition(!canRequest("https://example.org:9865/phone"))
}
print("Halo endpoint and resource checks passed.")
