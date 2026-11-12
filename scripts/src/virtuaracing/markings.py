from bisect import bisect_left, bisect_right
from collections import defaultdict
from fractions import Fraction

from attrs import define

from .glb import normal, triangulate
from .rom import ROAD_MARKING_LAYER, Color, Face, lift_marking

ROAD_LAYER = 4
MAX_HEIGHT_GAP = 32
MIN_ROAD_COVERAGE = Fraction(99, 100)
GRID_SIZE = 256

type Scalar = int | Fraction
type Point = tuple[Scalar, Scalar]
type Polygon = list[Point]
type Line = tuple[Scalar, Scalar, Scalar]
type Position = tuple[Scalar, Scalar, Scalar]
type Line3D = tuple[Position, Position]


@define(frozen=True)
class RoadTriangle:
    footprint: Polygon
    plane: Line
    face: Face


@define(frozen=True)
class Paint:
    footprint: Polygon
    face: Face


@define(frozen=True)
class Surface:
    vertices: list[Position]
    color: Color
    double_sided: bool


def evaluate(line: Line, point: Point) -> Scalar:
    a, b, c = line
    x, z = point
    return a * x + b * z + c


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


def project(face: Face) -> RoadTriangle | None:
    nx, ny, nz = normal(*face.vertices)
    if ny <= 0:
        return None
    x, y, z = face.vertices[0]
    a, b = Fraction(-nx, ny), Fraction(-nz, ny)
    # Upward-facing triangles wind clockwise in X/Z. Clipping uses CCW polygons.
    footprint = [(x, z) for x, _, z in reversed(face.vertices)]
    return RoadTriangle(footprint, (a, b, y - a * x - b * z), face)


def difference(first: Line, second: Line) -> Line:
    return tuple(a - b for a, b in zip(first, second, strict=True))


def find_receivers(
    mark: RoadTriangle,
    roads: list[RoadTriangle],
    grid: dict[tuple[int, int], list[int]],
) -> dict[int, Polygon]:
    candidates = {i for cell in grid_cells(mark.footprint) for i in grid.get(cell, [])}
    receivers = {}
    for i in sorted(candidates):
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
    receivers: dict[int, Polygon], roads: list[RoadTriangle]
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


def road_surfaces(
    road: RoadTriangle, paint: list[Paint], cuts: list[Polygon]
) -> list[Surface]:
    face = road.face
    if not paint and not cuts:
        return [Surface(face.vertices, face.color, face.double_sided)]

    remainder = [road.footprint]
    for cut in cuts:
        remainder = subtract(remainder, cut)

    surfaces = []
    for patch in sorted(
        paint, key=lambda p: (p.face.draw_layer, p.face.rom_offset), reverse=True
    ):
        unpainted = []
        for polygon in remainder:
            covered, outside = partition(polygon, patch.footprint)
            if covered:
                vertices = [
                    (x, evaluate(road.plane, (x, z)), z) for x, z in reversed(covered)
                ]
                surfaces.append(Surface(vertices, patch.face.color, False))
            unpainted.extend(outside)
        remainder = unpainted

    for polygon in remainder:
        vertices = [(x, evaluate(road.plane, (x, z)), z) for x, z in reversed(polygon)]
        surfaces.append(Surface(vertices, face.color, False))
    if face.double_sided:
        # The original road color still faces the underside of a two-sided road.
        surfaces.append(Surface(list(reversed(face.vertices)), face.color, False))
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


def bake_track_markings(faces: list[Face]) -> tuple[list[Face], int]:
    roads, marking_faces, output = [], [], []
    grid = defaultdict(list)
    for face in faces:
        if face.draw_layer == ROAD_MARKING_LAYER:
            marking_faces.append(face)
        elif face.draw_layer == ROAD_LAYER:
            for corners in triangulate(face.vertices):
                triangle = Face(
                    [face.vertices[i] for i in corners],
                    face.color,
                    face.double_sided,
                    face.draw_layer,
                    face.rom_offset,
                )
                road = project(triangle)
                if road is None:
                    output.append(triangle)
                else:
                    for cell in grid_cells(road.footprint):
                        grid[cell].append(len(roads))
                    roads.append(road)
        else:
            output.append(face)

    paint, cuts = defaultdict(list), defaultdict(list)
    baked_count = 0
    for face in marking_faces:
        triangles = [
            project(
                Face([face.vertices[i] for i in corners], face.color, face.double_sided)
            )
            for corners in triangulate(face.vertices)
        ]
        if not triangles or any(triangle is None for triangle in triangles):
            output.append(lift_marking(face))
            continue
        matches = [
            (triangle.footprint, find_receivers(triangle, roads, grid))
            for triangle in triangles
        ]
        total = sum(twice_area(footprint) for footprint, _ in matches)
        uncovered = sum(
            uncovered_area(footprint, receivers) for footprint, receivers in matches
        )
        if total - uncovered < MIN_ROAD_COVERAGE * total:
            output.append(lift_marking(face))
            continue

        baked_count += 1
        for _, receivers in matches:
            for i, footprint in visible_paint(receivers, roads):
                paint[i].append(Paint(footprint, face))
                # Remove the same painted region from coincident road triangles.
                for j, other in receivers.items():
                    if i != j and roads[i].plane == roads[j].plane:
                        overlap = clip(footprint, boundary_lines(other))
                        if overlap:
                            cuts[j].append(overlap)

    surfaces = [
        surface
        for i, road in enumerate(roads)
        for surface in road_surfaces(road, paint.get(i, []), cuts.get(i, []))
    ]
    output.extend(stitch_surfaces(surfaces))
    return output, baked_count
