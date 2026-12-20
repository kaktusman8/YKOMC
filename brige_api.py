import sqlite3
import threading
import time
import httpx
import uvicorn
from pydantic import BaseModel
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from api import app as api_app, connect_to_database, get_calculate

API_HOST = "127.0.0.1"
API_PORT = 8000
API_URL = f"http://{API_HOST}:{API_PORT}"

# _____________________________Расширение API под нужды клиента__________________________


class RecommendRequest(BaseModel):
    game: str
    fps: int
    resolution: str
    quality: str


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

    # Подбор минимально подходящих связок по целевому FPS с учётом пресета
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

    return {
        "found": True,
        "gpu": best_gpu[0],
        "cpu": best_cpu[0],
        "estimated_fps": calc["final_fps"],
    }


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


def fetch_games_via_api() -> tuple[list[tuple[str, str]], str | None]:
    try:
        response = httpx.get(f"{API_URL}/games", timeout=5)
        data = response.json()
        if response.is_success:
            return [(item["slug"], item["name"]) for item in data], None
        msg = (
            data.get("error", {}).get("message")
            or data.get("detail")
            or f"Ошибка сервера ({response.status_code})"
        )
        return [], str(msg)
    except httpx.RequestError:
        return [], "Сервер недоступен"
    except Exception as exc:
        return [], f"Ошибка чтения списка игр: {exc}"


def fetch_recommendation_via_api(slug: str, fps: int, resolution: str, quality: str) -> dict:
    payload = {"game": slug, "fps": fps, "resolution": resolution, "quality": quality}
    try:
        response = httpx.post(f"{API_URL}/recommend", json=payload, timeout=5)
        data = response.json()
        if response.is_success:
            return data
        msg = (
            data.get("error", {}).get("message")
            or data.get("detail")
            or f"Ошибка сервера ({response.status_code})"
        )
        return {"found": False, "message": str(msg)}
    except httpx.RequestError:
        return {"found": False, "message": "Сервер недоступен"}


# _________________________________GUI PySide6__________________________________


