import threading
import time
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

# Импортируем готовый FastAPI-сервер из api.py
from api import app as api_app

API_HOST = "127.0.0.1"
API_PORT = 8000
API_URL = f"http://{API_HOST}:{API_PORT}"


# ======================================== Заглушки API (без БД) ========================================

class RecommendRequest(BaseModel):
    game: str
    fps: int
    resolution: str
    quality: str


@api_app.get("/games")
def api_get_games():
    return [
        {"slug": "test-game-1", "name": "Cyberpunk 2077 (тест)"},
        {"slug": "test-game-2", "name": "CS2 (тест)"},
    ]


@api_app.post("/recommend")
def api_recommend(req: RecommendRequest):
    return {
        "found": True,
        "gpu": "RTX 4070 (тест)",
        "cpu": "Ryzen 5 7600 (тест)",
        "estimated_fps": req.fps,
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


# ======================================== Клиентские вызовы API ========================================

def fetch_games_via_api() -> list[tuple[str, str]]:
    response = httpx.get(f"{API_URL}/games", timeout=5)
    response.raise_for_status()
    return [(item["slug"], item["name"]) for item in response.json()]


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


# ======================================== GUI PySide6 ========================================

def run_gui() -> None:
    app = QApplication([])
    all_games = fetch_games_via_api()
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

    def show_sg_error(msg: str) -> None:
        error_sg.setText(msg)
        error_sg.setStyleSheet("color: red;")
        QTimer.singleShot(3000, error_sg.clear)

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
    pages.show()
    app.exec()


if __name__ == "__main__":
    start_api_in_background()
    run_gui()