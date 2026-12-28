<div align="center">
  <img src="web/halo.png" alt="Halo" width="96">
  <h1>Halo</h1>
  <p>中文优先的个人 AI 管家 · Windows 11 本地主机与 iPhone 随身端</p>
  <a href="docs/windows-native.md">Windows 应用</a> · <a href="docs/attention.md">主动提醒与记忆</a> · <a href="docs/gpt.md">GPT 与语音</a> · <a href="docs/life.md">生活与待办</a> · <a href="ios/README.md">连接手机</a> · <a href="LICENSE">MIT</a>
</div>

![晨光山谷](web/valley.svg)

Halo 0.6 是一个本地开发版。[Windows 桌面应用](docs/windows-native.md) 采用 WinUI 3、Fluent 2 与 Rust 核心，个人版和无声版共用同一个程序，[iPhone 随身端](ios/README.md) 使用 SwiftUI。两端的界面都由应用控件绘制。Python 主机在电脑上处理晨报、语音、音箱档案和授权。手机配对后可以遥控试听、调音、停止和保存，另行授权后可以共享普通待办。

## 从对话开始

配置好本机运行环境后，双击 `Start.cmd` 或 `release\HaloConnect\Halo.exe`。要先体验应用内提醒，可用 `Demo.cmd` 打开独立无声版，在对话里输入「十秒后提醒我喝水」。无需模型或云账户。

- 个人版的主管家是一条持续保存的会话。关闭窗口或重启后可继续聊，向上翻到顶部可查看更早的消息。原文和摘要在本机加密保存，后台主动判断不读取聊天原文。
- 侧栏保留主管家、健康、家、成长和设置。点主管家标题可以打开子会话。个人版可在机主单独授权后[连接 Oura 和 TP-LINK](docs/connections.md)。
- 个人版启用 GPT 后，每次对话先交给 GPT 理解。输入「明天下午三点提醒我去拿快递」「每隔两个小时提醒我起来活动一下」或「记住我喜欢早上散步」。提醒卡片可直接完成、稍后或选择「今天别催」。[主动提醒与记忆](docs/attention.md)说明了追问、过期、记忆分享和遗忘规则。
- 在「设置 → 主动提醒与记忆」选择电脑状态、主动聊天和是否允许外放。GPT 可以在关窗后按互动习惯判断要不要联系你。开启「接续主会话」后，打开「成长 → 管理线索」可查看、更正或忘记从主管家对话提炼的线索。详见[主动联系与记忆](docs/attention.md)。
- 输入框留空时点「语音通话」，开始后，Halo 在前台听你说话。回答过程中可以直接插话，切到后台会结束。音箱未就绪时只显示字幕。已委托的日常事项可以在通话中办完，须核准的操作会结束收音并回到窗口核对。
- 「设置 → GPT 与语音」可启用 [OpenAI 文字问答和实时语音](docs/gpt.md)。可选择沿用平台额度控制和本机月度预算，或手动核对余额。在「设置 → 主动提醒与记忆」中开启「直接办理日常事项」，明确交代的普通待办、提醒、记忆及持续跟进可以直接执行。每条长期记忆默认仅保存在本机。

要试声音控制，点输入框左下角的加号，选「声音与手机」。关掉窗口后主机仍在托盘运行。如需停止提醒和主机，选择托盘的「停止并退出」。详见[使用和构建说明](docs/windows-native.md)。

## 首次配置无声演示

