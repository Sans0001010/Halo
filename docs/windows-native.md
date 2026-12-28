# Halo Windows 应用

双击 `Start.cmd` 或 `release\HaloFluent\Halo.exe`。回车发送，Shift + Enter 换行。Ctrl + N 新建对话，Ctrl + K 搜索，Ctrl + B 切换侧栏。关窗后本机主机继续在托盘运行。双击托盘图标再次打开。`Stop.cmd` 停止个人主机，`Demo.cmd` 和 `StopDemo.cmd` 管理独立的无声版。

## 日常使用

- 输入「今天有什么安排」「十分钟后提醒我喝水」「记住我喜欢早上散步」。同一个对话可接着追问，最近对话与草稿只在当前窗口保存。进入隐私或访客模式、断连、锁屏会清空窗口记录。普通待办和单独添加的记忆由主机保存。见[提醒和记忆](attention.md)。
- 点击模型名切换本机或 GPT。GPT 模式不可用时会提示原因。模型文字问答最多带上同一模型最近三轮。能否使用主动判断、天气、记忆，可以在「设置」分别管理。见[GPT 与费用](gpt.md)。
- 输入框留空，点右侧波形键。确认后仅在本次前台通话打开默认麦克风。每轮发言最多 8 秒，停顿后提交。回答时麦克风关闭，按轮次交谈。挂断、切走或 5 分钟到时结束。GPT 通话可附带上一轮语音回答，不执行工具和指令。没有合适音箱时可选择只看字幕。原始音频不落盘。
- 输入框左下角点「＋ → 声音与手机」。核对实际接线和场景，确认外放后只调整 Halo 的音量。可延迟 5 到 90 秒试听，随时停止。实际听到并确认合适再保存当前档。晨报默认档需另外指定。系统静音、耳机和输出变化会阻止外放，不修改系统总音量。
- 「设置 → 更多工具」可打开生活记录、私人时间线、投递日志和高级账单。手机配对、音色及上限在「声音与手机」底部进入。iPhone 仍使用 [SwiftUI 客户端](../ios/README.md)。晨报演练和情境模拟放在无声版。

## 实现与构建

主窗口和通话使用 WinUI 3 与 C#，采用 Mica、SplitView、ContentDialog、系统图标和 Composition 动效。自定义动效尊重 Windows 减少动画设置。Rust 动态库负责回环通信、Windows 音频输入、天气、路由、习惯统计与主动联系策略。Python 主机负责调度、预算、授权、模型适配和外放安全。Qt 负责独立扩展工具和无声演示。主窗口没有使用浏览器控件。

Windows 11 x64 构建环境需要 Rust 稳定版 MSVC 工具链、Visual Studio C++ 构建工具、.NET 8 或兼容 SDK、Windows SDK、Windows App Runtime 2.4 x64 和 Python 3.13。窗口项目使用 Windows App SDK 2.4.0。安装 [Python 依赖](../requirements.txt)，打包使用 PyInstaller 6.16。构建和测试从仓库根目录运行。

```powershell
python -B -X utf8 tools/build_windows.py
python -B -X utf8 -m unittest discover -s tests -v
cargo test --locked --release --manifest-path crates/halo-core/Cargo.toml
python -B -X utf8 tools/test_fluent.py
```

`tools/build_windows.py` 检测项目内 `build/toolchain-halo` 或当前进程的 Cargo。构建输出在 `release\HaloFluent` 和 `release\HaloCompanion`。保留两个目录的全部文件以及项目主机和运行环境。目录已存在时，构建器改用带时间标记的新目录。托盘和启动脚本优先打开固定目录。源码回退入口为 `HaloApp.py`。个人版需要先构建 Rust 动态库。

`tools/test_fluent.py` 需要 Cargo 命令可用，并且已完成前述依赖恢复。测试复制 Rust 源码到临时目录，只给测试构建替换回环端口、凭据根目录和录音输入。Windows 原生窗口与本机主机真实运行，模拟模型、天气、麦克风及音箱，截图和结果保存在 `evidence/chat/fluent-日期-时间`。录音的前台校验和真实硬件表现需要另行验证。`tests/test_host.py`、`tests/test_morning.py` 覆盖 A01、A02、A04、A06。可在空闲的演示端口设置 `MORNING_TEST_TRAY=1` 运行 `tests/test_lifecycle.py` 检查托盘重启、备份与恢复。

## 回滚

保留需要的草稿，结束通话并退出个人版窗口。仅回退界面时打开之前保留的客户端。完整回退先用当前目录的 `Stop.cmd` 停止个人主机，再从升级前的独立源码目录运行 `Start.cmd`。沿用同一 Windows 账户下的档案。旧版云端可能需要重新核对余额。若需另一个数据副本，停止主机后执行 `python house.py backup`，再用 `restore --from-backup` 和未占用的 `--slot` 恢复到新副本。
