# Halo 普通话离线模型

Halo 支持两个独立的本地语音模型。合成使用 MyShell.ai 的 MeloTTS 中文和英文单音色转换包。识别使用阿里巴巴集团 FunAudioLLM / FunASR 团队的 SenseVoiceSmall INT8 转换包。两个 ONNX 转换包都来自 [k2-fsa / sherpa-onnx 的 GitHub Releases](https://github.com/k2-fsa/sherpa-onnx/releases)。不需要连接模型 API 或提交个人资料。

## 在本机核对

在 Halo 项目目录运行以下命令即可。默认只读本机文件，既不会联网，也不会加载模型做推理。校验不会打开麦克风、播放或录制音频。

```powershell
python -B -X utf8 tools/model_files.py
```

程序根据 [speech_zh.py](../speech_zh.py) 与 [校验工具](../tools/model_files.py) 中的固定 SHA-256 检查 `%LOCALAPPDATA%\Halo\models` 下的文件。它会逐项列出结果。9 项全部通过后无需重复获取。

| 路径 | 内容 |
|---|---|
| `melo/model.onnx`、`melo/lexicon.txt`、`melo/tokens.txt` | 中文语音合成模型、发音词典、词表 |
| `sense/model.int8.onnx`、`sense/tokens.txt` | 中文语音识别模型、词表 |
| `melo/LICENSE`、`melo/README.md`、`sense/LICENSE`、`sense/README.md` | 随转换包保留的作者、来源和许可文件 |

退出码 0 表示全部通过，1 表示检查后仍有异常或缺失，2 表示操作被中止。哈希比对能核对是否与本次固定文件一致，不能代替来源审核和许可确认。文件异常时保留原件，先由机主核对来源，不能通过关闭 TLS 验证等方式继续。

## 在另一台电脑补齐缺失文件

只有机主接受下述来源和许可范围，且确认需要获取时才使用此命令。若已有同名文件异常，工具会拒绝替换。它不会自动安装 Python 包或更改系统设置。

```powershell
python -B -X utf8 tools/model_files.py --fetch-missing
```

- 仅获取存在缺失项对应的完整压缩包。网络步骤依赖 `requests`，测试版本为 2.32.3。先向 GitHub API 请求指定的发布资产，使用 `Accept: application/octet-stream`，普通网络请求失败时可尝试同一公开版本的 GitHub 下载地址。证书错误或摘要不符直接停止。
- 只允许 GitHub 及其发布资产服务的固定 HTTPS 主机。使用公开请求，不读取 GitHub 登录信息，不请求个人账户。GitHub 会收到获取这些文件所需的标准网络请求。
- 校验包大小和 SHA-256 后，仅读取指定目录中列出的普通文件，不执行包内代码，不展开其他目录或链接。逐项校验通过后，在所在 NTFS 卷以独占方式新建缺失文件。同名已有文件保持不变。工具用自行创建的临时目录暂存，完成时仅释放自身临时文件。
- 两个包合计约 330 MB，解包后所需的固定文件约 417 MB。完全重新获取时建议为压缩包与暂存文件留出约 1 GB。缺少模型仍可保留文字和不发声的演示。
- 外部模型适用其各自的许可条款。模型、原始语音、个人档案和账户数据都留在项目目录之外，不要打进源代码或版本包。

## 固定发布版本

| 功能 | 发布资产 | 整包字节数 | SHA-256 |
|---|---|---:|---|
| 合成 | [vits-melo-tts-zh_en.tar.bz2](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2) · [GitHub 资产 920487528](https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/assets/920487528) | 167218472 | `826530766943389dad1512371db97997f51676922039268178105d79b5db8217` |
| 识别 | [sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2) · [GitHub 资产 288366523](https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/assets/288366523) | 163002883 | `7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e` |

## 署名和许可

- MeloTTS，作者 Wenliang Zhao、Xumin Yu、Zengyi Qin。随本转换包的许可标注 Copyright © 2024 MyShell.ai，采用 MIT 许可。见 [MeloTTS 项目和作者说明](https://github.com/myshell-ai/MeloTTS#license) 及 [上游许可原文](https://github.com/myshell-ai/MeloTTS/blob/main/LICENSE)。请保留版权和许可声明。
- SenseVoiceSmall，作者为阿里巴巴集团 FunAudioLLM / FunASR 团队。见 [原始模型](https://huggingface.co/FunAudioLLM/SenseVoiceSmall)、[FunASR 模型开源协议 v1.1 及 SenseVoiceSmall 说明](https://github.com/QwenAudio/SenseVoice/blob/main/MODEL_LICENSE.md)。随本转换包的 `LICENSE` 还指向 [FunASR 项目许可](https://github.com/modelscope/FunASR#license)。应保留模型名称、来源和作者署名。模型权重、第三方转换内容、词表和程序依赖各自的条款需分别核对。
- 如考虑转发安装包、上传权重或另行分发，请先核对对应版本的完整条款和授权范围。Halo 当前不会将这些文件对外发布。

## 复现校验工具的测试

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_model_files.py -v
```

7 项测试使用临时目录、小型合成压缩包和模拟 HTTP 响应。验证默认不联网不写盘、仅补缺、整包摘要不符、成员缺失或异常、重复或链接目标、HTTPS 及跳转范围、现有文件保护和源码目录保护。真实文件只做离线摘要校验。运行测试无需下载模型。
