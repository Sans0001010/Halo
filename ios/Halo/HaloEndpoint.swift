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

    var origin: String { "https://\(address):\(port)" }

    /// The address typed by the owner identifies the PC. Only the JSON routes below
    /// can produce a request. No credentials or command data are included in URLs.
    func request(_ command: PhoneCommand, token: String?, epoch: String?) throws -> URLRequest {
        let spec = command.spec
        guard let target = URL(string: origin + spec.path) else { throw PhoneError.invalid }
        var request = URLRequest(url: target, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = spec.method
        request.setValue(origin, forHTTPHeaderField: "Origin")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if case .pair(let code) = command {
            guard code.isDigits(count: 8), token == nil else { throw PhoneError.invalid }
        } else {
            guard let token, token.isCredential else { throw PhoneError.expired }
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body = spec.body {
            if command.requiresEpoch {
                guard let epoch, epoch.isCredential else { throw PhoneError.expired }
                request.setValue(epoch, forHTTPHeaderField: "X-Control-Epoch")
            }
            request.setValue(UUID().uuidString, forHTTPHeaderField: "X-Request-ID")
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            let data = try JSONSerialization.data(withJSONObject: body)
            guard data.count <= 16384 else { throw PhoneError.invalid }
            request.httpBody = data
        }
        return request
    }
}

extension String {
    func isDigits(count: Int) -> Bool {
        utf8.count == count && utf8.allSatisfy { (48...57).contains($0) }
    }

    var isCredential: Bool {
        (16...128).contains(utf8.count) && utf8.allSatisfy {
            (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0) || $0 == 45 || $0 == 95
        }
    }
}

enum PhoneError: Error {
    case invalid, expired
    case rejected(String)
}

enum SoundProfile: String, Decodable {
    case open, closed, desk, night

    var title: String {
        switch self {
        case .open: return "卧室开门"
        case .closed: return "卧室关门"
        case .desk: return "电脑前"
        case .night: return "夜间"
        }
    }
}

struct SoundState: Decodable {
    struct Playback: Decodable {
        let state: String
        let message: String
        let morning: Bool
        let remaining: Int
        var busy: Bool { ["playing", "queued", "starting"].contains(state) }
    }
    let profile: SoundProfile
    let alias: String
    let ready: Bool
    let reason: String
    let saved: Bool
    let volume: Int
    let limit: Int
    let phrase: String
    let voice: String
    let playback: Playback
}

struct PhoneItem: Decodable, Identifiable {
    let id: String
    let title: String
    let version: Int
    let label: String
    let due: String?
    let reminder: String
    let active: Bool
}

struct SharedState: Decodable {
    struct Message: Decodable {
        let q: String
        let a: String
    }
    let tasks: [PhoneItem]
    let messages: [Message]
    let summary: String
    let dayQuiet: Bool
    let target: String?

    var current: PhoneItem? {
        tasks.first(where: { $0.id == target }) ?? tasks.first(where: { $0.active })
    }

    enum CodingKeys: String, CodingKey {
        case tasks, messages, summary, target
        case dayQuiet = "day_quiet"
    }
}

struct PhoneState: Decodable {
    struct ResultInfo: Decodable { let reply: String? }
    let audio: SoundState
    let epoch: String
    let demo: Bool
    let role: String?
    let life: SharedState?
    let result: ResultInfo?

    var companion: SharedState? { role == "companion" ? life : nil }

    func matches(_ endpoint: HaloEndpoint) -> Bool {
        demo == (endpoint.port == 9866) && epoch.isCredential &&
        (1...60).contains(audio.limit) && (0...audio.limit).contains(audio.volume) &&
        ((role == nil && life == nil) || (role == "companion" && life != nil))
    }
}

enum PhoneCommand {
    enum Change: String { case doing, later, done, cancel }
    case pair(String)
    case state, preview, stop
    case volume(Int)
    case save(SoundProfile)
    case chat(String, PhoneItem?, Bool)
    case quiet(Bool)
    case add(String, Int)
    case task(PhoneItem, Change)

    var requiresEpoch: Bool {
        switch self {
        case .state, .pair, .stop: return false
        default: return true
        }
    }

    var requiresCompanion: Bool {
        switch self {
        case .chat, .add, .task, .quiet: return true
        default: return false
        }
    }

    typealias Spec = (method: String, path: String, body: [String: Any]?)

    var spec: Spec {
        func life(_ action: String, _ data: [String: Any]) -> Spec {
            ("POST", "/v1/work/life", ["action": action, "data": data])
        }
        switch self {
        case .state: return ("GET", "/v1/state", nil)
        case .pair(let code): return ("POST", "/v1/pair", ["code": code])
        case .preview: return ("POST", "/v1/voice/preview", ["delay": 0])
        case .stop: return ("POST", "/v1/playback/stop", [:])
        case .volume(let value): return ("POST", "/v1/audio/volume", ["volume": value])
        case .save(let profile): return ("PUT", "/v1/audio/profiles/" + profile.rawValue, [:])
        case .chat(let text, let target, let temporary):
            var data: [String: Any] = ["text": text, "private": temporary]
            if let target {
                data["target"] = target.id
                data["version"] = target.version
            }
            return life("chat", data)
        case .quiet(let enabled): return life("quiet", ["enabled": enabled])
        case .add(let title, let minutes): return life("add", ["title": title, "minutes": minutes])
        case .task(let task, let change):
            return life("task", ["id": task.id, "version": task.version, "state": change.rawValue])
        }
    }
}
