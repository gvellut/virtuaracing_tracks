# Project structure

- `scripts/` is the uv extractor project. The Click entry point is `virtuaracing.__main__:cli`. `rom.py` validates and decodes the European ROM, `collision.py` reads its tile indexes and collision tiles for `--embed-collision`, and `glb.py` builds an indexed GLB with a named race-start camera and the optional collision extension.
- `website/` is the static Vite, TypeScript 7 and Three.js viewer. Vite serves and copies the generated files from `public/tracks/`. The extractor output filenames match the three circuit radio values in `index.html`. `collision.ts` projects the blocked surface mask onto the mesh in world X/Z coordinates.
- `assets/` contains local ROM and research files. Keep these files and the generated GLBs out of version control.

The README records the verified ROM offsets and the SVP DRAM locations used to recover the camera. The captured poses apply to the single-player countdown and are specific to this ROM. Position and heading must use the same axis conversion as the track mesh.

Surface and height grids have independent row counts. Their tile data is stored byte-for-byte in the scene extension's buffer views. The metadata expresses the grid origin and cell sizes in glTF world coordinates, where the row axis points along positive glTF Z.

`extract-models` reads the standalone SVP model banks via the same polygon decoder as the tracks. The banks have two intervening pointer tables and an uncounted strip polygon. The assembled car uses the wheel placement triples from `0x0B5534` in SVP placement units, which are 32 local model units each.

`extract-audio` uses a temporary copy of the verified ROM with a 68000 startup hook after Z80 initialization. `audio.py` selects the ROM's song and effect commands and decodes the separate 4-bit delta PCM sample banks. `picodrive.py` captures the sequencer via the public Libretro audio callbacks using a user-supplied core.
