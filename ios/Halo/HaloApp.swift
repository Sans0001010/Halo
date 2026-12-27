import SwiftUI

@main
struct HaloApp: App {
    var body: some Scene {
        WindowGroup { HaloConnection() }
    }
}

private let ink = Color(uiColor: .label)
private let paper = Color(uiColor: .systemBackground)
private let mist = Color(uiColor: .secondarySystemBackground)

private struct Ring: View {
    var body: some View {
        ZStack {
            Ellipse().stroke(ink, lineWidth: 2.25).frame(width: 40, height: 29)
            Circle().fill(ink).frame(width: 9, height: 9)
                .padding(3).background(paper, in: Circle()).offset(x: 15, y: -10)
        }
        .rotationEffect(.degrees(-28)).frame(width: 50, height: 50)
        .accessibilityHidden(true)
    }
}

private struct HaloConnection: View {
    @Environment(\.scenePhase) private var phase
    @StateObject private var client = HaloClient()
    @State private var address = ""
    @State private var code = ""
    @State private var tools = false
    @State private var line = ""
    @State private var temporary = false
    @FocusState private var focused: Bool

    var body: some View {
        ZStack {
            paper.ignoresSafeArea()
            VStack(spacing: 0) {
                header
                if client.endpoint == nil {
                    entry
                } else if let check = client.check {
                    approval(check)
                } else if let state = client.state {
                    if let shared = state.companion {
                        ChatPanel(client: client, shared: shared, line: $line,
                                  temporary: temporary, tools: $tools)
                    } else {
                        ScrollView {
                            AudioPanel(client: client, audio: state.audio)
                                .id(state.epoch).frame(maxWidth: 480).padding(24)
                        }
                    }
                } else {
                    Spacer()
                    ProgressView("正在核对连接…")
                    Spacer()
                }
            }
            .opacity(phase == .active ? 1 : 0)
            .accessibilityHidden(phase != .active)
            if phase != .active {
                Text("Halo").font(.title.bold())
            }
        }
        .tint(ink)
        .sheet(isPresented: $tools) {
            UtilityPanel(client: client, line: $line, temporary: $temporary)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
                .opacity(phase == .active ? 1 : 0)
                .accessibilityHidden(phase != .active)
        }
        .onAppear { prepareDemo() }
        .onChange(of: phase, initial: true) { _, newPhase in
            if newPhase == .active {
                client.resume()
                if client.endpoint == nil { prepareDemo() }
            } else if newPhase == .background {
                code = ""
                reset()
                client.suspend()
            }
        }
        .onChange(of: client.endpoint) { _, endpoint in
            if endpoint == nil {
                reset()
                prepareDemo()
            }
        }
        .onChange(of: client.state?.companion != nil) { _, authorized in
            if !authorized { reset() }
        }
        .task {
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
                if phase == .active { client.refresh() }
            }
        }
    }

    private func reset() {
        line = ""
        temporary = false
        tools = false
    }

    private func prepareDemo() {
        #if targetEnvironment(simulator)
        if client.offlineDemo {
            address = HaloDemo.address
            code = HaloDemo.code
        }
        #endif
    }

    @ViewBuilder
    private var header: some View {
        HStack(spacing: 12) {
            Text("Halo").font(.title2.weight(.semibold))
            if client.offlineDemo {
                Text("模拟器 · 离线无声").font(.caption).foregroundStyle(.secondary)
                    .accessibilityIdentifier("offlineDemo")
            } else if let host = client.endpoint {
                Text(host.port == 9866 ? "无声演示" : "已选电脑").font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if client.endpoint != nil {
                if client.showStop { StopButton(client: client) }
                Button { tools = true } label: {
                    Image(systemName: "ellipsis").frame(width: 44, height: 44).contentShape(Rectangle())
                }
                .accessibilityLabel("更多").accessibilityIdentifier("more")
            }
        }
        .padding(.leading, 23).padding(.trailing, 10).frame(minHeight: 56)
        if let notice = client.notice, client.endpoint != nil, notice != client.state?.companion?.messages.last?.a {
            Text(verbatim: notice).font(.callout).foregroundStyle(.secondary)
                .padding(.horizontal, 20).padding(.bottom, 6)
                .accessibilityIdentifier("receipt")
        }
    }

    private var entry: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Ring().padding(.top, 28)
                VStack(alignment: .leading, spacing: 8) {
                    Text(client.offlineDemo ? "演练手机配对" : "连接你的电脑").font(.title.bold())
                    Text(client.offlineDemo
                         ? "已为你填入模拟信息。仅在本机演练，不连接网络或音箱。"
                         : "核对电脑托盘的地址和证书，在电脑上生成一次性配对码。")
                        .foregroundStyle(.secondary)
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text("电脑地址").font(.subheadline.weight(.medium))
                    TextField("https://192.168.1.20:9865/phone", text: $address)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .focused($focused).font(.callout)
                        .disabled(client.offlineDemo).accessibilityIdentifier("address")
                        .inputSurface()
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text("8 位配对码").font(.subheadline.weight(.medium))
                    TextField("输入一次性配对码", text: $code)
                        .keyboardType(.numberPad).textContentType(.oneTimeCode)
                        .focused($focused).monospacedDigit()
                        .autocorrectionDisabled().accessibilityIdentifier("pairCode")
                        .inputSurface()
                }
                if let notice = client.notice {
                    Text(verbatim: notice).font(.callout).accessibilityIdentifier("entryNotice")
                }
                Button {
                    focused = false
                    client.pair(address: address, code: code)
                    if client.endpoint != nil { code = "" }
                } label: {
                    Text("连接并核对").primaryAction()
                }
                .disabled(client.busy || address.isEmpty || !code.isDigits(count: 8))
                .accessibilityIdentifier("pairConnect")
                Text("默认仅限音箱控制。共享对话和普通待办需在电脑上另行允许。")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            .frame(maxWidth: 480).padding(24)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private func approval(_ check: String) -> some View {
        ScrollView {
            VStack(spacing: 20) {
                Ring().padding(.top, 52)
                Text("请核对两端号码").font(.title3.weight(.medium))
                Text(verbatim: check).font(.system(size: 54, weight: .medium, design: .rounded))
                    .tracking(8).monospacedDigit().accessibilityIdentifier("pairCheck")
                Text("号码一致后再允许，不一致请在电脑上拒绝。")
                    .foregroundStyle(.secondary).font(.callout).multilineTextAlignment(.center)
                #if targetEnvironment(simulator)
                if client.offlineDemo {
                    Toggle("另授普通待办和对话", isOn: $client.allowShared)
                        .tint(.gray).padding(.top, 30).accessibilityIdentifier("demoCompanion")
                    Button { client.approveDemo() } label: { Text("模拟电脑核准").primaryAction() }
                        .accessibilityIdentifier("demoApprove")
                }
                #endif
            }
            .frame(maxWidth: 460).padding(24)
        }
    }
}

