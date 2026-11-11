import { DataTexture, Mesh, RedFormat, Vector2, type Material } from "three";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";

const COLLISION_EXTENSION = "VIRTUARACING_track_collision";

interface CollisionExtension {
  version: number;
  originXZ: [number, number];
  surfaceTileIndex: number;
  surfaceCells: number;
  surface: {
    tileCount: [number, number];
    cellsPerTile: number;
    cellSize: number;
    blockedCode: number;
  };
}

export interface CollisionOverlay {
  setVisible(visible: boolean): void;
  dispose(): void;
}

export async function loadCollisionOverlay(
  gltf: GLTF,
  maxTextureSize: number,
): Promise<CollisionOverlay | undefined> {
  const extension: CollisionExtension | undefined =
    gltf.scene.userData.gltfExtensions?.[COLLISION_EXTENSION];
  if (extension?.version !== 1) return;

  const { tileCount: [tileColumns, tileRows], cellsPerTile, cellSize, blockedCode } =
    extension.surface;
  const width = tileColumns * cellsPerTile;
  const height = tileRows * cellsPerTile;
  if (
    ![tileColumns, tileRows, cellsPerTile].every((value) => Number.isInteger(value) && value > 0)
    || cellsPerTile % 4 !== 0
    || width > maxTextureSize
    || height > maxTextureSize
  ) {
    throw new Error("Invalid surface grid dimensions");
  }

  const [indexData, tileData]: [ArrayBuffer, ArrayBuffer] = await Promise.all([
    gltf.parser.getDependency("bufferView", extension.surfaceTileIndex),
    gltf.parser.getDependency("bufferView", extension.surfaceCells),
  ]);
  const tileIndex = new DataView(indexData);
  const tiles = new Uint8Array(tileData);
  const rowBytes = cellsPerTile / 4;
  const tileBytes = cellsPerTile * rowBytes;
  const mask = new Uint8Array(width * height);
  for (let tileZ = 0; tileZ < tileRows; tileZ++) {
    for (let tileX = 0; tileX < tileColumns; tileX++) {
      const id = tileIndex.getUint16(2 * (tileZ * tileColumns + tileX));
      const start = id * tileBytes;
      if (start + tileBytes > tiles.length) throw new Error("Missing surface tile");

      for (let row = 0; row < cellsPerTile; row++) {
        const source = start + row * rowBytes;
        const destination = (tileZ * cellsPerTile + row) * width + tileX * cellsPerTile;
        for (let column = 0; column < cellsPerTile; column++) {
          const packed = tiles[source + (column >> 2)];
          const code = (packed >> (6 - 2 * (column & 3))) & 3;
          mask[destination + column] = code === blockedCode ? 255 : 0;
        }
      }
    }
  }

  const texture = new DataTexture(mask, width, height, RedFormat);
  texture.needsUpdate = true;
  const origin = new Vector2(...extension.originXZ);
  const size = new Vector2(width * cellSize, height * cellSize);
  const opacity = { value: 0 };

  gltf.scene.traverse((object) => {
    if (!(object instanceof Mesh)) return;
    const materials: Material[] = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) {
      material.onBeforeCompile = (shader) => {
        shader.uniforms.collisionMask = { value: texture };
        shader.uniforms.collisionOrigin = { value: origin };
        shader.uniforms.collisionSize = { value: size };
        shader.uniforms.collisionOpacity = opacity;

        // Use world X/Z so every surface samples the same cell, including banks and walls.
        shader.vertexShader = `
          varying vec2 vCollisionUv;
          uniform vec2 collisionOrigin;
          uniform vec2 collisionSize;
          ${shader.vertexShader.replace("#include <project_vertex>", `
            #include <project_vertex>
            vec2 collisionXZ = (modelMatrix * vec4(transformed, 1.0)).xz;
            vCollisionUv = (collisionXZ - collisionOrigin) / collisionSize;
          `)}
        `;
        shader.fragmentShader = `
          varying vec2 vCollisionUv;
          uniform sampler2D collisionMask;
          uniform float collisionOpacity;
          ${shader.fragmentShader.replace("#include <color_fragment>", `
            #include <color_fragment>
            if (collisionOpacity > 0.0
                && all(greaterThanEqual(vCollisionUv, vec2(0.0)))
                && all(lessThan(vCollisionUv, vec2(1.0)))) {
              float blocked = texture2D(collisionMask, vCollisionUv).r;
              diffuseColor.rgb = mix(
                diffuseColor.rgb, vec3(1.0, 0.035, 0.014), blocked * collisionOpacity
              );
            }
          `)}
        `;
      };
    }
  });

  return {
    setVisible(visible) { opacity.value = visible ? 0.7 : 0; },
    dispose() { texture.dispose(); },
  };
}
