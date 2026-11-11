# Project structure

- `scripts/` is the uv extractor project. The Click entry point is `virtuaracing.__main__:cli`. `rom.py` validates and decodes the European ROM, and `glb.py` builds an indexed GLB with a named race-start camera.
- `website/` is the static Vite, TypeScript 7 and Three.js viewer. Vite serves and copies the generated files from `public/tracks/`. The extractor output filenames match the three circuit radio values in `index.html`.
- `assets/` contains local ROM and research files. Keep these files and the generated GLBs out of version control.

The README records the verified ROM offsets and the SVP DRAM locations used to recover the camera. The captured poses apply to the single-player countdown and are specific to this ROM. Position and heading must use the same axis conversion as the track mesh.
