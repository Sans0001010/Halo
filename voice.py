"""Generate two fixed, local prompts in memory. SAPI never opens an output device."""
import base64
import io
import json
import subprocess
import wave

ZH_PREVIEW = "早上好。这是卧室试听。请听听这句话，从卧室那边，能听清我的声音吗？现在的音量合适吗？"
ZH_MORNING = "早上好。今天最重要的两件事是交项目，和练十五分钟口语。想先从哪一件开始？"
EN_PREVIEW = "Good morning. This is your bedroom sound check. Can you hear my voice clearly from where you are standing?"
EN_MORNING = "Good morning. Today, submit the project and practice English for fifteen minutes. Which one would you like to do first?"

_RENDER = r'''
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $voices = @($s.GetInstalledVoices() | Where-Object Enabled | ForEach-Object { $_.VoiceInfo })
  $v = $voices | Where-Object { $_.Culture.Name -in @('zh-CN','zh-Hans','zh-SG') } | Select-Object -First 1
  $zh = $null -ne $v
  if (!$zh) { $v = $voices | Where-Object { $_.Culture.Name -eq 'en-US' } | Sort-Object { $_.Gender -ne 'Female' } | Select-Object -First 1 }
  if (!$v) { throw 'no voice' }
  $s.SelectVoice($v.Name)
  $s.Rate = -1
  $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, 16, 1)
  $record = @{ name=$v.Name; zh=$zh; clips=@() }
  $lines = if ($zh) { @('__ZH1__','__ZH2__') } else { @('__EN1__','__EN2__') }
  foreach ($line in $lines) {
    $pcm = New-Object System.IO.MemoryStream
    $s.SetOutputToAudioStream($pcm, $fmt)
    $s.Speak($line)
    $record.clips += [Convert]::ToBase64String($pcm.ToArray())
    $pcm.Dispose()
  }
  [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
  [Console]::Write(($record | ConvertTo-Json -Compress))
} finally { $s.Dispose() }
'''


def make_wav(data):
    if not 22050 * 2 < len(data) <= 22050 * 2 * 24 or len(data) % 2:
        raise ValueError("invalid prompt")
    dst = io.BytesIO()
    with wave.open(dst, "wb") as out:
        out.setparams((1, 2, 22050, 0, 'NONE', 'not compressed'))
        out.writeframes(data)
    return dst.getvalue()


class Voice:
    @staticmethod
    def lower(clip):
        import numpy as np
        from scipy.signal import resample_poly
        with wave.open(io.BytesIO(clip), "rb") as src:
            pcm = np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(np.float32)
        raw = resample_poly(pcm, 20, 19)
        return make_wav(np.clip(raw, -32768, 32767).astype("<i2").tobytes())

    def choose(self, name):
        self.clips = self.presets[name]
        self.name = name
        self.soft = name != next(iter(self.presets))

    def reply(self, text):
        raw = self.mandarin.synth(text,.96)
        clip = make_wav(raw.ljust(22050 * 2 + 2, b"\0"))
        return self.lower(clip) if self.soft else clip

    def __init__(self):
        from speech_zh import ROOT, Mandarin
        self.mandarin = None
        self.presets = {}
        self.soft = False
        if (ROOT / 'melo/model.onnx').exists():
            try:
                tts = Mandarin()
                self.clips = {"preview": make_wav(tts.synth(ZH_PREVIEW, .93)),
                              "morning": make_wav(tts.synth(ZH_MORNING, .93))}
                self.name = "中文 · Halo 晨光（MeloTTS 本地）"
                self.phrase = ZH_PREVIEW
                self.mandarin = tts
                self.presets[self.name] = self.clips
                self.presets["中文 · Halo 静夜（同声线低缓版）"] = {
                    k: self.lower(clip) for k,clip in self.clips.items()}
                return
            except Exception:
                self.presets.clear()
                self.mandarin = None
                # Any invalid or missing local weights leave SAPI and text usable.
                pass
        self.name = "缺少本地中英文语音 · 仅文字"
        self.phrase = ZH_PREVIEW
        self.clips = {}
        script = _RENDER
        for i, line in zip(("ZH1", "ZH2", "EN1", "EN2"),
                           (ZH_PREVIEW, ZH_MORNING, EN_PREVIEW, EN_MORNING)):
            script = script.replace("__" + i + "__", line.replace("'", "''"))
        try:
            raw = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                 base64.b64encode(script.encode("utf-16-le")).decode()],
                check=True, capture_output=True, timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW)
            obj = json.loads(raw.stdout.decode("utf-8-sig"))
            preview, morning = [make_wav(base64.b64decode(c)) for c in obj["clips"]]
            self.name = ("中文 · " if obj["zh"] else "未装中文，英文试听 · ") + obj["name"]
            self.phrase = ZH_PREVIEW if obj["zh"] else EN_PREVIEW
            self.clips = {"preview": preview, "morning": morning}
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
