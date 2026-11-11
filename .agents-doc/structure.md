# Project structure

- `scripts/` is the uv extractor project. The Click entry point is `virtuaracing.__main__:cli`. `rom.py` validates and decodes the European ROM, `collision.py` reads its tile indexes and collision tiles for `--embed-collision`, and `glb.py` builds an indexed GLB with a named race-start camera and the optional collision extension.
- `website/` is the static Vite, TypeScript 7 and Three.js viewer. Vite serves and copies the generated files from `public/tracks/`. The extractor output filenames match the three circuit radio values in `index.html`. `collision.ts` projects the blocked surface mask onto the mesh in world X/Z coordinates.
- `assets/` contains local ROM and research files. Keep these files and the generated GLBs out of version control.

The README records the verified ROM offsets and the SVP DRAM locations used to recover the camera. The captured poses apply to the single-player countdown and are specific to this ROM. Position and heading must use the same axis conversion as the track mesh.

Surface and height grids have independent row counts. Their tile data is stored byte-for-byte in the scene extension's buffer views. The metadata expresses the grid origin and cell sizes in glTF world coordinates, where the row axis points along positive glTF Z.
