# Halo 的 iPhone 应用与签名选择

**当前优先使用 SwiftUI 原生应用和 Apple 的模拟器。** Windows 用户可从项目的 GitHub Actions 手动选择 simulator 模式验证界面。模拟器测试只用合成数据，无需实体手机签名。真机部署前再决定苹果开发签名和续期方式。见[原生应用说明](../ios/README.md)。

### 区分应用签名和家庭网络授权

在本人实际设备上测试前，先核对证书和局域网范围。电脑每次手动开放最长 30 分钟，本机证书有效期约 30 天。8 位配对码有效 120 秒，确认窗口为 90 秒，核准后授权最多 20 分钟。过期后需重新配对。这些时限与开发者签名的有效期各自独立。

### 如果你记得的项目安装的是原生 App

| 路线 | 适合的情况 | 需要事先核对的影响 |
|---|---|---|
| [SideStore](https://docs.sidestore.io/docs/faq.html) | 最接近「在手机上自己刷新签名」的描述。初次配置之后，项目会尝试在 iPhone 后台刷新 | 要评估个人 Apple 账号、配对材料、开发者模式、本地回环 VPN 和第三方软件。后台刷新可能失败 |
| [AltStore Classic 与 AltServer](https://faq.altstore.io/altstore-classic/altserver) | Windows 主机经常开机时，可以通过同一 Wi-Fi 或 USB 尝试自动刷新 | 需要电脑端程序保持可用，需确认电脑、手机与 Apple 账号之间的信任 |
| [Apple Xcode 和 Personal Team](https://developer.apple.com/help/account/basics/about-your-developer-account) | 有 Mac 时可直接编译本目录的 SwiftUI 工程，适合验证专用客户端 | 免费 Personal Team 的描述文件有效期 7 天，到期需重新配置。自动签名仍受有效期限制 |

以上是条件比较。实际安装、Apple 账号、VPN、开发者模式和手机端信任均需机主另行确认。工作流只做编译或模拟器测试，不替机主登录、签名、安装或发布。
