import json
from math import cos, radians, sin
from struct import Struct, pack

from .collision import (
    BLOCKED_SURFACE,
    COLLISION_EXTENSION,
    GRID_ORIGIN,
    HEIGHT_CELLS_PER_TILE,
    HEIGHT_UNITS_PER_GLTF_UNIT,
    SURFACE_CELLS_PER_TILE,
    TILE_COLUMNS,
    TILE_SIZE,
    TrackCollision,
)
from .models import MODEL_UNITS_PER_SVP_UNIT, Model
from .rom import ROM_UNITS_PER_GLTF_UNIT, Face, MeshPosition, Track, to_gltf_axes

VERTEX_RECORD = Struct("<hhh2xBBBB")
FLOAT_VERTEX_RECORD = Struct("<fffBBBB")
FLOAT_POSITION = Struct("<fff")
ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963
SHORT = 5122
UNSIGNED_SHORT = 5123
UNSIGNED_INT = 5125
FLOAT = 5126
UNSIGNED_BYTE = 5121
QUANTIZATION = "KHR_mesh_quantization"
UNLIT = "KHR_materials_unlit"


def normal(a: MeshPosition, b: MeshPosition, c: MeshPosition) -> MeshPosition:
    ux, uy, uz = (end - start for start, end in zip(a, b))
    vx, vy, vz = (end - start for start, end in zip(a, c))
    return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx


def triangulate(vertices: list[MeshPosition]) -> list[tuple[int, int, int]]:
    if len(vertices) == 3:
        return [(0, 1, 2)] if any(normal(*vertices)) else []

    a, b, c, d = vertices
    first, second = normal(a, b, c), normal(a, c, d)
    # A concave quad needs the other diagonal when it is the one
    # that gives triangles with consistent winding.
    triangles = [(0, 1, 2), (0, 2, 3)]
    if sum(x * y for x, y in zip(first, second)) < 0:
        alternative = normal(b, c, d), normal(b, d, a)
        if sum(x * y for x, y in zip(*alternative)) >= 0:
            triangles = [(1, 2, 3), (1, 3, 0)]

    return [
        (i, j, k)
        for i, j, k in triangles
        if any(normal(vertices[i], vertices[j], vertices[k]))
    ]


