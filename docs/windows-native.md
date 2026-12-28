# Halo Windows 应用

双击 `Start.cmd` 或 `release\HaloFlow\Halo.exe`。回车发送，Shift + Enter 换行。Ctrl + N 新建对话，Ctrl + K 搜索，Ctrl + B 切换侧栏。关窗后本机主机继续在托盘运行。双击托盘图标再次打开。`Stop.cmd` 停止个人主机，`Demo.cmd` 和 `StopDemo.cmd` 管理独立的无声版。

## 日常使用

- 输入「今天有什么安排」「十分钟后提醒我喝水」「记住我喜欢早上散步」。同一个对话可接着追问，最近对话与草稿只在当前窗口保存。进入隐私或访客模式、断连、锁屏会清空窗口记录。普通待办和单独添加的记忆由主机保存。见[提醒和记忆](attention.md)。
- 个人版聊天需要启用 GPT。所有通过安全校验的提问都由 GPT 理解意图。连接不可用时暂停，输入留在窗口。默认最多带上本次会话最近三轮相关问答。能否使用主动判断、天气、记忆，可以在「设置」分别管理。见[GPT 与费用](gpt.md)。
- 输入框留空，点右侧波形键。确认后仅在本次前台通话打开默认麦克风。每轮发言最多 8 秒，停顿后提交。Halo 在思考和回答时继续监听，直接开口可以打断。回复结束后约 25 秒内可继续说。挂断、切走或 5 分钟到时结束。GPT 通话可附带上一轮语音回答，开启「直接办理日常事项」后，普通待办可在通话中创建，结果用字幕显示。需要核准的提议才会结束收音并显示一次性核对卡。没有合适音箱时只显示字幕。原始音频不落盘。
- 输入框左下角点「＋ → 声音与手机」。核对实际接线和场景，确认外放后只调整 Halo 的音量。可延迟 5 到 90 秒试听，随时停止。实际听到并确认合适再保存当前档。晨报默认档需另外指定。系统静音、耳机和输出变化会阻止外放，不修改系统总音量。
- 「设置 → 更多工具」可打开生活记录、私人时间线、投递日志和高级账单。手机配对、音色及上限在「声音与手机」底部进入。iPhone 仍使用 [SwiftUI 客户端](../ios/README.md)。晨报演练和情境模拟放在无声版。

## 实现与构建

主窗口、通话、配对、生活工具和无声演示均使用 WinUI 3 与 C#，采用 Mica、SplitView、ContentDialog、系统图标和 Composition 动效。自定义动效尊重 Windows 减少动画设置。Rust 动态库负责回环通信、Windows 音频输入、主机端回声抑制及插话检测、文字与语音费用计算、天气、路由、习惯统计与主动联系策略。Python 主机负责调度、预算、授权、模型适配和外放安全。托盘菜单与静音系统通知直接使用 Windows Shell。

Windows 11 x64 构建环境需要 Rust 稳定版 MSVC 工具链、Visual Studio C++ 构建工具、.NET 8 或兼容 SDK、Windows SDK、Windows App Runtime 2.4 x64 和 Python 3.13。窗口项目使用 Windows App SDK 2.4.0。安装 [Python 依赖](../requirements.txt)，打包图标使用 Pillow。构建和测试从仓库根目录运行。

```powershell
python -B -X utf8 tools/build_windows.py
python -B -X utf8 -m unittest discover -s tests -v
cargo test --locked --release --manifest-path crates/halo-core/Cargo.toml
python -B -X utf8 tools/test_fluent.py
```

`tools/build_windows.py` 检测项目内 `build/toolchain-halo` 或当前进程的 Cargo。构建输出在 `release\HaloFlow`。需要保留该目录的全部文件以及项目主机和运行环境。目录已存在时，构建器改用带时间标记的新目录。托盘和启动脚本优先打开固定目录。兼容启动入口为 `HaloApp.py`。个人版和演示版共用该目录下的 Rust 动态库。更新时请在退出客户端并停止两个主机后保留旧目录，把新目录命名为 HaloFlow。

`tools/test_fluent.py` 需要 Cargo 命令可用，并且已完成前述依赖恢复。测试复制 Rust 源码到临时目录，只给测试构建替换回环端口、凭据根目录和录音输入。Windows 原生窗口与本机主机真实运行，模拟模型、天气、前台切换、麦克风及音箱，截图和结果保存在 `evidence/chat/fluent-日期-时间`。个人版会验证两次插话、挂断、模拟失焦、回执和延迟试听。无声版会触发合成晨报并检查无麦克风访问。真实录音、回声环境及网络延迟需要另行验证。`tests/test_host.py`、`tests/test_morning.py` 覆盖 A01、A02、A04、A06。可在空闲的演示端口设置 `MORNING_TEST_TRAY=1` 运行 `tests/test_lifecycle.py` 检查托盘重启、备份与恢复。

## 回滚

保留需要的草稿，结束通话并退出个人版窗口。完整回退先关闭两个窗口，用当前目录的 `Stop.cmd` 和 `StopDemo.cmd` 停止两个主机，再从升级前的独立源码目录运行 `Start.cmd`。沿用同一 Windows 账户下的档案。旧版云端可能需要重新核对余额。若需另一个数据副本，停止主机后执行 `python house.py backup`，再用 `restore --from-backup` 和未占用的 `--slot` 恢复到新副本。
