import sqlite3
import threading
import time
from math import floor
import httpx
import uvicorn
from pydantic import BaseModel
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from api import app as api_app, connect_to_database, get_calculate

API_HOST = "127.0.0.1"
API_PORT = 8000
API_URL = f"http://{API_HOST}:{API_PORT}"


# _____________________________Модели запросов_____________________________


class RecommendRequest(BaseModel):
    game: str
    fps: int
    resolution: str
    quality: str
    ram_type: str | None = None
    ram_gb: int | None = None
    ram_sticks: int | None = None


class CompareRequest(BaseModel):
    games: list[str]
    resolution: str
    cpu: str | None = None
    gpu: str | None = None
    ram_type: str | None = None
    ram_gb: int | None = None
    ram_sticks: int | None = None


# _____________________________Расчёт влияния ОЗУ_____________________________


def calculate_ram_factor(
    ram_type: str | None,
    ram_gb: int | None,
    ram_sticks: int | None,
) -> tuple[float, list[str]]:
    multiplier = 1.0
    warnings: list[str] = []

    if ram_type:
        norm = ram_type.strip().upper()
        if norm not in {"DDR3", "DDR4", "DDR5"}:
            warnings.append(f"Неизвестный тип ОЗУ: {ram_type}")
        elif norm == "DDR3":
            multiplier *= 0.85
            warnings.append("DDR3 может ограничивать пропускную способность")

    if ram_gb is not None:
        if ram_gb <= 0:
            warnings.append("Некорректный объём ОЗУ")
        elif ram_gb < 8:
            multiplier *= 0.65
            warnings.append("Меньше 8 ГБ ОЗУ: возможны сильные фризы")
        elif ram_gb < 16:
            multiplier *= 0.88
            warnings.append("8–15 ГБ ОЗУ: возможен упор в память")

    if ram_sticks is not None:
        if ram_sticks <= 0:
            warnings.append("Некорректное количество плашек ОЗУ")
        elif ram_sticks == 1:
            multiplier *= 0.88
            warnings.append("Одна плашка ОЗУ (одноканал): просадка по CPU")
        elif ram_sticks > 4:
            warnings.append("Более 4 плашек ОЗУ: проверьте совместимость")

    return round(multiplier, 3), warnings


# _____________________________Эндпоинты API_____________________________


