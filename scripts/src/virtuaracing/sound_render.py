from array import array
from sys import byteorder

from ymfm import YM2612

from .sound_samples import PCM_RATE
from .sound_sequence import DAC_ENABLE, KEY_CONTROL, Sequencer

PAL_CLOCK = 7_600_489
PAL_FRAMES_PER_SECOND = 50
SILENCE_THRESHOLD = 16
DAC_DATA = 0x2A


def render_waveform(
    sequence: Sequencer, limit: int, duration: int | None
) -> tuple[int, bytes]:
    chip = YM2612(clock=PAL_CLOCK)
    rate = chip.sample_rate
    waveform = array("h")
    # Model the output coupling so the YM2612's DC offset stays out of the WAV.
    dc = [value << 16 for value in chip.generate(1).cast("B").cast("i")]
    dac = b""
    dac_position = 0
    dac_remaining = 0
    dac_remainder = 0

    def generate(count: int) -> None:
        raw = chip.generate(count).cast("B").cast("i")
        left, right = dc
        for i in range(0, len(raw), 2):
            l_sample = raw[i] - (left >> 16)
            r_sample = raw[i + 1] - (right >> 16)
            left += l_sample << 7
            right += r_sample << 7
            waveform.append(max(-32768, min(32767, l_sample)))
            waveform.append(max(-32768, min(32767, r_sample)))
        dc[:] = [left, right]

    def advance(remaining: int) -> None:
        nonlocal dac, dac_position, dac_remaining, dac_remainder
        while remaining and dac:
            if not dac_remaining:
                if dac_position == len(dac):
                    dac = b""
                    chip.write(0, DAC_ENABLE)
                    chip.write(1, 0)
                    break
                chip.write(0, DAC_DATA)
                chip.write(1, dac[dac_position])
                dac_position += 1
                dac_remaining, dac_remainder = divmod(rate + dac_remainder, PCM_RATE)
            count = min(remaining, dac_remaining)
            generate(count)
            dac_remaining -= count
            remaining -= count
        if remaining:
            generate(remaining)

    for frame in range(limit * PAL_FRAMES_PER_SECOND):
        start = frame * rate // PAL_FRAMES_PER_SECOND
        remaining = (frame + 1) * rate // PAL_FRAMES_PER_SECOND - start
        sequence.step()
        for bank, address, value in sequence.take_writes():
            chip.write(bank * 2, address)
            chip.write(bank * 2 + 1, value)
            if bank == 0 and address == KEY_CONTROL:
                # Let the envelope process key-off before a same-frame key-on.
                advance(1)
                remaining -= 1

        sample = sequence.take_sample()
        if sample is not None:
            dac = sample
            dac_position = dac_remaining = dac_remainder = 0
            chip.write(2, 0xB6)
            chip.write(3, 0xC0)
            chip.write(0, DAC_ENABLE)
            chip.write(1, 0x80 if dac else 0)
        advance(remaining)

    start = next(
        (i for i, value in enumerate(waveform) if abs(value) > SILENCE_THRESHOLD), None
    )
    if start is None:
        raise ValueError("The sound sequence produced silence.")

    start_frame = max(0, start // 2 - rate // 100)
    if duration is None:
        tail = next(
            i
            for i, value in enumerate(reversed(waveform))
            if abs(value) > SILENCE_THRESHOLD
        )
        end_frame = (len(waveform) - tail + 1) // 2 + rate // 10
    else:
        end_frame = start_frame + rate * duration
    trimmed = waveform[start_frame * 2 : end_frame * 2]
    if byteorder == "big":
        trimmed.byteswap()
    return rate, trimmed.tobytes()
