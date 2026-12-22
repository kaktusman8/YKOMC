# YKOMC (DKomc)

Учебный и практический проект команды из трёх участников по подбору компьютерных комплектующих и оценке производительности (FPS) в играх. Проект включает REST API на FastAPI, локальную базу данных SQLite, мост-обвязку для совместного запуска и десктопный интерфейс на PySide6.

## Обзор компонентов

| Файл / модуль | Роль | Как работает |
| :--- | :--- | :--- |
| `api.py` | Бэкенд FastAPI | Подключается к SQLite, рассчитывает `gpu_fps`, `cpu_fps`, `final_fps`, применяет пресеты графики (`medium`, `high`, `ultra`) и параметры ОЗУ (`ram_type`, `ram_gb`, `ram_sticks`) |
| `brige_api.py` | Мост API + GUI | Расширяет `api_app` эндпоинтами `/games` и `/recommend`, поднимает `uvicorn` в фоновом потоке и запускает окно PySide6 |
| `app.py` | Клиент PySide6 | Отдельный GUI-прототип: читает список игр из SQLite (в режиме только для чтения; есть закомментированный вариант через API) и запрашивает подбор через `POST /recommend` |
| `data/fps_conditions.sqlite` | База данных SQLite | Хранит игры, процессоры, видеокарты, разрешения, потолки FPS, множители настроек графики и таблицу исключений `fps_game_availability_exclusions` |

## Эндпоинты API

* **Базовый адрес локально:** `http://127.0.0.1:8000`
* **Swagger UI (интерактивная документация):** `http://127.0.0.1:8000/docs`
* **OpenAPI-схема:** `http://127.0.0.1:8000/openapi.json`

| Метод | Путь | Модуль | Назначение |
| :--- | :--- | :--- | :--- |
| `GET` | `/calculate` | `api.py` | Расчёт прогнозируемого FPS по CPU, GPU, игре, разрешению, пресету и опциональным параметрам ОЗУ |
| `GET` | `/games` | `brige_api.py` | Возвращает список доступных игр (`slug`, `name`) с учётом исключений из БД |
| `POST` | `/recommend` | `brige_api.py` | Подбирает GPU и CPU под целевой FPS, разрешение и качество графики, возвращает оценку FPS |

### Параметры `GET /calculate`

| Параметр | Тип | Обязательный | Описание |
| :--- | :--- | :--- | :--- |
| `cpu` | `string` | Да | Slug процессора (например, `amd-ryzen-5-5600x`) |
| `gpu` | `string` | Да | Slug видеокарты (например, `nvidia-rtx-3060-12gb`) |
| `game` | `string` | Да | Slug игры (например, `counter-strike-2`) |
| `resolution` | `string` | Да | Ключ разрешения (`1080p`, `1440p`, `uw1440`, `2160p`) |
| `preset` | `string` | Да | Пресет графики (`medium`, `high`, `ultra`) |
| `ram_type` | `string \| null` | Нет | Тип ОЗУ (`DDR3`, `DDR4`, `DDR5`) |
| `ram_gb` | `integer \| null` | Нет | Объём ОЗУ в ГБ |
| `ram_sticks` | `integer \| null` | Нет | Количество плашек ОЗУ |

### Ответ `GET /calculate`

```json
{
  "gpu_fps": 216,
  "cpu_fps": 390,
  "final_fps": 216,
  "ram_multiplier": 1.0,
  "ram_warnings": []
}
```

### Тело запроса и ответа `POST /recommend`

| Направление | Поля | Пример |
| :--- | :--- | :--- |
| Запрос (JSON) | `game`, `fps`, `resolution`, `quality` | `{"game":"counter-strike-2","fps":144,"resolution":"1080p","quality":"high"}` |
| Ответ (JSON) | `found`, `gpu`, `cpu`, `estimated_fps` | `{"found":true,"gpu":"NVIDIA RTX 3060 12GB","cpu":"AMD Ryzen 5 5600X","estimated_fps":165}` |

## Правила расчёта FPS и ОЗУ

