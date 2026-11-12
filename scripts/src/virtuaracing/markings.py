from bisect import bisect_left, bisect_right
from collections import defaultdict
from fractions import Fraction

from attrs import define

from .glb import normal, triangulate
from .rom import LANE_PAINT_MODE, Color, Face, Track, lift_marking, to_gltf_axes

ROAD_SURFACE_MODE = 4
NEAREST_VERTEX_MODE = 1
FARTHEST_VERTEX_MODE = 2
SVP_DEPTH_SCALE = 0x4000
SVP_DEPTH_BUCKET_SIZE = 4
MAX_HEIGHT_GAP = 32
MIN_ROAD_COVERAGE = Fraction(99, 100)
MIN_ROAD_AREA_RATIO = 4
GRID_SIZE = 256
PROJECTION_AXES = [(1, 2), (0, 2), (0, 1)]

type Scalar = int | Fraction
type Point = tuple[Scalar, Scalar]
type Polygon = list[Point]
type Line = tuple[Scalar, Scalar, Scalar]
type Position = tuple[Scalar, Scalar, Scalar]
type Line3D = tuple[Position, Position]
type DrawPriority = tuple[int, int]


@define(frozen=True)
class Surface:
    vertices: list[Position]
    color: Color
    double_sided: bool


@define(frozen=True)
class ProjectedTriangle:
    footprint: Polygon
    plane: Line
    face: Face
    vertices: list[Position]
    axis: int
    positive: bool
    clockwise: bool

    def surface(self, footprint: Polygon, color: Color) -> Surface:
        points = reversed(footprint) if self.clockwise else footprint
        # Insert the missing coordinate to put the clipped points back on the plane.
        vertices = [
            (*p[: self.axis], evaluate(self.plane, p), *p[self.axis :]) for p in points
        ]
        return Surface(vertices, color, False)


@define(frozen=True)
class Paint:
    footprint: Polygon
    color: Color
    priority: tuple[bool, int, int]


def evaluate(line: Line, point: Point) -> Scalar:
    a, b, c = line
    u, v = point
    return a * u + b * v + c


def boundary_lines(polygon: Polygon) -> list[Line]:
    return [
        (z - w, u - x, x * w - u * z)
        for (x, z), (u, w) in zip(polygon, polygon[1:] + polygon[:1], strict=True)
    ]


def twice_area(polygon: Polygon) -> Scalar:
    return sum(line[2] for line in boundary_lines(polygon))


def split(polygon: Polygon, line: Line) -> tuple[Polygon, Polygon]:
    values = [evaluate(line, point) for point in polygon]
    if min(values) >= 0:
        return polygon, []
    if max(values) <= 0:
        return [], polygon

    inside, outside = [], []
    previous, before = polygon[-1], values[-1]
    for current, after in zip(polygon, values, strict=True):
        if before * after < 0:
            # Exact intersections let adjacent triangles reuse identical seam points.
            t = Fraction(before, before - after)
            x, z = previous
            u, w = current
            intersection = (x + t * (u - x), z + t * (w - z))
            inside.append(intersection)
            outside.append(intersection)
        if after >= 0:
            inside.append(current)
        if after <= 0:
            outside.append(current)
        previous, before = current, after
    return inside, outside


def clip(polygon: Polygon, lines: list[Line]) -> Polygon:
    for line in lines:
        if not polygon:
            break
        polygon, _ = split(polygon, line)
    return polygon


def partition(polygon: Polygon, mask: Polygon) -> tuple[Polygon, list[Polygon]]:
    """Return the intersection and disjoint convex pieces of the remainder."""
    inside, remainder = polygon, []
    for line in boundary_lines(mask):
        inside, outside = split(inside, line)
        if not inside:
            return [], [polygon]
        if outside:
            remainder.append(outside)
    return inside, remainder


def subtract(polygons: list[Polygon], mask: Polygon) -> list[Polygon]:
    return [piece for polygon in polygons for piece in partition(polygon, mask)[1]]