private extension HaloClient {
    var showStop: Bool {
        canStop && (state?.companion == nil || state?.audio.playback.busy == true || busy)
    }
}

private struct StopButton: View {
    @ObservedObject var client: HaloClient
    var body: some View {
        Button { client.send(.stop) } label: {
            Label("停止", systemImage: "stop.fill")
                .font(.subheadline.weight(.medium)).padding(.horizontal, 14)
                .frame(minHeight: 40).background(mist, in: Capsule())
        }.accessibilityIdentifier("stop")
    }
}

private struct ChatPanel: View {
    @ObservedObject var client: HaloClient
    let shared: SharedState
    @Binding var line: String
    let temporary: Bool
    @Binding var tools: Bool
    @FocusState private var typing: Bool

    private var draft: String { line.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var canSend: Bool { !client.busy && !draft.isEmpty && draft.unicodeScalars.count <= 240 }

    var body: some View {
        VStack(spacing: 0) {
            if shared.messages.isEmpty {
                VStack(spacing: 14) {
                    Ring()
                    Text("想聊点什么？").font(.title2.weight(.semibold))
                        .accessibilityIdentifier("emptyChat")
                    Text("试试「今天第一件事是什么」").font(.subheadline).foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle()).onTapGesture { typing = false }
            } else {
                transcript
            }
            composer
        }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 24) {
                    ForEach(Array(shared.messages.indices), id: \.self) { i in
                        let row = shared.messages[i]
                        HStack {
                            Spacer(minLength: 45)
                            Text(verbatim: row.q)
                                .padding(.horizontal, 16).padding(.vertical, 12)
                                .background(mist, in: RoundedRectangle(cornerRadius: 21, style: .continuous))
                                .accessibilityIdentifier("userMessage-\(i)")
                        }
                        Text(verbatim: row.a).lineSpacing(5)
                            .accessibilityIdentifier("answer-\(i)")
                    }
                    Color.clear.frame(height: 1).id("latest")
                }
                .padding(.horizontal, 22).padding(.top, 24)
            }
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: shared.messages.map(\.q), initial: true) { _, _ in
                proxy.scrollTo("latest", anchor: .bottom)
            }
            .onChange(of: typing) { _, active in
                if active { proxy.scrollTo("latest", anchor: .bottom) }
            }
        }
    }

    private var composer: some View {
        VStack(spacing: 8) {
            HStack(alignment: .bottom, spacing: 7) {
                Button {
                    typing = false
                    tools = true
                } label: {
                    Image(systemName: "plus").font(.title3).frame(width: 44, height: 44)
                        .contentShape(Circle())
                }.accessibilityLabel("工具").accessibilityIdentifier("tools")
                TextField(temporary ? "临时查询" : "给 Halo 发消息", text: $line, axis: .vertical)
                    .lineLimit(1...6).focused($typing).autocorrectionDisabled()
                    .padding(.vertical, 11).accessibilityIdentifier("chatText")
                Button {
                    guard canSend else { return }
                    client.send(.chat(draft, shared.current, temporary))
                    line = ""
                    typing = false
                } label: {
                    Image(systemName: "arrow.up").font(.system(size: 18, weight: .semibold))
                        .frame(width: 36, height: 36)
                        .foregroundStyle(paper).background(ink, in: Circle()).frame(width: 44, height: 44)
                }
                .disabled(!canSend).accessibilityLabel("发送").accessibilityIdentifier("sendChat")
            }
            .padding(5).background(mist, in: RoundedRectangle(cornerRadius: 27, style: .continuous))
            Text(draft.unicodeScalars.count > 240 ? "最多 240 个字" : (temporary ? "临时查询 · 不记入对话" : "本地指令 · 仅处理短句和待办"))
                .font(.caption2).foregroundStyle(.secondary)
        }
        .padding(.horizontal, 15).padding(.top, 10).padding(.bottom, 6).background(paper)
    }
}

