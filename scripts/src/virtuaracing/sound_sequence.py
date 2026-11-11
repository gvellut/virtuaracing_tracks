from enum import IntEnum
from struct import unpack_from

from attrs import define, field

from .sound_samples import (
    ALTERNATE_SAMPLE_DATA,
    LOCAL_SAMPLE_DATA,
    SOUND_DRIVER,
    local_sample,
)

MUSIC_POINTERS = 0x0E8AAE
MUSIC_COUNT = 31
EFFECT_POINTERS = 0x0E48
SONG_ADDRESS = 0x1872
SONG_END = 0x1BF5
ALTERNATE_MUSIC = 0x10
MUSIC_CHANNELS = (6, 0, 2, 1, 5, 4)
NOTE_FREQUENCIES = 0x071B
PITCH_ENVELOPES = 0x0FF2
EFFECT_INSTRUMENTS = 0x0F8E
PERCUSSION_TABLE = 0x0DB1
PERCUSSION_INSTRUMENTS = 0x0DBD
INSTRUMENT_SIZE = 25
OPERATOR_OFFSETS = (0, 8, 4, 12)
KEY_CONTROL = 0x28
DAC_ENABLE = 0x2B

type RegisterWrite = tuple[int, int, int]


class Command(IntEnum):
    PAN = 0xE0
    VOLUME = 0xE1
    TIE = 0xE2
    INSTRUMENT = 0xE3
    END = 0xE4
    ENVELOPE = 0xE5
    JUMP = 0xE6
    REPEAT = 0xE7
    CALL = 0xE8
    RETURN = 0xE9
    TRANSPOSE = 0xEA
    SLIDE = 0xEB
    END_PERCUSSION = 0xEC
    FADE_FAST = 0xED
    FADE_LONG = 0xEE
    FADE = 0xEF
    FADE_SLOW = 0xF0


FADE_TIMINGS = {
    Command.FADE_FAST: (32, 3),
    Command.FADE_LONG: (42, 4),
    Command.FADE: (32, 4),
    Command.FADE_SLOW: (42, 5),
}


def word(data: bytes, offset: int) -> int:
    return unpack_from("<H", data, offset)[0]


def signed_byte(value: int) -> int:
    return (value ^ 0x80) - 0x80


def read_driver_data(rom: bytes, music: int | None = None) -> bytes:
    bank = bytearray(rom[SOUND_DRIVER : SOUND_DRIVER + SONG_END])
    if music is not None:
        # The song's internal pointers address the driver RAM after this copy.
        source = unpack_from(">I", rom, MUSIC_POINTERS + music * 4)[0]
        bank[SONG_ADDRESS:] = rom[source : source + SONG_END - SONG_ADDRESS]
    if music == ALTERNATE_MUSIC:
        # This cue uses the second PCM bank that the 68000 copies into the driver.
        size = SONG_ADDRESS - LOCAL_SAMPLE_DATA
        bank[LOCAL_SAMPLE_DATA:SONG_ADDRESS] = rom[
            ALTERNATE_SAMPLE_DATA : ALTERNATE_SAMPLE_DATA + size
        ]
    return bytes(bank)


@define
class Channel:
    hardware: int
    cursor: int
    transpose: int
    volume: int
    duration_scale: int
    instruments: int
    active: bool = True
    remaining: int = 1
    last_duration: int = 0
    sample_note: int = 0x80
    pan: int = 0xC0
    levels: bytes = b"\x7f" * 4
    frequency: int = 0
    tied: bool = False
    resting: bool = False
    slide: bool = False
    detune: int = 0
    gate: int = 0
    gate_remaining: int = 0
    envelope: int | None = None
    envelope_position: int = 0
    repeats: dict[int, int] = field(factory=dict)
    returns: list[int] = field(factory=list)

    def read(self, bank: bytes) -> int:
        value = bank[self.cursor]
        self.cursor += 1
        return value

    def read_word(self, bank: bytes) -> int:
        value = word(bank, self.cursor)
        self.cursor += 2
        return value


