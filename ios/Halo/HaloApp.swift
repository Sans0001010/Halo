import SwiftUI

@main
struct HaloApp: App {
    var body: some Scene {
        WindowGroup { HaloConnection() }
    }
}

private let accent = Color(red: 0.07, green: 0.39, blue: 0.34)

private struct HaloConnection: View {
    @Environment(\.scenePhase) private var phase
    @StateObject private var client = HaloClient()
    @State private var address = ""
    @State private var code = ""
    @State private var today = false
    @State private var confirmExit = false
    @FocusState private var focused: Bool

    var body: some View {
        ZStack {
            Color(red: 0.963, green: 0.975, blue: 0.963).ignoresSafeArea()
            VStack(spacing: 0) {
                header
                if let endpoint = client.endpoint {
                    connected(endpoint)
                } else {
                    entry
                }
            }
            .opacity(phase == .active ? 1 : 0)
            .accessibilityHidden(phase != .active)
            if phase != .active {
                Color(uiColor: .systemBackground).ignoresSafeArea()
                Text("Halo").font(.largeTitle.bold()).foregroundStyle(accent)
            }
        }
        .preferredColorScheme(.light)
        .tint(accent)
        .onAppear { prepareDemo() }
        .onChange(of: phase, initial: true) { _, newPhase in
            if newPhase == .active {
                client.resume()
                if client.endpoint == nil { prepareDemo() }
            } else if newPhase == .background {
                code = ""
                today = false
                confirmExit = false
                client.suspend()
            }
        }
        .onChange(of: client.endpoint) { _, endpoint in
            if endpoint == nil {
                today = false
                confirmExit = false
                prepareDemo()
            }
        }
        .task {
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
                if phase == .active { client.refresh() }
            }
        }
    }

    private func prepareDemo() {
        #if targetEnvironment(simulator)
        if client.offlineDemo {
            address = HaloDemo.address
            code = HaloDemo.code
        }
        #endif
    }

    private var header: some View {
        HStack {
            Image(systemName: "circle.dotted.circle.fill").foregroundStyle(accent)
            Text("Halo").font(.system(size: 26, weight: .bold, design: .rounded))
            Spacer()
            if client.offlineDemo {
                Text("模拟器 · 离线无声").font(.caption.bold()).foregroundStyle(accent)
                    .accessibilityIdentifier("offlineDemo")
            } else if let host = client.endpoint {
                Text(host.port == 9866 ? "无声演示" : "电脑音箱").font(.caption.bold())
            }
            if client.endpoint != nil {
                Button("断开") { confirmExit = true }
                    .frame(minHeight: 44).accessibilityIdentifier("disconnect")
            }
        }
        .padding(.horizontal, 18).padding(.vertical, 6)
        .confirmationDialog(client.offlineDemo ? "退出本次模拟连接？" : "断开只清除手机会话，请先停止播放并在电脑撤销配对。",
                            isPresented: $confirmExit, titleVisibility: .visible) {
            Button("断开连接", role: .destructive) { client.disconnect() }
            Button("继续使用", role: .cancel) {}
        }
    }

    private var entry: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text(client.offlineDemo ? "演练手机配对" : "连接家里的电脑").font(.title.bold())
                Text(client.offlineDemo
                     ? "使用预填的模拟地址和配对码。数据仅在当前进程内保留，不访问网络或硬件。"
                     : "请核对电脑托盘显示的地址与证书，在电脑生成一次性配对码。")
                    .foregroundStyle(.secondary)
                VStack(alignment: .leading, spacing: 12) {
                    Text("家庭电脑").font(.headline)
                    TextField("https://192.168.1.20:9865/phone", text: $address)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .disabled(client.offlineDemo).accessibilityIdentifier("address")
                    Text("8 位配对码").font(.headline)
                    TextField("电脑显示的一次性配对码", text: $code)
                        .keyboardType(.numberPad).textContentType(.oneTimeCode)
                        .autocorrectionDisabled().accessibilityIdentifier("pairCode")
                    if let notice = client.notice {
                        Text(verbatim: notice).foregroundStyle(.red).font(.callout)
                            .accessibilityIdentifier("entryNotice")
                    }
                    Button {
                        focused = false
                        client.pair(address: address, code: code)
                        if client.endpoint != nil { code = "" }
                    } label: {
                        Label("连接并核对", systemImage: "lock.shield").font(.headline)
                            .frame(maxWidth: .infinity, minHeight: 40)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(client.busy || address.isEmpty || !code.isDigits(count: 8))
                    .accessibilityIdentifier("pairConnect")
                }
                .focused($focused)
                .textFieldStyle(.roundedBorder)
                .panel()
                Label("默认只允许试听、调音、停止和保存当前档。", systemImage: "speaker.wave.2")
                Label("文字对话与普通待办由电脑单独授权。", systemImage: "lock")
                Label("不请求麦克风或摄像头。", systemImage: "mic.slash")
            }
            .font(.callout).frame(maxWidth: 480).padding(20)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private func connected(_ host: HaloEndpoint) -> some View {
        VStack(spacing: 0) {
            if let notice = client.notice {
                Text(verbatim: notice).font(.callout).foregroundStyle(accent)
                    .padding(.horizontal, 18).padding(.bottom, 6)
                    .accessibilityIdentifier("receipt")
            }
            if let check = client.check {
                approval(check)
            } else {
                if client.canStop {
                    HStack {
                        if let shared = client.state?.companion {
                            Button("声音") { today = false }
                                .fontWeight(today ? .regular : .bold).frame(minHeight: 44)
                                .accessibilityIdentifier("soundTab")
                            Button("今天") { today = true }
                                .fontWeight(today ? .bold : .regular).frame(minHeight: 44)
                                .accessibilityHint(shared.summary).accessibilityIdentifier("todayTab")
                        } else {
                            Text("仅试听").font(.subheadline)
                        }
                        Spacer()
                        Button {
                            client.send(.stop)
                        } label: {
                            Label("停止", systemImage: "stop.fill").frame(minHeight: 32)
                        }
                        .buttonStyle(.bordered).tint(.red)
                        .accessibilityIdentifier("stop")
                    }.padding(.horizontal, 20)
                }
                if let state = client.state {
                    ScrollView {
                        VStack(spacing: 16) {
                            if today, let shared = state.companion {
                                TodayPanel(client: client, shared: shared)
                            } else {
                                AudioPanel(client: client, audio: state.audio)
                                    .id(state.epoch)
                            }
                            #if targetEnvironment(simulator)
                            if client.offlineDemo {
                                Button("模拟电脑撤销配对") {
                                    client.disconnect("已撤销模拟权限，私人内容已隐藏。")
                                }
                                .frame(minHeight: 44)
                                .accessibilityIdentifier("demoRevoke")
                            }
                            #endif
                        }
                        .frame(maxWidth: 480).padding(18)
                    }
                    .scrollDismissesKeyboard(.interactively)
                } else {
                    Spacer()
                    ProgressView("正在核对连接…")
                    Text(verbatim: host.origin).font(.caption).foregroundStyle(.secondary).padding()
                    Spacer()
                }
            }
        }
    }

    private func approval(_ check: String) -> some View {
        ScrollView {
            VStack(spacing: 18) {
                Text("核对两端号码").font(.title2.bold())
                Text(verbatim: check).font(.system(size: 42, weight: .bold, design: .rounded))
                    .monospacedDigit().foregroundStyle(accent).accessibilityIdentifier("pairCheck")
                Text("两端号码一致后再允许，号码不同请在电脑拒绝。").foregroundStyle(.secondary)
                #if targetEnvironment(simulator)
                if client.offlineDemo {
                    Toggle("另授普通待办和对话", isOn: $client.allowShared)
                        .accessibilityIdentifier("demoCompanion")
                    Button("模拟电脑核准") { client.approveDemo() }
                        .buttonStyle(.borderedProminent).controlSize(.large)
                        .accessibilityIdentifier("demoApprove")
                }
                #endif
            }
            .panel().padding(20)
        }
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
        VStack(alignment: .leading, spacing: 16) {
            Text(audio.profile.title).font(.title2.bold())
            Text(verbatim: audio.alias).foregroundStyle(.secondary)
            if !audio.ready {
                Text(verbatim: audio.reason).foregroundStyle(.red)
            }
            HStack {
                Text("Halo 音量").font(.subheadline)
                Text("\(Int(level.wrappedValue))%").monospacedDigit().font(.largeTitle.bold())
                    .accessibilityIdentifier("volumeValue")
                Spacer()
                Text("上限 \(audio.limit)%").font(.caption)
            }
            HStack {
                Button { client.send(.volume(audio.volume - 1)) } label: {
                    Image(systemName: "minus").frame(width: 38, height: 44)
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
                    Image(systemName: "plus").frame(width: 38, height: 44)
                }
                .disabled(audio.volume >= audio.limit)
                .accessibilityLabel("提高音量").accessibilityIdentifier("volumeUp")
            }
            .disabled(blocked)
            Text(verbatim: audio.playback.message).font(.callout).accessibilityIdentifier("playbackStatus")
            Button {
                client.send(.preview)
            } label: {
                Label("试听一句", systemImage: "play.fill").frame(maxWidth: .infinity, minHeight: 38)
            }
            .buttonStyle(.borderedProminent)
            .disabled(blocked || audio.playback.busy || audio.volume == 0)
            .accessibilityIdentifier("preview")
            Button {
                client.send(.save(audio.profile))
            } label: {
                Label("保存当前档", systemImage: "checkmark.circle").frame(maxWidth: .infinity, minHeight: 34)
            }
            .buttonStyle(.bordered)
            .disabled(blocked || audio.volume == 0)
            .accessibilityIdentifier("saveProfile")
            Text(audio.saved ? "已保存" : "请用当前音量试听后保存")
                .font(.caption).foregroundStyle(.secondary).accessibilityIdentifier("saveStatus")
            DisclosureGroup("试听内容与音色") {
                Text(verbatim: audio.voice).font(.caption)
                Text(verbatim: audio.phrase)
            }
        }
        .panel()
    }
}