private struct UtilityPanel: View {
    enum Section { case options, tasks, audio }
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var client: HaloClient
    @Binding var line: String
    @Binding var temporary: Bool
    @State private var section = Section.options
    @State private var confirmExit = false

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                if section != .options {
                    Button { section = .options } label: {
                        Image(systemName: "chevron.left").frame(width: 40, height: 44)
                    }.accessibilityLabel("返回").accessibilityIdentifier("back")
                }
                Text(section == .tasks ? "待办" : (section == .audio ? "声音" : "工具")).font(.headline)
                Spacer()
                if client.showStop { StopButton(client: client) }
                Button { dismiss() } label: {
                    Image(systemName: "xmark").frame(width: 44, height: 44)
                }.accessibilityLabel("关闭").accessibilityIdentifier("closeTools")
            }
            .padding(.horizontal, 16).padding(.top, 16)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let notice = client.notice {
                        Text(verbatim: notice).foregroundStyle(.secondary).font(.callout)
                    }
                    if section == .tasks, let shared = client.state?.companion {
                        TaskPanel(client: client, shared: shared)
                    } else if section == .audio, let state = client.state {
                        AudioPanel(client: client, audio: state.audio).id(state.epoch)
                    } else {
                        options
                    }
                }.frame(maxWidth: 480, alignment: .leading).padding(24)
            }.scrollDismissesKeyboard(.interactively)
        }
        .background(paper).tint(ink)
        .confirmationDialog(client.offlineDemo ? "断开本次演练？" : "断开只清除手机会话，请先停止播放并在电脑撤销配对。",
                            isPresented: $confirmExit, titleVisibility: .visible) {
            Button("断开连接", role: .destructive) { client.disconnect() }
            Button("继续使用", role: .cancel) {}
        }
    }

    @ViewBuilder
    private var options: some View {
        if client.state?.companion != nil {
            Button { section = .tasks } label: { row("我的待办", "checklist") }
                .accessibilityIdentifier("todayTab")
            Button { section = .audio } label: { row("声音", "speaker.wave.2") }
                .accessibilityIdentifier("soundTab")
            Divider()
            Button {
                line = "今天第一件事是什么"
                dismiss()
            } label: { row("今天第一件事是什么", "text.bubble") }
            .accessibilityIdentifier("firstTask")
            Toggle("临时查询", isOn: $temporary).tint(.gray).frame(minHeight: 44)
                .accessibilityIdentifier("temporary")
            Text("临时查询不会写入会话或更改待办。")
                .foregroundStyle(.secondary).font(.footnote)
            Divider()
        }
        Button { confirmExit = true } label: { row("断开连接", "link") }
            .accessibilityIdentifier("disconnect")
        #if targetEnvironment(simulator)
        if client.offlineDemo {
            Button { client.disconnect("已撤销模拟权限，私人内容已隐藏。") } label: {
                row("模拟电脑撤销配对", "lock")
            }.accessibilityIdentifier("demoRevoke")
        }
        #endif
    }

    private func row(_ name: String, _ symbol: String) -> some View {
        Label(name, systemImage: symbol).frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
    }
}

