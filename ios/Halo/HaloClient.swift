import Foundation
import Combine

/// No trust exceptions, cross-origin redirects or authentication prompts.
private final class ConnectionRules: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        if challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust {
            completionHandler(.performDefaultHandling, nil)
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }
}

@MainActor
final class HaloClient: ObservableObject {
    private struct PairReceipt: Decodable { let token: String }
    private struct PairCheck: Decodable { let pending: Bool; let check: String }
    private struct Rejection: Decodable { let error: String }

    @Published private(set) var endpoint: HaloEndpoint?
    @Published private(set) var state: PhoneState?
    @Published private(set) var check: String?
    @Published private(set) var busy = false
    @Published private(set) var notice: String?
    @Published private(set) var canStop = false

    #if targetEnvironment(simulator)
    private let fixture: HaloDemo? = ProcessInfo.processInfo.arguments.contains("-HaloSimulatorDemo") ? HaloDemo() : nil
    var offlineDemo: Bool { fixture != nil }
    @Published var allowShared = false

    func approveDemo() {
        guard foreground, check == HaloDemo.check, let fixture else { return }
        do {
            try fixture.approve(extra: allowShared)
            send(.state)
        } catch { disconnect("本次模拟核对已过期。") }
    }
    #else
    var offlineDemo: Bool { false }
    #endif

    private var session: URLSession?
    private var token: String?
    private var inFlight: Task<Void, Never>?
    private var sequence = 0
    private var foreground = false

    func pair(address: String, code: String) {
        guard foreground, endpoint == nil, !busy else { return }
        guard let host = HaloEndpoint(address) else {
            notice = "请使用托盘显示的完整内网 HTTPS 地址，以 /phone 结尾。"
            return
        }
        guard code.isDigits(count: 8) else {
            notice = "请输入电脑显示的 8 位配对码。"
            return
        }
        #if targetEnvironment(simulator)
        if let fixture {
            guard address == HaloDemo.address, code == HaloDemo.code else {
                notice = "模拟器只接受预填演练地址和配对码。"
                return
            }
            fixture.begin()
            token = UUID().uuidString
            endpoint = host
            check = HaloDemo.check
            notice = nil
            return
        }
        #endif
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.allowsCellularAccess = false
        config.waitsForConnectivity = false
        config.timeoutIntervalForResource = 9
        session = URLSession(configuration: config, delegate: ConnectionRules(), delegateQueue: nil)
        endpoint = host
        send(.pair(code))
    }

    func resume() {
        foreground = true
        refresh()
    }

    func suspend() {
        foreground = false
        if token == nil {
            disconnect()
        } else {
            cancelRequest()
            check = nil
            state = nil
            notice = nil
        }
    }

    func disconnect(_ message: String? = nil) {
        cancelRequest()
        #if targetEnvironment(simulator)
        fixture?.revoke()
        allowShared = false
        #endif
        session?.invalidateAndCancel()
        session = nil
        endpoint = nil
        state = nil
        token = nil
        check = nil
        notice = message
        canStop = false
    }

    private func cancelRequest() {
        sequence += 1
        inFlight?.cancel()
        inFlight = nil
        busy = false
    }

    func refresh() {
        if foreground, token != nil, inFlight == nil { send(.state) }
    }

    func send(_ command: PhoneCommand) {
        guard foreground, let endpoint else { return }
        if command.requiresCompanion && state?.companion == nil { return }
        if command.requiresEpoch && state == nil { return }

        let poll: Bool
        switch command {
        case .state:
            guard inFlight == nil, token != nil else { return }
            poll = true
        case .stop:
            guard canStop else { return }
            poll = false
        default:
            guard !busy else { return }
            poll = false
        }

        #if targetEnvironment(simulator)
        if let fixture {
            do {
                if let next = try fixture.execute(command) {
                    state = next
                    check = nil
                    canStop = true
                    if !poll { notice = next.result?.reply }
                } else { check = HaloDemo.check }
            } catch PhoneError.rejected(let message) {
                notice = message
            } catch { disconnect("演练会话已失效。") }
            return
        }
        #endif
        guard let session else { return }
        // A stop may overtake any request. Late responses cannot restore stale controls.
        cancelRequest()
        let number = sequence
        let request: URLRequest
        do {
            request = try endpoint.request(command, token: token, epoch: state?.epoch)
        } catch {
            disconnect("请求已过期，请在电脑端重新配对。")
            return
        }
        if !poll {
            busy = true
            notice = nil
        }
        inFlight = Task { [weak self] in
            do {
                let (data, response) = try await session.data(for: request)
                guard let self, number == self.sequence, !Task.isCancelled else { return }
                self.inFlight = nil
                self.busy = false
                guard let http = response as? HTTPURLResponse, http.url == request.url,
                      http.mimeType == "application/json", data.count <= 4_194_304 else {
                    throw PhoneError.invalid
                }
                if [401, 403, 423].contains(http.statusCode) { throw PhoneError.expired }
                let decoder = JSONDecoder()
                if [400, 409].contains(http.statusCode), let response = try? decoder.decode(Rejection.self, from: data) {
                    throw PhoneError.rejected(String(response.error.prefix(120)))
                }
                guard http.statusCode == 200 else { throw PhoneError.invalid }
                if case .pair = command {
                    let receipt = try decoder.decode(PairReceipt.self, from: data)
                    guard receipt.token.isCredential else { throw PhoneError.invalid }
                    self.token = receipt.token
                    self.refresh()
                } else if let waiting = try? decoder.decode(PairCheck.self, from: data) {
                    guard poll, !self.canStop, waiting.pending, waiting.check.isDigits(count: 4) else {
                        throw PhoneError.invalid
                    }
                    self.check = waiting.check
                } else {
                    let snapshot = try decoder.decode(PhoneState.self, from: data)
                    guard snapshot.matches(endpoint) else { throw PhoneError.invalid }
                    self.check = nil
                    self.canStop = true
                    self.state = snapshot
                    if !poll { self.notice = snapshot.result?.reply }
                }
            } catch {
                guard let self, number == self.sequence, !Task.isCancelled else { return }
                self.inFlight = nil
                self.busy = false
                switch error {
                case PhoneError.expired:
                    self.disconnect("配对失效或电脑已锁定。请在电脑核对后重新配对。")
                case PhoneError.rejected(let explanation):
                    if self.token == nil { self.disconnect(explanation) }
                    else { self.notice = explanation }
                default:
                    self.state = nil
                    self.check = nil
                    if self.token == nil {
                        self.disconnect("无法核对配对结果。请检查局域网权限、电脑地址和证书信任。")
                    } else {
                        self.notice = "连接中断，操作结果待核实。只刷新状态，不重发指令。请在电脑确认是否已停止。"
                    }
                }
            }
        }
    }
}
