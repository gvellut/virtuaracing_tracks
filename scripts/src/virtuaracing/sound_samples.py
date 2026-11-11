from struct import unpack_from

SOUND_DRIVER = 0x0C0000
DELTA_TABLE = 0x0100
LOCAL_SAMPLE_TABLE = 0x0B3F
STREAM_SAMPLE_TABLE = SOUND_DRIVER + 0x0B6F
STREAM_POINTERS = 0x0E8992
PCM_RATE = 7_000
ALTERNATE_SAMPLE_DATA = 0x0C5672
LOCAL_SAMPLE_DATA = 0x1550
LOCAL_SAMPLE_COUNT = 6
DESCRIPTOR_SIZE = 8


def decode_sample(data: bytes, deltas: bytes, initial: int) -> bytes:
    samples = bytearray()
    value = initial
    for packed in data:
        for nibble in (packed >> 4, packed & 0xF):
            value = (value + deltas[nibble]) & 0xFF
            samples.append(value)
    return bytes(samples)


def local_sample(bank: bytes, offset: int) -> bytes:
    if (
        offset % DESCRIPTOR_SIZE
        or not 0 <= offset < LOCAL_SAMPLE_COUNT * DESCRIPTOR_SIZE
    ):
        raise ValueError(f"Invalid local sample descriptor offset 0x{offset:02X}.")
    start, length, initial = unpack_from("<HHB", bank, LOCAL_SAMPLE_TABLE + offset + 2)
    packed = bank[start : start + length]
    return decode_sample(packed, bank[DELTA_TABLE : DELTA_TABLE + 16], initial)


def streamed_sample(rom: bytes, index: int) -> bytes:
    start, end = unpack_from(">II", rom, STREAM_POINTERS + index * 8)
    _, length, initial = unpack_from("<HHB", rom, STREAM_SAMPLE_TABLE + index * 8 + 2)
    deltas = rom[SOUND_DRIVER + DELTA_TABLE : SOUND_DRIVER + DELTA_TABLE + 16]
    return decode_sample(rom[start : min(start + length, end)], deltas, initial)
