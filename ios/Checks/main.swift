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

let token = String(repeating: "a", count: 43)
let epoch = String(repeating: "e", count: 24)
let task = PhoneItem(id: "fixture", title: "口语", version: 3, label: "待开始", due: nil,
                     reminder: "", active: true)
let commands: [(PhoneCommand, String, String)] = [
    (.state, "GET", "/v1/state"),
    (.stop, "POST", "/v1/playback/stop"),
    (.preview, "POST", "/v1/voice/preview"),
    (.volume(3), "POST", "/v1/audio/volume"),
    (.save(.open), "PUT", "/v1/audio/profiles/open"),
    (.save(.closed), "PUT", "/v1/audio/profiles/closed"),
    (.save(.desk), "PUT", "/v1/audio/profiles/desk"),
    (.save(.night), "PUT", "/v1/audio/profiles/night"),
    (.chat("完成", task, false), "POST", "/v1/work/life"),
    (.quiet(true), "POST", "/v1/work/life"),
    (.task(task, .done), "POST", "/v1/work/life"),
    (.add("测试待办", 10), "POST", "/v1/work/life")
]

for candidate in allowed {
    guard let target = HaloEndpoint(candidate) else { fatalError("Private endpoint rejected") }
    let origin = String(candidate.dropLast("/phone".count))
    precondition(target.origin == origin)
    let pair = try target.request(.pair("12345678"), token: nil, epoch: nil)
    precondition(pair.url?.absoluteString == origin + "/v1/pair")
    precondition(pair.httpMethod == "POST")
    precondition(pair.value(forHTTPHeaderField: "Authorization") == nil)
    precondition((try? target.request(.pair("模糊"), token: nil, epoch: nil)) == nil)
    precondition((try? target.request(.state, token: nil, epoch: nil)) == nil)
    precondition((try? target.request(.state, token: token + "\r\n", epoch: nil)) == nil)
    precondition((try? target.request(.preview, token: token, epoch: nil)) == nil)
    precondition((try? target.request(.stop, token: token, epoch: nil)) != nil)
    for (command, method, path) in commands {
        let request = try target.request(command, token: token, epoch: epoch)
        precondition(request.httpMethod == method)
        precondition(request.url?.absoluteString == origin + path)
        precondition(request.value(forHTTPHeaderField: "Origin") == origin)
        precondition(request.value(forHTTPHeaderField: "Authorization") == "Bearer " + token)
        if method != "GET" {
            precondition(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
            precondition(request.value(forHTTPHeaderField: "X-Request-ID")?.count == 36)
            if command.requiresEpoch {
                precondition(request.value(forHTTPHeaderField: "X-Control-Epoch") == epoch)
            }
            let body = try JSONSerialization.jsonObject(with: request.httpBody!) as? [String: Any]
            precondition(body != nil)
            if case .task = command {
                let fields = body?["data"] as? [String: Any]
                precondition(fields?["version"] as? Int == 3 && fields?["state"] as? String == "done")
            }
        } else { precondition(request.httpBody == nil) }
    }

    let base = """
    {"audio":{"profile":"open","alias":"模拟","ready":true,"reason":"","saved":false,
    "volume":3,"limit":20,"phrase":"你好","voice":"模拟",
    "playback":{"state":"idle","message":"尚未试听","morning":false,"remaining":0}},
    "epoch":"\(epoch)","demo":\(target.port == 9866)
    """
    let companion = """
    ,"role":"companion","life":{"messages":[],"tasks":[],"summary":"没有待办","day_quiet":false}}
    """
    let decoder = JSONDecoder()
    let basic = try decoder.decode(PhoneState.self, from: Data((base + "}").utf8))
    precondition(basic.matches(target) && basic.companion == nil)
    let shared = try decoder.decode(PhoneState.self, from: Data((base + companion).utf8))
    precondition(shared.matches(target) && shared.companion?.tasks.count == 0)
    let mismatch = base + companion.replacingOccurrences(of: "companion", with: "desktop")
    let desktop = try decoder.decode(PhoneState.self, from: Data(mismatch.utf8))
    precondition(!desktop.matches(target))
}
print("Halo endpoint, request scope and model checks passed.")
