import SwiftUI

@main
struct HaloApp: App {
    var body: some Scene {
        WindowGroup {
            HaloConnection()
        }
    }
}

private struct HaloConnection: View {
    @Environment(\.scenePhase) private var phase
    @State private var input = ""
    @State private var active: HaloEndpoint?
    @State private var error: String?
    @State private var loading = false
    @State private var confirmExit = false
    @FocusState private var focused: Bool
    private let accent = Color(red: 0.07, green: 0.39, blue: 0.34)

    var body: some View {
        ZStack {
            Color(red: 0.963, green: 0.975, blue: 0.963).ignoresSafeArea()
            if let endpoint = active {
                connected(endpoint)
            } else {
                entry
            }
            if phase != .active {
                Color(uiColor: .systemBackground).ignoresSafeArea()
                Text("Halo").font(.largeTitle.bold()).foregroundStyle(accent)
            }
        }
        .preferredColorScheme(.light)
        .tint(accent)
    }

    private var entry: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                VStack(alignment: .leading, spacing: 14) {
                    ZStack {
                        Circle().stroke(accent.opacity(0.22), lineWidth: 1)
                        Circle().inset(by: 8).stroke(accent, lineWidth: 2)
                        Circle().inset(by: 18).fill(accent.opacity(0.15))
                        Circle().fill(.orange).frame(width: 12, height: 12).offset(x: 23, y: -20)
                    }
                    .frame(width: 78, height: 78)
                    .accessibilityHidden(true)
                    Text("Halo").font(.system(size: 40, weight: .semibold, design: .rounded))
                    Text("连接家里的电脑").font(.title2.bold())
                    Text("在电脑托盘开启 iPhone 局域网 HTTPS 后，核对并输入显示的完整手机地址。")
                        .foregroundStyle(.secondary)
                }
                VStack(alignment: .leading, spacing: 16) {
                    Text("手机入口").font(.headline)
                    TextField("https://192.168.1.20:9865/phone", text: $input)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focused)
                        .submitLabel(.go)
                        .onSubmit(connect)
                        .padding(12)
                        .background(.black.opacity(0.04), in: RoundedRectangle(cornerRadius: 12))
                        .accessibilityLabel("电脑托盘显示的手机 HTTPS 地址")
                    if let error {
                        Text(error).foregroundStyle(.red).font(.callout)
                    }
                    Button(action: connect) {
                        Label("连接并核对配对码", systemImage: "lock.shield")
                            .font(.headline)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(input.isEmpty)
                }
                .padding(20)
                .background(.white, in: RoundedRectangle(cornerRadius: 22))
                VStack(alignment: .leading, spacing: 10) {
                    Label("仅连接你确认的内网地址", systemImage: "house")
                    Label("手机仅用文字和按钮，不请求音视频", systemImage: "mic.slash")
                    Label("配对范围和撤销操作由电脑端管理", systemImage: "desktopcomputer")
                }
                .font(.callout)
                .foregroundStyle(.secondary)
            }
            .frame(maxWidth: 460)
            .padding(24)
            .padding(.top, 20)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private func connected(_ endpoint: HaloEndpoint) -> some View {
        VStack(spacing: 0) {
            HStack {
                Label(endpoint.port == 9866 ? "无声演示" : "电脑音箱", systemImage: "lock")
                    .font(.subheadline.weight(.medium))
                Spacer()
                Button("退出手机页") { confirmExit = true }
                    .frame(minHeight: 44)
            }
            .padding(.horizontal, 18)
            Divider()
            HaloWebView(endpoint: endpoint) { message in
                guard active == endpoint else { return }
                loading = false
                if let message {
                    error = message
                    active = nil
                }
            }
            .overlay {
                if loading { ProgressView("正在建立可信连接…").padding().background(.regularMaterial, in: Capsule()) }
            }
        }
        .confirmationDialog("退出会关闭本机网页。若仍在播放，请先按停止，并在电脑端撤销配对。",
                            isPresented: $confirmExit, titleVisibility: .visible) {
            Button("退出手机页") { active = nil; loading = false }
            Button("继续使用", role: .cancel) {}
        }
    }

    private func connect() {
        focused = false
        guard let endpoint = HaloEndpoint(input) else {
            error = "请使用托盘给出的内网 IPv4 地址，端口 9865 或 9866，以 /phone 结尾，不附加参数。"
            return
        }
        error = nil
        loading = true
        active = endpoint
    }
}
