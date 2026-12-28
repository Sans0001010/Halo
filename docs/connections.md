# Halo 设备连接

Windows 个人版独有。两条连接分别授权、分别断开。无声版仅使用隔离样本。不要把密钥、回调完整网址、验证码、设备信息或真实画面贴入聊天、工单或 Git 仓库。

## Oura

1. 打开「睡眠 → 连接 Oura → 打开 Oura 应用管理」，登录 [Oura 官方应用管理页](https://cloud.ouraring.com/oauth/applications)。个人使用可自行登记应用。回调地址需完全匹配 `http://localhost:8879/oura/callback`。网页注册时保留 Daily，取消其余所有 Scope。回调地址中的 localhost 必须原样填写，监听仅绑定本机回环地址。已有符合条件的个人应用可以继续用。
2. 将应用的 Client ID 与 Client Secret 输入本机 Halo，点击「继续到 Oura 授权」。Halo 打开默认浏览器，登录密码只输入在 Oura 官方网页。在五分钟内授权，回到睡眠页核对日期和时长。Oura App 需先与戒指同步。
3. [官方授权说明](https://cloud.ouraring.com/docs/authentication)中的 daily 还包括活动和准备度。Halo 只读 [v2 睡眠接口](https://cloud.ouraring.com/v2/docs) 最近七个本地日期，筛选主睡眠。原始回包可能含其他健康字段，不写入磁盘。日期、起止时间和时长只在当前页面保留。再次进入睡眠页时自动同步，也可以手动重试。尚未用于 GPT、后台监督或晨报。
4. 「断开连接」会在确认后清除本机保存的应用凭据和授权。要彻底撤销云端授权，还需在 Oura 账户中移除该授权。换账号前先断开原连接。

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
