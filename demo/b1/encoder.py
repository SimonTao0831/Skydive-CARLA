"""One B1 viewer per process. Serialize native codec lifetime on one worker."""
import asyncio
import ctypes as C
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image


def config(cfg):
    # High profile, levels 4.2, 5.0, 5.1 and 5.2.
    level = (42 if cfg.height <= 1080 else 50 if cfg.height <= 1440 and cfg.fps <= 40
             else 51 if cfg.fps <= 30 else 52)
    return dict(codec=f"avc1.6400{level:02x}", w=cfg.width, h=cfg.height)


class Encoder:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lib = C.CDLL(str(Path(__file__).with_name("nv.so")))
        self.lib.start.argtypes = [C.c_int]*4
        self.lib.finish.argtypes = []
        self.lib.finish.restype = None
        self.lib.encode.argtypes = [C.c_char_p,C.c_int,C.c_int,C.POINTER(C.c_void_p),
                                     C.POINTER(C.c_int)]
        self.pool = ThreadPoolExecutor(max_workers=1)

    async def __aenter__(self):
        cfg = self.cfg
        try:
            result = await asyncio.get_running_loop().run_in_executor(
                self.pool,self.lib.start,cfg.width,cfg.height,cfg.mbps,cfg.fps)
            if result < 0:
                raise RuntimeError(f"NVENC initialization failed ({result})")
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        # A cancelled asyncio future may still be executing native code.
        self.pool.submit(self.lib.finish)
        self.pool.shutdown(wait=True)

    async def __aexit__(self, *args):
        self.close()

    def packet(self, image, frame):
        if (image.width,image.height) != (self.cfg.width,self.cfg.height):
            raise ValueError("Unexpected encoder input dimensions")
        raw = (image.tobytes("raw","BGRX") if isinstance(image,Image.Image)
               else bytes(image.raw_data))
        p, key = C.c_void_p(), C.c_int()
        size = self.lib.encode(raw,len(raw),frame-1,C.byref(p),C.byref(key))
        if size <= 0 or not p.value or (frame == 1 and not key.value):
            raise RuntimeError(f"NVENC packet failure ({size})")
        return struct.pack("!IB",frame,bool(key.value)) + C.string_at(p,size)

    async def encode(self, image, frame):
        return await asyncio.get_running_loop().run_in_executor(self.pool,self.packet,image,frame)
