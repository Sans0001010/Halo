"""The same local Rust engine is used by the host and the WinUI client."""
from functools import lru_cache
from pathlib import Path
import ctypes
import json
import sys


class CoreError(ValueError):
    pass


@lru_cache(maxsize=1)
def _load():
    root=Path(__file__).resolve().parent
    paths=([Path(sys._MEIPASS)/"halo_core.dll"] if getattr(sys,"frozen",False) else [
        root/"release"/"HaloConnect"/"halo_core.dll",
        root/"build"/"halo-core"/"release"/"halo_core.dll",
        root/"crates"/"halo-core"/"target"/"release"/"halo_core.dll"])
    for path in paths:
        if path.is_file() and not path.is_symlink():
            lib=ctypes.CDLL(str(path))
            fn=lib.halo_dispatch
            fn.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_size_t]
            fn.restype=ctypes.c_size_t
            reference=lib.halo_reference
            reference.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_uint32]
            reference.restype=None
            fn.reference=reference
            return fn
    raise CoreError("请先构建 Halo 的 Rust 核心。")


def render_reference(pcm,rate):
    try:
        _load().reference(pcm,len(pcm),rate)
    except (ValueError, OSError, AttributeError):
        pass  # No reference means no hands-free interruption during output.

def call(op, **fields):
    try:
        fn=_load()
        src=json.dumps(dict(fields,op=op),ensure_ascii=False,allow_nan=False).encode()
        out=ctypes.create_string_buffer(65536)
        n=fn(src,len(src),out,len(out))
        obj=json.loads(out.raw[:n])
    except (OSError,AttributeError,TypeError,json.JSONDecodeError,OverflowError):
        raise CoreError("无法连接 Halo 本机核心。") from None
    if "error" in obj:
        raise CoreError(obj["error"])
    return obj["result"]
