"""Small offline Qwen3-0.6B text decoder for Halo's isolated CPU worker.

Only local UTF-8 JSON and the fixed dense safetensors layout are accepted.
There is no remote model loader, pickle, plugin, shell or tool interface.
"""
from __future__ import annotations

import json
import math
import mmap
from pathlib import Path
import re
import struct
import threading
import unicodedata
from typing import Callable

MAX_INPUT = 512
MAX_OUTPUT = 96
THREADS = 4
_ENGINE = threading.BoundedSemaphore(1)
_SHAPE = {"hidden_size": 1024, "intermediate_size": 3072, "num_hidden_layers": 28,
          "head_dim": 128, "num_attention_heads": 16, "num_key_value_heads": 8,
          "vocab_size": 151936}
_INSTRUCTION = ("你是 Halo，一位友善、务实的中文助手。用简体中文直接回答问题，"
                "尽量在三句话内说清楚。不知道就直说。你不能联网、执行操作或读取个人数据。")
_CONTRACTION = re.compile(r"'(?:s|t|re|ve|m|ll|d)", re.I)


def check(condition, msg="本机 Qwen3 模型文件不符合预期，请重新校验。"):
    if not condition:
        raise ValueError(msg)


def validate_context(context):
    """Only complete Q/A pairs, oldest first. The caller cannot supply model roles."""
    if context is None:
        return []
    check(type(context) is list and len(context) <= 3, "最多携带最近三轮问答。")
    turns = []
    for turn in context:
        check(type(turn) is dict and set(turn) == {"q", "a"}, "每轮只能包含问题和回答。")
        for key, limit in (("q", 160), ("a", 1600)):
            value = turn[key]
            check(type(value) is str and len(value) <= limit and value.strip()
                  and not any(unicodedata.category(c) == "Cs" for c in value),
                  "请核对最近问答，问题限 160 字，回答限 1600 字。")
        turns.append({"q": turn["q"].strip(), "a": turn["a"].strip()})
    return turns


def _local(folder: Path, name: str, maximum: int):
    target = folder / name
    check(not target.is_symlink() and target.is_file() and 0 < target.stat().st_size <= maximum)
    return target


def _byte_table():
    # GPT-style byte alphabet used by the ByteLevel pre-tokenizer.
    direct = set(range(33, 127)) | set(range(161, 173)) | set(range(174, 256))
    other = 256
    table = []
    for i in range(256):
        if i in direct:
            table.append(chr(i))
        else:
            table.append(chr(other))
            other += 1
    return table


def _pieces(text: str):
    """Qwen's pre-token split with Unicode letters/numbers and single digits.

    Keeping each digit separate and attaching one optional leading punctuation
    character to a following word are both relevant for Chinese prompts.
    """
    classes = [unicodedata.category(c)[0] for c in text]
    i, n = 0, len(text)
    while i < n:
        start = i
        if text[i] == "'" and (match := _CONTRACTION.match(text, i)):
            i = match.end()
        elif classes[i] == "L" or (text[i] not in "\r\n" and classes[i] != "N"
                                  and i+1 < n and classes[i+1] == "L"):
            i += 1
            while i < n and classes[i] == "L":
                i += 1
        elif classes[i] == "N":
            i += 1
        elif not text[i].isspace() or (text[i] == " " and i+1 < n and
                                       not text[i+1].isspace() and classes[i+1] not in ("L", "N")):
            i += 1
            while i < n and not text[i].isspace() and classes[i] not in ("L", "N"):
                i += 1
            while i < n and text[i] in "\r\n":
                i += 1
        else:
            last_newline = None
            while i < n and text[i].isspace():
                i += 1
                if text[i-1] in "\r\n":
                    last_newline = i
            if last_newline is not None:
                i = last_newline
            elif i < n and i > start+1:
                i -= 1
        yield text[start:i]