1. Из базы данных выбираются базовый FPS видеокарты (`base_gpu_fps`), лимит кадров игры (`fps_cap`) и потолок процессора (`cpu_ceiling_raw`).
2. К `base_gpu_fps` применяются множители настроек графики в зависимости от пресета (`medium`, `high`, `ultra`); настройки `rt` и `upscale` фиксируются на базовом индексе `0`.
3. Если переданы параметры ОЗУ, функция `calculate_ram_factor` вычисляет коэффициент штрафа `ram_multiplier` и список предупреждений `ram_warnings`:
   * **Тип (`ram_type`):** `DDR4` и `DDR5` — без штрафа; `DDR3` — коэффициент `0.85` + предупреждение; неизвестное значение — предупреждение.
   * **Объём (`ram_gb`):** `< 8 ГБ` — коэффициент `0.65` (влияет на CPU и GPU); `8–15 ГБ` — коэффициент `0.88` (по CPU); `>= 16 ГБ` — без штрафа; `<= 0` — предупреждение.
   * **Канальность (`ram_sticks`):** `1` плашка (одноканал) — коэффициент `0.88` (по CPU); `2–4` плашки — без штрафа; `> 4` или `<= 0` — предупреждение.
4. Итоговый FPS рассчитывается как округлённый минимум из скорректированных значений GPU, CPU и лимита `fps_cap`.

## Интерфейс приложения (PySide6)

| Экран | Элементы управления | Действие |
| :--- | :--- | :--- |
| Выбор игры (`window_sg`) | Таблица игр, поле поиска, кнопки «Искать» и «Выбрать» | Фильтрация по названию и переход к настройкам с сохранением `slug` выбранной игры |
| Выбор пресетов (`window_dp`) | `fpsDP` (60–240), `resolutionDP`, `grph_presetDP`, «Подобрать», «Отмена» | Проверка заполнения всех полей и отправка запроса на подбор комплектующих |
| Рекомендации (`window_rc`) | Вывод видеокарты, процессора, оценки FPS, кнопки «Назад» / «Выйти» | Отображение результата подбора и возврат к выбору параметров |

## Установка и запуск

Требуется Python 3.10+. Установите зависимости:

```powershell
python -m pip install fastapi uvicorn httpx pydantic PySide6
```

* **Только API (из ветки `api`):**
  ```powershell
  git checkout api
  git pull origin api
  python -m uvicorn api:app --reload
  ```
* **API + интерфейс вместе (через мост):**
  ```powershell
  python brige_api.py
  ```
* **Отдельный прототип GUI:**
  ```powershell
  python app.py
  ```

> **Примечание:** в команде запуска модуль указывается строчными буквами (`api:app`, а не `API:app`).

## Сценарии проверки

После запуска сервера откройте `http://127.0.0.1:8000/docs` или перейдите по ссылкам ниже:

1. **Базовый запрос (без ОЗУ — проверка обратной совместимости):**
   ```text
   [http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra](http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra)
   ```
   Ожидается: `200 OK`, `ram_multiplier: 1`, `ram_warnings: []`.

2. **Нормальная конфигурация ОЗУ (DDR4, 16 ГБ, 2 плашки):**
   ```text
   [http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra&ram_type=DDR4&ram_gb=16&ram_sticks=2](http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra&ram_type=DDR4&ram_gb=16&ram_sticks=2)
   ```
   Ожидается: `200 OK`, `ram_multiplier: 1`, `ram_warnings: []`.

3. **Проблемная конфигурация ОЗУ (DDR3, 4 ГБ, 1 плашка):**
   ```text
   [http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra&ram_type=DDR3&ram_gb=4&ram_sticks=1](http://127.0.0.1:8000/calculate?cpu=amd-ryzen-5-5600x&gpu=nvidia-rtx-3060-12gb&game=counter-strike-2&resolution=1080p&preset=ultra&ram_type=DDR3&ram_gb=4&ram_sticks=1)
   ```
   Ожидается: `200 OK`, `ram_multiplier: 0.486`, снижение `gpu_fps`/`cpu_fps`/`final_fps` и 3 предупреждения в `ram_warnings`.

## Известные ограничения и заметки

* В `app.py` файл базы данных `data/fps_conditions.sqlite` открывается в режиме только для чтения (`?mode=ro`), поэтому файл БД должен находиться рядом со скриптом.
* В `app.py` и `brige_api.py` есть небольшие расхождения по структуре функций — перед финальной сдачей рекомендуется синхронизировать оба файла и при необходимости влить ветку `api` в `main`.
* При передаче несуществующего `slug` игры, CPU или GPU эндпоинт `/calculate` не падает, а возвращает `0` по соответствующему компоненту.
* Для сохранения единого стиля истории репозитория коммиты оформляются с префиксом `Изменено:`.
