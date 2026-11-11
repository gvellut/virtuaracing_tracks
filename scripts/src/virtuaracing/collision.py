from struct import Struct

from attrs import define

from .rom import ROM_UNITS_PER_GLTF_UNIT, WORD, Track

COLLISION_EXTENSION = "VIRTUARACING_track_collision"
COLLISION_POINTERS = Struct(">4I")
TILE_COLUMNS = 128
TILE_SIZE = 512 / ROM_UNITS_PER_GLTF_UNIT
GRID_ORIGIN = -0x8000 / ROM_UNITS_PER_GLTF_UNIT
SURFACE_CELLS_PER_TILE = 16
HEIGHT_CELLS_PER_TILE = 4
HEIGHT_UNITS_PER_GLTF_UNIT = 8 * ROM_UNITS_PER_GLTF_UNIT
BLOCKED_SURFACE = 2


@define(frozen=True)
class CollisionGrid:
    tile_index: bytes
    tiles: bytes
    rows: int


@define(frozen=True)
class TrackCollision:
    surface: CollisionGrid
    height: CollisionGrid


def read_grid(
    rom: bytes, index_start: int, tiles_start: int, tile_size: int
) -> CollisionGrid:
    tile_index = rom[index_start:tiles_start]
    rows, remainder = divmod(len(tile_index), TILE_COLUMNS * WORD.size)
    if not rows or remainder:
        raise ValueError(f"Invalid collision tile index at 0x{index_start:06X}.")

    # Several map locations share a tile, so the largest referenced ID
    # determines the size of the tile data.
    tile_count = 1 + max(tile_id for (tile_id,) in WORD.iter_unpack(tile_index))
    tiles = rom[tiles_start : tiles_start + tile_count * tile_size]
    if len(tiles) != tile_count * tile_size:
        raise ValueError(f"Truncated collision tile data at 0x{tiles_start:06X}.")
    return CollisionGrid(tile_index, tiles, rows)


def read_collision(rom: bytes, track: Track) -> TrackCollision:
    height_index, height_tiles, surface_index, surface_tiles = (
        COLLISION_POINTERS.unpack_from(rom, track.collision_pointers)
    )
    # Each surface byte packs four cells. A height cell has four signed words.
    surface = read_grid(
        rom, surface_index, surface_tiles, SURFACE_CELLS_PER_TILE**2 // 4
    )
    height = read_grid(rom, height_index, height_tiles, HEIGHT_CELLS_PER_TILE**2 * 8)
    return TrackCollision(surface, height)
