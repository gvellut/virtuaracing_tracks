import wave
from array import array
from pathlib import Path
from struct import pack, unpack_from
from sys import byteorder
from tempfile import TemporaryDirectory

from .picodrive import STARTUP_FRAMES, STEREO_FRAME_BYTES, PicoDrive

SOUND_DRIVER = 0x0C0000
DELTA_TABLE = SOUND_DRIVER + 0x0100
LOCAL_SAMPLE_TABLE = SOUND_DRIVER + 0x0B3F
STREAM_SAMPLE_TABLE = SOUND_DRIVER + 0x0B6F
STREAM_POINTERS = 0x0E8992
MUSIC_POINTERS = 0x0E8AAE
ALTERNATE_SAMPLE_DATA = 0x0C5672
MUSIC_WITH_ALTERNATE_SAMPLE = 0x10
PCM_RATE = 7_000
MUSIC_STOP_SECONDS = 44
EFFECT_SECONDS = 4
SILENCE_THRESHOLD = 16

BOOT_REDIRECT = 0x0201CC
HARNESS_ADDRESS = 0x137000
Z80_BUS_REQUEST = 0xA11100
Z80_SOUND_COMMAND = 0xA01C09
Z80_ENGINE_PITCH = 0xA01FA0

MUSIC_NAMES = {
    0x05: "race_start_medium",
    0x06: "race_start_beginner_expert",
    0x10: "time_extend",
}
LOOPING_MUSIC = {0x00, 0x01, 0x03, 0x17, 0x18}
EFFECT_NAMES = {
    0xA2: "menu_move",
    0xA4: "countdown_first",
    0xA5: "countdown_second",
    0xE4: "engine_transition",
}
PCM_NAMES = {0x05: "car_impact", 0x09: "wall_impact"}


def jsr(address: int) -> bytes:
    return pack(">HI", 0x4EB9, address)


def move_word(value: int, address: int) -> bytes:
    return pack(">HHI", 0x33FC, value, address)


def move_byte(value: int, address: int) -> bytes:
    return pack(">HHI", 0x13FC, value, address)


def audio_rom(
    rom: bytes, command: int, *, music: int | None = None, pitch: int | None = None
) -> bytes:
    # Redirect the 68000 immediately after it loads the game's Z80 sound driver.
    # Keep VBlank active and leave game logic and controller input idle.
    program = bytearray.fromhex("46fc 2700")  # move.w #$2700,sr
    program.extend(move_word(0x8164, 0xC00004))
    program.extend(jsr(0x021672))  # Silence both engine channels.
    program.extend(pack(">H", 0x7800 | (STARTUP_FRAMES - 1)))  # moveq #frames-1,d4
    program.extend(
        bytes.fromhex(
            "0839 0003 00c00005 66f6 "  # Wait for the previous VBlank to end.
            "0839 0003 00c00005 67f6 "  # Wait for the next VBlank to start.
            "51cc ffea"  # dbra d4,wait
        )
    )

    if music is not None:
        if music == MUSIC_WITH_ALTERNATE_SAMPLE:
            program.extend(move_byte(1, 0xFFD884))
            program.extend(jsr(0x034992))
        program.extend(pack(">H", 0x7000 | music))  # moveq #song,d0
        program.extend(jsr(0x035016))  # Copy the song into Z80 RAM.

    program.extend(move_word(0x0100, Z80_BUS_REQUEST))
    program.extend(bytes.fromhex("0839 0000 00a11100 66f6"))  # Wait for the Z80 bus.
    if pitch is not None:
        program.extend(move_word(pitch, Z80_ENGINE_PITCH))
        program.extend(move_word(pitch, Z80_ENGINE_PITCH + 2))
    program.extend(move_byte(command, Z80_SOUND_COMMAND))
    program.extend(move_word(0, Z80_BUS_REQUEST))
    program.extend(bytes.fromhex("60fe"))  # Stay idle while the sound driver runs.

    patched = bytearray(rom)
    patched[BOOT_REDIRECT : BOOT_REDIRECT + 6] = pack(">HI", 0x4EF9, HARNESS_ADDRESS)
    patched[HARNESS_ADDRESS : HARNESS_ADDRESS + len(program)] = program
    return bytes(patched)


