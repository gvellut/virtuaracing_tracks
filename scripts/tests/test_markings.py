from collections import Counter
from fractions import Fraction
from pathlib import Path
from unittest import TestCase, skipUnless

from virtuaracing.glb import normal, triangulate
from virtuaracing.markings import bake_track_markings, draw_priority
from virtuaracing.rom import TRACKS, Face, load_rom, read_faces

ROAD = (20, 20, 20)
WHITE = (255, 255, 255)
YELLOW = (180, 180, 0)
ROM_PATH = Path(__file__).resolve().parents[2] / "assets/ROMS/Virtua Racing (Europe).md"


def quad(
    x_min, x_max, z_min, z_max, height, color, layer, offset, *, double_sided=False
):
    corners = [(x_min, z_min), (x_min, z_max), (x_max, z_max), (x_max, z_min)]
    return Face(
        [(x, height(x), z) for x, z in corners], color, double_sided, layer, offset
    )


def front_areas(faces):
    areas = Counter()
    for face in faces:
        _, y, _ = normal(*face.vertices)
        if y > 0:
            areas[face.color] += Fraction(y, 2)
    return areas


def covering_faces(faces, u, v, *, axis=1, side=1):
    hits = []
    first, second = [i for i in range(3) if i != axis]
    for face in faces:
        for corners in triangulate(face.vertices):
            a, b, c = [face.vertices[i] for i in corners]
            component = normal(a, b, c)[axis]
            if not component or (not face.double_sided and component * side < 0):
                continue
            # Use an interior sample so an ordinary shared edge is never counted twice.
            cross = [
                (q[first] - p[first]) * (v - p[second])
                - (q[second] - p[second]) * (u - p[first])
                for p, q in ((a, b), (b, c), (c, a))
            ]
            if all(value > 0 for value in cross) or all(value < 0 for value in cross):
                hits.append(face)
    return hits