def append_buffer_view(
    binary: bytearray, buffer_views: list[dict[str, int]], data: bytes
) -> int:
    index = len(buffer_views)
    buffer_views.append(
        {"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)}
    )
    binary.extend(data)
    binary.extend(b"\0" * (-len(binary) % 4))
    return index


def make_glb(
    track: Track,
    faces: list[Face],
    collision: TrackCollision | None = None,
    *,
    float_positions: bool = False,
) -> bytes:
    scale = 1 / ROM_UNITS_PER_GLTF_UNIT
    half_pitch = track.camera_pitch / 2
    return build_glb(
        track.name.title(),
        faces,
        scale,
        collision=collision,
        float_positions=float_positions,
        camera_node={
            "name": "Race start",
            "camera": 0,
            "translation": [
                coord * scale for coord in to_gltf_axes(track.camera_position)
            ],
            "rotation": [sin(half_pitch), 0, 0, cos(half_pitch)],
        },
    )


def make_model_glb(model: Model) -> bytes:
    scale = 1 / (MODEL_UNITS_PER_SVP_UNIT * ROM_UNITS_PER_GLTF_UNIT)
    return build_glb(
        model.name.replace("_", " ").title(),
        model.faces,
        scale,
        source_offsets=model.offsets,
    )


def build_glb(
    name: str,
    faces: list[Face],
    scale: float,
    *,
    collision: TrackCollision | None = None,
    camera_node: dict | None = None,
    source_offsets: list[int] | None = None,
    float_positions: bool = False,
) -> bytes:
    vertices = {}
    indices = {False: [], True: []}
    binary = bytearray()
    vertex_record = FLOAT_VERTEX_RECORD if float_positions else VERTEX_RECORD
    for face in faces:
        positions = face.vertices
        if float_positions:
            # Use the stored precision for deduplication, degeneracy and bounds.
            positions = [
                FLOAT_POSITION.unpack(FLOAT_POSITION.pack(*p)) for p in positions
            ]
        for triangle in triangulate(positions):
            for corner in triangle:
                position = positions[corner]
                key = (position, face.color)
                if key not in vertices:
                    vertices[key] = len(vertices)
                    binary.extend(vertex_record.pack(*position, *face.color, 255))
                indices[face.double_sided].append(vertices[key])

    axes = list(zip(*(position for position, _ in vertices)))
    count = len(vertices)
    buffer_views = [
        {
            "buffer": 0,
            "byteLength": len(binary),
            "byteStride": vertex_record.size,
            "target": ARRAY_BUFFER,
        },
    ]
    accessors = [
        {
            "bufferView": 0,
            "componentType": FLOAT if float_positions else SHORT,
            "type": "VEC3",
            "count": count,
            "min": [min(axis) for axis in axes],
            "max": [max(axis) for axis in axes],
        },
        {
            "bufferView": 0,
            "byteOffset": vertex_record.size - 4,
            "componentType": UNSIGNED_BYTE,
            "normalized": True,
            "type": "VEC4",
            "count": count,
        },
    ]
    materials = []
    primitives = []
    # glTF reserves the largest value of an index type for primitive restart.
    index_code, index_type = (
        ("H", UNSIGNED_SHORT) if count <= 65535 else ("I", UNSIGNED_INT)
    )
    for double_sided, group in indices.items():
        if not group:
            continue
        packed_indices = pack(f"<{len(group)}{index_code}", *group)
        index_view = append_buffer_view(binary, buffer_views, packed_indices)
        buffer_views[index_view]["target"] = ELEMENT_ARRAY_BUFFER
        accessors.append(
            {
                "bufferView": index_view,
                "componentType": index_type,
                "type": "SCALAR",
                "count": len(group),
            }
        )
        primitives.append(
            {
                "attributes": {"POSITION": 0, "COLOR_0": 1},
                "indices": len(accessors) - 1,
                "material": len(materials),
            }
        )
        materials.append({"doubleSided": double_sided, "extensions": {UNLIT: {}}})

    nodes = [{"name": name, "mesh": 0, "scale": [scale] * 3}]
    asset = {"version": "2.0", "generator": "virtuaracing"}
    if source_offsets is not None:
        asset["extras"] = {"romOffsets": source_offsets}
    scene = {"name": name, "nodes": [0]}
    extensions_required = [UNLIT] if float_positions else [QUANTIZATION, UNLIT]
    extensions_used = list(extensions_required)
    if collision is not None:
        surface = collision.surface
        height = collision.height
        extensions_used.append(COLLISION_EXTENSION)
        scene["extensions"] = {
            COLLISION_EXTENSION: {
                "version": 1,
                "byteOrder": "big-endian",
                "originXZ": [GRID_ORIGIN, GRID_ORIGIN],
                "surfaceTileIndex": append_buffer_view(
                    binary, buffer_views, surface.tile_index
                ),
                "surfaceCells": append_buffer_view(binary, buffer_views, surface.tiles),
                "heightTileIndex": append_buffer_view(
                    binary, buffer_views, height.tile_index
                ),
                "heightPlanes": append_buffer_view(binary, buffer_views, height.tiles),
                "surface": {
                    "tileCount": [TILE_COLUMNS, surface.rows],
                    "cellsPerTile": SURFACE_CELLS_PER_TILE,
                    "cellSize": TILE_SIZE / SURFACE_CELLS_PER_TILE,
                    "blockedCode": BLOCKED_SURFACE,
                },
                "height": {
                    "tileCount": [TILE_COLUMNS, height.rows],
                    "cellsPerTile": HEIGHT_CELLS_PER_TILE,
                    "cellSize": TILE_SIZE / HEIGHT_CELLS_PER_TILE,
                    "unitsPerGLTFY": HEIGHT_UNITS_PER_GLTF_UNIT,
                },
            }
        }

    camera_data = {}
    if camera_node is not None:
        nodes.append(camera_node)
        scene["nodes"].append(1)
        camera_data["cameras"] = [
            {
                "type": "perspective",
                "perspective": {"yfov": radians(48), "znear": 0.4, "zfar": 10000},
            }
        ]

    gltf = {
        "asset": asset,
        "extensionsUsed": extensions_used,
        "extensionsRequired": extensions_required,
        "scene": 0,
        "scenes": [scene],
        "nodes": nodes,
        **camera_data,
        "meshes": [{"primitives": primitives}],
        "materials": materials,
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    document = json.dumps(gltf, separators=(",", ":")).encode()
    document += b" " * (-len(document) % 4)
    size = 12 + 8 + len(document) + 8 + len(binary)
    return b"".join(
        (
            pack("<4sII", b"glTF", 2, size),
            pack("<I4s", len(document), b"JSON"),
            document,
            pack("<I4s", len(binary), b"BIN\0"),
            binary,
        )
    )
