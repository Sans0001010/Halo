# 如何减少 iPhone 的签名操作

**Halo 当前推荐主屏幕网页 App。** 手机只需访问同一家庭网络中的 Windows 主机，适合站在卧室试听、调节、停止、保存或接续待办。无需 IPA、Apple 开发账号或七天重签。先打开托盘提供的地址，再按 [Apple 的 Safari 操作说明](https://support.apple.com/zh-cn/guide/iphone/iphea86e5236/ios) 加到主屏幕。看不到「添加到主屏幕」时可从分享菜单编辑操作。

### 先分清三种有效期

| 项目 | 本版行为 | 到期后 |
|---|---|---|
| 网页 App 图标 | 主屏幕快捷入口，不含个人令牌 | 主机地址变化后核对新入口 |
| 局域网 HTTPS | 电脑每次手动开放最长 30 分钟。自建证书有效期约 30 天 | 电脑关掉监听或过期后，手机不可操作。证书变化要重新核对 |
| 手机临时授权 | 8 位一次性码 120 秒，确认窗口 90 秒，核准后最多 20 分钟 | 再次配对即可，无需重新签网页 App |

启用过程中不应降低浏览器校验要求。设置证书信任会影响整部手机，需本人在机上核准。只传公开 `Halo.cer`，先逐字核对 SHA-256。任何警告都可退回电脑延迟试听。参阅 [Halo 实际步骤](../ios/README.md) 和 [Apple 关于手动信任证书的说明](https://support.apple.com/zh-cn/102390)。

### 如果你记得的项目安装的是原生 App

| 路线 | 适合的情况 | 需要事先核对的影响 |
|---|---|---|
| [SideStore](https://docs.sidestore.io/docs/faq.html) | 最接近「在手机上自己刷新签名」的描述。初次配置之后，项目会尝试在 iPhone 后台刷新 | 要评估个人 Apple 账号、配对材料、开发者模式、本地回环 VPN 和第三方软件。后台刷新可能失败 |
| [AltStore Classic 与 AltServer](https://faq.altstore.io/altstore-classic/altserver) | Windows 主机经常开机时，可以通过同一 Wi-Fi 或 USB 尝试自动刷新 | 需要电脑端程序保持可用，需确认电脑、手机与 Apple 账号之间的信任 |
| [Apple Xcode 和 Personal Team](https://developer.apple.com/help/account/basics/about-your-developer-account) | 有 Mac 时可直接编译本目录的 SwiftUI 工程，适合验证专用客户端 | 免费 Personal Team 的描述文件有效期 7 天，到期需重新配置。自动签名仍受有效期限制 |

这些是使用条件比较。未安装第三方商店、VPN、证书或任何手机应用，未接触 Apple 账号和配对资料。项目自带 [原生工程](../ios/Halo.xcodeproj/project.pbxproj)，使用 SwiftUI 和受限 WKWebView，保留 Halo 图标，只允许已核对的本地 HTTPS 手机页面，禁用原生端摄像头与麦克风。[构建指南](../ios/README.md) 提供在 macOS 上编译设备版和用 Windows 检查未签名 IPA 的步骤。未提供开发者签名、外网入口、锁屏通知或蜂窝网络中继。
