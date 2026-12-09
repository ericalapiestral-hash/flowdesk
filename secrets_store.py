import ctypes
import json
import os
import tempfile
import threading
from copy import deepcopy
from ctypes import wintypes
from pathlib import Path


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def windows_protect(data, encrypt):
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(data), buffer)
    target = DataBlob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    action = library.CryptProtectData if encrypt else library.CryptUnprotectData
    action.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    action.restype = wintypes.BOOL
    if not action(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        free(target.data)


class SecretStore:
    def __init__(self, directory):
        self.path = directory / "integrations.private"
        self.lock = threading.RLock()
        self.entries = {}
        if self.path.exists():
            data = self.path.read_bytes()
            if os.name == "nt":
                data = windows_protect(data, False)
            self.entries = json.loads(data)

    def get(self, name):
        with self.lock:
            return deepcopy(self.entries.get(name))

    def set(self, name, value):
        with self.lock:
            entries = self.entries.copy()
            if value is None:
                entries.pop(name, None)
            else:
                entries[name] = deepcopy(value)
            data = json.dumps(entries).encode()
            if os.name == "nt":
                data = windows_protect(data, True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as output:
                staged = Path(output.name)
            try:
                staged.write_bytes(data)
                staged.replace(self.path)
            finally:
                staged.unlink(missing_ok=True)
            self.entries = entries
