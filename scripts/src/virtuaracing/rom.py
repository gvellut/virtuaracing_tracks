from hashlib import sha256
from math import atan2
from pathlib import Path
from struct import Struct

from attrs import define

EUROPE_SHA256 = "4239e75eb42db439eb68e5a3ced67679598192898db08ca2402d0607621aa891"
ROM_UNITS_PER_GLTF_UNIT = 32

WORD = Struct(">H")
POINTER = Struct(">I")
VERTEX = Struct(">hhh")
TRIANGLE = 0x10
CULL_BACK_FACE = 0x40
DRAW_LAYER_MASK = 0x0F
ROAD_MARKING_LAYER = 5

type Position = tuple[int, int, int]
type Color = tuple[int, int, int]
type Palette = list[tuple[float, float, float]]


@define(frozen=True)
class Track:
    name: str
    pointer_table: int
    geometry_end: int
    palette: int
    collision_pointers: int
    camera_position: Position
    camera_sin_cos: tuple[int, int]

    @property
    def camera_pitch(self) -> float:
        sine, cosine = self.camera_sin_cos
        return -atan2(sine, cosine)


# Camera position and pitch were read from the SVP at the single-player
# countdown, at 0x30FE80 and in the 0x30EC0E view matrix respectively.
TRACKS = [
    Track(
        "beginner",
        0x138000,
        0x14BDD0,
        0x1D3020,
        0x03523C,
        (-7392, 381, -7330),
        (0x0964, 0x3F4E),
    ),
    Track(
        "medium",
        0x14C000,
        0x16254E,
        0x1D30A0,
        0x035284,
        (-6572, 1018, -34),
        (0x0919, 0x3F59),
    ),
    Track(
        "expert",
        0x164000,
        0x17EA5C,
        0x1D3120,
        0x0352CC,
        (-10224, 180, -6226),
        (0x0964, 0x3F4E),
    ),
]


@define(frozen=True)
class Face:
    vertices: list[Position]
    color: Color
    double_sided: bool


def load_rom(path: Path) -> bytes:
    rom = path.read_bytes()
    if sha256(rom).hexdigest() != EUROPE_SHA256:
        raise ValueError(
            "Expected the original, unmodified European Virtua Racing ROM (.md)."
        )
    return rom


def to_gltf_axes(position: Position) -> Position:
    x, y, z = position
    return x, y, -z


def linear_channel(level: int) -> float:
    srgb = level / 7
    return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4


def read_palette(rom: bytes, offset: int) -> Palette:
    return [
        (
            linear_channel((word >> 1) & 7),
            linear_channel((word >> 5) & 7),
            linear_channel((word >> 9) & 7),
        )
        for (word,) in WORD.iter_unpack(rom[offset : offset + 32])
    ]


def read_polygon_block(
    rom: bytes, start: int, palette: Palette, *, lift_markings: bool = False
) -> tuple[list[Face], int]:
    (last_face,) = WORD.unpack_from(rom, start)
    offset = start + WORD.size
    faces = []
    for _ in range(last_face + 1):
        colors, flags = rom[offset : offset + 2]
        offset += 2
        vertex_count = 3 if flags & TRIANGLE else 4
        # SVP draws lane paint over the road even when they share a plane.
        # A small lift preserves that ordering in a depth-buffered viewer.
        lift = (
            2 if lift_markings and flags & DRAW_LAYER_MASK == ROAD_MARKING_LAYER else 0
        )
        vertices = []
        for _ in range(vertex_count):
            x, y, z = VERTEX.unpack_from(rom, offset)
            vertices.append(to_gltf_axes((x, y + lift, z)))
            offset += VERTEX.size
        first_color = palette[colors >> 4]
        second_color = palette[colors & 15]
        red, green, blue = (
            round((first + second) * 127.5)
            for first, second in zip(first_color, second_color)
        )
        faces.append(Face(vertices, (red, green, blue), not flags & CULL_BACK_FACE))
    return faces, offset


def read_faces(rom: bytes, track: Track) -> list[Face]:
    palette = read_palette(rom, track.palette)
    (first_segment,) = POINTER.unpack_from(rom, track.pointer_table)
    segments = [
        pointer
        for (pointer,) in POINTER.iter_unpack(rom[track.pointer_table : first_segment])
    ]
    ends = [*segments[1:], track.geometry_end]
    faces = []

    for start, end in zip(segments, ends, strict=True):
        segment, offset = read_polygon_block(rom, start, palette, lift_markings=True)
        if offset != end:
            raise ValueError(f"Invalid {track.name} segment length at 0x{start:06X}.")
        faces.extend(segment)

    return faces
