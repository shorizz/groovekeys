"""Windows: record what's playing with WASAPI loopback (pyaudiowpatch).

Nothing about the user's sound is changed: we only listen to the default output.
The default device is read through Core Audio (COM via ctypes), so we notice
headphones or Bluetooth taking over, and the registry tells us whether it's
Bluetooth (enumerator BTHENUM / BTHHFENUM).
"""
import ctypes
import time
import winreg

import numpy as np
import pyaudiowpatch as pyaudio

from ..analysis import HOP
from .base import Capture, Device

BLUETOOTH_ENUMERATORS = {"BTHENUM", "BTHHFENUM", "BTHLEDEVICE"}
_RENDER_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
_PKEY_NAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"          # e.g. "Speakers"
_PKEY_ADAPTER = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"       # e.g. "Senary Audio"
_PKEY_ENUMERATOR = "{a45c254e-df1c-4efd-8020-67d146a850e0},24"   # e.g. "BTHENUM"

_CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort),
                ("d4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


def _method(obj, index, *argtypes):
    """Bind COM vtable entry `index` of obj (HRESULT failures raise OSError)."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])
    return lambda *args: fn(obj, *args)


def _release(obj):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(obj)


def default_render_guid():
    """Registry GUID of the default output device, e.g. '{214df35d-...}', or None."""
    ole32 = ctypes.oledll.ole32
    try:
        ole32.CoInitializeEx(None, 0)          # multithreaded; fine if already initialised
        inited = True
    except OSError:                            # thread already uses another COM mode: still usable
        inited = False
    enum, dev, sid = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
    try:
        ole32.CoCreateInstance(ctypes.byref(_guid(_CLSID_MMDeviceEnumerator)), None, 0x17,
                               ctypes.byref(_guid(_IID_IMMDeviceEnumerator)), ctypes.byref(enum))
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eConsole, &device)
        _method(enum, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(0, 0, ctypes.byref(dev))
        _method(dev, 5, ctypes.POINTER(ctypes.c_wchar_p))(ctypes.byref(sid))   # IMMDevice::GetId
        return guid_from_endpoint_id(sid.value)
    except OSError:
        return None                            # no output device at all
    finally:
        if sid:
            ole32.CoTaskMemFree(sid)
        for obj in (dev, enum):
            if obj:
                _release(obj)
        if inited:
            ole32.CoUninitialize()


def guid_from_endpoint_id(endpoint_id):
    """'{0.0.0.00000000}.{214df35d-...}' -> '{214df35d-...}'"""
    return endpoint_id.rpartition(".")[2] if endpoint_id else None


def endpoint_info(guid):
    """(friendly name, is_bluetooth) for an output device, from the registry."""
    def read(key, name):
        try:
            return str(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return ""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{_RENDER_KEY}\{guid}\Properties") as k:
            name, adapter, enum = read(k, _PKEY_NAME), read(k, _PKEY_ADAPTER), read(k, _PKEY_ENUMERATOR)
    except OSError:
        return "", False
    friendly = f"{name} ({adapter})" if adapter else name
    return friendly, enum.upper() in BLUETOOTH_ENUMERATORS


class WindowsCapture(Capture):
    def __init__(self, on_chunk):
        super().__init__(on_chunk)
        self._pa = None
        self._stream = None

    def default_id(self):
        return default_render_guid()

    def start(self):
        guid = default_render_guid()
        friendly, bluetooth = endpoint_info(guid) if guid else ("", False)
        self._pa = pyaudio.PyAudio()               # fresh instance = fresh device list
        try:
            dev = self._find_loopback(friendly)
            rate, channels = int(dev["defaultSampleRate"]), int(dev["maxInputChannels"])

            def callback(in_data, frame_count, time_info, status):
                samples = np.frombuffer(in_data, dtype=np.float32).reshape(-1, channels).mean(axis=1)
                self.on_chunk(samples, time.perf_counter())
                return (None, pyaudio.paContinue)

            self._stream = self._pa.open(format=pyaudio.paFloat32, channels=channels, rate=rate,
                                         input=True, input_device_index=dev["index"],
                                         frames_per_buffer=HOP, stream_callback=callback)
        except Exception:
            self.stop()
            raise
        name = friendly or dev["name"].replace(" [Loopback]", "")
        self.device = Device(id=guid, name=name, bluetooth=bluetooth, samplerate=rate)

    def _find_loopback(self, friendly):
        if friendly:
            for dev in self._pa.get_loopback_device_info_generator():
                if dev["name"].startswith(friendly):
                    return dev
        return self._pa.get_default_wasapi_loopback()

    def stop(self):
        stream, self._stream = self._stream, None
        pa, self._pa = self._pa, None
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
        if pa is not None:
            pa.terminate()