@api_app.get("/games")
def api_get_games():
    with connect_to_database() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT slug, name FROM games
                WHERE slug NOT IN (SELECT game_slug FROM fps_game_availability_exclusions)
                ORDER BY name COLLATE NOCASE
                """
            )
        except sqlite3.OperationalError:
            cur.execute("SELECT slug, name FROM games ORDER BY name COLLATE NOCASE")
        rows = cur.fetchall()
    return [{"slug": slug, "name": name} for slug, name in rows]


@api_app.get("/cpus")
def api_get_cpus():
    with connect_to_database() as conn:
        cur = conn.cursor()
        cur.execute("SELECT slug, name FROM cpus ORDER BY name COLLATE NOCASE")
        rows = cur.fetchall()
    return [{"slug": slug, "name": name} for slug, name in rows]


@api_app.get("/gpus")
def api_get_gpus():
    with connect_to_database() as conn:
        cur = conn.cursor()
        cur.execute("SELECT slug, name FROM gpus ORDER BY name COLLATE NOCASE")
        rows = cur.fetchall()
    return [{"slug": slug, "name": name} for slug, name in rows]


@api_app.post("/recommend")
def api_recommend(req: RecommendRequest):
    with connect_to_database() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT gpu.name, gpu.slug, b.base_gpu_fps, g.fps_cap
            FROM gpu_game_resolution_base AS b
            JOIN games AS g ON b.game_id = g.id
            JOIN gpus AS gpu ON b.gpu_id = gpu.id
            JOIN resolutions AS r ON b.resolution_id = r.id
            WHERE g.slug = ? AND r.key = ?
            """,
            (req.game, req.resolution),
        )
        gpu_rows = cur.fetchall()

        cur.execute(
            """
            SELECT cp.name, cp.slug, c.cpu_ceiling_raw
            FROM cpu_game_ceiling AS c
            JOIN games AS g ON c.game_id = g.id
            JOIN cpus AS cp ON c.cpu_id = cp.id
            WHERE g.slug = ?
            """,
            (req.game,),
        )
        cpu_rows = cur.fetchall()

    if not gpu_rows or not cpu_rows:
        return {
            "found": False,
            "message": "Недостаточно данных в БД для выбранной игры или разрешения",
        }

    preset_mult = {"medium": 1.15, "high": 1.0, "ultra": 0.8}.get(req.quality, 1.0)
    target = req.fps / preset_mult

    valid_gpus = [r for r in gpu_rows if (r[2] or 0) >= target]
    valid_cpus = [r for r in cpu_rows if (r[2] or 0) >= req.fps]

    best_gpu = min(valid_gpus, key=lambda r: r[2]) if valid_gpus else max(gpu_rows, key=lambda r: r[2] or 0)
    best_cpu = min(valid_cpus, key=lambda r: r[2]) if valid_cpus else max(cpu_rows, key=lambda r: r[2] or 0)

    calc = get_calculate(
        cpu=best_cpu[1],
        gpu=best_gpu[1],
        game=req.game,
        resolution=req.resolution,
        preset=req.quality,
    )
    ram_mult, ram_warnings = calculate_ram_factor(req.ram_type, req.ram_gb, req.ram_sticks)
    estimated_fps = floor(calc["final_fps"] * ram_mult + 0.5)

    return {
        "found": True,
        "gpu": best_gpu[0],
        "cpu": best_cpu[0],
        "estimated_fps": estimated_fps,
        "ram_multiplier": ram_mult,
        "ram_warnings": ram_warnings,
    }


@api_app.post("/compare")
def api_compare(req: CompareRequest):
    ram_mult, ram_warnings = calculate_ram_factor(req.ram_type, req.ram_gb, req.ram_sticks)
    results = []

    for game_slug in req.games:
        cpu_slug = req.cpu
        gpu_slug = req.gpu

        if not cpu_slug or not gpu_slug:
            rec = api_recommend(
                RecommendRequest(
                    game=game_slug,
                    fps=60,
                    resolution=req.resolution,
                    quality="high",
                )
            )
            if not rec.get("found"):
                results.append(
                    {
                        "game": game_slug,
                        "medium_fps": 0,
                        "high_fps": 0,
                        "error": rec.get("message", "Недоступно"),
                    }
                )
                continue

            with connect_to_database() as conn:
                cur = conn.cursor()
                if not cpu_slug:
                    cur.execute("SELECT slug FROM cpus WHERE name = ?", (rec["cpu"],))
                    r = cur.fetchone()
                    cpu_slug = r[0] if r else None
                if not gpu_slug:
                    cur.execute("SELECT slug FROM gpus WHERE name = ?", (rec["gpu"],))
                    r = cur.fetchone()
                    gpu_slug = r[0] if r else None

        if not cpu_slug or not gpu_slug:
            results.append({"game": game_slug, "medium_fps": 0, "high_fps": 0, "error": "Нет CPU/GPU"})
            continue

        med = get_calculate(cpu=cpu_slug, gpu=gpu_slug, game=game_slug, resolution=req.resolution, preset="medium")
        hi = get_calculate(cpu=cpu_slug, gpu=gpu_slug, game=game_slug, resolution=req.resolution, preset="high")

        med_fps = floor(med["final_fps"] * ram_mult + 0.5)
        hi_fps = floor(hi["final_fps"] * ram_mult + 0.5)

        results.append(
            {
                "game": game_slug,
                "cpu": cpu_slug,
                "gpu": gpu_slug,
                "medium_fps": med_fps,
                "high_fps": hi_fps,
                "error": None,
            }
        )

    return {
        "results": results,
        "ram_multiplier": ram_mult,
        "ram_warnings": ram_warnings,
    }


