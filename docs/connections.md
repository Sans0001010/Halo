# Halo 设备连接

Windows 个人版独有。两条连接分别授权、分别断开。无声版仅使用隔离样本。不要把密钥、回调完整网址、验证码、设备信息或真实画面贴入聊天、工单或 Git 仓库。

## Oura

1. 打开「健康 → 连接 Oura」。在 [Oura 应用管理页](https://developer.ouraring.com/applications) 登记自己的应用，回调地址严格填写 `http://localhost:8879/oura/callback`，仅绑定本机回环地址。门户要求的[隐私政策](oura-privacy.md)和[使用条款](oura-terms.md)请使用与你的部署相符的版本。
2. 完整健康支持 Daily、Heartrate、Stress、SpO2、Heart Health、Workout、Session、Ring Configuration、Tag、Personal、Email。健康指标与戒指略去最后三项。仅睡眠只申请 Daily。门户允许的 Scope 要覆盖你选择的范围，Required 可留空。
3. 将 Client ID 和 Client Secret 仅填入本机对话框。点「继续到 Oura 授权」，在 5 分钟内于 Oura 官方网页登录并同意所需权限。不要向 Halo 提供 Oura 登录密码。第一次同步前请让 Oura App 与戒指同步。
4. 每次打开健康页或点「同步健康」时读取近期数据。概览显示最新评分及各指标的记录日期，柱状图从左到右为本地最近七天，悬停可查看每日数值。睡眠页可选择某晚。单项失败时展开「部分项目未同步」核对。若网页授权失败，先检查应用范围与回调地址。不要分享带有授权码的地址。
5. 连接菜单中的「重新授权」可复用本机加密保存的应用凭据调整权限。旧版仅睡眠连接不会自动扩大范围。选择「断开连接」并确认可移除本机授权。要撤销 Oura 端的权限，需另在 Oura 账户中移除授权。
6. 参考 [Oura 授权说明](https://cloud.ouraring.com/docs/authentication)和 [Oura API v2](https://cloud.ouraring.com/v2/docs)。运行 `python -B -m unittest discover -s tests -p test_oura_health.py` 验证多权限授权、脱敏、分项失败和续期。测试使用合成数据。

## TP-LINK

1. 使用和电脑同一可信局域网内的摄像机。先核对型号和本地取流支持，确认这台设备的 IPv4 地址和本地账号。不要把云账号或 Wi-Fi 凭据填入设备密码框。
2. 「家 → 连接 TP-LINK」仅接受私有 IPv4。点「授权并预览」后，向指定相机请求 [TP-LINK RTSP 子码流](https://security.tp-link.com.cn/m/detail_article_4432.html)，使用 TCP 554 端口和 stream2 路径。传输未加密，不向公网开放摄像机端口。不会尝试其他地址或密码，不修改设备设置。
3. 首帧解码成功后保存连接。再次打开家页时点「查看画面」才开始取流。画面在本机内存中显示，关闭音频，不录制、不上传、不送给 GPT。离开页面、窗口失焦、停止、断连、隐私或访客模式会中断预览。预览停止后可点「断开连接」清除本机保存的地址与凭据，不影响相机。
4. 如果没有画面，核对设备与电脑能否在局域网内互通、地址是否变化、设备是否支持并允许本地视频、是否为摄像机本地密码。未授权其他相机，不进行网段扫描或自动重试。

## 凭据和测试

连接凭据由 Windows DPAPI 保护，保存在当前主机档案独立数据库中。连接进程通过本机匿名管道接收加密请求。手机、GPT 工具和聊天记录不会收到这些数据。应用不记录访问令牌、回调参数、码流地址或相机画面。授权回调只监听本机，核对 state 并使用 PKCE。连接数据库不进入主机资料备份。

- `python -B -m unittest discover -s tests -p test_device_links.py` 用虚构令牌、回环回调与临时数据库检查边界。
- `python -B tools/test_camera_loopback.py` 使用已安装的可选 imageio-ffmpeg 与 OpenCV，回环地址传输合成 H.264 视频，测试正式解码器。
- `python -B tools/test_fluent.py` 通过 WinUI 3 测试窗口和虚构数据验证显示、切换、停止、重连和撤销。
