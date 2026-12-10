# virtuaracing_tracks

Extract and explore the three Mega Drive Virtua Racing circuits in a static Three.js viewer.

[Open the web viewer](https://www.vellut.com/games/virtuaracing-tracks/).

## Input ROM

European Virtua Racing Genesis ROM:

https://www.planetemu.net/en/rom/sega-mega-drive/virtua-racing-europe

Use the raw, unmodified 2 MiB European `.md` image with these checksums:

- **CRC32:** `9624d4ef`
- **SHA-256:** `4239e75eb42db439eb68e5a3ced67679598192898db08ca2402d0607621aa891`

The extractor checks its SHA-256 before reading the track data.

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

Open [the local viewer](http://127.0.0.1:5173/) in Chrome or Firefox. Drag to orbit, right-drag to pan, and scroll to zoom. Starting a right-drag on the track makes that point follow the pointer. With the canvas focused, use Up and Down to move forward and backward, Left and Right to turn in place, Shift+Left and Shift+Right to strafe, and Page Up and Page Down to move up and down relative to the camera. Hold the navigation keys for continuous movement or turning. Hold Shift with Up, Down, Page Up, or Page Down to double movement speed. **Race start** and **Overhead** reset the view. The VS Code launch configurations run the extractor and the local viewer server.

Add `--embed-collision` to the extract command to include the collision grids and enable **Blocked areas**. The toggle tints visible geometry red wherever its X/Z position lies in a blocked cell.

Add `--bake-markings` to build lane paint, tire marks, and coplanar lettering into their underlying surfaces as vertex colors. Road markings follow the road across slopes and seams. The flag can be combined with `--embed-collision`.

`npm --prefix website run build` checks the TypeScript 7 code and builds the static site in `website/dist`, including the generated GLBs. The default build uses `/games/virtuaracing-tracks/` as its asset base. Both uv and npm use a seven-day dependency cooldown.

## GitHub releases and staging

- **Build and deploy WWW prod and publish GLBs** runs manually from the Actions tab or on `prod*` tags. It uses the `prod` environment, deploys the viewer directly to `https://www.vellut.com/games/virtuaracing-tracks/`, and publishes a GitHub Release tagged `virtuaracing-tracks-v<UTC date>-<UTC time>-<short SHA>` and titled `Virtua Racing Tracks <version>`.
  - The only release attachment is `virtuaracing-tracks-glb-<version>.zip`, containing the three circuit GLBs under `tracks/` and the standalone models under `models/`. The website is not included in the release.
- **Build and deploy WWW staging preview** runs manually or on `staging*` tags. It uses the `staging` environment and serves the built viewer at `/games/virtuaracing-tracks/` on the named Cloudflare Worker Preview `staging`. GitHub links to the preview on the environment deployment.

In the repository's **Settings → Environments**, create `prod` and `staging` and configure these values in each. Upload the raw European `.md` image to the configured private bucket. Generate S3 credentials with **Object Read only** permission for that bucket. [Cloudflare R2 authentication](https://developers.cloudflare.com/r2/api/tokens/)

| Name | GitHub setting | Value |
| --- | --- | --- |
| `R2_ENDPOINT_URL` | Variable | The bucket's S3 API endpoint, for example `https://<account-id>.r2.cloudflarestorage.com`. |
| `R2_BUCKET` | Variable | The private R2 bucket name. |
| `R2_ROM_KEY` | Variable | The full object key, for example `roms/Virtua Racing (Europe).md`. |
| `R2_ACCESS_KEY_ID` | Secret | The R2 S3 Access Key ID. |
| `R2_SECRET_ACCESS_KEY` | Secret | The R2 S3 Secret Access Key. |

For both `prod` and `staging`, also set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` as environment secrets. The Cloudflare API token needs **Workers Scripts: Edit** on the deployment account and production route permissions for the `vellut.com` zone. Enable the account's `workers.dev` subdomain for named previews. The shared Worker name is set in the root `wrangler.jsonc`. The production `workers.dev` route and Version URLs are disabled. [Cloudflare Worker Preview setup](https://developers.cloudflare.com/workers/previews/get-started/)

Both jobs use the same build action. It downloads the ROM to the runner's temporary directory, validates its SHA-256 through the extractor, and generates all three circuit GLBs with baked markings and collision data. The release job enables `with-models` to extract standalone models from the same ROM. Production and staging use the same asset base `/games/virtuaracing-tracks/` and deploy `website/dist` directly through Wrangler `assets.base_path`. Production uses `deploy` with route `www.vellut.com/games/virtuaracing-tracks/*`; staging uses `preview --name staging`. Both workflows use Wrangler `latest`.

## Export audio and standalone models

The uv project also provides `virtuaracing extract-audio` and `virtuaracing extract-models`. Both take `--rom` and `--output-dir`.

- **Audio.** The exporter writes 30 unique music cues to `music/` and 51 sound effects to `effects/` under the output directory. Recognized cues use names such as `time_extend.wav` and `menu_move.wav`. Unidentified cues and samples use numbered names. See [Audio extraction and rendering](#audio-extraction-and-rendering).
- **Models.** The exporter reads 145 counted polygon records between `0x108000` and `0x130242` and adds an assembled `player_car.glb` using the game's wheel offsets. It exports individual car parts and pit crew poses. GLBs record the source offsets in `asset.extras.romOffsets` and use the Beginner palette as the default for standalone models.

## Audio extraction and rendering

`extract-audio` reads the European ROM as data. A Python sequencer interprets the music and effect streams, and a standalone YM2612 synthesizer renders the resulting register writes. The `ymfm-py` package bundles the compiled YM2612 synthesizer from the C++ `ymfm` library. `uv sync` installs `ymfm-py` as a project dependency, so no separate synthesizer installation is needed. The extractor runs without a PicoDrive or Libretro core. [ymfm-py](https://pypi.org/project/ymfm-py/#bundled-dependencies)

### Music and synthesized effects

| Data | ROM offset |
| --- | --- |
| Music pointer table | `0x0E8AAE` |
| Synthesized effect pointer table | `0x0C0E48` |
| Streamed sample pointer table | `0x0E8992` |
| Streamed sample descriptors | `0x0C0B6F` |
| Local sample descriptors | `0x0C0B3F` |

The music table has 31 entries. Cues `0x00` and `0x02` share a pointer and export once. The extractor maps each song to `0x1872` in a byte buffer laid out like the driver's Z80 RAM, so the song's internal pointers resolve. Each song specifies five FM melody channels and a rhythm channel that can trigger FM percussion or digitized drums. The sequencer advances at 50 Hz for PAL and decodes note durations, instrument patches, pitch changes, panning, repeats, and fades into YM2612 register writes and drum sample triggers.

Seven effect commands use the same sequencer with their own channel and instrument data. Command `0xA3` fades the current music. The exporter also renders the engine transition (`0xE4`) and four sustained engine examples from YM2612 patches stored in the ROM. The game changes the engine pitch while driving, so the examples use fixed idle and high pitches for three seconds each in single- and dual-channel modes.

### Digitized samples

Each packed byte contains two 4-bit deltas. The decoder reads the high nibble first and uses each nibble to look up a step in the driver's table at `0x0C0100`. It adds each step to the running 8-bit value, starting from the initial value in the sample descriptor and wrapping at 256. The exporter writes 29 streamed samples, six local samples, and four changed samples from the alternate local bank used by the time-extend cue. These 39 effects are unsigned 8-bit mono WAVs at a nominal 7 kHz.

### WAV rendering

The renderer applies the sequencer's writes to the YM2612 and feeds decoded drum samples to the chip's DAC at 7 kHz. It writes the resulting mix as signed 16-bit stereo WAVs at 52,781 Hz, the chip's sample rate at the PAL clock. It trims near-silence from finite cues and effects. The five looping music cues default to 60 seconds, adjustable with `--loop-seconds`. Frame-based scheduling and the steady drum sample rate can make the synthesized WAVs sound different from console captures.

## ROM layout

| Circuit | Segment pointers | First segment | Palette | Segments | Faces |
| --- | --- | --- | --- | ---: | ---: |
| Beginner | `0x00138000` | `0x00138200` | `0x001D3020` | 128 | 3,264 |
| Medium | `0x0014C000` | `0x0014C200` | `0x001D30A0` | 128 | 3,657 |
| Expert | `0x00164000` | `0x00164298` | `0x001D3120` | 166 | 4,420 |

The game's 68000 table at `0x0221FC` holds the three segment-table addresses in SVP word units. Each segment table contains big-endian 32-bit ROM offsets and ends at its first segment. A segment starts with a 16-bit face count minus one, followed by a two-byte header and three or four signed 16-bit XYZ triples per face. Positions are absolute. The low header byte uses `0x10` for triangles, `0x20` for the dithering pattern and `0x40` for backface culling.

The two nibbles of the high header byte select colors from the first 16 Genesis CRAM entries of each course's palette. The palette pointers are at `0x0248FC`. The GLB blends the two colors for an unlit surface. The default export slightly lifts road markings to approximate their draw order and shares 16-bit positions and indices across faces with matching vertex colors.

The low three bits of the face flags select an SVP depth calculation. With `--bake-markings`, the exporter clips mode-5 lane paint to nearby mode-4 road faces. A small mode-4 face can also become a road marking when larger road faces cover its footprint and the SVP depth calculation puts it in front. The same sort calculation helps identify mode-1 artwork contained by a coplanar mode-2 surface, including lettering on either side of a board. The resulting GLBs store fractional positions as 32-bit floats and remain texture-free.

Each GLB also contains the single-player countdown camera. Its position was measured in PicoDrive at SVP DRAM `0x30FE80` and its heading and pitch came from the matrix at `0x30EC0E`. Beginner starts in the pit lane. For **Race start**, the viewer uses the captured position and heading with a level pitch, a 48° vertical field of view, and a plain sky backdrop.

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