class MarkingBakeTests(TestCase):
    def test_marking_follows_both_road_planes_and_stitches_the_seam(self):
        flat = quad(0, 10, 0, 10, lambda x: 0, ROAD, 4, 0)
        slope = quad(10, 20, 0, 10, lambda x: x - 10, ROAD, 4, 1)
        marking = quad(3, 17, 2, 7, lambda x: -3, WHITE, 5, 2)
        faces, count = bake_track_markings(TRACKS[0], [flat, slope, marking])

        self.assertEqual(count, 1)
        self.assertEqual(front_areas(faces), {ROAD: 130, WHITE: 70})
        seam_edges = Counter()
        for face in faces:
            for x, y, _ in face.vertices:
                self.assertEqual(y, max(0, x - 10))
            a, b, c = face.vertices
            for start, end in ((a, b), (b, c), (c, a)):
                if start[0] == end[0] == 10:
                    seam_edges[tuple(sorted((start[2], end[2])))] += 1
        self.assertEqual(set(seam_edges.values()), {2})
        self.assertIn(2, [z for edge in seam_edges for z in edge])
        self.assertIn(7, [z for edge in seam_edges for z in edge])

    def test_layer_and_rom_offset_resolve_overlapping_markings(self):
        road = quad(0, 16, 0, 10, lambda x: 4, ROAD, 4, 999, double_sided=True)
        early = quad(2, 10, 2, 8, lambda x: 5, WHITE, 5, 10)
        late = quad(6, 14, 2, 8, lambda x: 1, YELLOW, 5, 11)
        faces, count = bake_track_markings(TRACKS[0], [late, early, road])

        self.assertEqual(count, 2)
        self.assertEqual(front_areas(faces), {ROAD: 88, WHITE: 24, YELLOW: 48})
        underside = [face for face in faces if normal(*face.vertices)[1] < 0]
        self.assertEqual({face.color for face in underside}, {ROAD})
        self.assertEqual(sum(-normal(*face.vertices)[1] for face in underside), 320)

    def test_paint_uses_highest_eligible_road_and_cuts_coplanar_duplicate(self):
        low = quad(0, 16, 0, 10, lambda x: 0, ROAD, 4, 0)
        high = quad(0, 16, 0, 10, lambda x: 4, ROAD, 4, 1)
        duplicate = quad(0, 16, 0, 10, lambda x: 4, ROAD, 4, 2)
        remote = quad(0, 16, 0, 10, lambda x: 100, ROAD, 4, 3)
        marking = quad(1, 15, 1, 9, lambda x: 1, YELLOW, 5, 4)
        faces, count = bake_track_markings(
            TRACKS[0], [low, high, duplicate, remote, marking]
        )

        self.assertEqual(count, 1)
        hits = covering_faces(faces, Fraction(31, 5), Fraction(13, 4))
        self.assertCountEqual(
            [(face.vertices[0][1], face.color) for face in hits],
            [(0, ROAD), (4, YELLOW), (100, ROAD)],
        )
        self.assertEqual(front_areas(faces)[YELLOW], 112)

    def test_overhang_is_trimmed_and_unmatched_geometry_keeps_legacy_lift(self):
        road = quad(0, 200, 0, 10, lambda x: 2, ROAD, 4, 0)
        marking = quad(-1, 150, 2, 8, lambda x: 0, WHITE, 5, 1)
        unmatched = quad(199, 201, 0, 10, lambda x: 0, YELLOW, 5, 2)
        faces, count = bake_track_markings(TRACKS[0], [road, marking, unmatched])

        self.assertEqual(count, 1)
        self.assertEqual(
            front_areas([face for face in faces if len(face.vertices) == 3]),
            {ROAD: 1100, WHITE: 900},
        )
        self.assertEqual(
            [face.vertices for face in faces if face.color == YELLOW],
            [[(x, 2, z) for x, _, z in unmatched.vertices]],
        )

    def test_coplanar_overlay_uses_the_correct_side_of_a_rotated_panel(self):
        board = Face(
            [(3, 0, 0), (3, 200, 0), (3, 200, 100), (3, 0, 100)], WHITE, True, 2, 20
        )
        symbol = Face(
            [(3, 30, 20), (3, 30, 70), (3, 90, 70), (3, 90, 20)], ROAD, False, 1, 10
        )
        faces, count = bake_track_markings(TRACKS[0], [board, symbol])
        self.assertEqual(count, 1)
        for side, expected in ((1, WHITE), (-1, ROAD)):
            hits = covering_faces(faces, 51, 41, axis=0, side=side)
            self.assertEqual([face.color for face in hits], [expected])

    def test_smaller_same_mode_face_bakes_without_track_or_color_rules(self):
        road = quad(0, 120, 0, 200, lambda x: 6, ROAD, 4, 10)
        marking = quad(13, 15, 40, 140, lambda x: 5, YELLOW, 4, 11)
        faces, count = bake_track_markings(TRACKS[0], [road, marking])
        self.assertEqual(count, 1)
        self.assertEqual(front_areas(faces), {ROAD: 23800, YELLOW: 200})
        self.assertTrue(all(y == 6 for face in faces for _, y, _ in face.vertices))

    @skipUnless(ROM_PATH.is_file(), "Requires the local European ROM")
    def test_reported_rom_overlaps_leave_one_visible_surface(self):
        rom = load_rom(ROM_PATH)
        samples = [
            (
                TRACKS[0],
                866,
                1,
                321,
                Fraction(-65251, 10),
                Fraction(154207, 10),
                YELLOW,
            ),
            (
                TRACKS[1],
                953,
                2,
                0,
                Fraction(-659167, 100),
                Fraction(134233, 100),
                (73, 0, 0),
            ),
            (TRACKS[2], 1230, 1, 118, Fraction(-1023033, 100), 3885, (5, 5, 5)),
        ]
        for track, expected_count, axis, plane, u, v, color in samples:
            with self.subTest(track=track.name):
                source = read_faces(rom, track, lift_markings=False)
                faces, count = bake_track_markings(track, source)
                self.assertEqual(count, expected_count)
                hits = covering_faces(faces, u, v, axis=axis)
                self.assertEqual(
                    [
                        f.color
                        for f in hits
                        if all(vertex[axis] == plane for vertex in f.vertices)
                    ],
                    [color],
                )
                if track.name == "expert":
                    by_offset = {f.rom_offset: f for f in source}
                    self.assertEqual(
                        draw_priority(track, by_offset[0x164638])[0], -(0xE54 // 4)
                    )
                    self.assertEqual(
                        draw_priority(track, by_offset[0x1649A0])[0], -(0xD98 // 4)
                    )
