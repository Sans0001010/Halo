"""Check Halo speech model files offline. Network use requires --fetch-missing."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit

PROJECT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT))
from speech_zh import ROOT, SUMS

# name -> (release tag, archive directory, API asset ID, bytes, SHA-256).
PACKS = {
    "melo": ("tts-models", "vits-melo-tts-zh_en", 920487528, 167218472,
             "826530766943389dad1512371db97997f51676922039268178105d79b5db8217"),
    "sense": ("asr-models", "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17",
              288366523, 163002883,
              "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e"),
}
EXPECTED = {
    **SUMS,
    "melo/LICENSE": "88a50e5a02bbc2a5c2f084dc19da751aa97b1690f5fda76cd8005c8634d1ca70",
    "melo/README.md": "ae6e44dead53dfdbd5b4a77106226f3118eb910222b46cb5533a3860773fc6c7",
    "sense/LICENSE": "221c6df10b0931a5629adad671ea48fb7747e034c414b6d2bfa275bc3dd4ea17",
    "sense/README.md": "763991a00edaea534ab36bf1b7cf89e61e911666dcfabbba71f91f9f7c593a63",
}
ALLOWED = frozenset(("api.github.com", "github.com", "release-assets.githubusercontent.com",
                     "objects.githubusercontent.com"))
CHUNK = 1024 * 1024


def digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_location(root: Path):
    if not root.is_absolute() or root.resolve().is_relative_to(PROJECT):
        raise ValueError("请使用 Windows 个人应用数据目录，不能把模型写进源码。")
    for path in (root.parent, root, *(root / name for name in PACKS)):
        if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_dir()):
            raise ValueError("模型目录不能是链接、联接或普通文件。")


def inspect_files(root: Path):
    check_location(root)
    status = {}
    for name, expected in sorted(EXPECTED.items()):
        dst = root / name
        if dst.is_symlink() or dst.is_junction() or (dst.exists() and not dst.is_file()):
            status[name] = "拒绝链接或非普通文件"
        elif not dst.exists():
            status[name] = "缺失"
        else:
            status[name] = "通过" if digest(dst) == expected else "摘要不匹配"
    return status


def urls(pack):
    tag, directory, asset_id, _, _ = PACKS[pack]
    return (f"https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/assets/{asset_id}",
            f"https://github.com/k2-fsa/sherpa-onnx/releases/download/{tag}/{directory}.tar.bz2")


def fetch_one(session, url, destination, size, expected):
    """Allow only the official HTTPS release and its GitHub asset redirects."""
    for _ in range(5):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in ALLOWED or parsed.port not in (None, 443)
                or parsed.username is not None or parsed.password is not None):
            raise ValueError("下载被引向未授权地址，已停止。")
        with session.get(url, headers={"Accept": "application/octet-stream", "Accept-Encoding": "identity"},
                         allow_redirects=False, timeout=(12, 90), stream=True, verify=True) as r:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"])
                continue
            r.raise_for_status()
            if r.status_code != 200 or r.headers.get("Content-Length", str(size)) != str(size):
                raise ValueError("发布包响应不完整或长度发生变化。")
            count, h = 0, hashlib.sha256()
            with destination.open("xb") as out:
                for part in r.iter_content(CHUNK):
                    count += len(part)
                    if count > size:
                        raise ValueError("发布包超过固定大小。")
                    h.update(part)
                    out.write(part)
            if count != size or h.hexdigest() != expected:
                raise ValueError("发布包大小或摘要不匹配，已停止。")
            return destination
    raise ValueError("发布包重定向次数过多。")


def download(pack, temp: Path):
    try:
        import requests
    except ImportError:
        raise ValueError("缺少 requests。离线校验仍可用，不会自动安装。") from None
    _, _, _, size, sha = PACKS[pack]
    with requests.Session() as session:
        session.trust_env = False  # No implicit netrc authentication.
        for index, link in enumerate(urls(pack)):
            try:
                return fetch_one(session, link, temp / f"{pack}-{index}.tar.bz2", size, sha)
            except requests.exceptions.SSLError:
                raise ValueError("HTTPS 证书校验失败。不会降低 TLS 安全要求。") from None
            except requests.RequestException:
                if index:
                    raise ValueError("无法获取 GitHub 发布包。请核对网络后重试。") from None


def prepare(pack, archive: Path, temp: Path):
    """Decompress regular, fixed members into staging. Never use archive paths as filesystem paths."""
    _, directory, _, size, sha = PACKS[pack]
    if archive.stat().st_size != size or digest(archive) != sha:
        raise ValueError("安装前发布包校验失败。")
    targets = {directory + "/" + name.split("/", 1)[1]: name for name in EXPECTED if name.startswith(pack + "/")}
    staged = {}
    with tarfile.open(archive, "r|bz2") as stream:
        for entry in stream:
            name = targets.get(entry.name.removeprefix("./"))
            if not name:
                continue
            if not entry.isfile() or entry.issparse() or name in staged or not 0 < entry.size <= 300 * CHUNK:
                raise ValueError("发布包内出现链接、重复目标或非预期数据。")
            dst = temp / (pack + "-" + Path(name).name)
            with stream.extractfile(entry) as data, dst.open("xb") as out:
                while part := data.read(CHUNK):
                    out.write(part)
            if dst.stat().st_size != entry.size or digest(dst) != EXPECTED[name]:
                raise ValueError("发布包内部文件校验失败。")
            staged[name] = dst
    if set(staged) != set(targets.values()):
        raise ValueError("发布包缺少指定成员。")
    return staged


def restore(root: Path, status: dict):
    if any(value not in {"缺失", "通过"} for value in status.values()):
        raise ValueError("发现已有文件异常，请先人工核对。此工具不会覆盖或清理已有文件。")
    missing = {name for name, value in status.items() if value == "缺失"}
    if not missing:
        return
    check_location(root)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=".halo-model-check-") as staging:
        temp = Path(staging)
        ready = {}
        for pack in sorted({name.split("/", 1)[0] for name in missing}):
            print("从 GitHub 校验发布包", PACKS[pack][1])
            ready.update(prepare(pack, download(pack, temp), temp))
        check_location(root)
        for name in sorted(missing):
            dst = root / name
            dst.parent.mkdir(exist_ok=True)
            check_location(root)
            # Same-volume exclusive link creation on NTFS. Another writer's file always wins.
            os.link(ready[name], dst)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Halo 中文模型文件校验。默认只读，不使用网络。", allow_abbrev=False)
    parser.add_argument("--fetch-missing", action="store_true",
                        help="机主主动获取缺失的固定文件。联网访问 GitHub，不覆盖已有文件。")
    args = parser.parse_args(argv)
    try:
        status = inspect_files(ROOT)
        for name, result in status.items():
            print(result, name, EXPECTED[name] if result == "通过" else "")
        if args.fetch_missing and "缺失" in status.values():
            restore(ROOT, status)
            status = inspect_files(ROOT)
        ok = sum(value == "通过" for value in status.values())
        print(f"校验通过 {ok}/{len(status)}。已有异常文件不会被覆盖。")
        return 0 if ok == len(status) else 1
    except ValueError as exc:
        print("校验中止。", exc)
    except (OSError, tarfile.TarError, EOFError):
        print("文件读取、解包或独占创建失败。请检查文件状态及磁盘空间。")
    return 2


if __name__ == "__main__":
    sys.exit(main())
