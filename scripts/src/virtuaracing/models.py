from attrs import define

from .rom import TRACKS, VERTEX, Face, read_palette, read_polygon_block, to_gltf_axes

# The gaps contain an uncounted polygon and two pointer tables.
MODEL_BANKS = [
    (0x108000, 0x1080BA),
    (0x1080D4, 0x113404),
    (0x113490, 0x121B06),
    (0x121B22, 0x130242),
]
MODEL_GROUPS = [
    (0x108756, 0x10A31E, "car_body"),
    (0x10B024, 0x10CB98, "car_body_blue"),
    (0x10CFE0, 0x10EB9C, "car_body_red"),
    (0x1101D8, 0x1114BC, "crash_debris"),
    (0x113490, 0x11FDC4, "pit_crew_pose"),
    (0x11FDC4, 0x12003C, "pit_box"),
    (0x12716E, 0x1296F2, "sega_logo_part"),
]
MODEL_NAMES = {
    0x108000: "cube",
    0x1080D4: "cockpit_body_01",
    0x1082F2: "cockpit_body_02",
    0x108516: "cockpit_wheel_left",
    0x108636: "cockpit_wheel_right",
    0x1099CA: "player_car_body",
    0x10A31E: "front_wheel_left",
    0x10A48C: "front_wheel_right",
    0x10A5FA: "rear_wheels",
    0x10A8D4: "steering_wheel",
    0x10ABE2: "cockpit_body_03",
    0x10AE00: "cockpit_body_04",
    0x10CB98: "cockpit_body_05",
    0x10CDBC: "cockpit_body_06",
    0x10EB9C: "low_detail_wheels_01",
    0x10ECD6: "low_detail_wheels_02",
    0x120090: "goal_text",
    0x120878: "game_over_text",
    0x121B22: "menu_panel",
    0x121BA6: "two_players_vs_text",
    0x1225E0: "virtua_racing_text_reverse",
    0x12319A: "free_run_text",
    0x123820: "options_text",
    0x123FC8: "records_text",
    0x12487C: "virtua_racing_text",
    0x125450: "produced_by_sega_text",
    0x1296F2: "car_body_high_detail",
    0x12B266: "high_detail_wheel_left_01",
    0x12B7E4: "high_detail_wheel_right_01",
    0x12BD62: "high_detail_rear_wheels_01",
    0x12C85C: "high_detail_wheel_left_02",
    0x12CD0A: "high_detail_wheel_right_02",
    0x12D1B8: "high_detail_rear_wheels_02",
}
PLAYER_CAR_PARTS = [0x1099CA, 0x10A31E, 0x10A48C, 0x10A5FA]
PLAYER_WHEEL_OFFSETS = 0x0B5534
MODEL_UNITS_PER_SVP_UNIT = 32


@define(frozen=True)
class Model:
    name: str
    offsets: list[int]
    faces: list[Face]


def read_models(rom: bytes) -> list[Model]:
    palette = read_palette(rom, TRACKS[0].palette)
    models = []
    group_counts: dict[str, int] = {}
    for start, end in MODEL_BANKS:
        offset = start
        while offset < end:
            faces, next_offset = read_polygon_block(rom, offset, palette)
            group = next(
                (label for lo, hi, label in MODEL_GROUPS if lo <= offset < hi),
                "model",
            )
            name = MODEL_NAMES.get(offset)
            if name is None:
                group_counts[group] = group_counts.get(group, 0) + 1
                name = f"{group}_{group_counts[group]:03d}"
            models.append(Model(name, [offset], faces))
            offset = next_offset
        if offset != end:
            raise ValueError(f"Invalid standalone model bank at 0x{start:06X}.")

    parts = {model.offsets[0]: model.faces for model in models}
    body, *wheels = PLAYER_CAR_PARTS
    car = list(parts[body])
    # The 68000 places the wheel slots relative to the body using these offsets.
    for index, address in enumerate(wheels):
        translation = VERTEX.unpack_from(
            rom, PLAYER_WHEEL_OFFSETS + index * VERTEX.size
        )
        dx, dy, dz = to_gltf_axes(
            tuple(coord * MODEL_UNITS_PER_SVP_UNIT for coord in translation)
        )
        for face in parts[address]:
            vertices = [(x + dx, y + dy, z + dz) for x, y, z in face.vertices]
            car.append(Face(vertices, face.color, face.double_sided))
    models.append(Model("player_car", PLAYER_CAR_PARTS, car))
    return models
