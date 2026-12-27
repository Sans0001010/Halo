"""CPU-only offline Chinese speech. No capture API, network or custom ONNX operators."""
import hashlib
import math
import os
from pathlib import Path
import re
import threading

ROOT = Path(os.getenv("LOCALAPPDATA", ".")) / "Halo" / "models"
SUMS = {
    "melo/model.onnx": "bf30582eb1b012250a35b1a4a80e7dfbcf8485e7bb9de0d95efbbeef0e4ad86d",
    "melo/tokens.txt": "d18664a7e12bd7ea1022ddaf951e534e136815016c5a809d6b64156bffb4369d",
    "melo/lexicon.txt": "7236884b02435ac5d10cf69b4be40a61b45aa676b5300f0e412f185748fee528",
    "sense/model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    "sense/tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"
}


def data(name):
    with (ROOT / name).open("rb") as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != SUMS[name]:
            raise ValueError("语音模型校验不匹配。")
    return ROOT / name


def session(name):
    import onnxruntime as ort
    # Stable preview clips and repeatable synthetic PCM for regression tests.
    if name == "melo/model.onnx":
        ort.set_seed(0)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.enable_cpu_mem_arena = False
    opts.log_severity_level = 3
    return ort.InferenceSession(str(data(name)), opts, providers=["CPUExecutionProvider"])


def tokens(name):
    table = {}
    for line in data(name).read_text("utf8").splitlines():
        key, idx = line.rsplit(" ", 1)
        table[key] = int(idx)
    return table


class Mandarin:
    def __init__(self):
        self.model = session("melo/model.onnx")
        self.speaker_id = int(self.model.get_modelmeta().custom_metadata_map["speaker_id"])
        self.ids = tokens("melo/tokens.txt")
        self.dictionary = {}
        with data("melo/lexicon.txt").open(encoding="utf8") as f:
            for row in f:
                word, _, value = row.strip().partition(" ")
                if word and value and (word[0] >= "\u3400" or word in ("halo", "ai", "ok")):
                    self.dictionary.setdefault(word, value)

    def phonemes(self, text):
        digits = "零一二三四五六七八九"
        text = re.sub("[0-9]", lambda m: digits[int(m[0])], text.lower())
        text = text.translate(str.maketrans("，。？！、；：\n", ",.?!,,,,"))
        text = text.replace("halo", "哈喽").replace("ai", "诶爱")
        phones, tones = [0], [0]
        while text:
            if text[0] in ".,!?":
                phones.append(self.ids[text[0]])
                tones.append(0)
                text = text[1:]
                continue
            for n in range(min(len(text), 6), 0, -1):
                if word := self.dictionary.get(text[:n]):
                    seq = word.split()
                    half = len(seq)//2
                    phones.extend(self.ids[s] for s in seq[:half])
                    tones.extend(int(v) for v in seq[half:])
                    break
            text = text[n:]
        if len(phones) < 3:
            raise ValueError("没有可朗读的中文内容。")
        phones.append(0)
        tones.append(0)
        return phones, tones

    def synth(self, text, speed=1.0):
        import numpy as np
        from scipy.signal import resample_poly
        if not 0 < len(text) <= 110 or not .8 <= speed <= 1.3:
            raise ValueError("仅支持短句朗读。")
        phones, tones = self.phonemes(text)
        def padded(ids):
            x = np.zeros((1, 2*len(ids)+1), dtype=np.int64)
            x[0,1::2] = ids
            return x
        x = padded(phones)
        inputs = dict(x=x, x_lengths=np.array([x.shape[1]],np.int64), tones=padded(tones),
                      sid=np.array([self.speaker_id],np.int64), noise_scale=np.array([.4],np.float32),
                      noise_scale_w=np.array([.5],np.float32), length_scale=np.array([1/speed],np.float32))
        raw = self.model.run(None, inputs)[0].reshape(-1)
        y = resample_poly(raw, 1, 2)
        if not np.isfinite(y).all() or np.std(y) < .0005:
            raise ValueError("未生成有效语音。")
        y *= min(.11 / max(float(np.sqrt(np.mean(y**2))), .01), .76 / max(float(abs(y).max()), .01))
        return (np.clip(y, -.78, .78) * 32767).astype("<i2").tobytes()


def features(pcm, rate=16000):
    """80 log Mel bins on 25 ms windows and 10 ms stride, 7-frame stacks every 6 frames."""
    import numpy as np
    from scipy.signal import resample_poly
    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if rate != 16000:
        divisor = math.gcd(16000, rate)
        signal = resample_poly(signal, 16000//divisor, rate//divisor)
    if not 3200 <= len(signal) <= 16000*24:
        raise ValueError("语音长度不合适。")
    if np.sqrt(np.mean(signal**2)) < 18:
        raise ValueError("没有检测到语音。")
    frames = np.lib.stride_tricks.sliding_window_view(signal, 400)[::160].copy()
    frames -= frames.mean(axis=1,keepdims=True)
    frames[:,1:] -= .97 * frames[:,:-1]
    frames[:,0] *= .03
    power = abs(np.fft.rfft(frames * np.hamming(400), n=512))**2
    mel = lambda freq: 1127 * np.log1p(freq / 700)
    bounds = np.linspace(mel(20), mel(8000), 82)
    axis = mel(np.fft.rfftfreq(512, 1/16000))
    weights = np.maximum(0, 1 - np.abs(axis[:,None] - bounds[1:-1]) / (bounds[1]-bounds[0]))
    fb = np.log(np.maximum(power @ weights, np.finfo(np.float32).eps))
    idx = np.arange(0,len(fb),6)[:,None] + np.arange(-3,4)
    return fb[idx.clip(0,len(fb)-1)].reshape(-1,560).astype(np.float32)


class Recognizer:
    def __init__(self):
        import numpy as np
        self.model = session("sense/model.int8.onnx")
        self.table = {v:k for k,v in tokens("sense/tokens.txt").items()}
        meta = self.model.get_modelmeta().custom_metadata_map
        self.mean = np.fromstring(meta["neg_mean"], dtype=np.float32, sep=",")
        self.scale = np.fromstring(meta["inv_stddev"], dtype=np.float32, sep=",")

    def transcribe(self, pcm, rate=16000):
        import numpy as np
        x = (features(pcm, rate) + self.mean) * self.scale
        inputs = dict(x=x[None], x_length=np.array([len(x)],np.int32),
                      language=np.array([3],np.int32),text_norm=np.array([15],np.int32))
        logits = self.model.run(None, inputs)[0]
        last, pieces = -1, []
        for idx in np.argmax(logits[0],axis=-1):
            token = self.table.get(idx,"")
            if idx and last != idx and not token.startswith("<"):
                pieces.append(token)
            last = idx
        return "".join(pieces).replace("▁"," ").strip()


class LocalInput:
    """ASR runs only after separate, foreground opt-in. Never persist raw audio."""
    def __init__(self):
        self.lock = threading.Lock()
        self.model = None
        self.available = (ROOT / "sense/model.int8.onnx").is_file()

    def transcribe(self, pcm):
        if not self.lock.acquire(False):
            raise ValueError("识别正在进行。")
        try:
            if not self.model:
                self.model = Recognizer()
            return self.model.transcribe(pcm)
        finally:
            self.lock.release()
