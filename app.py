from PySide6.QtWidgets import *
from PySide6.QtCore import QTimer, Qt
import sqlite3
from pathlib import Path
import httpx

# ======================================== Адрес сервера ========================================

API_URL = 'http://127.0.0.1:8000'

# ======================================== подключение БД ========================================

DB_PATH = Path(__file__).resolve().parent / 'data' / 'fps_conditions.sqlite' # путь к БД

conn = sqlite3.connect(DB_PATH.as_uri() + '?mode=ro', uri=True)

# ======================================== создание db() ========================================

def db(querty, *args):
    cur = conn.cursor()
    cur.execute(querty, args)
    result = cur.fetchall()
    cur.close()
    return result

# ======================================== получаем инфу из таблицы ========================================

# через SQL
def get_games():    
    query = '''
        SELECT slug, name FROM games
        WHERE slug NOT IN (SELECT game_slug FROM fps_game_availability_exclusions)
        ORDER BY name COLLATE NOCASE  
    '''
    return db(query)

# через API
# def get_games():    
#     response = httpx.get(API_URL + '/games', timeout=5)
#     response.raise_for_status()
#     games_data = response.json()
#     return [(game['slug'], game['name']) for game in games_data]

# ======================================== переменные ========================================

all_games = get_games()     # Список всех игр
selected_slug = None        # идентификатор для выбранной юзером игры 

# ======================================== окна ========================================

app = QApplication([])

windowSG = QWidget()
textSG = QLabel('Выберите игру из списка:')
table = QTableWidget(0, 1)
table.setHorizontalHeaderLabels(['Игра'])
table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)         # Запрещяет редачить таблицу
table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)  # Не разрешает выделять что либо помимо строки
table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)     # Разрешает выделять лиш одну строку
table.horizontalHeader().setStretchLastSection(True)                        # Растягивает столбец на всю таблицу
search = QLineEdit()
errorSG = QLabel()
search.setPlaceholderText('Введите название игры...')
search_button = QPushButton('Искать')
buttonSG = QPushButton('Выбрать')

windowDP = QWidget()
fpsDP = QComboBox()
fpsDP.setPlaceholderText('Целевой FPS')
fpsDP.addItem('60fps', 60)
fpsDP.addItem('90fps', 90)
fpsDP.addItem('120fps', 120)
fpsDP.addItem('144fps', 144)
fpsDP.addItem('165fps', 165)
fpsDP.addItem('240fps', 240)
resolutionDP = QComboBox()
resolutionDP.setPlaceholderText('Разрешение')
resolutionDP.addItem('1920x1080', '1080p')
resolutionDP.addItem('2560x1440', '1440p')
resolutionDP.addItem('3440x1440', 'uw1440')
resolutionDP.addItem('3840x2160', '2160p')
grph_presetDP = QComboBox()
grph_presetDP.setPlaceholderText('Качество графики')
grph_presetDP.addItem('Средние', 'medium')
grph_presetDP.addItem('Высокие', 'high')
grph_presetDP.addItem('Ультра', 'ultra')
errorDP = QLabel()
buttonDP = QPushButton('Подобрать')
exitDP = QPushButton('Отмена')

windowRC = QWidget()
textRC = QLabel('Для выбранной игры и заданных настроек\nрекомендуются следующие комплектующие:')
gputextRC = QLabel('Видеокарта:')
gpunameRC = QLabel()
cputextRC = QLabel('Процессор:')
cpunameRC = QLabel()
exitRC = QPushButton('Выйти')

# ======================================== макеты ========================================

layoutSG = QVBoxLayout(windowSG)
layoutSG.addWidget(textSG)
layoutSG.addWidget(table)
layoutSG.addWidget(errorSG)
search_layout = QHBoxLayout()
search_layout.addWidget(search)
search_layout.addWidget(search_button)
layoutSG.addLayout(search_layout)
layoutSG.addWidget(buttonSG)

layoutDP = QVBoxLayout(windowDP)
layoutDP.addWidget(fpsDP)
layoutDP.addWidget(resolutionDP)
layoutDP.addWidget(grph_presetDP)
layoutDP.addWidget(errorDP)
layoutDP.addWidget(buttonDP)
layoutDP.addWidget(exitDP)

layoutRC = QVBoxLayout(windowRC)
layoutRC.addWidget(textRC)
layoutRC.addWidget(gputextRC)
layoutRC.addWidget(gpunameRC)
layoutRC.addWidget(cputextRC)
layoutRC.addWidget(cpunameRC)
layoutRC.addWidget(exitRC)

# ======================================== страницы ========================================

pages = QStackedWidget()
pages.resize(350, 300)
pages.addWidget(windowSG)
pages.setWindowTitle('Выбор игры')
pages.addWidget(windowDP)
pages.addWidget(windowRC)

