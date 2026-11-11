from ctypes import (
    CDLL,
    CFUNCTYPE,
    POINTER,
    Structure,
    byref,
    c_bool,
    c_char_p,
    c_double,
    c_float,
    c_int,
    c_int16,
    c_size_t,
    c_uint,
    c_void_p,
    cast,
    string_at,
)
from math import ceil
from os import fsencode
from pathlib import Path
from typing import Self

RETRO_SET_PIXEL_FORMAT = 10
RETRO_GET_AUDIO_VIDEO_ENABLE = 0x1002F
RETRO_PIXEL_FORMAT_RGB565 = 2
RETRO_AUDIO_ENABLE = 2
STEREO_FRAME_BYTES = 4
STARTUP_FRAMES = 15


class GameInfo(Structure):
    _fields_ = [
        ("path", c_char_p),
        ("data", c_void_p),
        ("size", c_size_t),
        ("meta", c_char_p),
    ]


class SystemInfo(Structure):
    _fields_ = [
        ("library_name", c_char_p),
        ("library_version", c_char_p),
        ("valid_extensions", c_char_p),
        ("need_fullpath", c_bool),
        ("block_extract", c_bool),
    ]


class AVInfo(Structure):
    _fields_ = [
        ("dimensions", c_uint * 4),
        ("aspect_ratio", c_float),
        ("fps", c_double),
        ("sample_rate", c_double),
    ]


def environment(command: int, data: int) -> bool:
    if command == RETRO_SET_PIXEL_FORMAT:
        return cast(data, POINTER(c_int))[0] == RETRO_PIXEL_FORMAT_RGB565
    if command == RETRO_GET_AUDIO_VIDEO_ENABLE:
        cast(data, POINTER(c_int))[0] = RETRO_AUDIO_ENABLE
        return True
    return False


class PicoDrive:
    def __init__(self, path: Path) -> None:
        self.core = CDLL(str(path.resolve()))
        self.pcm = bytearray()
        try:
            self.core.retro_api_version.restype = c_uint
            self.core.retro_get_system_info.argtypes = [POINTER(SystemInfo)]
            self.core.retro_get_system_info.restype = None
            self.core.retro_get_system_av_info.argtypes = [POINTER(AVInfo)]
            self.core.retro_get_system_av_info.restype = None
            self.core.retro_load_game.argtypes = [POINTER(GameInfo)]
            self.core.retro_load_game.restype = c_bool
            for method in (
                self.core.retro_init,
                self.core.retro_deinit,
                self.core.retro_run,
                self.core.retro_unload_game,
            ):
                method.argtypes = []
                method.restype = None
        except AttributeError as error:
            raise ValueError("Expected a PicoDrive Libretro shared library.") from error

        info = SystemInfo()
        self.core.retro_get_system_info(byref(info))
        if info.library_name != b"PicoDrive" or self.core.retro_api_version() != 1:
            raise ValueError(
                "Expected a PicoDrive Libretro core implementing API version 1."
            )

        # Keep the C callbacks alive for as long as the core can call them.
        self.callbacks = [
            CFUNCTYPE(c_bool, c_uint, c_void_p)(environment),
            CFUNCTYPE(None, c_void_p, c_uint, c_uint, c_size_t)(lambda *_: None),
            CFUNCTYPE(None, c_int16, c_int16)(self.capture_sample),
            CFUNCTYPE(c_size_t, c_void_p, c_size_t)(self.capture_batch),
            CFUNCTYPE(None)(lambda: None),
            CFUNCTYPE(c_int16, c_uint, c_uint, c_uint, c_uint)(lambda *_: 0),
        ]
        setters = (
            self.core.retro_set_environment,
            self.core.retro_set_video_refresh,
            self.core.retro_set_audio_sample,
            self.core.retro_set_audio_sample_batch,
            self.core.retro_set_input_poll,
            self.core.retro_set_input_state,
        )
        for setter, callback in zip(setters, self.callbacks, strict=True):
            setter.argtypes = [type(callback)]
            setter.restype = None
            setter(callback)

    def __enter__(self) -> Self:
        self.core.retro_init()
        return self

    def __exit__(self, *_: object) -> None:
        self.core.retro_deinit()

    def capture_sample(self, left: int, right: int) -> None:
        samples = (c_int16 * 2)(left, right)
        self.pcm.extend(bytes(samples))

    def capture_batch(self, data: int, frames: int) -> int:
        self.pcm.extend(string_at(data, frames * STEREO_FRAME_BYTES))
        return frames

    def render(self, rom: Path, seconds: float) -> tuple[int, bytearray]:
        self.pcm = bytearray()
        game = GameInfo(fsencode(rom), None, 0, None)
        if not self.core.retro_load_game(byref(game)):
            raise ValueError("PicoDrive could not load the temporary audio ROM.")
        try:
            info = AVInfo()
            self.core.retro_get_system_av_info(byref(info))
            if info.fps <= 0 or info.sample_rate <= 0:
                raise ValueError("PicoDrive returned invalid audio timing.")
            for _ in range(STARTUP_FRAMES):
                self.core.retro_run()
            self.pcm.clear()
            for _ in range(ceil(info.fps * seconds)):
                self.core.retro_run()
            if not self.pcm:
                raise ValueError("PicoDrive did not return any audio samples.")
            return round(info.sample_rate), self.pcm
        finally:
            self.core.retro_unload_game()