class Tokenizer:
    def __init__(self, folder: Path):
        source = json.loads(_local(folder, "tokenizer.json", 32 * 1024**2).read_text("utf-8"))
        model = source["model"]
        check(model["type"] == "BPE")
        self.vocab = model["vocab"]
        self.special = {entry["content"]:entry["id"] for entry in source["added_tokens"]}
        self.byte = _byte_table()
        check(all(c in self.vocab for c in self.byte))
        self.inverse = {c:i for i,c in enumerate(self.byte)}
        self.words = {v:k for k,v in self.vocab.items()}
        self.ranks = {}
        for rank, entry in enumerate(model["merges"]):
            pair = entry.split(" ", 1) if isinstance(entry, str) else entry
            check(len(pair) == 2 and all(isinstance(part, str) for part in pair))
            self.ranks[tuple(pair)] = rank
        self.start = self.special["<|im_start|>"]
        self.end = self.special["<|im_end|>"]
        self.limit = min(self.special.values())
        check(self.limit == len(self.words) and len(self.words) == len(self.vocab))
        check(all(type(idx) is int and 0 <= idx < self.limit for idx in self.words))
        check(all(type(idx) is int and self.limit <= idx < _SHAPE["vocab_size"]
                  for idx in self.special.values()))

    def _bpe(self, word):
        parts = [self.byte[b] for b in word.encode("utf-8")]
        # Merge all non-overlapping occurrences of the best-ranked adjacent pair.
        while len(parts) > 1:
            best = None
            score = len(self.ranks)
            for pair in zip(parts, parts[1:]):
                rank = self.ranks.get(pair)
                if rank is not None and rank < score:
                    score, best = rank, pair
            if best is None:
                break
            merged, i = [], 0
            a, b = best
            while i < len(parts):
                if parts[i] == a and i+1 < len(parts) and parts[i+1] == b:
                    merged.append(a+b)
                    i += 2
                else:
                    merged.append(parts[i])
                    i += 1
            parts = merged
        return [self.vocab[p] for p in parts]

    def encode(self, text):
        # No special-token parsing for user text, including pasted role delimiters.
        return [index for word in _pieces(unicodedata.normalize("NFC", text)) for index in self._bpe(word)]

    def decode(self, ids):
        symbols = "".join(self.words[i] for i in ids)
        return bytes(self.inverse[c] for c in symbols).decode("utf-8", errors="ignore")

    def _history(self, context, room):
        # Reserve complete role markers before clipping any text. No special-token
        # parsing is performed on the client-supplied questions or answers.
        turns = validate_context(context)
        if not turns:
            return []
        user = [self.start] + self.encode("user\n")
        assistant = [self.start] + self.encode("assistant\n")
        end = [self.end] + self.encode("\n")
        framing = len(user) + len(assistant) + 2*len(end)
        pairs = []
        for turn in reversed(turns):
            size = room - framing
            if size < 2:
                break
            q, a = self.encode(turn["q"]), self.encode(turn["a"])
            if len(q) + len(a) > size:
                # Prefer complete recent exchanges. When even the latest pair is
                # too large, keep as much of both sides as possible on UTF-8 boundaries.
                if pairs:
                    break
                q_size = min(len(q), max(size//2, size-len(a)))
                q = self._prefix(q, q_size)
                a = self._prefix(a, size-len(q))
                if not q or not a:
                    break
            pairs.append(user + q + end + assistant + a + end)
            room -= len(pairs[-1])
        return [token for pair in reversed(pairs) for token in pair]

    def _prefix(self, ids, limit):
        if len(ids) <= limit:
            return ids
        # BPE tokens may end mid-codepoint. Discard only the incomplete tail.
        prefix = ids[:limit]
        while prefix and sum(len(self.words[i]) for i in prefix) != len(self.decode(prefix).encode("utf-8")):
            prefix.pop()
        return prefix

    def prompt(self, text, context=None):
        check(isinstance(text, str) and text.strip() and len(text) <= 2048,
              "请输入简短的问题。")
        check(not any(unicodedata.category(c) == "Cs" for c in text), "输入包含无效字符。")
        end = [self.end] + self.encode("\n")
        system = [self.start] + self.encode("system\n" + _INSTRUCTION) + end
        ids = [self.start] + self.encode("user\n" + text.strip() + " /no_think") + end
        ids += [self.start] + self.encode("assistant\n")
        # Match enable_thinking=False in Qwen3's template using an already closed empty thought.
        for marker, suffix in (("<think>", "\n\n"), ("</think>", "\n\n")):
            ids += ([self.special[marker]] if marker in self.special else self.encode(marker))
            ids += self.encode(suffix)
        room = MAX_INPUT - len(system) - len(ids)
        check(room >= 0, "输入连同提示超过 512 个词元，请缩短问题。")
        return system + self._history(context, room) + ids


def _config(folder):
    cfg = json.loads(_local(folder, "config.json", 65536).read_text("utf-8"))
    check(cfg.get("model_type") == "qwen3" and cfg.get("tie_word_embeddings") is True)
    check(cfg.get("hidden_act") == "silu" and not cfg.get("attention_bias"))
    check(not cfg.get("rope_scaling") and not cfg.get("use_sliding_window"))
    for key, value in _SHAPE.items():
        check(type(cfg.get(key)) is int and cfg[key] == value)
    check(float(cfg["rms_norm_eps"]) == 1e-6 and float(cfg["rope_theta"]) == 1e6)
    return cfg


def _shapes(cfg):
    hidden, inner = cfg["hidden_size"], cfg["intermediate_size"]
    dim = cfg["head_dim"]
    q, kv = cfg["num_attention_heads"]*dim, cfg["num_key_value_heads"]*dim
    yield "model.embed_tokens.weight", (cfg["vocab_size"], hidden)
    yield "model.norm.weight", (hidden,)
    for i in range(cfg["num_hidden_layers"]):
        layer = f"model.layers.{i}."
        for name, shape in (
            ("input_layernorm", (hidden,)), ("post_attention_layernorm", (hidden,)),
            ("self_attn.q_proj", (q,hidden)), ("self_attn.k_proj", (kv,hidden)),
            ("self_attn.v_proj", (kv,hidden)), ("self_attn.o_proj", (hidden,q)),
            ("self_attn.q_norm", (dim,)), ("self_attn.k_norm", (dim,)),
            ("mlp.gate_proj", (inner,hidden)), ("mlp.up_proj", (inner,hidden)),
            ("mlp.down_proj", (hidden,inner)),
        ):
            yield layer + name + ".weight", shape


def _unique(pairs):
    obj = {}
    for k,v in pairs:
        check(k not in obj)
        obj[k] = v
    return obj


def _layout(mapped, cfg):
    """Parse dense BF16 tensor metadata only. Confirm every offset before exposing the mapping."""
    check(len(mapped) >= 9)
    size = struct.unpack_from("<Q", mapped, 0)[0]
    check(0 < size < 2*1024**2 and 8+size < len(mapped) and size % 8 == 0)
    index = json.loads(mapped[8:8+size].decode("utf-8"), object_pairs_hook=_unique)
    index.pop("__metadata__", None)
    shapes = dict(_shapes(cfg))
    # Some releases materialize both copies of the tied output matrix.
    if "lm_head.weight" in index:
        shapes["lm_head.weight"] = shapes["model.embed_tokens.weight"]
    check(set(index) == set(shapes))
    ranges = []
    for name, shape in shapes.items():
        item = index[name]
        check(item["dtype"] == "BF16" and item["shape"] == list(shape))
        offsets = item["data_offsets"]
        check(len(offsets) == 2 and all(type(i) is int for i in offsets))
        start, end = offsets
        check(end - start == 2 * math.prod(shape))
        ranges.append((start, end, name))
    cursor, layout = 0, {}
    for start, end, name in sorted(ranges):
        check(start == cursor and end <= len(mapped)-size-8)
        cursor = end
        layout[name] = (shapes[name], 8+size+start)
    check(cursor == len(mapped)-size-8)
    return layout


class Brain:
    def __init__(self, folder: Path):
        import torch
        self.torch = torch
        folder = Path(folder)
        check(folder.is_dir() and not folder.is_symlink() and not folder.is_junction())
        cfg = _config(folder)
        self.tokenizer = Tokenizer(folder)
        self._load_tensors(folder, cfg)

    def _load_tensors(self, folder, cfg):
        torch = self.torch
        self.hidden = cfg["hidden_size"]
        self.dim = cfg["head_dim"]
        self.heads = cfg["num_attention_heads"]
        self.kv_heads = cfg["num_key_value_heads"]
        self.groups = self.heads // self.kv_heads
        self.eps = cfg["rms_norm_eps"]
        path = _local(folder, "model.safetensors", 1600 * 1024**2)
        with path.open("rb") as src:
            weights = mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_COPY)
        try:
            layout = _layout(weights, cfg)
        except Exception:
            weights.close()
            raise
        # Keep a private, copy-on-write mapping alive for as long as views are used.
        self._mapped = weights
        tensors = {name: torch.frombuffer(weights, dtype=torch.bfloat16, count=math.prod(shape),
                                           offset=offset).view(shape)
                   for name,(shape,offset) in layout.items()}
        self.embed = tensors["model.embed_tokens.weight"]
        self.head = tensors.get("lm_head.weight",self.embed)
        self.norm = tensors["model.norm.weight"]
        self.layers = []
        for i in range(cfg["num_hidden_layers"]):
            prefix = f"model.layers.{i}."
            self.layers.append({key[len(prefix):-7]:val for key,val in tensors.items() if key.startswith(prefix)})
        base = float(cfg["rope_theta"])
        inv = base ** (-torch.arange(0, self.dim, 2, device="cpu", dtype=torch.float32) / self.dim)
        angles = torch.outer(torch.arange(MAX_INPUT + MAX_OUTPUT, device="cpu", dtype=torch.float32), inv)
        self.cos, self.sin = angles.cos().to(self.embed.dtype), angles.sin().to(self.embed.dtype)

    def _norm(self, x, weight):
        xf = x.float()
        return (xf * self.torch.rsqrt(xf.square().mean(-1, keepdim=True) + self.eps)).to(x.dtype) * weight

    def _rope(self, x, start):
        end = start+x.size(0)
        c, s = self.cos[start:end, None], self.sin[start:end, None]
        a,b = x.chunk(2,dim=-1)
        return self.torch.cat((a*c-b*s,b*c+a*s),dim=-1)

    def _cache(self):
        # Per-request cache, never shared between users, prompts or interrupted generations.
        return self.torch.empty((len(self.layers),2,self.kv_heads,MAX_INPUT+MAX_OUTPUT,self.dim),
                                device="cpu",dtype=self.embed.dtype)

    def _forward(self, ids, offset, cache, cancelled):
        torch = self.torch
        F = torch.nn.functional
        T = len(ids)
        check(T >= 1 and (offset == 0 or T == 1) and 0 <= offset <= cache.size(3)-T)
        stop = offset+T
        x = F.embedding(torch.tensor(ids, device="cpu", dtype=torch.long), self.embed)
        for i,w in enumerate(self.layers):
            if i % 4 == 0 and cancelled():
                raise InterruptedError("已停止生成。")
            norm = self._norm(x, w["input_layernorm"])
            q = F.linear(norm, w["self_attn.q_proj"]).view(T,self.heads,self.dim)
            k = F.linear(norm, w["self_attn.k_proj"]).view(T,self.kv_heads,self.dim)
            v = F.linear(norm, w["self_attn.v_proj"]).view(T,self.kv_heads,self.dim)
            q = self._rope(self._norm(q, w["self_attn.q_norm"]), offset)
            k = self._rope(self._norm(k, w["self_attn.k_norm"]), offset)
            kc,vc = cache[i].unbind()
            kc[:,offset:stop].copy_(k.transpose(0,1))
            vc[:,offset:stop].copy_(v.transpose(0,1))
            # Group query heads under each KV head. Decode sees every cached position.
            q = q.transpose(0,1).unflatten(0, (self.kv_heads,self.groups))
            ctx = F.scaled_dot_product_attention(q, kc[:,None,:stop], vc[:,None,:stop], is_causal=T>1)
            ctx = ctx.permute(2,0,1,3).reshape(T,-1)
            x = x + F.linear(ctx, w["self_attn.o_proj"])
            norm = self._norm(x,w["post_attention_layernorm"])
            gate = F.silu(F.linear(norm,w["mlp.gate_proj"]))
            x = x + F.linear(gate * F.linear(norm,w["mlp.up_proj"]),w["mlp.down_proj"])
        x = self._norm(x[-1:],self.norm)
        return F.linear(x,self.head)[0].float()

    def answer(self, text: str, cancelled: Callable[[],bool], context=None) -> str:
        if not _ENGINE.acquire(blocking=False):
            raise ValueError("本地助手正在回答，请稍后再试。")
        torch = self.torch
        previous = torch.get_num_threads()
        try:
            if cancelled():
                raise InterruptedError("已停止生成。")
            ids = self.tokenizer.prompt(text, context=context)
            if previous > THREADS:
                torch.set_num_threads(THREADS)
            with torch.inference_mode():
                generated, offset = [], 0
                cache = self._cache()
                generator = torch.Generator(device="cpu").manual_seed(37)
                for _ in range(MAX_OUTPUT):
                    if cancelled():
                        raise InterruptedError("已停止生成。")
                    logits = self._forward(ids, offset, cache, cancelled)
                    offset += len(ids)
                    if generated:
                        repeat = list(set(generated[-32:]))
                        history = logits[repeat]
                        logits[repeat] = torch.where(history>0,history/1.08,history*1.08)
                    logits[self.tokenizer.limit:self.tokenizer.end] = -math.inf
                    logits[self.tokenizer.end+1:] = -math.inf
                    vals, idx = torch.topk(logits,min(20,len(logits)))
                    check(bool(torch.isfinite(vals[0])), "本地模型未能生成有效结果。")
                    probs = torch.softmax(vals / .35,dim=-1)
                    candidate = int(idx[torch.multinomial(probs,1,generator=generator).item()])
                    if candidate >= self.tokenizer.limit:
                        break
                    generated.append(candidate)
                    ids = [candidate]
                    if len(generated) >= 62 and self.tokenizer.decode(generated).rstrip().endswith(("。","？","！","?","!")):
                        break
            if cancelled():
                raise InterruptedError("已停止生成。")
            out = self.tokenizer.decode(generated).strip()
            check(out, "本地模型没有给出文字，请换一种问法。")
            return out
        finally:
            try:
                if previous > THREADS:
                    torch.set_num_threads(previous)
            finally:
                _ENGINE.release()