在 Windows 11 x64 上使用 Python 3.13。核对[依赖](requirements.txt) 后可在项目目录使用独立虚拟环境。先按[构建说明](docs/windows-native.md)配置 Rust、.NET 与 Windows App Runtime。以下命令会创建虚拟环境，安装图标打包依赖，构建应用并启动无声版。可选的模型、HTTPS 和测试依赖另见下文。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install Pillow==10.4.0
.\.venv\Scripts\python.exe -B -X utf8 tools/build_windows.py
.\.venv\Scripts\python.exe -B -X utf8 house.py start --demo
```

无声版从「设置 → 演示中心」进入晨报和情境演练。打包后的客户端仍需要项目里的 Python 主机和本地运行环境。

| 操作 | 在配置好依赖的环境下使用 |
|---|---|
| 个人版、重启、停止 | `Start.cmd`、`Restart.cmd`、`Stop.cmd` |
| 无声版、停止 | `Demo.cmd`、`StopDemo.cmd` |
| 使用指定 Python | `python -B -X utf8 house.py start`，另有 `status`、`restart` 和 `stop`，演示版追加 `--demo` |
| 备份和恢复 | 停止后运行 `python house.py backup`，随后可用 `python house.py restore --from-backup 备份编号 --slot check1` 恢复到全新副本 |

个人版只监听回环地址的 8865 端口，演示版为 8866。局域网授权入口在「声音与手机 → 手机配对」。在「设置 → 声音与手机」选择并确认独立外放，试听并保存后，开启「朗读回复」可自动朗读新聊天回复。音箱按设备标识固定，允许 Windows 默认使用其他设备，不会跟随切换。初次试听从应用音量 3% 开始，不解除系统静音。若耳机和音箱共享物理插孔，系统可能无法区分，务必先核对实际接线。

## 运行 iPhone 原生应用

[Halo iOS](ios/README.md) 使用 SwiftUI 和 URLSession，部署目标为 iOS 18.4。手机原生控件直接调用主机的 JSON 接口。日常遥控只有试听、调音、停止和保存权限，接续本地指令和普通待办须在电脑核准时单独勾选。

- 在 [GitHub Actions 工作流](.github/workflows/iphone.yml) 手动选择 `simulator` 模式，标准 macOS 运行器会选择可用的 iPhone、启动 Apple 模拟器并执行 XCUITest。截图见该次运行的 `Halo-Simulator` 附件。只用合成数据，不连接家庭主机，也不需要 Apple 开发者账号。
- 有 Mac 时可在 Xcode 运行 Halo 方案，加入 `-HaloSimulatorDemo` 参数进入同样的离线演练。模拟器测试与真机测试分开记录。GitHub 托管运行器提供自动化和截图，无法在 Windows 上实时点击它的屏幕。
- `device` 模式保留按需构建设备包的能力。该模式只编译未签名的 iPhoneOS IPA，不安装和发布。实机连接前分别核对开发签名、家庭内网地址和证书信任。仅由机主主动开启 HTTPS，监听最长 30 分钟，配对最长 20 分钟。电脑需要 cryptography，离线二维码可选 opencv-python。

## 可选功能与边界

- [普通话语音](docs/speech-models.md) 使用 MeloTTS 和 SenseVoiceSmall。需要 NumPy、SciPy 和 ONNX Runtime。手动授权后可进行最长 8 秒的前台输入，原始音频不写入 Halo 数据库。短句可能误识别，转写需要核对。紧急停止使用按钮。
- 电脑端可选 [Qwen3-0.6B](https://modelscope.cn/models/Qwen/Qwen3-0.6B) 和 PyTorch CPU。普通对话最多参考最近三轮问答，输出不执行操作。模型放在项目相邻的 `Halo-Models/qwen` 目录。`python tools/text_files.py` 默认只检查本地文件，明确需要获取公开数据后才使用 `--fetch-missing`，下载需要 requests 和约 1.52 GB 存储空间。
- [十四个生活模块](docs/life.md) 支持单独暂停。私人记录和设置由当前 Windows 账户的 DPAPI 保护。数据保存在 `%LOCALAPPDATA%\Halo`。不应提交数据库、证书、音视频、真实账户或授权链接。
- 个人版可在「健康」开启 [Oura 静默起床观察](docs/connections.md)，本机记录到达延迟和误判反馈。[情境和相机演练](docs/senses.md) 使用模拟事件与合成画面。真实睡眠和画面不会触发晨报、GPT 请求或外发。[开放平台](docs/platform.md) 演练插件权限、预算和回滚。
- [隔离测试](tests) 使用临时数据库与模拟设备。安装对应测试依赖后运行 `python -B -X utf8 -m unittest discover -s tests -v`。旧网页的兼容性测试需要 Playwright 和本机 Chrome、Edge 或 Chromium。运行原生应用无需浏览器。模型缺失时部分用例会跳过。`python -B -X utf8 tools/soak.py` 加速回放合成的一天。

## 许可证

Halo 自有源码按 [MIT](LICENSE) 许可开放。外部组件、模型和词表保留各自许可。仓库只提供源码、图标、测试和文档，不分发模型权重、个人数据或签名证书。