@define
class Sequencer:
    bank: bytes
    channels: list[Channel]
    tempo: int = 0
    tempo_count: int = 0
    rhythm: Channel | None = None
    percussion: Channel | None = None
    fade_steps: int = 0
    fade_interval: int = 0
    fade_count: int = 0
    fade_pending: bool = False
    writes: list[RegisterWrite] = field(factory=list)
    sample: bytes | None = None

    def register(self, bank: int, register: int, value: int) -> None:
        self.writes.append((bank, register, value & 0xFF))

    def channel_register(self, channel: Channel, register: int, value: int) -> None:
        self.register(channel.hardware >> 2, register + (channel.hardware & 3), value)

    def key_off(self, channel: Channel) -> None:
        if not channel.tied:
            self.register(0, KEY_CONTROL, channel.hardware)

    def levels(self, channel: Channel) -> None:
        for offset, level in zip(OPERATOR_OFFSETS, channel.levels, strict=True):
            if level & 0x80:
                level += channel.volume
            self.channel_register(channel, 0x40 + offset, level & 0x7F)

    def instrument(self, channel: Channel, start: int) -> None:
        data = self.bank[start : start + INSTRUMENT_SIZE]
        self.channel_register(channel, 0xB4, channel.pan)
        self.channel_register(channel, 0xB0, data[0])
        for group, register in enumerate((0x30, 0x50, 0x60, 0x70, 0x80)):
            for operator, offset in enumerate(OPERATOR_OFFSETS):
                self.channel_register(
                    channel, register + offset, data[1 + group * 4 + operator]
                )
        channel.levels = data[21:25]
        self.levels(channel)

    def command(self, channel: Channel, opcode: int) -> None:
        bank = self.bank
        match opcode:
            case Command.PAN:
                channel.pan = (channel.pan & 0x3F) | channel.read(bank)
                self.channel_register(channel, 0xB4, channel.pan)
            case Command.VOLUME:
                channel.volume = (channel.volume + channel.read(bank)) & 0xFF
                self.levels(channel)
            case Command.TIE:
                channel.tied = True
            case Command.INSTRUMENT:
                index = channel.read(bank)
                # The following sequence byte also sets the gate length.
                channel.gate = bank[channel.cursor]
                for offset in OPERATOR_OFFSETS:
                    self.channel_register(channel, 0x80 + offset, 0xFF)
                self.instrument(channel, channel.instruments + index * INSTRUMENT_SIZE)
            case Command.END | Command.END_PERCUSSION:
                channel.active = False
                self.key_off(channel)
                if opcode == Command.END_PERCUSSION:
                    self.sample = b""
                    if self.percussion is not None:
                        self.percussion.active = False
            case Command.ENVELOPE:
                index = channel.read(bank)
                channel.envelope = (
                    word(bank, PITCH_ENVELOPES + 2 * (index - 1)) if index else None
                )
            case Command.JUMP:
                channel.cursor = channel.read_word(bank)
            case Command.REPEAT:
                slot, count = channel.read(bank), channel.read(bank)
                target = channel.read_word(bank)
                remaining = (channel.repeats.get(slot, count) - 1) & 0xFF
                if remaining:
                    channel.repeats[slot] = remaining
                    channel.cursor = target
                else:
                    channel.repeats.pop(slot, None)
            case Command.CALL:
                target = channel.read_word(bank)
                channel.returns.append(channel.cursor)
                channel.cursor = target
            case Command.RETURN:
                channel.cursor = channel.returns.pop()
            case Command.TRANSPOSE:
                channel.transpose = (channel.transpose + channel.read(bank)) & 0xFF
            case Command.SLIDE:
                channel.slide = channel.read(bank) == 1
                if not channel.slide:
                    channel.tied = False
                    channel.detune = 0
            case (
                Command.FADE_FAST | Command.FADE_LONG | Command.FADE | Command.FADE_SLOW
            ):
                self.fade_steps, self.fade_interval = FADE_TIMINGS[opcode]
                self.fade_count = self.fade_interval
                self.fade_pending = True
            case _:
                raise ValueError(
                    f"Unsupported sound command 0x{opcode:02X} at driver offset "
                    f"0x{channel.cursor - 1:04X}."
                )

    def event(self, channel: Channel) -> int | None:
        # Commands can change the read cursor before the next note or duration.
        for _ in range(256):
            opcode = channel.read(self.bank)
            if opcode < Command.PAN:
                return opcode
            self.command(channel, opcode)
            if not channel.active:
                return None
        raise ValueError("Sound commands loop without a note or duration.")

    def duration(self, channel: Channel, value: int) -> None:
        if value < 0x80:
            channel.last_duration = (value * channel.duration_scale) & 0xFF
        else:
            channel.cursor -= 1
        channel.remaining = channel.last_duration

    def frequency(self, channel: Channel) -> None:
        value = (channel.frequency + channel.detune) & 0xFFFF
        f_number = value & 0x7FF
        # Normalize the F-number into the adjacent YM2612 block at an octave boundary.
        if f_number <= 0x283:
            value -= 0x57B
        elif f_number > 0x508:
            value += 0x57C
        if channel.slide:
            channel.frequency = value & 0xFFFF

        if channel.envelope is not None:
            position = channel.envelope_position
            if self.bank[channel.envelope + position] == 0x80:
                position = 0
            value += signed_byte(self.bank[channel.envelope + position])
            channel.envelope_position = position + 1
        self.channel_register(channel, 0xA4, value >> 8)
        self.channel_register(channel, 0xA0, value)

    def step_channel(self, channel: Channel) -> None:
        if not channel.active:
            return
        channel.remaining = (channel.remaining - 1) & 0xFF
        if channel.remaining:
            if channel.resting:
                return
            if channel.gate_remaining:
                channel.gate_remaining -= 1
                if not channel.gate_remaining:
                    self.key_off(channel)
                    return
            if channel.detune or channel.envelope is not None:
                self.frequency(channel)
            return

        channel.tied = False
        channel.resting = False
        event = self.event(channel)
        if event is None:
            return
        self.key_off(channel)
        if event >= 0x80:
            channel.resting = event == 0x80
            if not channel.resting:
                note = (event - 0x81 + channel.transpose) & 0xFF
                octave, pitch = divmod(note, 12)
                channel.frequency = (octave << 11) | word(
                    self.bank, NOTE_FREQUENCIES + pitch * 2
                )
            if channel.slide:
                channel.detune = signed_byte(channel.read(self.bank))
            event = channel.read(self.bank)
        self.duration(channel, event)
        if not channel.tied:
            channel.envelope_position = 0
            channel.gate_remaining = channel.gate
        if not channel.resting:
            self.frequency(channel)
            if channel.frequency and not channel.tied:
                self.register(0, KEY_CONTROL, 0xF0 | channel.hardware)

    def step_rhythm(self, channel: Channel) -> None:
        if not channel.active:
            return
        channel.remaining = (channel.remaining - 1) & 0xFF
        if channel.remaining:
            return
        event = self.event(channel)
        if event is None:
            return
        if event < 0x80:
            channel.cursor -= 1
            event = channel.sample_note
        if event >= 0x90:
            self.sample = local_sample(self.bank, event - 0x90)
            # The driver selects an empty FM percussion entry for a DAC note.
            event = 0x86
        channel.sample_note = event
        voice = (event & 15) - 1
        if voice >= 0:
            if self.percussion is not None:
                self.key_off(self.percussion)
            descriptor = word(self.bank, PERCUSSION_TABLE + voice * 2)
            cursor, transpose, volume = unpack_from("<HBB", self.bank, descriptor)
            preset = self.bank[descriptor + 5]
            self.percussion = Channel(
                6,
                cursor,
                (transpose + channel.transpose) & 0xFF,
                (volume + channel.volume) & 0xFF,
                1,
                0,
            )
            self.instrument(
                self.percussion, word(self.bank, PERCUSSION_INSTRUMENTS + 2 * preset)
            )
            self.percussion.volume = volume
            self.register(0, 0x27, 0)
        self.duration(channel, channel.read(self.bank))

    def step_fade(self) -> None:
        if self.fade_pending:
            for channel in (self.rhythm, self.percussion):
                if channel is not None:
                    channel.active = False
            self.fade_pending = False

        self.fade_count -= 1
        if self.fade_count:
            return
        self.fade_count = self.fade_interval
        self.fade_steps -= 1
        if not self.fade_steps:
            # The driver releases every voice at the end of the fade, including ties.
            for hardware in MUSIC_CHANNELS:
                self.register(0, KEY_CONTROL, hardware)
            if self.rhythm is not None:
                for channel in self.channels:
                    channel.active = False
            return

        if self.rhythm is not None:
            for channel in self.channels:
                volume = (channel.volume + 1) & 0xFF
                if volume < 0x80:
                    channel.volume = volume
                    if channel.active:
                        self.levels(channel)

    def step(self) -> None:
        if self.tempo:
            self.tempo_count -= 1
            if not self.tempo_count:
                self.tempo_count = self.tempo
                for channel in [self.rhythm, *self.channels, self.percussion]:
                    if channel is not None:
                        channel.remaining = (channel.remaining + 1) & 0xFF
        if self.fade_steps:
            self.step_fade()
        if self.rhythm is not None:
            self.step_rhythm(self.rhythm)
        for channel in self.channels:
            self.step_channel(channel)
        if self.percussion is not None:
            self.step_channel(self.percussion)

    def take_writes(self) -> list[RegisterWrite]:
        writes, self.writes = self.writes, []
        return writes

    def take_sample(self) -> bytes | None:
        sample, self.sample = self.sample, None
        return sample