def trim_capture(samples: bytearray, rate: int, duration: float | None) -> bytes:
    values = memoryview(samples).cast("h")
    start = next(
        (index for index, value in enumerate(values) if abs(value) > SILENCE_THRESHOLD),
        None,
    )
    if start is None:
        raise ValueError("The sound driver produced silence.")

    start_frame = max(0, start // 2 - rate // 100)
    if duration is None:
        tail = next(
            index
            for index, value in enumerate(reversed(values))
            if abs(value) > SILENCE_THRESHOLD
        )
        end_frame = (len(values) - tail + 1) // 2 + rate // 10
    else:
        end_frame = start_frame + round(rate * duration)
    result = samples[start_frame * STEREO_FRAME_BYTES : end_frame * STEREO_FRAME_BYTES]
    if byteorder == "big":
        native = array("h")
        native.frombytes(result)
        native.byteswap()
        return native.tobytes()
    return bytes(result)


def write_wave(
    path: Path, samples: bytes, rate: int, channels: int, width: int
) -> None:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(width)
        output.setframerate(rate)
        output.writeframes(samples)


def decode_sample(data: bytes, deltas: bytes, initial: int) -> bytes:
    samples = bytearray()
    value = initial
    for packed in data:
        for nibble in (packed >> 4, packed & 0xF):
            value = (value + deltas[nibble]) & 0xFF
            samples.append(value)
    return bytes(samples)


def export_samples(rom: bytes, output: Path) -> list[Path]:
    deltas = rom[DELTA_TABLE : DELTA_TABLE + 16]
    paths = []
    # Entries zero and one point to the same all-zero sample.
    for index in range(2, 31):
        start, end = unpack_from(">II", rom, STREAM_POINTERS + index * 8)
        _, length, initial = unpack_from(
            "<HHB", rom, STREAM_SAMPLE_TABLE + index * 8 + 2
        )
        data = rom[start : min(start + length, end)]
        label = PCM_NAMES.get(index, f"sample_{index:02d}")
        path = output / f"{label}.wav"
        write_wave(path, decode_sample(data, deltas, initial), PCM_RATE, 1, 1)
        paths.append(path)

    for index in range(6):
        start, length, initial = unpack_from(
            "<HHB", rom, LOCAL_SAMPLE_TABLE + index * 8 + 2
        )
        data = rom[SOUND_DRIVER + start : SOUND_DRIVER + start + length]
        path = output / f"driver_sample_{index:02d}.wav"
        write_wave(path, decode_sample(data, deltas, initial), PCM_RATE, 1, 1)
        paths.append(path)
        if start == 0x154F:
            # The alternate bank is loaded one byte after the sample pointer.
            data = (
                data[:1]
                + rom[ALTERNATE_SAMPLE_DATA : ALTERNATE_SAMPLE_DATA + length - 1]
            )
            path = output / f"driver_sample_{index:02d}_alternate.wav"
            write_wave(path, decode_sample(data, deltas, initial), PCM_RATE, 1, 1)
            paths.append(path)
    return paths


def export_audio(
    rom: bytes, core_path: Path, output: Path, loop_seconds: int
) -> tuple[int, int]:
    music_dir = output / "music"
    effects_dir = output / "effects"
    with PicoDrive(core_path) as core, TemporaryDirectory() as directory:
        temporary_rom = Path(directory) / "audio.md"
        music_dir.mkdir(parents=True, exist_ok=True)
        effects_dir.mkdir(parents=True, exist_ok=True)

        def render(
            path: Path,
            command: int,
            *,
            music: int | None = None,
            pitch: int | None = None,
            duration: int | None = None,
        ) -> None:
            temporary_rom.write_bytes(audio_rom(rom, command, music=music, pitch=pitch))
            if duration is not None:
                seconds = duration + 1
            else:
                seconds = MUSIC_STOP_SECONDS if music is not None else EFFECT_SECONDS
            try:
                rate, samples = core.render(temporary_rom, seconds)
                pcm = trim_capture(samples, rate, duration)
            except ValueError as error:
                raise ValueError(f"{path.name}: {error}") from error
            write_wave(path, pcm, rate, 2, 2)

        music_offsets = set()
        for index in range(31):
            (offset,) = unpack_from(">I", rom, MUSIC_POINTERS + index * 4)
            if offset in music_offsets:
                continue
            music_offsets.add(offset)
            name = MUSIC_NAMES.get(index, f"music_{index:02d}")
            duration = loop_seconds if index in LOOPING_MUSIC else None
            render(music_dir / f"{name}.wav", 0x81, music=index, duration=duration)

        # A3 is a fade command. E2/E3 stop the engine channels.
        effects = [*range(0xA0, 0xA3), *range(0xA4, 0xA8), 0xE4]
        for index, command in enumerate(effects, 1):
            name = EFFECT_NAMES.get(command, f"effect_{index:02d}")
            render(effects_dir / f"{name}.wav", command)

        for mode, command in (("single", 0xE1), ("dual", 0xE0)):
            for name, pitch in (("idle", 0x1D21), ("high", 0x27F0)):
                render(
                    effects_dir / f"engine_{mode}_{name}.wav",
                    command,
                    pitch=pitch,
                    duration=3,
                )

    sample_paths = export_samples(rom, effects_dir)
    return len(music_offsets), len(effects) + 4 + len(sample_paths)
