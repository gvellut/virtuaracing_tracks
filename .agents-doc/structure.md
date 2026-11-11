# Project structure

- `scripts/` is the uv extractor project. The Click entry point is `virtuaracing.__main__:cli`. `rom.py` validates and decodes the European ROM, `collision.py` reads its tile indexes and collision tiles for `--embed-collision`, and `glb.py` builds an indexed GLB with a named race-start camera and the optional collision extension.
- `website/` is the static Vite, TypeScript 7 and Three.js viewer. Vite serves and copies the generated files from `public/tracks/`. The extractor output filenames match the three circuit radio values in `index.html`. `collision.ts` projects the blocked surface mask onto the mesh in world X/Z coordinates. The masthead uses the bundled white GitHub mark in `src/github-mark.svg` for the repository link. [GitHub Brand Toolkit](https://brand.github.com/foundations/logo)
- `assets/` contains local ROM and research files. Keep these files and the generated GLBs out of version control.

The README records the verified ROM offsets and the SVP DRAM locations used to recover the camera. The captured poses apply to the single-player countdown and are specific to this ROM. Position and heading must use the same axis conversion as the track mesh.

The viewer projects the GLB camera's forward direction onto the horizontal X/Z plane for the Race start view. Keyboard movement on the focused canvas translates the camera and the OrbitControls target together along camera-local axes. Scrolling in closes the gap to the target down to 10 scene units and then moves both forward. These controls are in `main.ts`.

Surface and height grids have independent row counts. Their tile data is stored byte-for-byte in the scene extension's buffer views. The metadata expresses the grid origin and cell sizes in glTF world coordinates, where the row axis points along positive glTF Z.

`extract-models` reads the standalone SVP model banks via the same polygon decoder as the tracks. The banks have two intervening pointer tables and an uncounted strip polygon. The assembled car uses the wheel placement triples from `0x0B5534` in SVP placement units, which are 32 local model units each.

`extract-audio` reads the verified ROM directly. `audio.py` selects and names the WAV exports. `sound_sequence.py` interprets the Z80 driver's sequence data, including ties, percussion, and fades. Song pointers locate data mapped at `0x1872` in the driver address space, and cue `0x10` uses an alternate local sample bank. `sound_samples.py` decodes the streamed and local delta PCM. `sound_render.py` applies the resulting YM2612 writes through `ymfm-py`, which synthesizes the sound chip without executing the ROM. Timing uses 50 Hz PAL sequence updates and a nominal 7 kHz DAC rate.
