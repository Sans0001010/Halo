#if targetEnvironment(simulator)
import Foundation

/// Simulator-only fixtures. Zero sockets, device I/O, persistence or cloud access.
final class HaloDemo {
    static let address = "https://192.168.1.20:9866/phone"
    static let code = "12345678"
    static let check = "2468"

    private var approved = false
    private var companion = false
    private var deadline: Date?
    private var approvalDeadline: Date?
    private var volume = 3
    private var tested: Int?
    private var saved: Int?
    private var status = "尚未试听"
    private var tasks = [PhoneItem(id: "lesson", title: "练十五分钟口语", version: 1, label: "待开始",
                                   due: nil, reminder: "", active: true)]
    private var messages: [SharedState.Message] = []
    private var quiet = false
    private var target: String? = "lesson"
    private var epoch = UUID().uuidString

    func begin() {
        approved = false
        companion = false
        tested = nil
        deadline = nil
        approvalDeadline = Date().addingTimeInterval(90)
        volume = saved ?? 3
        status = "尚未试听"
    }

    func approve(extra: Bool) throws {
        guard !approved, let until = approvalDeadline, until > Date() else { throw PhoneError.expired }
        approved = true
        companion = extra
        approvalDeadline = Date().addingTimeInterval(1200)
    }

    func revoke() {
        approved = false
        companion = false
        deadline = nil
        approvalDeadline = nil
        tested = nil
        epoch = UUID().uuidString
    }

    private func transition(_ item: PhoneItem, _ change: PhoneCommand.Change) throws {
        guard let index = tasks.firstIndex(where: { $0.id == item.id && $0.version == item.version && $0.active })
        else { throw PhoneError.rejected("该任务已更新，请先核对。") }
        var due: String?
        let label: String
        switch change {
        case .doing: label = "进行中"
        case .later:
            label = "稍后"
            due = ISO8601DateFormatter().string(from: Date().addingTimeInterval(600))
        case .done: label = "已完成"
        case .cancel: label = "已取消"
        }
        tasks[index] = PhoneItem(id: item.id, title: item.title, version: item.version + 1, label: label,
                                 due: due, reminder: "", active: change != .done && change != .cancel)
        target = item.id
    }

    func execute(_ command: PhoneCommand) throws -> PhoneState? {
        guard let until = approvalDeadline, until > Date() else { throw PhoneError.expired }
        guard approved else { return nil }
        guard companion || !command.requiresCompanion else { throw PhoneError.expired }
        if let end = deadline, end <= Date() {
            deadline = nil
            status = "模拟播放完成"
        }
        var reply: String?
        switch command {
        case .state: break
        case .pair: throw PhoneError.invalid
        case .preview:
            guard deadline == nil, volume > 0 else { throw PhoneError.rejected("请先核对音量和播放状态。") }
            deadline = Date().addingTimeInterval(8)
            tested = volume
            status = "模拟播放中"
        case .volume(let level):
            guard (0...20).contains(level) else { throw PhoneError.rejected("演示上限为 20%。") }
            volume = level
            if level == 0 { deadline = nil; status = "已停止" }
            if deadline != nil { tested = volume }
        case .stop:
            deadline = nil
            status = "已停止"
            epoch = UUID().uuidString
        case .save(let profile):
            guard profile == .open, volume > 0, tested == volume else {
                throw PhoneError.rejected("请先用当前音量试听，再保存本档。")
            }
            saved = volume
        case .task(let item, let change): try transition(item, change)
        case .quiet(let enabled): quiet = enabled
        case .add(let title, let minutes):
            let id = UUID().uuidString
            let due = minutes > 0 ? ISO8601DateFormatter().string(from: Date().addingTimeInterval(Double(minutes * 60))) : nil
            tasks.append(PhoneItem(id: id, title: title, version: 1, label: "待开始", due: due,
                                   reminder: "", active: true))
            target = id
        case .chat(let text, let item, let temporary):
            if text == "今天第一件事是什么" {
                reply = tasks.first(where: { $0.active })?.title ?? "还没有待办。"
            } else if temporary {
                reply = "这次只查询，不会改变模拟待办。"
            } else if text == "今天别催" {
                quiet = true
                reply = "今天不再追问。"
            } else if let item, ["稍后", "十分钟后再叫我", "完成"].contains(text) {
                try transition(item, text == "完成" ? .done : .later)
                reply = text == "完成" ? "已完成。" : "已延后十分钟。"
            } else {
                reply = "离线演练只处理示例短句，可以用下方按钮修改模拟待办。"
            }
            if !temporary, let reply { messages.append(SharedState.Message(q: text, a: reply)) }
        }
        let remaining = Int(ceil(max(deadline?.timeIntervalSinceNow ?? 0, 0)))
        let playback = SoundState.Playback(state: deadline == nil ? "idle" : "playing",
                                           message: status, morning: false, remaining: remaining)
        let audio = SoundState(profile: .open, alias: "电脑房模拟音箱", ready: true, reason: "",
                               saved: saved == volume, volume: volume, limit: 20, phrase: "早上好，这是卧室试听。",
                               voice: "模拟 · 无声音", playback: playback)
        let summary = "还剩 \(tasks.filter { $0.active }.count) 项待办"
        let life = companion ? SharedState(tasks: tasks, messages: Array(messages.suffix(40)),
                                           summary: summary, dayQuiet: quiet, target: target) : nil
        return PhoneState(audio: audio, epoch: epoch, demo: true, role: companion ? "companion" : nil,
                          life: life, result: PhoneState.ResultInfo(reply: reply))
    }
}
#endif
