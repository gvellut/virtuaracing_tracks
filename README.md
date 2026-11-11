# virtuaracing_tracks

Extract and explore the three Mega Drive Virtua Racing circuits in a static Three.js viewer.

## Input ROM

European Virtua Racing Genesis ROM:

https://www.planetemu.net/en/rom/sega-mega-drive/virtua-racing-europe

Use the raw, unmodified 2 MiB European `.md` image. The extractor checks its SHA-256 before reading the track data.

## Run locally

From the repository root, with uv and Python 3.14, Node.js 22.12+ and npm 11.10+:

```sh
uv sync --project scripts --locked
uv run --project scripts --locked virtuaracing extract \
  --rom "assets/ROMS/Virtua Racing (Europe).md" \
  --output-dir website/public/tracks
npm --prefix website ci
npm --prefix website run dev
```

Open [the local viewer](http://127.0.0.1:5173/) in Chrome or Firefox. Drag to orbit, right-drag or use the arrow keys on the focused canvas to pan, and scroll to zoom. **Race start** and **Overhead** reset the view. The VS Code launch configurations run the extractor and the local viewer server.

Add `--embed-collision` to the extract command to include the collision grids and enable **Blocked areas**. The toggle tints visible geometry red wherever its X/Z position lies in a blocked cell.

`npm --prefix website run build` checks the TypeScript 7 code and builds the static site in `website/dist`, including the generated GLBs. Both uv and npm use a seven-day dependency cooldown.

## Export audio and standalone models

The uv project also provides `virtuaracing extract-audio` and `virtuaracing extract-models`. Both take `--rom` and `--output-dir`. The **Extract Virtua Racing audio** and **Extract Virtua Racing models** VS Code configurations use `assets/extracted/` for local output.

- **Audio.** Supply a compiled PicoDrive Libretro core with `--core` or set `PICODRIVE_CORE`. The exporter runs the ROM's Z80 driver in PicoDrive to render 30 unique music cues and the sequenced effects, then decodes the ROM's 4-bit delta PCM samples into mono WAVs at a nominal PAL rate of 7 kHz. Looping cues default to 60 seconds, adjustable with `--loop-seconds`. The engine WAVs capture three-second examples at idle and high pitch. The music table starts at `0x0E8AAE` and the streamed sample table starts at `0x0E8992`. For the core source and its Libretro build files, see [PicoDrive](https://github.com/libretro/picodrive).
- **Models.** The exporter reads 145 counted polygon records between `0x108000` and `0x130242` and adds an assembled `player_car.glb` using the game's wheel offsets. It exports individual car parts and pit crew poses. GLBs record the source offsets in `asset.extras.romOffsets` and use the Beginner palette as the default for standalone models.

## ROM layout

| Circuit | Segment pointers | First segment | Palette | Segments | Faces |
| --- | --- | --- | --- | ---: | ---: |
| Beginner | `0x00138000` | `0x00138200` | `0x001D3020` | 128 | 3,264 |
| Medium | `0x0014C000` | `0x0014C200` | `0x001D30A0` | 128 | 3,657 |
| Expert | `0x00164000` | `0x00164298` | `0x001D3120` | 166 | 4,420 |

The game's 68000 table at `0x0221FC` holds the three segment-table addresses in SVP word units. Each segment table contains big-endian 32-bit ROM offsets and ends at its first segment. A segment starts with a 16-bit face count minus one, followed by a two-byte header and three or four signed 16-bit XYZ triples per face. Positions are absolute. The low header byte uses `0x10` for triangles, `0x20` for the dithering pattern and `0x40` for backface culling.

The two nibbles of the high header byte select colors from the first 16 Genesis CRAM entries of each course's palette. The palette pointers are at `0x0248FC`. The GLB blends the two colors for an unlit surface and slightly lifts road markings to preserve their draw order. It triangulates quads and shares 16-bit positions and indices across faces with matching vertex colors.

Each GLB also contains the single-player countdown camera. Its position was measured in PicoDrive at SVP DRAM `0x30FE80` and its heading and pitch came from the matrix at `0x30EC0E`. Beginner starts in the pit lane. The viewer uses a 48° vertical field of view and a plain sky backdrop.

Format references include [From bytes to 3d](https://freds72.itch.io/virtua-racing/devlog/100269/from-bytes-to-3d) and [Sega Virtua Processor research](https://forums.sonicretro.org/threads/sega-virtua-processor-virtua-racing-research.38296/).

## Track collision and ground

The European ROM stores track collision in two X/Z grids. Each grid uses an index of coarse tiles to locate finer cells. The sizes below are in the render mesh's ROM coordinates.

- **Surface and obstacles.** The game samples four contact points around the car in a grid of 32-unit cells with two bits per cell. Code `0` is the main driving surface, `2` blocks movement, and `1` and `3` occur along verges and road edges. A wall or rail blocks the car where the grid marks its footprint as blocked. When a contact enters a blocked cell, the boundary routine can retry the move in quarter steps and keep the last clear position.
- **Height and slope.** The height grid stores one plane per 128-unit cell. The game evaluates the plane at the car's X/Z position and samples nearby heights to tilt the car along and across the slope.

On Medium's bridge at ROM `Z = 2000`, the surface grid gives road at `X = -6400`, edge strip at `X = -6800`, and blocked space at `X = -6840`. The height lookup follows the rising deck.

| Circuit | Surface index / data | Height index / data |
| --- | --- | --- |
| Beginner | `0x06585A` / `0x06C85A` | `0x03F0DA` / `0x0461DA` |
| Medium | `0x0A1B40` / `0x0A8340` | `0x07F040` / `0x085840` |
| Expert | `0x1AC100` / `0x1B2D00` | `0x185E00` / `0x18C900` |

The 68000 routines for surface lookup, height lookup, and boundary response start at `0x027F1E`, `0x028004`, and `0x027BF2` respectively.

With `--embed-collision`, the optional scene extension `VIRTUARACING_track_collision` points to four GLB buffer views containing the original big-endian data. The two tile indexes store unsigned 16-bit tile IDs in row order, with X increasing across each row and glTF Z increasing between rows. Surface tiles pack 16 × 16 cells, with the leftmost cell in the top two bits of each byte.

Height tiles store 4 × 4 planes, each as four signed 16-bit words `(a, b, c, base)`. The player height routine at `0x027F86` computes `base - trunc(16 * (a * dx + c * dz) / b)`, with local coordinates `dx` and `dz` in the 0–63 range. The routine at `0x028004` multiplies by 16 after division. A zero `b` marks an empty plane. The extension records the origin, grid dimensions, cell sizes, and height scale in glTF units.
