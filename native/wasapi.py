"""Minimal WASAPI bindings for Python 3 on Windows.

The method numbers follow the SDK vtables in mmdeviceapi.h, endpointvolume.h,
propsys.h and audioclient.h. Render endpoints only. No setters for Windows
volume, default device, mute, or mixer session state are bound here.
"""
from __future__ import annotations

import ctypes as c
import struct
from contextlib import contextmanager
from functools import lru_cache
from uuid import UUID

P = c.c_void_p
U = c.c_uint32
I = c.c_int32
T = c.c_int64
ref = c.byref

ole = c.WinDLL("ole32")
ole.CoInitializeEx.argtypes = P, U
ole.CoInitializeEx.restype = I
ole.CoCreateInstance.argtypes = P, P, U, P, P
ole.CoCreateInstance.restype = I
ole.CoTaskMemFree.argtypes = (P,)
ole.CoTaskMemFree.restype = None
ole.CoUninitialize.argtypes = ()
ole.CoUninitialize.restype = None
ole.PropVariantClear.argtypes = (P,)
ole.PropVariantClear.restype = I


def _guid(value):
    return (c.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)


ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
ENUMERATOR_IID = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
ENDPOINT_VOLUME = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
AUDIO_CLIENT = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
RENDER_CLIENT = _guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")
SESSION_VOLUME = _guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")
CLSCTX_INPROC_SERVER = 1
ACTIVE = 1
RENDER = 0
CONSOLE, MULTIMEDIA = 0, 1


class _Key(c.Structure):
    _fields_ = [("fmtid", c.c_byte * 16), ("pid", U)]


class _Variant(c.Structure):
    # PROPVARIANT. Only VT_UI4 and VT_LPWSTR are inspected.
    _fields_ = [("vt", c.c_uint16), ("reserved", c.c_uint16 * 3),
                ("value", P), ("unused", P)]


_name = _Key(_guid("a45c254e-df1c-4efd-8020-67d146a850e0"), 14)
_interface = _Key(_guid("026e516e-b814-414b-83cd-856d6fef4822"), 2)
_factor = _Key(_guid("1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E"), 0)


class AudioError(Exception):
    """A local reason code. No driver strings or device identifiers in logs."""


def _check(result):
    if result < 0:
        code = result & 0xFFFFFFFF
        if code in (0x80070490, 0x88890004, 0x88890026):
            raise AudioError("device_unavailable")
        raise AudioError("audio_error")


@lru_cache(maxsize=32)
def _signature(types):
    return c.WINFUNCTYPE(I, P, *types)


def _call(obj, index, types=(), *args):
    if not obj:
        raise AudioError("device_unavailable")
    slot = c.cast(obj, c.POINTER(c.POINTER(P)))[0][index]
    _check(_signature(types)(slot)(obj, *args))


@contextmanager
def _owned(ptr):
    if not ptr:
        raise AudioError("device_unavailable")
    try:
        yield ptr
    finally:
        _call(ptr, 2)  # IUnknown.Release


def _child(parent, slot, types, *args):
    child = P()
    _call(parent, slot, types + (P,), *args, ref(child))
    return _owned(child)


@contextmanager
def enumerator():
    hr = ole.CoInitializeEx(None, 0)  # MTA, or continue in caller's existing STA.
    if hr & 0xFFFFFFFF != 0x80010106:  # RPC_E_CHANGED_MODE
        _check(hr)
    try:
        ptr = P()
        _check(ole.CoCreateInstance(ref(ENUMERATOR), None, CLSCTX_INPROC_SERVER,
                                    ref(ENUMERATOR_IID), ref(ptr)))
        with _owned(ptr):
            yield ptr
    finally:
        if hr >= 0:
            ole.CoUninitialize()


def _number(obj, slot, dtype=U):
    value = dtype()
    _call(obj, slot, (P,), ref(value))
    return value.value


def default_device(enum, role=MULTIMEDIA):
    return _child(enum, 4, (I, I), RENDER, role)


@contextmanager
def pinned_device(enum, key):
    # Resolve only an active render endpoint. Never open an arbitrary caller-supplied
    # IMMDevice, a capture device, or a fallback when the selected ID disappears.
    with _child(enum, 3, (I, U), RENDER, ACTIVE) as collection:
        for index in range(_number(collection, 3)):
            with _child(collection, 4, (U,), index) as device:
                if endpoint_id(device) == key:
                    yield device
                    return
    raise AudioError("device_unavailable")