def music_sequence(rom: bytes, index: int) -> Sequencer:
    bank = read_driver_data(rom, index)
    instruments, count, _, scale, tempo = unpack_from("<HBBBB", bank, SONG_ADDRESS)
    channels = []
    for i, hardware in enumerate(MUSIC_CHANNELS[:count]):
        cursor, transpose, volume = unpack_from("<HBB", bank, SONG_ADDRESS + 6 + 4 * i)
        channels.append(
            Channel(hardware, cursor, transpose, volume, scale, instruments)
        )
    rhythm, *melody = channels
    return Sequencer(bank, melody, tempo, tempo, rhythm)


def effect_sequence(rom: bytes, command: int, pitch: int = 0) -> Sequencer:
    bank = read_driver_data(rom)
    if command >= 0xE0:
        sequence = Sequencer(bank, [])
        # Engine sounds are sustained FM patches whose frequency is set by the game.
        for channel, registers, values in [(5, 0x0982, 0x09A0), (4, 0x0964, 0x09BE)]:
            if (command == 0xE1 and channel == 5) or (command == 0xE4 and channel == 4):
                continue
            for register, value in zip(
                bank[registers : registers + 30], bank[values : values + 30]
            ):
                sequence.register(1, register, value)
            sequence.register(1, 0xA4 + (channel & 3), pitch >> 8)
            sequence.register(1, 0xA0 + (channel & 3), pitch)
            sequence.register(0, KEY_CONTROL, 0xF0 | channel)
        return sequence

    pointer = word(bank, EFFECT_POINTERS + 2 * (command - 0xA0))
    channels = []
    for i in range(bank[pointer]):
        _, _, hardware, scale, cursor, transpose, volume = unpack_from(
            "<HBBBHBB", bank, pointer + 1 + 9 * i
        )
        channels.append(
            Channel(hardware, cursor, transpose, volume, scale, EFFECT_INSTRUMENTS)
        )
    return Sequencer(bank, channels)
