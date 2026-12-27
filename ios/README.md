# Halo · iPhone 原生客户端

随身端使用 **SwiftUI 控件** 完成配对、试听、调音、停止、保存、文字对话和普通待办。连接 Windows 主机时由 `URLSession` 调用本地 JSON 接口。界面编译进 App，不加载网页或脚本。本工程的 iOS 部署目标为 18.4，只依赖 Apple 系统框架。

## 使用界面

只授权音箱控制时，进入声音页，手机不会收到聊天或待办内容。单独批准共享后默认显示对话。消息由电脑的本地短句和待办规则处理，手机不会访问电脑的自由问答模型或私人时间线。

- 点底部加号或右上角「更多」打开工具。可查看待办和声音，切换「临时查询」，或填入「今天第一件事是什么」。填入后还需点上箭头才提交。
- 文字输入框最多自动展开六行，每次最多 240 字。「临时查询」不会把短句写入会话或修改待办。
- 播放期间，顶部和工具页均提供「停止」。断开连接在「更多」里。界面随系统切换浅色与深色，离开前台隐藏私人内容。

## 先用 Apple 的 iPhone Simulator

[离线演练](Halo/HaloDemo.swift) 使用主应用的[同一套原生控件](Halo/HaloApp.swift)。模拟服务只在 `targetEnvironment(simulator)` 条件下编译，且须以 `-HaloSimulatorDemo` 参数启动。自动化测试已包含这个参数。演练时不创建网络会话，不连接家庭电脑，不打开麦克风、摄像头或音箱。数据只在当前 App 进程内保留。

手动运行 [iPhone 工作流](../.github/workflows/iphone.yml) 时，选择 `simulator` 会在临时 macOS 环境执行同一项测试。可在该次运行的 `Halo-Simulator` 附件中查看截图。请勿把真实配对资料、用户记录或设备凭据加入测试。

在装有 Xcode 和 iOS 18.4 或更高版本模拟器运行时的 Mac 上打开 `Halo.xcodeproj`，选择 Halo 方案和 iPhone 模拟器。

1. 选 Product → Test 运行 `HaloUITests`。测试报告保留配对、核对号、保存、延后、完成、撤销、双向对话和初始对话页共八张屏幕截图附件。
2. 手动查看时，在 Edit Scheme → Run → Arguments 中添加启动参数 `-HaloSimulatorDemo`，再运行。顶部必须显示「模拟器 · 离线无声」。没有该标识时请不要输入配对资料。
3. 使用预填的模拟地址和 8 位模拟码，点击「连接并核对」。核对号是 2468。保持共享关闭并点「模拟电脑核准」，确认没有聊天输入区和待办入口。先把音量调到 4%，再点「试听一句」，在 8 秒模拟播放中停止并保存。
4. 从「更多」里点「模拟电脑撤销配对」。再次连接，打开「另授普通待办和对话」后核准。检查「想聊点什么？」初始状态。点加号，选「今天第一件事是什么」，点上箭头。应看到发送内容和回复「练十五分钟口语」。从「更多」进入「我的待办」，把该任务延后 10 分钟，再标记为完成。返回工具后进入声音页，音量应保持 4%。撤销后无法访问会话。
5. 可手动新增普通待办、查询第一件事、切换「今天别催」。离线演练支持固定短句，不能验证 Windows 上的真实模型、数据持久化、网络、系统证书或音频链路。

也可以在 Mac 的 `ios` 目录使用下列命令。将示例设备标识替换为本机已安装的 iPhone 模拟器 UDID。测试结果写入新建的临时目录。

```sh
xcrun simctl list devices available
device='替换成模拟器 UDID'
out="$(mktemp -d)" &&
xcodebuild test -project Halo.xcodeproj -scheme Halo \
  -destination "platform=iOS Simulator,id=$device" \
  -parallel-testing-enabled NO -derivedDataPath "$out/DerivedData" \
  -resultBundlePath "$out/Halo.xcresult"
```

## 源码与静态检查

在 Windows 项目根目录运行 `python -B -X utf8 ios/verify_project.py`。它检查 Info.plist、图标、同源接口清单、SwiftUI 控件、模拟器条件编译、应用目标和测试目标。已有 OpenStep 和 Swift 语法解析器时还会检查工程引用及语法树。静态检查无法证明 iOS SDK 编译或安装成功。

[协议检查](Checks/main.swift) 在 Mac 上只使用 Foundation。核对私网地址、请求方法、请求头、配对权限、任务版本和两种响应范围，全程不访问网络。在 `ios` 目录执行。