def endpoint_id(device):
    ptr = _number(device, 5, P)
    if not ptr:
        raise AudioError("device_unavailable")
    try:
        return c.wstring_at(ptr)
    finally:
        ole.CoTaskMemFree(ptr)


def _property(store, key):
    data = _Variant()
    try:
        _call(store, 5, (P, P), ref(key), ref(data))
        if data.vt == 31 and data.value:  # VT_LPWSTR
            return c.wstring_at(data.value)
        if data.vt == 19:  # VT_UI4
            return (data.value or 0) & 0xFFFFFFFF
        return None
    finally:
        ole.PropVariantClear(ref(data))


def metadata(device):
    with _child(device, 4, (U,), 0) as store:  # STGM_READ
        return _property(store, _name), _property(store, _interface), _property(store, _factor)


def _activate(device, iid):
    return _child(device, 3, (P, U, P), ref(iid), CLSCTX_INPROC_SERVER, None)


def endpoint_volume(device):
    return _activate(device, ENDPOINT_VOLUME)


def read_level(volume, *, session=False):
    level = _number(volume, 4 if session else 9, c.c_float)
    muted = _number(volume, 6 if session else 15, I)
    if not 0 <= level <= 1:
        raise AudioError("audio_error")
    return round(level * 100), bool(muted)


def default_id(enum):
    with default_device(enum) as media, default_device(enum, CONSOLE) as console:
        selected = endpoint_id(media)
        if endpoint_id(console) != selected:
            raise AudioError("device_changed")
        return selected


def inventory():
    result = []
    with enumerator() as enum, _child(enum, 3, (I, U), RENDER, ACTIVE) as collection:
        try:
            current = default_id(enum)
        except AudioError:
            current = None
        for index in range(_number(collection, 3)):
            try:
                with _child(collection, 4, (U,), index) as device:
                    key = endpoint_id(device)
                    name, interface, factor = metadata(device)
                    with endpoint_volume(device) as volume:
                        level, muted = read_level(volume)
                    result.append((key, name, interface, factor, key == current, level, muted))
            except AudioError:
                # One unplugged or unreadable driver must not hide other outputs.
                continue
    return result


def active(device):
    return _number(device, 6) == ACTIVE


class Stream:
    """Thread-confined shared render stream. PCM data is pre-scaled by the caller."""

    def __init__(self, client, render, session, capacity):
        self.client = client
        self.render = render
        self.session = session
        self.capacity = capacity
        self.running = False

    def padding(self):
        return _number(self.client, 6)

    def write(self, pcm):
        count = len(pcm) // 2
        dst = P()
        _call(self.render, 3, (U, P), count, ref(dst))
        if not dst:
            raise AudioError("audio_error")
        c.memmove(dst, pcm, len(pcm))
        _call(self.render, 4, (U, U), count, 0)

    def start(self):
        _call(self.client, 10)
        self.running = True

    def close(self):
        if self.running:
            _call(self.client, 11)  # Stop
        _call(self.client, 12)  # Reset discards this stream's unplayed audio.


@contextmanager
def stream(device, sample_rate):
    # WAVEFORMATEX / PCM, 16-bit mono. WASAPI converts to the endpoint mix.
    fmt = struct.pack("<HHIIHHH", 1, 1, sample_rate, sample_rate * 2, 2, 16, 0)
    flags = 0x80000000 | 0x08000000 | 0x00080000  # AUTOCONVERTPCM, SRC_DEFAULT_QUALITY, NOPERSIST
    with _activate(device, AUDIO_CLIENT) as client:
        _call(client, 3, (I, U, T, T, P, P), 0, flags, 400_000, 0, fmt, None)
        capacity = _number(client, 4)
        if not capacity:
            raise AudioError("audio_error")
        with _child(client, 14, (P,), ref(RENDER_CLIENT)) as render, \
             _child(client, 14, (P,), ref(SESSION_VOLUME)) as session:
            output = Stream(client, render, session, capacity)
            try:
                yield output
            finally:
                output.close()