# ======================================== заполнение таблицы ========================================

def fill_table(games):
    table.setRowCount(len(games))
    for row, (slug, name) in enumerate(games):
        item = QTableWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, slug)
        table.setItem(row, 0, item)
    table.clearSelection()

fill_table(all_games)   # вызываем функцию чтобы заполнить таблицу

# ======================================== Поисковик ========================================

def search_game():
    errorSG.clear()
    text = search.text().strip().lower()
    found_games = []


    for slug, name in all_games:
        if text in name.lower():
            found_games.append((slug, name))

    fill_table(found_games)

    if not found_games:
        errorSG.setText('Ничего не найдено')
        errorSG.setStyleSheet('color: red;')
        QTimer.singleShot(5000, errorSG_end)

# ======================================== кнопка "Выбрать" ========================================

def choose():
    global selected_slug
    if table.selectedItems():
        selected = table.selectedItems()                            # Программа обращается к выбранной ячейке
        selected_slug = selected[0].data(Qt.ItemDataRole.UserRole)  # Сохраняет идентификатор "slug"
        pages.resize(0, 200)
        pages.setCurrentWidget(windowDP)
        pages.setWindowTitle('Выбор пресетов')
        fpsDP.setCurrentIndex(-1)
        resolutionDP.setCurrentIndex(-1)
        grph_presetDP.setCurrentIndex(-1)
    else:
        errorSG.setText('Сначала выберите игру')
        errorSG.setStyleSheet('color: red;')
        QTimer.singleShot(3000, errorSG_end)

# ======================================== ошибка SG ========================================

def errorSG_end():
    errorSG.clear()

# ======================================== подбор комплектующих ========================================

def get_recommendation(slug, fps, resolution, quality):
    payload = {                     # Формирование данных
        'game': slug,
        'fps': fps,
        'resolution': resolution,
        'quality': quality
    }
    try:
        response = httpx.post(          # Отправка запроса серверу
            API_URL + '/recommend',
            json=payload,
            timeout=5
        )

        try:
            if response.is_success:     # Проверяем HTTP-статус ответа
                data = response.json()          # Получение ответа

                if data['found']:
                    return {
                        'found': True,
                        'gpu': data['gpu'],
                        'cpu': data['cpu']
                    }
                else:
                    return {
                        'found': False,
                        'message': data['message']
                    }
            else:
                error_data = response.json()
                return {
                    'found': False,
                    'message': error_data['error']['message']
                }
        except (ValueError, KeyError, TypeError):
            return {
                'found': False,
                'message': f'Некорректный ответ сервера (код {response.status_code})'
            }

    except httpx.RequestError:  # обработка ошибки соединения
        return {
            'found': False,
            'message': 'Сервер недоступен'
        }

# ======================================== кнопка "Подобрать" ========================================

def parts_sourcing():
    errorDP.clear()
    if fpsDP.currentIndex() == -1 or resolutionDP.currentIndex() == -1 or grph_presetDP.currentIndex() == -1:
        errorDP.setText('Не все параметры выбраны.\nПожалуйста, выберите все параметры')
        errorDP.setStyleSheet('color: red;')
        QTimer.singleShot(5000, errorDP_end)
    else:
        errorDP.setText('Загрузка...')
        errorDP.setStyleSheet('')
        QApplication.processEvents()
        result = get_recommendation(
            selected_slug,
            fpsDP.currentData(),
            resolutionDP.currentData(),
            grph_presetDP.currentData()
        )
        errorDP.clear()
        if result['found']:
            pages.setCurrentWidget(windowRC)
            pages.setWindowTitle('Рекомендации')
            gpunameRC.setText(result['gpu'])
            cpunameRC.setText(result['cpu'])
        else:
            errorDP.setText(result['message'])
            errorDP.setStyleSheet('color: red;')
            QTimer.singleShot(5000, errorDP_end)

# ======================================== ошибка DP ========================================

def errorDP_end():
    errorDP.clear()

# ======================================== кнопка "Отмена" ========================================

def cancel():
    pages.resize(350, 300)
    pages.setCurrentWidget(windowSG)
    pages.setWindowTitle('Выбор игры')
    search.clear()
    errorSG.clear()
    fill_table(all_games)

# ======================================== кнопка "Выйти" ========================================

def exit_from_RC():
    pages.setCurrentWidget(windowDP)
    pages.setWindowTitle('Выбор пресетов')

# ======================================== вывод окон и подключение кнопок ========================================

search_button.clicked.connect(search_game)
search.returnPressed.connect(search_game)   # Теперь кнопка Enter работает с поисковиком
buttonSG.clicked.connect(choose)
buttonDP.clicked.connect(parts_sourcing)
exitDP.clicked.connect(cancel)
exitRC.clicked.connect(exit_from_RC)
pages.show()
app.exec()