private struct AudioPanel: View {
    @ObservedObject var client: HaloClient
    let audio: SoundState
    @State private var draft: Double?

    private var blocked: Bool {
        !audio.ready || client.busy || (audio.playback.busy && audio.playback.morning)
    }

    private var level: Binding<Double> {
        Binding(get: { min(Double(audio.limit), draft ?? Double(audio.volume)) },
                set: { draft = $0 })
    }

    var body: some View {
        VStack(spacing: 18) {
            Image(systemName: "hifispeaker").font(.system(size: 36, weight: .light)).padding(.top, 12)
            VStack(spacing: 6) {
                Text(audio.profile.title).font(.title2.weight(.semibold))
                Text(verbatim: audio.alias).foregroundStyle(.secondary)
            }
            Text(verbatim: "\(Int(level.wrappedValue))%")
                .font(.system(size: 56, weight: .regular, design: .rounded)).monospacedDigit()
                .accessibilityIdentifier("volumeValue")
            HStack {
                Button { client.send(.volume(audio.volume - 1)) } label: {
                    Image(systemName: "minus").frame(width: 44, height: 44).background(mist, in: Circle())
                }
                .disabled(audio.volume == 0)
                .accessibilityLabel("降低音量").accessibilityIdentifier("volumeDown")
                Slider(value: level, in: 0...Double(audio.limit), step: 1) { editing in
                    if !editing, let draft {
                        self.draft = nil
                        client.send(.volume(min(audio.limit, Int(draft))))
                    }
                }
                .accessibilityLabel("Halo 音量").accessibilityIdentifier("volumeSlider")
                Button { client.send(.volume(audio.volume + 1)) } label: {
                    Image(systemName: "plus").frame(width: 44, height: 44).background(mist, in: Circle())
                }
                .disabled(audio.volume >= audio.limit)
                .accessibilityLabel("提高音量").accessibilityIdentifier("volumeUp")
            }
            .disabled(blocked)
            Text("仅调节 Halo · 上限 \(audio.limit)%").font(.footnote).foregroundStyle(.secondary)
            if !audio.ready {
                Text(verbatim: audio.reason)
            }
            Text(verbatim: audio.playback.message).font(.callout).accessibilityIdentifier("playbackStatus")
            Button { client.send(.preview) } label: {
                Label("试听一句", systemImage: "play.fill").primaryAction()
            }
            .disabled(blocked || audio.playback.busy || audio.volume == 0)
            .accessibilityIdentifier("preview")
            Button { client.send(.save(audio.profile)) } label: {
                Text("保存当前档").font(.headline).frame(maxWidth: .infinity, minHeight: 48)
                    .background(mist, in: Capsule())
            }
            .disabled(blocked || audio.volume == 0)
            .accessibilityIdentifier("saveProfile")
            Text(audio.saved ? "已保存" : "请用当前音量试听后保存")
                .font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("saveStatus")
            DisclosureGroup("试听内容与音色") {
                Text(verbatim: audio.voice).font(.caption)
                Text(verbatim: audio.phrase)
            }
        }
    }
}