```sh
out="$(mktemp -d)" &&
xcrun swiftc Halo/HaloEndpoint.swift Checks/main.swift -o "$out/halo-checks" &&
"$out/halo-checks"
```

## 真实手机连接范围，待单独授权

程序不在 iPhone 真机上编译模拟器的核准按钮。使用真实主机前，须先获准使用本人设备、网络和测试签名环境。编译、签名、安装、允许局域网访问和信任证书是不同的操作。

- 在电脑先选择无声演示版，实际音箱另行核验后再使用。托盘「开启 iPhone 局域网 HTTPS…」会展示地址、允许的子网及最长 30 分钟时限。启用会撤销旧配对，Windows 防火墙保持原样。
- 上机前核对「查看公开证书与指纹」显示的地址和 SHA-256。只将公开 `Halo.cer` 通过可信渠道交给自己的 iPhone，切勿复制私钥或整个目录。信任证书会改变系统信任设置。无法核验时停止连接，勿绕过警告。参考 [Apple 手动信任证书说明](https://support.apple.com/zh-cn/102390)。
- 本人确认后，输入电脑托盘显示的完整入口地址，如 `https://192.168.1.20:9866/phone`。`/phone` 仅用来校验地址格式，不会请求该页面。只允许 `10.0.0.0/8`、`172.16.0.0/12` 和 `192.168.0.0/16` 内的 HTTPS IPv4，以及 9865（实际主机）和 9866（无声演示）两个端口。拒绝域名、查询参数、凭据、锚点和重定向。
- 先在电脑生成配对码，120 秒内输入 8 位码，点击「连接并核对」。首次连接时按需允许 iOS 局域网访问。两端 4 位核对号一致后，90 秒内由电脑核准。默认只允许试听、调节 Halo 自身音量、停止与保存当前档。获得额外授权后才显示文字对话和普通待办。配对最多有效 20 分钟。
- [连接层](Halo/HaloClient.swift) 使用临时 URLSession，不缓存 Cookie、凭据或响应。系统校验证书，同源固定路径由[协议层](Halo/HaloEndpoint.swift)限定，电脑端逐次复核权限。进入后台后停止轮询并隐藏内容，返回时先核对会话。通信失败只刷新状态，不自动重发指令。未收到停止回执请从电脑托盘操作。
- 用完先停止，再在电脑选择「关闭局域网并撤销配对」。手机「断开」只清除客户端凭据，不能保证电脑端已停止播放。手机的证书信任由本人在系统设置另行管理。没有安装客户端时仍可在电脑选择延迟试听。


## 可选的 GitHub 手动构建设备包

在仓库的 Actions 中选择 **Halo iPhone · Simulator or unsigned device build**，将模式设为 `device` 后手动运行。可选两种标准的 macOS 环境。每次只把指定提交构建为 arm64 iPhoneOS 设备包。工作流先检查工程，再编译、运行地址和 JSON 接口范围的 Foundation 测试。整个过程不需要也不应上传 Apple 私钥、账号、描述文件或真实手机数据。

成功后从该次运行的 Artifacts 下载 `Halo-iPhone-unsigned`，将压缩包中的 `Halo-unsigned.ipa` 和 `SHA256SUMS.txt` 解到同一目录。使用 Python 3.13 从项目根目录核对，参数替换为实际路径和本次 Actions 摘要中的 64 位 SHA-256。

```powershell
python -B -X utf8 ios/verify_ipa.py "路径/Halo-unsigned.ipa" --sha256 "本次构建的摘要"
```

校验程序会检查压缩包、应用标识、权限字段、可执行文件、arm64 设备平台和未签名状态。产物保存 7 天。仅完成构建时不能直接安装使用，安装前还需要在本人信任的签名工具中完成开发签名，具体方式见[签名选择](../docs/iphone-options.md)。安装授权与内网证书信任分开管理。


如后续需要实机安装，应先确认授权范围，包括要使用的 Apple 账户、开发团队、目标 iPhone、注册设备和安装开发版。获授权后再在 Xcode 的 Signing & Capabilities 选择本人 Team 并将 `local.halo.companion` 换成自己的唯一 Bundle Identifier。工程没有预填团队、密钥或发布配置。Apple 的 [Personal Team 规则](https://developer.apple.com/help/account/basics/about-your-developer-account) 中免费描述文件有效期为 7 天，Xcode 自动签名不能保证免续期。
