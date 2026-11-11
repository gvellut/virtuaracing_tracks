import wave
from pathlib import Path
from struct import unpack_from

from .sound_render import render_waveform
from .sound_samples import (
    DESCRIPTOR_SIZE,
    LOCAL_SAMPLE_COUNT,
    PCM_RATE,
    local_sample,
    streamed_sample,
)
from .sound_sequence import (
    ALTERNATE_MUSIC,
    MUSIC_COUNT,
    MUSIC_POINTERS,
    Sequencer,
    effect_sequence,
    music_sequence,
    read_driver_data,
)

MUSIC_STOP_SECONDS = 44
EFFECT_SECONDS = 4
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


def write_wave(
    path: Path, samples: bytes, rate: int, channels: int, width: int
) -> None:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(width)
        output.setframerate(rate)
        output.writeframes(samples)


def export_samples(rom: bytes, output: Path) -> int:
    count = 0
    # Entries zero and one point to the same all-zero sample.
    for index in range(2, 31):
        label = PCM_NAMES.get(index, f"sample_{index:02d}")
        write_wave(output / f"{label}.wav", streamed_sample(rom, index), PCM_RATE, 1, 1)
        count += 1

    bank = read_driver_data(rom)
    alternate_bank = read_driver_data(rom, ALTERNATE_MUSIC)
    for index in range(LOCAL_SAMPLE_COUNT):
        offset = index * DESCRIPTOR_SIZE
        samples = local_sample(bank, offset)
        label = f"driver_sample_{index:02d}"
        write_wave(output / f"{label}.wav", samples, PCM_RATE, 1, 1)
        count += 1
        alternate = local_sample(alternate_bank, offset)
        if alternate != samples:
            write_wave(output / f"{label}_alternate.wav", alternate, PCM_RATE, 1, 1)
            count += 1
    return count


def export_sequence(
    path: Path, sequence: Sequencer, limit: int, duration: int | None = None
) -> None:
    try:
        rate, samples = render_waveform(sequence, limit, duration)
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from error
    write_wave(path, samples, rate, 2, 2)


def export_audio(rom: bytes, output: Path, loop_seconds: int) -> tuple[int, int]:
    music_dir = output / "music"
    effects_dir = output / "effects"
    music_dir.mkdir(parents=True, exist_ok=True)
    effects_dir.mkdir(parents=True, exist_ok=True)

    music_offsets = set()
    for index in range(MUSIC_COUNT):
        (offset,) = unpack_from(">I", rom, MUSIC_POINTERS + index * 4)
        if offset in music_offsets:
            continue
        music_offsets.add(offset)
        name = MUSIC_NAMES.get(index, f"music_{index:02d}")
        duration = loop_seconds if index in LOOPING_MUSIC else None
        limit = MUSIC_STOP_SECONDS if duration is None else duration + 1
        export_sequence(
            music_dir / f"{name}.wav", music_sequence(rom, index), limit, duration
        )

    # A3 fades music. E2 and E3 stop the engine channels.
    effects = [*range(0xA0, 0xA3), *range(0xA4, 0xA8), 0xE4]
    for index, command in enumerate(effects, 1):
        name = EFFECT_NAMES.get(command, f"effect_{index:02d}")
        export_sequence(
            effects_dir / f"{name}.wav", effect_sequence(rom, command), EFFECT_SECONDS
        )

    for mode, command in (("single", 0xE1), ("dual", 0xE0)):
        # Keep the effective YM2612 pitches of the original idle and high exports.
        for name, pitch in (("idle", 0x1D00), ("high", 0x2700)):
            path = effects_dir / f"engine_{mode}_{name}.wav"
            export_sequence(
                path, effect_sequence(rom, command, pitch), EFFECT_SECONDS, 3
            )

    return len(music_offsets), len(effects) + 4 + export_samples(rom, effects_dir)