# _____________________________Фоновый запуск API_____________________________


def start_api_in_background() -> threading.Thread:
    config = uvicorn.Config(api_app, host=API_HOST, port=API_PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 5.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{API_URL}/openapi.json", timeout=0.5)
            if r.is_success:
                break
        except httpx.RequestError:
            time.sleep(0.1)
    return thread


# _____________________________Клиентские вызовы API_____________________________


def _safe_get_list(path: str) -> tuple[list[tuple[str, str]], str | None]:
    try:
        r = httpx.get(f"{API_URL}{path}", timeout=5)
        data = r.json()
        if r.is_success:
            return [(item["slug"], item["name"]) for item in data], None
        return [], f"Ошибка сервера ({r.status_code})"
    except httpx.RequestError:
        return [], "Сервер недоступен"
    except Exception as exc:
        return [], f"Ошибка: {exc}"


def fetch_compare_via_api(
    games: list[str],
    resolution: str,
    cpu: str | None,
    gpu: str | None,
    ram_type: str | None,
    ram_gb: int | None,
    ram_sticks: int | None,
) -> dict:
    payload = {
        "games": games,
        "resolution": resolution,
        "cpu": cpu,
        "gpu": gpu,
        "ram_type": ram_type,
        "ram_gb": ram_gb,
        "ram_sticks": ram_sticks,
    }
    try:
        r = httpx.post(f"{API_URL}/compare", json=payload, timeout=10)
        data = r.json()
        if r.is_success:
            return data
        return {"results": [], "error": f"Ошибка сервера ({r.status_code})"}
    except httpx.RequestError:
        return {"results": [], "error": "Сервер недоступен"}


# _____________________________GUI PySide6_____________________________


def run_gui() -> None:
    app = QApplication([])
    all_games, startup_error = _safe_get_list("/games")
    all_cpus, _ = _safe_get_list("/cpus")
    all_gpus, _ = _safe_get_list("/gpus")
    selected_games: list[tuple[str, str]] = []
    request_counter = 0

    # --- Экран 1: Выбор нескольких игр ---
    window_sg = QWidget()
    text_sg = QLabel("Выберите одну или несколько игр (Ctrl/Shift):")
    table = QTableWidget(0, 1)
    table.setHorizontalHeaderLabels(["Игра"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.horizontalHeader().setStretchLastSection(True)

    search = QLineEdit()
    search.setPlaceholderText("Поиск игры...")
    search_button = QPushButton("Искать")
    error_sg = QLabel()
    button_sg = QPushButton("Подтвердить выбор")
    cancel_sg = QPushButton("Сбросить выбор")

    layout_sg = QVBoxLayout(window_sg)
    layout_sg.addWidget(text_sg)
    layout_sg.addWidget(table)
    layout_sg.addWidget(error_sg)
    search_layout = QHBoxLayout()
    search_layout.addWidget(search)
    search_layout.addWidget(search_button)
    layout_sg.addLayout(search_layout)
    sg_btns = QHBoxLayout()
    sg_btns.addWidget(button_sg)
    sg_btns.addWidget(cancel_sg)
    layout_sg.addLayout(sg_btns)

    # --- Экран 2: Параметры, поиск CPU/GPU, ОЗУ и применение ко всем играм ---
    window_dp = QWidget()
    cpu_search = QLineEdit()
    cpu_search.setPlaceholderText("Поиск CPU...")
    cpu_combo = QComboBox()

    gpu_search = QLineEdit()
    gpu_search.setPlaceholderText("Поиск GPU...")
    gpu_combo = QComboBox()

    resolution_dp = QComboBox()
    for label, key in [
        ("1920x1080", "1080p"),
        ("2560x1440", "1440p"),
        ("3440x1440", "uw1440"),
        ("3840x2160", "2160p"),
    ]:
        resolution_dp.addItem(label, key)

    ram_type_dp = QComboBox()
    ram_type_dp.addItem("Не указано", None)
    for t in ("DDR3", "DDR4", "DDR5"):
        ram_type_dp.addItem(t, t)

    ram_gb_dp = QComboBox()
    ram_gb_dp.addItem("Не указано", None)
    for gb in (4, 8, 16, 32, 64):
        ram_gb_dp.addItem(f"{gb} ГБ", gb)

    ram_sticks_dp = QComboBox()
    ram_sticks_dp.addItem("Не указано", None)
    for sticks in (1, 2, 4):
        ram_sticks_dp.addItem(f"{sticks} шт.", sticks)

    error_dp = QLabel()
    button_compare = QPushButton("Применить ко всем играм и сравнить High / Medium")
    exit_dp = QPushButton("Отмена")

    layout_dp = QVBoxLayout(window_dp)
    layout_dp.addWidget(QLabel("Процессор (опционально):"))
    layout_dp.addWidget(cpu_search)
    layout_dp.addWidget(cpu_combo)
    layout_dp.addWidget(QLabel("Видеокарта (опционально):"))
    layout_dp.addWidget(gpu_search)
    layout_dp.addWidget(gpu_combo)
    layout_dp.addWidget(QLabel("Разрешение:"))
    layout_dp.addWidget(resolution_dp)

    ram_layout = QHBoxLayout()
    ram_type_box = QVBoxLayout()
    ram_type_box.addWidget(QLabel("Тип ОЗУ:"))
    ram_type_box.addWidget(ram_type_dp)
    ram_gb_box = QVBoxLayout()
    ram_gb_box.addWidget(QLabel("Объём ОЗУ:"))
    ram_gb_box.addWidget(ram_gb_dp)
    ram_sticks_box = QVBoxLayout()
    ram_sticks_box.addWidget(QLabel("Плашки:"))
    ram_sticks_box.addWidget(ram_sticks_dp)
    ram_layout.addLayout(ram_type_box)
    ram_layout.addLayout(ram_gb_box)
    ram_layout.addLayout(ram_sticks_box)
    layout_dp.addLayout(ram_layout)

    layout_dp.addWidget(error_dp)
    layout_dp.addWidget(button_compare)
    layout_dp.addWidget(exit_dp)

    # --- Экран 3: Сравнение High / Medium ---
    window_rc = QWidget()
    ram_summary_rc = QLabel()
    res_table = QTableWidget(0, 4)
    res_table.setHorizontalHeaderLabels(["Игра", "Medium FPS", "High FPS", "Статус"])
    res_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    res_table.horizontalHeader().setStretchLastSection(True)
    exit_rc = QPushButton("Назад")

    layout_rc = QVBoxLayout(window_rc)
    layout_rc.addWidget(QLabel("Сравнение High и Medium по выбранным играм:"))
    layout_rc.addWidget(ram_summary_rc)
    layout_rc.addWidget(res_table)
    layout_rc.addWidget(exit_rc)

    pages = QStackedWidget()
    pages.resize(560, 480)
    pages.addWidget(window_sg)
    pages.addWidget(window_dp)
    pages.addWidget(window_rc)
    pages.setWindowTitle("Выбор игр")

    def fill_table(games: list[tuple[str, str]]) -> None:
        table.setRowCount(len(games))
        for row, (slug, name) in enumerate(games):
            item = QTableWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, slug)
            table.setItem(row, 0, item)
        table.clearSelection()

    def fill_combo(combo: QComboBox, items: list[tuple[str, str]], query: str) -> None:
        combo.clear()
        combo.addItem("Автоподбор", None)
        q = query.strip().lower()
        for slug, name in items:
            if not q or q in name.lower():
                combo.addItem(name, slug)

    def show_sg_error(msg: str, timeout_ms: int = 3000) -> None:
        error_sg.setText(msg)
        error_sg.setStyleSheet("color: red;")
        QTimer.singleShot(timeout_ms, error_sg.clear)

    def show_dp_error(msg: str) -> None:
        error_dp.setText(msg)
        error_dp.setStyleSheet("color: red;")
        QTimer.singleShot(5000, error_dp.clear)

    def search_game() -> None:
        q = search.text().strip().lower()
        found = [(s, n) for s, n in all_games if q in n.lower()]
        fill_table(found)
        if not found:
            show_sg_error("Ничего не найдено")

    def choose() -> None:
        nonlocal selected_games
        rows = sorted({idx.row() for idx in table.selectedIndexes()})
        if not rows:
            show_sg_error("Сначала выберите хотя бы одну игру")
            return
        selected_games = [
            (table.item(r, 0).data(Qt.ItemDataRole.UserRole), table.item(r, 0).text())
            for r in rows
        ]
        fill_combo(cpu_combo, all_cpus, cpu_search.text())
        fill_combo(gpu_combo, all_gpus, gpu_search.text())
        pages.setCurrentWidget(window_dp)
        pages.setWindowTitle(f"Настройки ({len(selected_games)} игр)")

    def run_compare() -> None:
        nonlocal request_counter
        if not selected_games:
            show_dp_error("Игры не выбраны")
            return

        request_counter += 1
        current_req = request_counter
        button_compare.setEnabled(False)
        error_dp.setText("Загрузка...")
        error_dp.setStyleSheet("")
        QApplication.processEvents()

        data = fetch_compare_via_api(
            [s for s, _ in selected_games],
            resolution_dp.currentData(),
            cpu_combo.currentData(),
            gpu_combo.currentData(),
            ram_type_dp.currentData(),
            ram_gb_dp.currentData(),
            ram_sticks_dp.currentData(),
        )
        button_compare.setEnabled(True)

        if current_req != request_counter:
            return

        error_dp.clear()
        if data.get("error"):
            show_dp_error(data["error"])
            return

        ram_mult = data.get("ram_multiplier", 1.0)
        ram_warns = data.get("ram_warnings", [])
        summary = f"Множитель ОЗУ: {ram_mult}"
        if ram_warns:
            summary += " | " + "; ".join(ram_warns)
        ram_summary_rc.setText(summary)

        names_map = dict(selected_games)
        rows = data.get("results", [])
        res_table.setRowCount(len(rows))
        for i, item in enumerate(rows):
            res_table.setItem(i, 0, QTableWidgetItem(names_map.get(item["game"], item["game"])))
            res_table.setItem(i, 1, QTableWidgetItem(str(item.get("medium_fps", 0))))
            res_table.setItem(i, 2, QTableWidgetItem(str(item.get("high_fps", 0))))
            res_table.setItem(i, 3, QTableWidgetItem(item.get("error") or "OK"))

        pages.setCurrentWidget(window_rc)
        pages.setWindowTitle("Сравнение High / Medium")

    def cancel_to_games() -> None:
        pages.setCurrentWidget(window_sg)
        pages.setWindowTitle("Выбор игр")
        search.clear()
        error_sg.clear()
        fill_table(all_games)

    search_button.clicked.connect(search_game)
    search.returnPressed.connect(search_game)
    cpu_search.textChanged.connect(lambda text: fill_combo(cpu_combo, all_cpus, text))
    gpu_search.textChanged.connect(lambda text: fill_combo(gpu_combo, all_gpus, text))
    button_sg.clicked.connect(choose)
    cancel_sg.clicked.connect(table.clearSelection)
    button_compare.clicked.connect(run_compare)
    exit_dp.clicked.connect(cancel_to_games)
    exit_rc.clicked.connect(
        lambda: (pages.setCurrentWidget(window_dp), pages.setWindowTitle(f"Настройки ({len(selected_games)} игр)"))
    )

    fill_table(all_games)
    if startup_error:
        show_sg_error(startup_error, timeout_ms=8000)
    pages.show()
    app.exec()


if __name__ == "__main__":
    start_api_in_background()
    run_gui()