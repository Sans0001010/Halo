# Halo 连接 iPhone

**只想在卧室拿起手机就用，建议在 Safari 把 Halo 添加到主屏幕。** 这条路径无需打包 App、登录开发者账号或定期重签。主屏幕图标可以一直保留，连接仍受电脑端的临时配对限制。电脑和手机要在同一个可信家庭网络，电脑需保持运行。

这里同时提供 SwiftUI 原生客户端源码，供有 Mac 和受支持 iPhone 的主人自行评估。Windows 可检查工程、图标、源码与资源清单。GitHub Actions 可以使用 Xcode 编译 iPhone 真机版。构建生成未签名 IPA，安装签名、手机局域网授权和实际连接测试需另行完成。

## 第一次用网页 App

1. 在电脑启动 `Demo.cmd` 可试无声模拟音箱。使用已校准的真实电脑音箱需启动 `Start.cmd` 并先核对所选输出。没有手机或暂时不想调整手机信任设置时，可直接用电脑端延迟试听。
2. 在 Halo 托盘选「开启 iPhone 局域网 HTTPS…」。查看将开放的地址、子网与时长。本人同意后才开启，监听最长 30 分钟，开启会撤销上次配对。Windows 防火墙保持原样。
3. 从「查看公开证书与指纹」核对地址及 SHA-256。只把公开的 `Halo.cer` 通过可信方式交给自己的 iPhone，切勿复制私钥或整个目录。信任根证书会改变这部手机的系统信任范围。先将手机显示的根证书指纹与电脑逐字核对，确认接受影响后再按 [Apple 证书信任说明](https://support.apple.com/zh-cn/102390) 操作。无法核验、地址变更或出现证书警告时停止连接，回到电脑端延迟试听。不要忽略警告。
4. 在 Safari 打开托盘给出的完整 HTTPS 手机地址，点「分享 → 添加到主屏幕」，有「作为网页 App 打开」时开启该选项。操作见 [Apple iPhone 使用手册](https://support.apple.com/zh-cn/guide/iphone/iphea86e5236/ios)。从主屏幕图标重新打开后再配对。
5. 电脑控制台点「生成配对码」，将 8 位码在 120 秒内填入手机。两端出现的 4 位核对号相同时，在电脑上于 90 秒内允许。默认只允许试听、调节 Halo 音量、停止与保存当前档。仅在有需要时另外允许对话和普通待办。手机配对最多有效 20 分钟，关闭监听或撤销配对会提前失效。重新配对不需要重签应用。
6. 听完先按「停止」，再从电脑托盘选「关闭局域网并撤销配对」。只关闭手机页面可能仍有音频在电脑播放。需要立刻停止时，托盘可选「撤销手机配对并停止」。

再次打开图标前先确认托盘地址无变化。电脑更换内网地址后，要用当前入口重新核验连接。若不再使用，先停止并关闭局域网。主人如决定撤销手机的证书信任，核对名称和指纹，按 Apple 的设置说明只处理该次安装的证书。移除图标不会撤销系统信任。

## 可选的 SwiftUI 客户端

`Halo.xcodeproj` 只依赖 Apple 系统框架。原生端负责地址校验、连接状态和限制，配对、音箱控制和文字对话复用电脑提供的手机网页。该版本使用 iOS 18.4 才有的 [WebKit 文件选择回调](https://developer.apple.com/documentation/webkit/wkuidelegate/webview%28_%3Arunopenpanelwith%3Ainitiatedbyframe%3Acompletionhandler%3A%29) 拒绝文件选择，因此需要 iOS 18.4 或更新版本。使用包含 iOS 18.4 或更新 SDK、且兼容目标设备的 Xcode。可查 [Apple 的 Xcode 与 SDK 对照](https://developer.apple.com/xcode/system-requirements)。

- 主人手动输入完整地址，如 `https://192.168.1.20:9866/phone`。此处是样例，请使用托盘实际地址。允许的地址仅覆盖 `10.0.0.0/8`、`172.16.0.0/12` 和 `192.168.0.0/16`。只允许 HTTPS、端口 9865（电脑音箱）或 9866（无声演示）和精确路径 `/phone`。拒绝域名、查询参数、凭据、传入的锚点、重定向和额外窗口。页面载入后可在声音和对话页间切换。
- iOS 可显示[局域网用途说明](https://developer.apple.com/documentation/bundleresources/information-property-list/nslocalnetworkusagedescription)。客户端不扫描网络。信任交给系统校验，不能替代上面的证书核验和配对。WebKit 内容规则仅放行同一来源的固定网页资产和遥控、配对、普通会话接口。实际权限由电脑逐次检查。仅连接自己核实过的电脑。
- 原生端只用文字和按钮，拒绝[摄像头及麦克风访问](https://developer.apple.com/documentation/webkit/wkuidelegate/webview%28_%3Arequestmediacapturepermissionfor%3Ainitiatedbyframe%3Atype%3Adecisionhandler%3A%29)，不注入自定义脚本，不提供脚本桥。网页通过临时数据存储运行。原生层不会保存配对码或令牌。[WebKit 的规则存储](https://developer.apple.com/documentation/webkit/wkcontentruleliststore) 可能保留含该内网地址的已编译规则。离开 App 时遮挡内容，退出手机页后仍应在电脑撤销配对。

### GitHub 手动构建

在仓库的 Actions 中选择 **Build Halo for iPhone**，手动运行。可选两种标准的 macOS 环境。每次只把指定提交构建为 arm64 iPhoneOS 设备包。工作流先检查工程，再编译、运行地址和 WebKit 资源范围的 Foundation 测试。整个过程不需要也不应上传 Apple 私钥、账号、描述文件或真实手机数据。

成功后从该次运行的 Artifacts 下载 `Halo-iPhone-unsigned`，将压缩包中的 `Halo-unsigned.ipa` 和 `SHA256SUMS.txt` 解到同一目录。使用 Python 3.13 从项目根目录核对，参数替换为实际路径和本次 Actions 摘要中的 64 位 SHA-256。

```powershell
python -B -X utf8 ios/verify_ipa.py "路径/Halo-unsigned.ipa" --sha256 "本次构建的摘要"
```

校验程序会检查压缩包、应用标识、权限字段、可执行文件、arm64 设备平台和未签名状态。产物保存 7 天。仅完成构建时不能直接安装使用，安装前还需要在本人信任的签名工具中完成开发签名，具体方式见[签名选择](../docs/iphone-options.md)。安装授权与内网证书信任分开管理。

### 本地校验和构建

在 Windows 项目根目录运行下列只读检查。若本地已有 OpenStep 和 Swift 语法解析器，还会检查工程引用关系及语法树。

```powershell
python -X utf8 -B ios/verify_project.py
```

以下是供 Mac 复核的命令，在 `ios` 目录运行。它们先执行无需联网的 Foundation 地址及资源规则测试，再向新的临时目录构建未签名模拟器版本。

```sh
out="$(mktemp -d)" &&
xcrun swiftc Halo/HaloEndpoint.swift Checks/main.swift -o "$out/halo-checks" &&
"$out/halo-checks" &&
xcodebuild -project Halo.xcodeproj -scheme Halo \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath "$out/DerivedData" CODE_SIGNING_ALLOWED=NO build
```

如后续需要实机安装，应先确认授权范围，包括要使用的 Apple 账户、开发团队、目标 iPhone、注册设备和安装开发版。获授权后再在 Xcode 的 Signing & Capabilities 选择本人 Team 并将 `local.halo.companion` 换成自己的唯一 Bundle Identifier。工程没有预填团队、密钥或发布配置。Apple 的 [Personal Team 规则](https://developer.apple.com/help/account/basics/about-your-developer-account) 中免费描述文件有效期为 7 天，Xcode 自动签名不能保证免续期。无需原生功能时选主屏幕网页 App 即可。

### 待真机确认的项目

- 不联网时，非内网、HTTP、带参数、路径错误的输入应就地被拒绝。拒绝局域网访问或根证书尚未受信任时，应提示连接失败。
- 获授权后，先接入 9866。完成配对并检查无声试听、调节、停止、保存及电脑端撤销。确认默认没有个人页，另授权限才显示文字入口，原生端始终不出现麦克风入口。
- 确认电脑输出设备和现有音量档后，才按需切换到 9865。检查实际音箱的声音、停止响应和重新打开后的档案。不要调整 Windows 总音量或解除静音。若音箱不可用，保持阻断并回到无声演示。