def run_gui() -> None:
    app = QApplication([])
    all_games, startup_error = fetch_games_via_api()
    selected_slug: str | None = None

    window_sg = QWidget()
    text_sg = QLabel("Выберите игру из списка:")
    table = QTableWidget(0, 1)
    table.setHorizontalHeaderLabels(["Игра"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.horizontalHeader().setStretchLastSection(True)
    search = QLineEdit()
    search.setPlaceholderText("Введите название игры...")
    search_button = QPushButton("Искать")
    error_sg = QLabel()
    button_sg = QPushButton("Выбрать")

    layout_sg = QVBoxLayout(window_sg)
    layout_sg.addWidget(text_sg)
    layout_sg.addWidget(table)
    layout_sg.addWidget(error_sg)
    search_layout = QHBoxLayout()
    search_layout.addWidget(search)
    search_layout.addWidget(search_button)
    layout_sg.addLayout(search_layout)
    layout_sg.addWidget(button_sg)

    window_dp = QWidget()
    fps_dp = QComboBox()
    fps_dp.setPlaceholderText("Целевой FPS")
    for val in (60, 90, 120, 144, 165, 240):
        fps_dp.addItem(f"{val}fps", val)

    resolution_dp = QComboBox()
    resolution_dp.setPlaceholderText("Разрешение")
    for label, key in [
        ("1920x1080", "1080p"),
        ("2560x1440", "1440p"),
        ("3440x1440", "uw1440"),
        ("3840x2160", "2160p"),
    ]:
        resolution_dp.addItem(label, key)

    preset_dp = QComboBox()
    preset_dp.setPlaceholderText("Качество графики")
    for label, key in [("Средние", "medium"), ("Высокие", "high"), ("Ультра", "ultra")]:
        preset_dp.addItem(label, key)

    error_dp = QLabel()
    button_dp = QPushButton("Подобрать")
    exit_dp = QPushButton("Отмена")

    layout_dp = QVBoxLayout(window_dp)
    layout_dp.addWidget(fps_dp)
    layout_dp.addWidget(resolution_dp)
    layout_dp.addWidget(preset_dp)
    layout_dp.addWidget(error_dp)
    layout_dp.addWidget(button_dp)
    layout_dp.addWidget(exit_dp)

    window_rc = QWidget()
    text_rc = QLabel("Для выбранной игры и заданных настроек\nрекомендуются следующие комплектующие:")
    gpu_name_rc = QLabel()
    cpu_name_rc = QLabel()
    fps_info_rc = QLabel()
    exit_rc = QPushButton("Назад")

    layout_rc = QVBoxLayout(window_rc)
    layout_rc.addWidget(text_rc)
    layout_rc.addWidget(QLabel("Видеокарта:"))
    layout_rc.addWidget(gpu_name_rc)
    layout_rc.addWidget(QLabel("Процессор:"))
    layout_rc.addWidget(cpu_name_rc)
    layout_rc.addWidget(fps_info_rc)
    layout_rc.addWidget(exit_rc)

    pages = QStackedWidget()
    pages.resize(350, 300)
    pages.addWidget(window_sg)
    pages.addWidget(window_dp)
    pages.addWidget(window_rc)
    pages.setWindowTitle("Выбор игры")

    def fill_table(games: list[tuple[str, str]]) -> None:
        table.setRowCount(len(games))
        for row, (slug, name) in enumerate(games):
            item = QTableWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, slug)
            table.setItem(row, 0, item)
        table.clearSelection()

    def show_sg_error(msg: str, timeout_ms: int = 3000) -> None:
        error_sg.setText(msg)
        error_sg.setStyleSheet("color: red;")
        QTimer.singleShot(timeout_ms, error_sg.clear)

    def show_dp_error(msg: str) -> None:
        error_dp.setText(msg)
        error_dp.setStyleSheet("color: red;")
        QTimer.singleShot(5000, error_dp.clear)

    def search_game() -> None:
        query = search.text().strip().lower()
        found = [(s, n) for s, n in all_games if query in n.lower()]
        fill_table(found)
        if not found:
            show_sg_error("Ничего не найдено")

    def choose() -> None:
        nonlocal selected_slug
        selected = table.selectedItems()
        if not selected:
            show_sg_error("Сначала выберите игру")
            return
        selected_slug = selected[0].data(Qt.ItemDataRole.UserRole)
        pages.setCurrentWidget(window_dp)
        pages.setWindowTitle("Выбор пресетов")
        fps_dp.setCurrentIndex(-1)
        resolution_dp.setCurrentIndex(-1)
        preset_dp.setCurrentIndex(-1)

    def parts_sourcing() -> None:
        if -1 in (fps_dp.currentIndex(), resolution_dp.currentIndex(), preset_dp.currentIndex()):
            show_dp_error("Не все параметры выбраны.\nПожалуйста, выберите все параметры")
            return
        error_dp.setText("Загрузка...")
        error_dp.setStyleSheet("")
        QApplication.processEvents()

        result = fetch_recommendation_via_api(
            selected_slug,
            fps_dp.currentData(),
            resolution_dp.currentData(),
            preset_dp.currentData(),
        )
        error_dp.clear()
        if result.get("found"):
            gpu_name_rc.setText(result["gpu"])
            cpu_name_rc.setText(result["cpu"])
            est = result.get("estimated_fps")
            fps_info_rc.setText(f"Оценка FPS: {est}" if est is not None else "")
            pages.setCurrentWidget(window_rc)
            pages.setWindowTitle("Рекомендации")
        else:
            show_dp_error(result.get("message", "Ошибка подбора"))

    def cancel() -> None:
        pages.setCurrentWidget(window_sg)
        pages.setWindowTitle("Выбор игры")
        search.clear()
        error_sg.clear()
        fill_table(all_games)

    search_button.clicked.connect(search_game)
    search.returnPressed.connect(search_game)
    button_sg.clicked.connect(choose)
    button_dp.clicked.connect(parts_sourcing)
    exit_dp.clicked.connect(cancel)
    exit_rc.clicked.connect(lambda: (pages.setCurrentWidget(window_dp), pages.setWindowTitle("Выбор пресетов")))

    fill_table(all_games)
    if startup_error:
        show_sg_error(startup_error, timeout_ms=8000)
    pages.show()
    app.exec()


if __name__ == "__main__":
    start_api_in_background()
    run_gui()