private struct TodayPanel: View {
    @ObservedObject var client: HaloClient
    let shared: SharedState
    @State private var line = ""
    @State private var title = ""
    @State private var minutes = 0
    @State private var temporary = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(verbatim: shared.summary).font(.headline)
                Spacer()
                Button(shared.dayQuiet ? "恢复提醒" : "今天别催") { client.send(.quiet(!shared.dayQuiet)) }
                    .frame(minHeight: 44).accessibilityIdentifier("quiet")
            }
            ForEach(shared.tasks.filter { $0.active }) { item in taskRow(item) }
            ForEach(shared.tasks.filter { !$0.active }.suffix(5)) { item in taskRow(item) }
            VStack(alignment: .leading, spacing: 12) {
                Text("添加待办").font(.headline)
                TextField("想做的一件事", text: $title).textFieldStyle(.roundedBorder)
                    .accessibilityIdentifier("newTask")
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
                    .disabled(!valid(title, max: 100)).accessibilityIdentifier("addTask")
                }
            }.panel()
            conversation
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
            if !item.reminder.isEmpty { Text(verbatim: item.reminder).foregroundStyle(accent) }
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
        }.panel()
    }

    private var conversation: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("文字对话").font(.headline)
            ForEach(Array(shared.messages.suffix(6).indices), id: \.self) { i in
                let row = shared.messages[i]
                Text(verbatim: row.q).font(.callout).foregroundStyle(.secondary)
                Text(verbatim: row.a)
            }
            TextField("输入短句", text: $line).textFieldStyle(.roundedBorder)
                .accessibilityIdentifier("chatText")
            Toggle("本次不记，仅查询", isOn: $temporary)
            HStack {
                Button("第一件事？") { client.send(.chat("今天第一件事是什么", shared.current, temporary)) }
                    .accessibilityIdentifier("firstTask")
                Spacer()
                Button("提交") {
                    client.send(.chat(line, shared.current, temporary))
                    line = ""
                }.disabled(!valid(line, max: 240))
            }
            .buttonStyle(.bordered)
        }.panel()
    }

    private func valid(_ text: String, max length: Int) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && text.unicodeScalars.count <= length
    }
}

private extension View {
    func panel() -> some View {
        self.frame(maxWidth: .infinity, alignment: .leading)
            .padding(18)
            .background(.white, in: RoundedRectangle(cornerRadius: 20))
    }
}