def grid_cells(polygon: Polygon) -> list[tuple[int, int]]:
    xs, zs = zip(*polygon, strict=True)
    return [
        (x, z)
        for x in range(min(xs) // GRID_SIZE, max(xs) // GRID_SIZE + 1)
        for z in range(min(zs) // GRID_SIZE, max(zs) // GRID_SIZE + 1)
    ]


def face_triangles(face: Face) -> list[list[Position]]:
    return [
        [face.vertices[i] for i in corners] for corners in triangulate(face.vertices)
    ]


def project(
    face: Face, vertices: list[Position], axis: int
) -> ProjectedTriangle | None:
    n = normal(*vertices)
    if n[axis] == 0:
        return None
    u, v = PROJECTION_AXES[axis]
    anchor = vertices[0]
    a, b = Fraction(-n[u], n[axis]), Fraction(-n[v], n[axis])
    plane = (a, b, anchor[axis] - a * anchor[u] - b * anchor[v])
    footprint = [(p[u], p[v]) for p in vertices]
    clockwise = (n[axis] < 0) != (axis == 1)
    if clockwise:
        # Clipping uses counterclockwise polygons, independently of the 3D winding.
        footprint.reverse()
    return ProjectedTriangle(
        footprint, plane, face, vertices, axis, n[axis] > 0, clockwise
    )


def project_face(face: Face, axis: int | None = None) -> list[ProjectedTriangle]:
    projected = []
    for vertices in face_triangles(face):
        if axis is None:
            components = normal(*vertices)
            axis = max(range(3), key=lambda i: abs(components[i]))
        triangle = project(face, vertices, axis)
        if triangle is None:
            return []
        projected.append(triangle)
    return projected


def draw_priority(
    track: Track, face: Face, *, reverse_heading: bool = False
) -> DrawPriority:
    """Compare original faces from a reference view, before tessellating their outlines."""
    _, camera_y, camera_z = to_gltf_axes(track.camera_position)
    sine, cosine = track.camera_sin_cos
    if reverse_heading:
        cosine = -cosine
    depths = [
        (-sine * (y - camera_y) - cosine * (z - camera_z)) // SVP_DEPTH_SCALE
        for _, y, z in face.vertices
    ]
    # The SVP uses the biased average for mode-4 triangles and the biased maximum for quads.
    if face.sort_mode == ROAD_SURFACE_MODE:
        depth = sum(depths) * 0x2AAA // 0x8000 if len(depths) == 3 else max(depths)
        depth += 0x400
    elif face.sort_mode == NEAREST_VERTEX_MODE:
        depth = min(depths)
    elif face.sort_mode in (FARTHEST_VERTEX_MODE, LANE_PAINT_MODE):
        depth = max(depths)
    else:
        raise ValueError(f"Unsupported overlay sort mode {face.sort_mode}.")
    # Farther buckets draw first. Use the ROM offset as a stable tie-breaker.
    return -(depth // SVP_DEPTH_BUCKET_SIZE), face.rom_offset


def difference(first: Line, second: Line) -> Line:
    return tuple(a - b for a, b in zip(first, second, strict=True))


def nearby_roads(
    mark: ProjectedTriangle, grid: dict[tuple[int, int], list[int]]
) -> list[int]:
    return sorted(
        {i for cell in grid_cells(mark.footprint) for i in grid.get(cell, [])}
    )


def find_receivers(
    mark: ProjectedTriangle, roads: list[ProjectedTriangle], candidates: list[int]
) -> dict[int, Polygon]:
    receivers = {}
    for i in candidates:
        road = roads[i]
        overlap = clip(mark.footprint, boundary_lines(road.footprint))
        if overlap:
            a, b, c = difference(road.plane, mark.plane)
            overlap = clip(
                overlap, [(a, b, c + MAX_HEIGHT_GAP), (-a, -b, MAX_HEIGHT_GAP - c)]
            )
            if overlap:
                receivers[i] = overlap
    return receivers


def uncovered_area(mark: Polygon, receivers: dict[int, Polygon]) -> Scalar:
    remainder = [mark]
    for footprint in receivers.values():
        remainder = subtract(remainder, footprint)
        if not remainder:
            break
    return sum(twice_area(piece) for piece in remainder)


def visible_paint(
    receivers: dict[int, Polygon], roads: list[ProjectedTriangle]
) -> list[tuple[int, Polygon]]:
    visible = []
    for i, footprint in receivers.items():
        patches = [footprint]
        for j, other in receivers.items():
            if i == j:
                continue
            if roads[i].plane == roads[j].plane:
                if (roads[j].face.rom_offset, j) < (roads[i].face.rom_offset, i):
                    continue
                mask = other
            else:
                mask = clip(other, [difference(roads[j].plane, roads[i].plane)])
            if mask:
                patches = subtract(patches, mask)
                if not patches:
                    break
        visible.extend((i, patch) for patch in patches)
    return visible


def paint_side(
    receiver: ProjectedTriangle, paint: list[Paint], cuts: list[Polygon]
) -> list[Surface]:
    remainder = [receiver.footprint]
    for cut in cuts:
        remainder = subtract(remainder, cut)

    surfaces = []
    for patch in sorted(paint, key=lambda p: p.priority, reverse=True):
        unpainted = []
        for polygon in remainder:
            covered, outside = partition(polygon, patch.footprint)
            if covered:
                surfaces.append(receiver.surface(covered, patch.color))
            unpainted.extend(outside)
        remainder = unpainted

    for polygon in remainder:
        surfaces.append(receiver.surface(polygon, receiver.face.color))
    return surfaces


def painted_surfaces(
    receiver: ProjectedTriangle,
    paint: list[Paint],
    cuts: list[Polygon],
    back_paint: list[Paint] | None = None,
) -> list[Surface]:
    face = receiver.face
    if not paint and not cuts and not back_paint:
        return [Surface(receiver.vertices, face.color, face.double_sided)]

    surfaces = paint_side(receiver, paint, cuts)
    if back_paint:
        surfaces.extend(
            Surface(list(reversed(patch.vertices)), patch.color, False)
            for patch in paint_side(receiver, back_paint, [])
        )
    elif face.double_sided:
        # Preserve the receiver's original color on its reverse side.
        surfaces.append(Surface(list(reversed(receiver.vertices)), face.color, False))
    return surfaces


def supporting_line(start: Position, end: Position) -> Line3D:
    delta = tuple(b - a for a, b in zip(start, end, strict=True))
    axis = next(i for i, value in enumerate(delta) if value)
    direction = tuple(Fraction(value, delta[axis]) for value in delta)
    intercept = tuple(
        x - start[axis] * d for x, d in zip(start, direction, strict=True)
    )
    return direction, intercept


def stitch_surfaces(surfaces: list[Surface]) -> list[Face]:
    points_by_line = defaultdict(set)
    edges_by_surface = []
    for surface in surfaces:
        vertices = surface.vertices
        edges = []
        for a, b in zip(vertices, vertices[1:] + vertices[:1], strict=True):
            key = supporting_line(a, b)
            points_by_line[key].update((a, b))
            edges.append((a, b, key))
        edges_by_surface.append(edges)
    sorted_points = {key: sorted(points) for key, points in points_by_line.items()}

    faces = []
    for surface, edges in zip(surfaces, edges_by_surface, strict=True):
        perimeter = []
        for a, b, key in edges:
            points = sorted_points[key]
            lo, hi = sorted((a, b))
            between = points[bisect_right(points, lo) : bisect_left(points, hi)]
            perimeter.append(a)
            perimeter.extend(between if a < b else reversed(between))
        if len(perimeter) == 3:
            faces.append(Face(perimeter, surface.color, surface.double_sided))
            continue
        # A center fan keeps every shared boundary vertex, including collinear cuts.
        center = tuple(
            Fraction(sum(axis), len(perimeter)) for axis in zip(*perimeter, strict=True)
        )
        faces.extend(
            Face([center, a, b], surface.color, surface.double_sided)
            for a, b in zip(perimeter, perimeter[1:] + perimeter[:1], strict=True)
        )
    return faces


def coplanar_projection(face: Face) -> list[ProjectedTriangle]:
    parts = project_face(face)
    if parts and all(
        p.plane == parts[0].plane and p.positive == parts[0].positive for p in parts
    ):
        return parts
    return []


def reference_priorities(track: Track, face: Face) -> tuple[DrawPriority, DrawPriority]:
    return draw_priority(track, face), draw_priority(track, face, reverse_heading=True)


def draws_over(
    mark: tuple[DrawPriority, DrawPriority], receiver: tuple[DrawPriority, DrawPriority]
) -> bool:
    return any(a > b for a, b in zip(mark, receiver, strict=True))


def bake_coplanar_overlays(
    track: Track, faces: list[Face]
) -> tuple[list[Surface], set[int]]:
    # Nearest-depth artwork can cover a coplanar farthest-depth panel. Index by
    # plane so the rule also works on rotated panels and on either visible side.
    by_plane = defaultdict(list)
    for face in faces:
        if face.sort_mode == FARTHEST_VERTEX_MODE and (
            parts := coplanar_projection(face)
        ):
            by_plane[parts[0].axis, parts[0].plane].append(parts)

    paint = defaultdict(list)
    backgrounds = {}
    replaced = set()
    for face in faces:
        if face.sort_mode != NEAREST_VERTEX_MODE or not (
            marks := coplanar_projection(face)
        ):
            continue
        priority = reference_priorities(track, face)
        mark_area = sum(twice_area(mark.footprint) for mark in marks)
        candidates = []
        for panels in by_plane.get((marks[0].axis, marks[0].plane), []):
            receiver = panels[0].face
            backside = marks[0].positive != panels[0].positive
            if (backside or face.double_sided) and not receiver.double_sided:
                continue
            if sum(twice_area(panel.footprint) for panel in panels) <= mark_area:
                continue
            if not draws_over(priority, reference_priorities(track, receiver)):
                continue
            matches = [
                {
                    i: overlap
                    for i, panel in enumerate(panels)
                    if (
                        overlap := clip(mark.footprint, boundary_lines(panel.footprint))
                    )
                }
                for mark in marks
            ]
            if all(
                not uncovered_area(mark.footprint, hits)
                for mark, hits in zip(marks, matches, strict=True)
            ):
                candidates.append((panels, backside, matches))

        if len(candidates) != 1:
            continue
        panels, backside, matches = candidates[0]
        offset = panels[0].face.rom_offset
        backgrounds[offset] = panels
        replaced.update((offset, face.rom_offset))
        for hits in matches:
            for i, footprint in hits.items():
                patch = Paint(footprint, face.color, (False, *priority[0]))
                paint[offset, i, backside].append(patch)
                if face.double_sided:
                    paint[offset, i, not backside].append(patch)

    surfaces = [
        surface
        for offset, panels in backgrounds.items()
        for i, panel in enumerate(panels)
        for surface in painted_surfaces(
            panel, paint[offset, i, False], [], paint[offset, i, True]
        )
    ]
    return surfaces, replaced


def add_road_paint(
    roads: list[ProjectedTriangle],
    matches: list[tuple[dict[int, Polygon], dict[int, Polygon]]],
    paint: dict[int, list[Paint]],
    cuts: dict[int, list[Polygon]],
    face: Face,
    priority: tuple[bool, int, int],
) -> None:
    for receivers, nearby in matches:
        for i, footprint in visible_paint(receivers, roads):
            paint[i].append(Paint(footprint, face.color, priority))
            # Remove the same painted region from coincident road triangles.
            for j, other in nearby.items():
                if i != j and roads[i].plane == roads[j].plane:
                    overlap = clip(footprint, boundary_lines(other))
                    if overlap:
                        cuts[j].append(overlap)


def bake_road_overlays(
    track: Track,
    roads: list[ProjectedTriangle],
    road_parts: dict[int, list[ProjectedTriangle]],
    grid: dict[tuple[int, int], list[int]],
    paint: dict[int, list[Paint]],
    cuts: dict[int, list[Polygon]],
) -> set[int]:
    road_areas = {
        offset: sum(twice_area(p.footprint) for p in parts)
        for offset, parts in road_parts.items()
    }
    priorities = {
        offset: reference_priorities(track, parts[0].face)
        for offset, parts in road_parts.items()
    }
    road_overlays = set()
    # A same-mode overlay must sit on much larger road faces and draw in front
    # from at least one heading. Check the larger faces first so paint lands on
    # retained geometry even if several small polygons are nested.
    for offset in sorted(road_parts, key=road_areas.get, reverse=True):
        parts = road_parts[offset]
        face = parts[0].face
        if len(parts) != len(face_triangles(face)):
            continue
        min_area = MIN_ROAD_AREA_RATIO * road_areas[offset]
        matches = []
        uncovered = 0
        for part in parts:
            candidates = [
                i
                for i in nearby_roads(part, grid)
                if road_areas[roads[i].face.rom_offset] >= min_area
                and roads[i].face.rom_offset not in road_overlays
            ]
            nearby = find_receivers(part, roads, candidates)
            receivers = {
                i: footprint
                for i, footprint in nearby.items()
                if draws_over(priorities[offset], priorities[roads[i].face.rom_offset])
            }
            matches.append((receivers, nearby))
            uncovered += uncovered_area(part.footprint, receivers)
        total = road_areas[offset]
        if total - uncovered >= MIN_ROAD_COVERAGE * total:
            road_overlays.add(offset)
            add_road_paint(
                roads, matches, paint, cuts, face, (False, *priorities[offset][0])
            )
    return road_overlays


def bake_track_markings(track: Track, faces: list[Face]) -> tuple[list[Face], int]:
    coplanar_surfaces, replaced = bake_coplanar_overlays(track, faces)
    roads, marking_faces, output = [], [], []
    road_parts = defaultdict(list)
    grid = defaultdict(list)
    for face in faces:
        if face.rom_offset in replaced:
            continue
        if face.sort_mode == LANE_PAINT_MODE:
            marking_faces.append(face)
        elif face.sort_mode == ROAD_SURFACE_MODE:
            for vertices in face_triangles(face):
                road = project(face, vertices, 1)
                if road is None or not road.positive:
                    output.append(Face(vertices, face.color, face.double_sided))
                else:
                    for cell in grid_cells(road.footprint):
                        grid[cell].append(len(roads))
                    road_parts[face.rom_offset].append(road)
                    roads.append(road)
        else:
            output.append(face)

    paint, cuts = defaultdict(list), defaultdict(list)
    road_overlays = bake_road_overlays(track, roads, road_parts, grid, paint, cuts)
    if road_overlays:
        grid = {
            cell: [i for i in indices if roads[i].face.rom_offset not in road_overlays]
            for cell, indices in grid.items()
        }

    baked_count = sum(
        f.sort_mode == NEAREST_VERTEX_MODE and f.rom_offset in replaced for f in faces
    ) + len(road_overlays)
    for face in marking_faces:
        triangles = project_face(face, 1)
        if not triangles or any(not triangle.positive for triangle in triangles):
            output.append(lift_marking(face))
            continue
        matches = []
        total = uncovered = 0
        for triangle in triangles:
            nearby = find_receivers(triangle, roads, nearby_roads(triangle, grid))
            matches.append((nearby, nearby))
            total += twice_area(triangle.footprint)
            uncovered += uncovered_area(triangle.footprint, nearby)
        if total - uncovered < MIN_ROAD_COVERAGE * total:
            output.append(lift_marking(face))
            continue

        baked_count += 1
        # Lane paint goes over tire marks and keeps its later-offset precedence.
        add_road_paint(roads, matches, paint, cuts, face, (True, 0, face.rom_offset))

    surfaces = [
        surface
        for i, road in enumerate(roads)
        if road.face.rom_offset not in road_overlays
        for surface in painted_surfaces(road, paint.get(i, []), cuts.get(i, []))
    ]
    output.extend(stitch_surfaces(coplanar_surfaces + surfaces))
    return output, baked_count
