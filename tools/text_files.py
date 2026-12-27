"""Fetch only pinned, public data for the optional, local Qwen3 reader."""
from pathlib import Path
import hashlib
import sys
import uuid

FOLDER = Path(__file__).resolve().parents[2] / "Halo-Models" / "qwen"
FILES = {
    "config.json": (726, "660db3b73d788119c04535e48cf9be5f55bc3100841a718637ae695b442f27dd"),
    "tokenizer.json": (11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
    "LICENSE": (11343, "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"),
    "merges.txt": (1671853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
    "vocab.json": (2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
    "tokenizer_config.json": (9732, "d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101"),
    "model.safetensors": (1503300328, "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b"),
}

def check(name, file):
    size, sha = FILES[name]
    if file.is_symlink() or not file.is_file() or file.stat().st_size != size:
        raise ValueError("缺少文件或大小不符 " + name)
    with file.open("rb") as r:
        if hashlib.file_digest(r, "sha256").hexdigest() != sha:
            raise ValueError("文件校验失败 " + name)

def fetch(name, folder):
    import requests
    target = folder/name
    url = "https://www.modelscope.cn/models/Qwen/Qwen3-0.6B/resolve/master/" + name
    temp = folder/(name+"."+uuid.uuid4().hex+".part")
    print("下载", name, flush=True)
    with requests.get(url, stream=True, timeout=(12,90)) as response:
        response.raise_for_status()
        with temp.open("xb") as dest:
            for block in response.iter_content(1024*1024):
                if dest.tell()+len(block)>FILES[name][0]:
                    raise ValueError("数据超过预期大小")
                dest.write(block)
    check(name, temp)
    if target.exists():
        raise FileExistsError(name)
    temp.rename(target)  # Windows rename refuses to replace an existing destination.

if __name__ == "__main__":
    if sys.argv[1:] == ["--fetch-missing"]:
        FOLDER.mkdir(parents=True, exist_ok=True)
    elif sys.argv[1:]:
        raise SystemExit("text_files.py [--fetch-missing]")
    for name in FILES:
        if not (FOLDER/name).exists() and len(sys.argv)>1:
            fetch(name, FOLDER)
        check(name, FOLDER/name)
        print("已校验", name, flush=True)