private struct TaskPanel: View {
    @ObservedObject var client: HaloClient
    let shared: SharedState
    @State private var title = ""
    @State private var minutes = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Text(verbatim: shared.summary).foregroundStyle(.secondary)
                Spacer()
                Button(shared.dayQuiet ? "恢复提醒" : "今天别催") { client.send(.quiet(!shared.dayQuiet)) }
                    .frame(minHeight: 44).accessibilityIdentifier("quiet")
            }
            ForEach(shared.tasks.filter { $0.active }) { item in taskRow(item) }
            ForEach(shared.tasks.filter { !$0.active }.suffix(5)) { item in taskRow(item) }
            TextField("添加待办", text: $title).inputSurface().accessibilityIdentifier("newTask")
            HStack {
                Picker("提醒", selection: $minutes) {
                    Text("不提醒").tag(0)
                    Text("10 分钟后").tag(10)
                    Text("30 分钟后").tag(30)
                }
                Spacer()
                Button("添加") {
                    client.send(.add(title, minutes))
                    title = ""
                }
                .buttonStyle(.bordered)
                .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || title.unicodeScalars.count > 100)
                .accessibilityIdentifier("addTask")
            }
        }
        .disabled(client.busy)
    }

    private func taskRow(_ item: PhoneItem) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(verbatim: item.title).font(.headline)
            Text(verbatim: item.label).font(.callout).foregroundStyle(.secondary)
                .accessibilityIdentifier("taskState-" + item.id)
            if let due = item.due, let date = ISO8601DateFormatter().date(from: due) {
                Text(date, style: .relative).font(.caption)
            }
            if !item.reminder.isEmpty { Text(verbatim: item.reminder) }
            if item.active {
                HStack {
                    Button("开始") { client.send(.task(item, .doing)) }
                    Button("稍后 10 分钟") { client.send(.task(item, .later)) }
                        .accessibilityIdentifier("taskLater-" + item.id)
                    Button("完成") { client.send(.task(item, .done)) }
                        .accessibilityIdentifier("taskDone-" + item.id)
                }
                .buttonStyle(.bordered).font(.subheadline)
            }
            Divider().padding(.top, 8)
        }
    }
}

private extension View {
    func inputSurface() -> some View {
        self.padding(.horizontal, 16).frame(minHeight: 52)
            .background(mist, in: RoundedRectangle(cornerRadius: 15, style: .continuous))
    }

    func primaryAction() -> some View {
        self.font(.headline).frame(maxWidth: .infinity, minHeight: 52)
            .foregroundStyle(paper).background(ink, in: Capsule())
    }
}
