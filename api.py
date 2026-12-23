import json
import sqlite3
from contextlib import contextmanager
from math import floor
from fastapi import FastAPI

app = FastAPI()


@contextmanager
def connect_to_database():
    conn = sqlite3.connect("data/fps_conditions.sqlite")
    try:
        yield conn
    finally:
        conn.close()


def _parse_selected_json(selected: str | None) -> dict[int, int]:
    if not selected:
        return {}
    data = json.loads(selected)
    if not isinstance(data, dict):
        return {}
    parsed: dict[int, int] = {}
    for k, v in data.items():
        if isinstance(k, str) and k.startswith("@"):
            try:
                parsed[int(k[1:])] = int(v)
            except (ValueError, TypeError):
                continue
    return parsed


def _decode_state_id(state_id: str, groups: list[tuple[int, int, str, int | None, list[tuple[int, float]]]]) -> dict[int, int]:
    val = int(state_id)
    state_count = 1
    for _, _, _, _, options in groups:
        state_count *= max(1, len(options))
    if val < 0 or val >= state_count:
        raise ValueError("stateId out of range")
    indexes: dict[int, int] = {}
    rem = val
    for setting_order, _, _, _, options in groups:
        n = max(1, len(options))
        opt_pos = rem % n
        rem //= n
        indexes[setting_order] = options[opt_pos][0]
    return indexes


def _preset_option_index(setting_type: str, high_index: int | None, options: list[tuple[int, float]], preset: str) -> int:
    option_indexes = [idx for idx, _ in options]
    if setting_type in ("rt", "upscale"):
        return 0 if 0 in option_indexes else option_indexes[0]
    if preset == "high":
        if high_index is not None and high_index in option_indexes:
            return high_index
        return option_indexes[-1]
    if preset == "medium":
        if high_index is not None and high_index in option_indexes:
            pos = option_indexes.index(high_index)
            if pos > 0:
                return option_indexes[pos - 1]
        return option_indexes[floor((len(option_indexes) - 1) / 2)]
    if preset == "ultra":
        return option_indexes[-1]
    if preset == "low":
        return option_indexes[0]
    return 0 if 0 in option_indexes else option_indexes[0]


@app.get("/calculate")
def get_calculate(
    cpu: str,
    gpu: str,
    game: str,
    resolution: str,
    preset: str = "high",
    selected: str | None = None,
    state_id: str | None = None,
):
    with connect_to_database() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT b.base_gpu_fps, c.cpu_ceiling_raw, g.fps_cap
            FROM games AS g
            JOIN gpus AS gpu ON gpu.slug = ?
            JOIN cpus AS cpu ON cpu.slug = ?
            JOIN resolutions AS r ON r.key = ?
            JOIN gpu_game_resolution_base AS b
              ON b.game_id = g.id AND b.gpu_id = gpu.id AND b.resolution_id = r.id
            JOIN cpu_game_ceiling AS c
              ON c.game_id = g.id AND c.cpu_id = cpu.id
            WHERE g.slug = ?
            """,
            (gpu, cpu, resolution, game),
        )
        row = cur.fetchone()
        if row is None:
            base_gpu_fps = 0.0
            cpu_ceiling_raw = 0.0
            fps_cap = 0.0
        else:
            base_gpu_fps = float(row[0] or 0.0)
            cpu_ceiling_raw = float(row[1] or 0.0)
            fps_cap = float("inf") if row[2] is None else float(row[2])

        cur.execute(
            """
            SELECT s.id, s.setting_order, s.type, s.high_index, o.option_index, o.multiplier
            FROM game_settings AS s
            JOIN games AS g ON s.game_id = g.id
            JOIN game_setting_options AS o ON o.setting_id = s.id
            WHERE g.slug = ?
            ORDER BY s.setting_order, s.id, o.option_index
            """,
            (game,),
        )
        rows = cur.fetchall()

        grouped: dict[int, list] = {}
        for s_id, s_order, s_type, high_idx, opt_idx, mult in rows:
            grouped.setdefault(s_id, []).append((s_order, s_type, high_idx, opt_idx, float(mult)))

        settings_groups = []
        for s_id, items in grouped.items():
            s_order, s_type, high_idx, _, _ = items[0]
            options = [(opt_idx, mult) for _, _, _, opt_idx, mult in items]
            settings_groups.append((s_id, s_order, s_type, high_idx, options))
        settings_groups.sort(key=lambda x: (x[1], x[0]))

        selected_map: dict[int, int] = {}
        if state_id is not None:
            selected_map = _decode_state_id(
                state_id,
                [(g[1], g[0], g[2], g[3], g[4]) for g in settings_groups],
            )
        elif selected is not None:
            selected_map = _parse_selected_json(selected)
        else:
            for _, s_order, s_type, high_idx, options in settings_groups:
                selected_map[s_order] = _preset_option_index(s_type, high_idx, options, preset)

        multiplier = 1.0
        resolved_indexes = []
        for _, s_order, _, _, options in settings_groups:
            opt_map = dict(options)
            chosen_idx = selected_map.get(s_order, 0)
            resolved_indexes.append(chosen_idx)
            if chosen_idx in opt_map:
                multiplier *= opt_map[chosen_idx]

        gpu_fps_raw = base_gpu_fps * multiplier
        cpu_fps_raw = cpu_ceiling_raw
        final_fps = floor(min(gpu_fps_raw, cpu_fps_raw, fps_cap) + 0.5)
        cpu_bound = cpu_fps_raw < 0.97 * gpu_fps_raw

        return {
            "gpu_fps": floor(gpu_fps_raw + 0.5),
            "cpu_fps": floor(cpu_fps_raw + 0.5),
            "final_fps": final_fps,
            "setting_multiplier": multiplier,
            "selected_setting_indexes": resolved_indexes,
            "cpu_bound": cpu_bound,
            "ram_multiplier": 1.0,
            "ram_warnings": [],
        }