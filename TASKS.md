# Статус проекта и задачи (Tasks & Roadmap)

Документ отражает текущее состояние проекта **«Акакий»**, историю завершённых этапов и перечень ближайших задач.

---

## 1. Текущий статус проекта

* **Текущая версия**: Акакий 2.0 (Desktop Hub + Voice UX + Household Assistant + Memory + Core Dev Tools + Notifications + Fast CLI REPL + Global Push-to-Talk + Backup & Restore + UI Filter & Pagination + Recurring Reminders & Tasks + Daily Briefing + Audio Notifications & Settings + Sub-Agent Foundation + ImageAgent v1 + VRAM Manager v1 + Image Request Routing + ImageAgent v2 Generation Parameters + Agent Router Robust Routing + AgentContext v2 Foundation Contract + AgentResult v2 & Artifacts Foundation + PresentationAgent v1 Foundation + DocumentAgent v1 Foundation + ResearchAgent v1 Foundation + CodingAgent v1 Foundation + FileAgent v1 Foundation + Agent Teamwork v1 Pipeline + Task Planner v2 Structured Plans + Task Executor v2 Execution Engine + Self-Healing Error Recovery + Persistent Memory Layer + Voice Pipeline Engine + Desktop Hub GUI 2.0 + Permissions & Safety Layer + ComfyUIManager + GUI Clipboard & Context Menus + Image PromptCompiler & Revision Pipeline + Image Modification & img2img Pipeline + Qwen Native Tool Image Orchestration + Vision `qwen3-vl:4b` Inspection + ComfyUI Masked Inpainting & ControlNet).
* **Состояние кодовой базы**: Стабильное, синтаксис проекта чист (`validate_project`: 1116 Python-файлов, 0 ошибок), ключевые целевые и расширенные регрессионные наборы пройдены на 100%.
* **Последний этап**: Этап №37 — Связка `qwen3:8b` (Native Tool Calling) + `qwen3-vl:4b` (`inspect_image`) + ComfyUI Masked Inpainting (`SetLatentNoiseMask` / `InpaintModelConditioning`) и `ControlNet` (`Canny` / `OpenPose`).
* **Ветка**: `master`, синхронизирована с `origin/master`.

---

## 2. Реализованный функционал (Done)

### 2.0. Архитектурный аудит, документация и инфраструктура тестов
- [x] **Вынос утилиты времени в `tools/datetime_utils.py` (Этап R4)**: Чистая функция `parse_reminder_time` вынесена из монолита `tools/household.py` в специализированный модуль `tools/datetime_utils.py`. В `tools/household.py` сохранён прозрачный реэкспорт для 100% обратной совместимости. Разработан специализированный тестовый набор `tests/test_datetime_utils.py` (9 тестов, 100% pass, всего 166 тестов в `tests/`).
- [x] **Вынос экранов Главная и Чат из `gui.py`, завершение этапа R3 (Этап R3.5)**: Из `gui.py` вынесены последние два экрана в отдельные классы `BaseView`: `ui/views/home.py` (`HomeView` с 3D Neural Core и сводными карточками) и `ui/views/chat.py` (`ChatView` с двухколоночным интерфейсом диалога и системного лога). `gui.py` трансформирован в чистый Shell (Topbar, Sidebar, Command Bar, Polling очереди, Voice integration, управление состояниями). Сохранены все фасадные свойства и методы (`chat_text`, `log_text`, `_append_chat`, `_append_log`, `_clear_chat`, `_quick_complete_task`). Реактивное обновление `refresh_current_view()` дополнено вызовами `home_view.refresh()` и `chat_view.refresh()`. Создан тестовый набор `tests/test_home_chat_views.py` (6 тестов, 100% pass, всего 157 тестов в `tests/`).
- [x] **Вынос экранов памяти и настроек из `gui.py` (Этап R3.4)**: Из монолита `gui.py` вынесены экраны `MemoryView` (`ui/views/memory.py`) и `SettingsView` (`ui/views/settings.py`). Сохранены все фасадные методы и прокси-атрибуты (`entry_mem`, `mem_list_frame`, `lbl_val_res`, `_ui_remember`, `_ui_forget`, `_ui_run_validation`). Реактивное обновление `refresh_current_view()` дополнено вызовами `memory_view.refresh()` и `settings_view.refresh()`. Создан тестовый набор `tests/test_memory_settings_views.py` (5 тестов, 100% pass, всего 151 тест в `tests/`).
- [x] **Вынос бытовых экранов из `gui.py` (Этап R3.3)**: Из монолита `gui.py` вынесены 4 бытовых экрана в независимые классы `BaseView`: `ui/views/tasks.py` (`TasksView`), `ui/views/reminders.py` (`RemindersView`), `ui/views/notes.py` (`NotesView`), `ui/views/lists.py` (`ListsView`). В `gui.py` сохранены чистые делегирующие фасады и свойства (`entry_task`, `entry_rem_*`, `entry_note_*`, `entry_new_list`, `entry_item_text`, `tasks_list_frame`, etc.) для 100% обратной совместимости. Обновлён `refresh_current_view()` для обновления через экземпляры Views. Создан тестовый набор `tests/test_household_views.py` (4 теста, 100% pass, всего 146 тестов в `tests/`).
- [x] **Базовая инфраструктура экранов `ui/views/` (Этап R3.2)**: Создан пакет `ui/views/` с базовым классом `BaseView(tk.Frame)` (`ui/views/base.py`) и единым контрактом (`render()`, `refresh()`, доступ к `shell` и сервисам `agent`, `household`, `memory`, `voice` без дублирования, темовые константы). Общая утилита `_bind_hover` вынесена в `ui/views/base.py`. Создан набор тестов `tests/test_base_view.py` (5 тестов, 100% pass, всего 142 теста).
- [x] **Исследование и подготовка разделения GUI (Этап R3.1)**: Проведён детальный аудит всех 51 методов `gui.py`, составлена классификация по 8 экранам и Shell, выявлены и задокументированы все cross-screen зависимости.
- [x] **Стабилизация и регрессионная проверка `CommandRouter` (Этап R2.5)**: Проведена полная регрессионная проверка реальных вызовов через `Agent.process()` по всем 5 направлениям (Household CRUD задач и заметок; память remember/recall/search/forget/clear; проектные команды find/list/search; планирование create/get/clear с поддержкой естественных фраз «создай план ...»; свободные запросы к LLM). Тестовое покрытие расширено до 22 тестов в `test_command_router.py` (всего 137 тестов в `tests/`, 100% pass).
- [x] **Выделение `CommandRouter` (Этап R2)**: Создан модуль [tools/router.py](file:///c:/Akakiy%20agent/tools/router.py) с классом `CommandRouter`. Вся детерминированная маршрутизация CLI-команд проекта, бытовых сущностей (Tasks, Notes, Reminders, Lists), команд памяти и управления планами вынесена из `tools/agent.py`. `Agent.process()` трансформирован в чистый оркестратор. `Agent.choose_tool()` сохранён как фасад. Создан тестовый набор [tests/test_command_router.py](file:///c:/Akakiy%20agent/tests/test_command_router.py).
- [x] **Организация каталога тестов `tests/` (Этап R1)**: Все 9 стабильных наборов тестов перенесены из `scratch/` в официальный пакет `tests/` с `__init__.py`. Запуск через `python -m unittest discover -s tests` (115 тестов, 100% pass). Вспомогательные диагностические утилиты сохранены в `scratch/`.
- [x] **Архитектурный аудит (Task 024)**: Исследование связности `Agent → Router → Skills → Tools`, модулей `gui.py`, `tools/agent.py`, `tools/household.py`, `voice/service.py`, формирование матрицы рефакторинга («что делать / что не трогать») с оценкой рисков.
- [x] **Актуализация проектной документации**: Созданы [ARCHITECTURE.md](file:///c:/Akakiy%20agent/ARCHITECTURE.md), [DECISIONS.md](file:///c:/Akakiy%20agent/DECISIONS.md), [TASKS.md](file:///c:/Akakiy%20agent/TASKS.md), регламент [GEMINI.md](file:///c:/Akakiy%20agent/GEMINI.md) оптимизирован.

### 2.1. Слой представления и интерфейсы
- [x] **Консольный терминал (CLI REPL)**: Интерактивный цикл в `main.py`, форматирование через `cli_formatters.py`.
- [x] **Десктопный хаб GUI 2.0 (`gui.py`)**: Полноэкранный интерфейс (Topbar, Sidebar, Main Workspace, Command Bar).
  - [x] Разделы: Главная, Чат, Задачи, Напоминания, Заметки, Списки, Память, Настройки.
  - [x] Сохранение состояния чата и поля ввода при переключении между разделами.
  - [x] Реактивное обновление карточек и списков при выполнении операций без перезагрузки интерфейса.
  - [x] Потокобезопасная асинхронная очередь `queue.Queue` для событий агента и голоса.
  - [x] Модальные окна подтверждения опасных операций (`request_confirmation`).
- [x] **Модульная система уведомлений (`notifications/`)**:
  - [x] Независимый фоновый монитор напоминаний `ReminderMonitor` без Tkinter (`notifications/monitor.py`).
  - [x] Централизованный сервис `NotificationService` с управлением стеком окон в правом нижнем углу и автоматическим репозиционированием (`notifications/service.py`).
  - [x] Компактные модульные окна `NotificationWindow` (`tk.Toplevel`, `overrideredirect(True)`) в стиле Акакия с кнопками `✓ Выполнено` и `⏰ Отложить` (`notifications/window.py`).
  - [x] Подключение к `AkakiyGUI` через потокобезопасную очередь событий `queue.Queue`.
  - [x] Набор из 14 тестов (`tests/test_notifications.py`), покрывающий весь жизненный цикл (всего 180 тестов в `tests/`).
- [x] **Neural Core (`ui/neural_core.py`)**: Процедурный математический 3D-компонент (нейросфера на `tk.Canvas`), реагирующий на состояния (`idle`, `thinking`, `working`, `listening`, `speaking`, `error`) и громкость микрофона (RMS).
- [x] **Подсистема копирования текста и контекстных меню (`ui/clipboard.py`)**:
  - [x] Выделение текста мышью и копирование `Ctrl+C` (с гарантированной поддержкой русской раскладки Windows `Cyrillic_es`, `Ctrl+A`) в `ChatView` (`chat_text`, `log_text`).
  - [x] Тёмные контекстные меню правой кнопки мыши («Копировать») с умным fallback: копирование выделенного фрагмента, либо сообщения / строки лога целиком при отсутствии выделения.
  - [x] Полноценные контекстные меню для всех текстовых полей ввода (`cmd_input`, поля поиска и создания бытовых сущностей: Копировать, Вставить, Вырезать, Выделить всё).
  - [x] Контекстные меню карточек артефактов (`ImageArtifactCard`, `FileArtifactCard`: копирование промпта, пути, имени файла) и карточек недавних результатов дашборда (`HomeView`).
  - [x] Быстрое копирование строк и карточек бытовых сущностей (задачи, заметки, напоминания, списки, память) и всплывающих окон уведомлений (`NotificationWindow`).
  - [x] Набор из 11 тестов (`tests/test_clipboard_and_copy.py`), 100% pass.


### 2.2. Голосовой интерфейс (Voice UX)
- [x] **Локальное распознавание речи (STT Vosk)**:
  - [x] Адаптивная калибровка фонового аппаратного шума микрофона.
  - [x] Быстрый endpointing (отсечение тишины за 1.1 с, устранение 10–15с задержки).
  - [x] Сохранение Wake Word «Акакий» в распознанном тексте для отображения в UI и логах.
  - [x] Отделение обращения от команды через `strip_wake_word`.
  - [x] Мгновенный ответ на прямое обращение по имени («Да, я здесь! Чем могу помочь?»).
- [x] **Локальный синтез речи (TTS pyttsx3 / SAPI5)**:
  - [x] Фоновый рабочий поток с неблокирующей очередью фраз.
  - [x] Поддержка мгновенного прерывания речи.
  - [x] Голосовые команды выхода («стоп», «хватит», «отключись»).
  - [x] Очистка текстов от разметки Markdown, путей и спецсимволов перед озвучкой (`voice/cleaner.py`).
  - [x] Защита от ложных успешных ответов: ошибки (`success=False`) строго озвучиваются и логируются как ошибки.
- [x] **Голосовой конвейер Voice Pipeline (`voice/pipeline.py`)**:
  - [x] Единый модульный конвейер: STT → Agent → TTS (`VoicePipeline`).
  - [x] Стандартизированная модель `VoicePipelineResult` со словарной совместимостью.
  - [x] Универсальный экстрактор озвучиваемого текста `extract_speech_text` (поддержка `AgentResult`, `Artifact`, словарей субагентов, инструментов и ошибок).
  - [x] Обработка фраз выхода («стоп», «хватит», «отключись», «выключи голос»), тишины, ошибок и отмены (`stop_event`).
  - [x] Интеграция в `VoiceService` с автоматической синхронизацией моков в тестах.

### 2.3. Инструменты и бытовой контекст (Household & Memory)
- [x] **Подсистема долговременной памяти (`tools/memory.py`)**:
  - [x] Многоуровневая эвристическая фильтрация системного мусора (трейсбеки, дампы памяти, HTML/XML).
  - [x] Акустическая нормализация для отсечения дубликатов фактов.
  - [x] Потокобезопасное атомарное сохранение в `data/memory.json`.
- [x] **Бытовой ассистент (`tools/household.py`)**:
  - [x] Задачи (Tasks): статус, создание, нумерация, выполнение.
  - [x] Заметки (Notes): заголовок, текст, поиск по содержимому.
  - [x] Списки (Lists): именованные списки, добавление, завершение пунктов.
  - [x] Напоминания (Reminders): даты/время, естественные форматы, статус срабатывания.
  - [x] Потокобезопасное хранение в `data/household.json`.

### 2.4. Долговременная память и контекст
- [x] **Долговременная память (`tools/memory.py`)**: Сохранение фактов, поиск, удаление по ID или подстроке, очистка всей памяти.
- [x] **Фильтрация и дедупликация**: Отсечение системного мусора, дампов ошибок, нормализованное сравнение для предотвращения дубликатов.
- [x] **Изоляция данных в `data/`**: Атомарная запись через `.tmp` и `os.replace`, блокировки `threading.RLock`, исключение из git.
- [x] **Единый ContextManager (`tools/context.py`)**:
  - [x] Скользящее окно краткосрочной памяти (`max_turns=10`).
  - [x] Prompt Injection Shield (чистый системный промпт + справочный блок данных).
  - [x] Контекстный поиск релевантных воспоминаний по ключевым словам.

### 2.5. Ядро, маршрутизация и инструменты разработки
- [x] **Детерминированная маршрутизация (`choose_tool`)**:
  - [x] Быстрый путь для типовых бытовых команд, памяти и CLI (< 1.1 мс).
  - [x] Разгрузка локального процессора от холостых LLM-вызовов.
- [x] **Архитектура навыков (`skills/`)**: Навыки `ProjectSkill`, `MemorySkill`, `HouseholdSkill` со скоупингом системных инструкций и схем инструментов.
- [x] **Native Tool Calling (Ollama `qwen3:8b`)**: Поддержка мульти-раундового вызова инструментов (до 5 раундов за ход) и самовосстановления (self-healing).
- [x] **Инструменты разработчика (`tools/`)**:
  - [x] Файлы: чтение, запись, точечное редактирование, поиск текста, поиск файлов, листинг.
  - [x] Git: статус, диффы, коммиты, история, пуш.
  - [x] Безопасный терминал: выполнение команд PowerShell с подтверждением.
  - [x] Статический анализ: AST-анализ структуры кода `analyze_file`.
  - [x] Валидация: проверка синтаксиса проекта через `py_compile`.
- [x] **Многошаговое планирование (`tools/planner.py`, `tools/plan_executor.py`)**: JSON-планы, пошаговое исполнение с валидацией, отчётность.
- [x] **Подтверждение опасных действий**: Защита деструктивных операций через `requires_confirmation = True`.

---

## 3. Ближайшие задачи (Backlog)

### Архитектурный рефакторинг (По результатам аудита Task 024)
* [x] **Этап R1: Организация каталога тестов `tests/`** (Высокий приоритет, Низкий риск):
  * Создать официальный каталог `tests/` с `__init__.py`.
  * Перенести стабильные тестовые наборы из `scratch/` в `tests/` (`test_household_skill.py`, `test_gui_v2.py`, `test_gui_voice_integration.py`, `test_voice_household_023.py`, `test_context_architecture.py`, `test_skills_architecture.py`, `test_memory_system.py`, `test_stt_adaptive.py`, `test_voice_ux_polish.py`).
  * Обеспечить запуск стандартной командой `python -m unittest discover -s tests`.
* [x] **Этап R2: Выделение `CommandRouter` из `tools/agent.py`** (Высокий приоритет, Средний риск):
  * Вынести детерминированный fast-path парсинг (`choose_tool`) и строковые перехваты памяти/планов в отдельный модуль `tools/router.py`.
  * Устранить затенение команд памяти между `choose_tool()` и `process()`.
  * В `Agent.process()` выстроить прозрачный конвейер: `Router (fast-path) -> Planner -> SkillRegistry -> Ollama Native Tool Calling`.
* [x] **Этап R3: Модуляризация представлений `gui.py` в `ui/views/`** (Средний приоритет, Средний риск):
  * [x] **R3.1**: Аудит и классификация всех 51 методов `gui.py`, карта зависимостей экранов и Shell.
  * [x] **R3.2**: Инфраструктура `BaseView(tk.Frame)` и общие UI-хелперы в `ui/views/base.py`.
  * [x] **R3.3**: Вынос бытовых экранов (`TasksView`, `RemindersView`, `NotesView`, `ListsView`) с сохранением фасадов и атрибутов.
  * [x] **R3.4**: Вынос экранов памяти и настроек (`MemoryView`, `SettingsView`).
  * [x] **R3.5**: Вынос экранов Главная и Чат (`HomeView`, `ChatView`), превращение `gui.py` в компактный Shell (Topbar, Sidebar, Command Bar, Polling, Neural Core).
* [x] **Этап R4: Вынос утилит парсинга времени из `tools/household.py`** (Низкий приоритет, Низкий риск):
  * [x] Вынести чистую функцию `parse_reminder_time` из `tools/household.py` в `tools/datetime_utils.py`.

### Функциональное развитие (Product Backlog)
* [x] **Фоновые уведомления о напоминаниях в GUI**:
  * Реализован независимый фоновый монитор `ReminderMonitor` с дедупликацией наступивших событий.
  * Реализован централизованный сервис `NotificationService` с управлением стеком окон в правом нижнем углу и авторепозиционированием.
  * Реализованы всплывающие окна `NotificationWindow` с действиями «✓ Выполнено» и «⏰ Отложить».
* [x] **Подключение быстрых команд `commands.py` к `main.py`**:
  * Реализован диспетчер быстрых команд `handle_cli_command()` в `commands.py` с короткими алиасами (`:status`, `:files`, `:ls`, `:read <файл>`, `:cat <файл>`, `:help`, `:exit`, `:quit`).
  * Исправлен вывод `show_files()` (поддержка словаря `tools.files.list_files()`), добавлена функция `_safe_print` с защитой от `UnicodeEncodeError` и снятием BOM `\ufeff`.
  * В `main.py` подключены быстрые команды без перехвата естественных запросов к `Agent.process()`.
  * Создан набор тестов `tests/test_cli_commands.py` (17 тестов, 100% pass, всего 197 тестов в `tests/`).
* [x] **Глобальный хоткей Push-to-Talk для голоса**:
  * Реализован `GlobalHotKeyManager` в `voice/hotkey.py` через Win32 API `RegisterHotKey`/`GetMessageW` без внешних зависимостей.
  * Системная комбинация `Ctrl+Shift+Space` активирует голосовой режим из любого приложения Windows.
  * Поддержка двух сценариев: Toggle (быстрое нажатие) и Push-to-Talk (удержание и досрочный сброс фразы `finish_listening()` при отпускании).
  * Защита от повторного/параллельного запуска голосовых сессий; корректное освобождение ресурсов при закрытии GUI (`_on_window_close`).
* [x] **Экспорт и резервное копирование пользовательских данных**:
  * Реализован модуль `tools/backup.py` (`export_data`, `import_data`, `validate_backup`).
  * Единый JSON-архив с версионированием (`akakiy_backup_version = 1`), метаданными приложения и статистикой сущностей.
  * Строгая валидация типов, версий и структуры до модификации хранилищ.
  * Транзакционный импорт с байтовыми снимками файлов в памяти, атомарной заменой `.tmp` $\to$ `os.replace` и автоматическим откатом при сбоях.
  * Защита от сохранения бэкапов внутри рабочей директории `data/`, автоматическое игнорирование `backups/` и `*.backup.json` в `.gitignore`.
  * Горячее обновление данных без перезапуска: методы `reload()` у `HouseholdManager` и `MemoryManager`, вызов `shell.refresh_current_view()`.
  * Интеграция: кнопки «⬆ Экспорт данных...» и «⬇ Импорт данных...» в `SettingsView` с диалогами `filedialog` и подтверждением `messagebox.askyesno`; команды `:export [файл]` и `:import <файл>` в CLI REPL.
* [x] **Поддержка фильтрации и пагинации в GUI (Tasks, Notes, Memory, Lists)**:
  * Реализован независимый модуль `ui/pagination.py` с тремя уровнями: `PaginationModel` (чистая логика без GUI), `PaginationBar` (виджет навигации с кнопками «← / →» и счетчиком страниц) и `PagedListController` (универсальный контроллер списков).
  * Подключена динамическая фильтрация и пагинация к `TasksView` (`page_size=8`, поле поиска по названию и #ID задачи) с сохранением CRUD и обратной совместимости.
  * Подключена динамическая фильтрация и пагинация к `NotesView` (`page_size=6`, поле поиска по названию, тексту и #ID заметки).
  * Подключена динамическая фильтрация и пагинация к `MemoryView` (`page_size=8`, поле поиска по тексту и #ID записи, сохранение всех существующих атрибутов и CRUD).
  * Подключена динамическая фильтрация и пагинация к `ListsView` (`page_size=8`, поле поиска по названию, #ID и содержимому пунктов, сохранение просмотра пунктов и чекбоксов).
  * Корректный сброс на 1-ю страницу при изменении поискового запроса; автоматический откат страницы назад при удалении последнего элемента текущей страницы.
  * Тестовый набор `tests/test_pagination.py` расширен до 21 теста (100% pass, всего 299 тестов в `tests/`).
* [x] **Повторяющиеся напоминания и задачи (Recurring Reminders & Tasks)**:
  * В `tools/datetime_utils.py` реализованы чистые функции `parse_repeat_rule`, `compute_next_reminder_time` и `format_repeat_rule`.
  * Поддержка 4 типов правил повторения: каждый день (`daily`), по будням (`weekdays`), каждую неделю (`weekly`), с интервалом в часах (`every_N_hours`).
  * Полная обратная совместимость: старые записи без поля `repeat` трактуются как `repeat=None`.
  * В `HouseholdManager.check_due_reminders()` повторяющиеся напоминания не завершаются навсегда (`triggered=True`), а автоматически переносятся на следующее целевое время с фиксацией снимка срабатывания.
  * Реализован метод `HouseholdManager.complete_reminder()`: безопасное выполнение (досрочное и после срабатывания) без двойного сдвига и без случайного удаления повторяющихся напоминаний.
  * В `ReminderMonitor` обновлена дедупликация: для повторяющихся напоминаний отслеживается уникальный ключ каждого конкретного срабатывания.
  * В `RemindersView` добавлены бейджи регулярности (`🔁 ...`), кнопка «✓ Выполнено» и подсказка форматов в строке ввода.
  * Создан специализированный тестовый набор `tests/test_recurring_reminders.py` (22 теста, 100% pass, всего 260 тестов в `tests/`).
* [x] **Дневной брифинг «Что у меня сегодня?» (Daily Briefing)**:
  * Создан специализированный read-only модуль `tools/daily_briefing.py` (`get_daily_briefing`, `pluralize_ru`, `is_task_overdue`, `does_recurring_apply_to_date`).
  * Детерминированная агрегация без LLM: активные задачи (с выделением просроченных), одноразовые напоминания на сегодня, повторяющиеся напоминания (daily, weekdays, weekly, hourly), активные списки дел с подсчетом оставшихся пунктов.
  * Чёткий эталонный формат вывода с грамматическими склонениями на русском языке («• 3 задачи, из них 1 просрочена.», «• 2 напоминания.», «• В списке "Покупки" осталось 4 пункта.»).
  * В `HouseholdManager.create_task` добавлен опциональный параметр `due_date: Optional[str] = None` с сохранением обратной совместимости.
  * Инструмент `daily_briefing` зарегистрирован в `tools.registry.TOOLS` и `TOOL_PARAMETERS`.
  * Быстрая детерминированная маршрутизация естественных запросов в `CommandRouter` («Что у меня сегодня?», «Что на сегодня?», «План на день», «Акакий, что запланировано на сегодня?», «дневной брифинг»).
  * Кнопка «⚡ Сводка дня» в блоке «Сегодня» дашборда `HomeView` с диалоговым окном `messagebox.showinfo` и безопасным воспроизведением через `VoiceService.speak_phrase()` (если активен голос).
  * Быстрые команды `:brief`, `:today`, `:сводка` в CLI REPL (`commands.py`).
  * Создан полный тестовый набор `tests/test_daily_briefing.py` (14 тестов, 100% pass, всего 274 теста в `tests/`).
* [x] **Звуковые уведомления и настройки Акакия (Audio Notifications & Settings)**:
  * Создан модуль персистентных настроек `tools/settings.py` (`AppSettings`, `get_app_settings`) с атомарным сохранением в `data/settings.json` (`notification_sound: True`, `speak_reminders: True`).
  * Создан модуль звуковых эффектов `notifications/sound.py` (`play_notification_sound`, `play_system_sound`) на базе стандартного Win32-механизма `winsound` с асинхронным воспроизведением (`SND_ASYNC`) и защитой от аппаратных сбоев.
  * Интеграция звука в `NotificationService.notify()`: при отображении каждого нового всплывающего окна воспроизводится системный звук (если включен в настройках).
  * Интеграция голосового оповещения в `AkakiyGUI._handle_reminder_due()`: при наступлении напоминания текст озвучивается через существующий экземпляр `self.voice.tts.speak()` (если `speak_reminders=True`) без создания дублирующего голосового пайплайна.
  * В `SettingsView` добавлена интерактивная секция «УВЕДОМЛЕНИЯ И ЗВУК» с тумблерами «Звук уведомлений» и «Озвучивать напоминания (TTS)», мгновенным сохранением состояния и кнопкой проверки звукового сигнала.
* [x] **Архитектура специализированных Sub-Agent'ов (Этап 1: Foundation)**:
  * Создан независимый пакет `tools/agents/` без внешних зависимостей.
  * Реализован базовый абстрактный контракт `SubAgent` (`tools/agents/base.py`) с валидацией контекста и обязательным методом `run(context: AgentContext) -> AgentResult`.
  * Реализован контейнер `AgentContext` (`tools/agents/context.py`) для изолированной передачи задачи, списка файлов, результатов предыдущих шагов, метаданных и ссылки на родительский агент.
  * Реализован стандартизированный контейнер `AgentResult` (`tools/agents/result.py`) со статусом `success`, сообщением, списком созданных файлов (`created_files`), структурированными данными (`data`), ошибкой (`error`), фабричными методами `ok`/`fail` и dict-like совместимостью.
  * Реализован потокобезопасный `AgentRegistry` (`tools/agents/registry.py`) с регистрацией, поиском, динамическим включением/отключением (`enable`/`disable`) и синглтоном `get_agent_registry()`.
  * Реализован эталонный тестовый Sub-Agent `EchoAgent` (`tools/agents/echo.py`) с эхо-обработкой контекста, mock-генерацией файлов и эмуляцией сбоев.
  * Минимальная обратная интеграция с `Agent` (`tools/agent.py`): регистрация `agent_registry` в `__init__`, фасадный метод `Agent.run_subagent()`. Существующие методы `process`, `execute_tool`, `create_plan` не затронуты.
  * Создан специализированный тестовый набор `tests/test_subagents_architecture.py` (30 тестов, 100% pass, всего 329 тестов в `tests/`).
* [x] **ImageAgent v1 с интеграцией ComfyUI Worker**:
  * Реализован клиент `ComfyUIClient` (`tools/agents/image.py`) на стандартной библиотеке Python (`urllib.request`) без установки сторонних зависимостей в основной `.venv`.
  * Реализован `ImageAgent(SubAgent)` со стандартным SDXL-Lightning workflow (1024x1024, 4 steps, Euler, sgm_uniform, CFG 1.5).
  * Получение бинарных данных PNG через официальный endpoint `/view` с сохранением в `data/generated/images/img_<timestamp>_<uuid>.png`.
  * Автоматический вызов `/free` для своевременного освобождения видеопамяти VRAM.
  * Регистрация в `AgentRegistry` по умолчанию под ключом `"image"`.
  * Создан модульный тестовый набор `tests/test_image_agent.py` (12 unit-тестов с mock HTTP, 100% pass).
  * Создан интеграционный тест `tests/test_image_agent_integration.py` (валидация реальной генерации на RTX 4070 Laptop GPU, 9.17с, валидация PNG через `struct` без внешних зависимостей).
  * Всего 342 теста в `tests/` (341 unit pass + 1 integration skip by default).
* [x] **VRAM Manager v1 (GPU Memory Orchestration)**:
  * Создан инфраструктурный менеджер `VRAMManager` (`tools/vram.py`) для бесконфликтного разделения видеопамяти GPU (8 GB) между Ollama (`qwen3:8b`) и ComfyUI (`sdxl_lightning_4step`).
  * Мониторинг VRAM через `nvidia-smi` (`get_gpu_stats()`) без тяжелых сторонних библиотек.
  * Безопасная выгрузка Ollama через `POST /api/generate` с `keep_alive: 0` (высвобождает ~5.5 GB VRAM перед генерацией).
  * Освобождение памяти ComfyUI через `POST /free` (`unload_models: true, free_memory: true`).
  * Контекстный менеджер `image_generation_session()` с гарантией очистки в `finally`.
  * Интеграция с `ImageAgent`: безопасная предварительная выгрузка Ollama, гарантированный `/free` в блоке `finally` даже при ошибках генерации, защита созданного PNG от потери при сбоях очистки.
  * Создан модульный тестовый набор `tests/test_vram_manager.py` (12 unit-тестов с mock HTTP/GPU, 100% pass).
  * Создан сквозной интеграционный тест `tests/test_image_vram_integration.py` (`RUN_IMAGE_VRAM_INTEGRATION=1`): реальная проверка полного жизненного цикла на RTX 4070 (Ollama load -> unload -> ComfyUI gen -> /free -> Ollama reload).
  * Всего 355 тестов в `tests/` (353 unit pass + 2 integration skip by default).
* [x] **Маршрутизация пользовательских запросов к ImageAgent (Image Request Routing)**:
  * В `CommandRouter` (`tools/router.py`) добавлены шаблоны распознавания естественных запросов на генерацию изображений («создай изображение...», «нарисуй...», «сгенерируй картинку...», «сделай фото...», «изобрази...») с поддержкой вежливых форм («пожалуйста»), обращения («Акакий») и извлечением чистого текстового промпта без служебных префиксов.
  * Детерминированная проверка в `CommandRouter.route()` с возвратом `type: "image"` без вызова LLM (< 1 мс).
  * Исключены ложные срабатывания (вопросы «что такое изображение?», бытовые команды «создай заметку купить картину», создание планов «создай план...»).
  * В `Agent.process()` (`tools/agent.py`) добавлен маршрут `route_type == "image"` с вызовом `self.run_subagent("image", task=prompt)`, фиксацией хода диалога в едином `ContextManager` и возвратом структурированного `resp` (`answer`, `result`, `created_files`, `success`).
  * При недоступности ComfyUI или ошибке генерации возвращается корректный `AgentResult.fail()` без необработанных исключений и падений.
  * В `main.py` добавлено чистое CLI-отображение для `result["type"] == "image"` с выводом пути к сохранённому файлу PNG.
  * Создан модульный тестовый набор `tests/test_image_routing.py` (7 тестов: 13 позитивных паттернов, 10 негативных проверок, latency < 1 мс, flow успеха и ошибки, регистры и пунктуация, 100% pass).
  * Всего 362 теста в `tests/` (360 unit pass + 2 integration skip by default).
* [x] **ImageAgent v2: Базовые параметры генерации изображений (Generation Parameters)**:
  * Поддержка пресетов соотношения сторон: `square` / `квадрат` (1024x1024), `landscape` / `широкое` / `горизонтальное` (1216x832), `portrait` / `вертикальное` / `портретное` (832x1216), `16:9` (1344x768), `9:16` (768x1344).
  * Поддержка явного разрешения WxH (например, `1280x720`, `800х600`, `1920x1080`) с автоматической нормализацией `safe_validate_resolution`: пропорциональное масштабирование при превышении допустимого лимита VRAM (~1.35 MP) и строгое округление до ближайшего кратного 64 (требование VAE SDXL).
  * Поддержка количества изображений (1..4, `safe_validate_count`) цифровыми и словесными числительными («два», «две», «три», «четыре», «пару»).
  * Последовательная генерация нескольких изображений с уникальными seeds (`for i in range(count):`) в рамках одной сессии VRAMManager (Ollama выгружается 1 раз в начале, ComfyUI `/free` вызывается 1 раз в конце). Пиковое потребление VRAM не превышает 7.4 GB независимо от количества сгенерированных файлов.
  * Возврат путей ко всем сохранённым файлам в `AgentResult.created_files`, чистое форматирование вывода в CLI REPL (`main.py`).
  * Добавлено 10 новых unit-тестов (6 в `tests/test_image_routing.py` и 4 в `tests/test_image_agent.py`), 100% pass.
  * Всего 372 теста в `tests/` (370 unit pass + 2 integration skip by default).
* [x] **Agent Router: Robust Routing (Этап 4)**:
  * Централизованная нормализация обращений («Акакий, ...», «Пожалуйста, ...», «Плиз, ...») через `strip_call_prefixes` во всех методах маршрутизатора (`choose_tool`, `match_memory`, `match_plan`, `match_image`, `route`).
  * Поддержка косвенного местоимения «мне» в бытовых командах (`создай мне задачу ...`, `создай мне заметку ...`, `напомни мне ...`, `создай мне список ...`) и планах (`создай мне план ...`).
  * Полное исключение ложных срабатываний ImageAgent на запросах создания файлов, скриптов, папок, кода, тестов, документов и таблиц (`NON_IMAGE_TARGET_PATTERN`).
  * Требование явного визуального объекта (существительное, пресет, разрешение или количество) для универсальных глаголов создания (`создай`, `сгенерируй`, `сделай`).
  * Реализована явная маршрутизация специализированных субагентов (`match_subagent`: `субагент <name>: <task>`, `запусти субагента <name>: <task>`) и диспетчеризация в `Agent.process()`.
  * Сохранение естественного диалога при общих приветствиях и вопросах («Акакий, привет!», «Как дела?»).
  * Создан специализированный тестовый набор `tests/test_router_robustness.py` (12 тестов, latency < 1 мс, 100% pass).
  * Всего 384 теста в `tests/` (382 unit pass + 2 integration skip by default).
* [x] **AgentContext v2: общий контракт multi-agent системы (Этап 5)**:
  * Структурированные атрибуты задачи: `task_id` (уникальный UUID), `root_task_id` (сквозной trace ID), `task_type`, `instruction`, `status` (`pending`, `running`, `completed`, `failed`), методы `mark_completed()`, `mark_failed()`.
  * Работа с файлами и метаданными: упорядоченный список `files`, словарь метаданных `file_metadata`, методы `add_file(path, **meta)`, `get_file_metadata(path)`, `set_file_metadata(path, meta)`, `remove_file(path)`, `has_file(path)`.
  * Передача результатов предыдущих агентов: список `previous_results`, методы `add_result(res, agent_name)`, `get_last_result(agent_name)`, `get_results_from(agent_name)`.
  * Метаданные параметров и протокол сопоставления: методы `get`, `set`, `update_metadata`, `has_metadata`, операторы `__getitem__`, `__setitem__`, `__contains__`.
  * Иерархическая связь parent/child: сохранение `parent_agent`, добавление ссылки `parent_context`, метод `create_child_context(...)` с безопасным глубоким копированием метаданных и изоляцией состояния, метод `copy()`.
  * Сериализация и десериализация: `to_dict()`, `from_dict()`, `to_json()`, `from_json()`, защита от циклических ссылок, 100% обратная совместимость со словарями v1.
  * Создан модульный тестовый набор `tests/test_agent_context_v2.py` (16 тестов, 100% pass).
  * Всего 400 тестов в `tests/` (398 unit pass + 2 integration skip by default).
* [x] **AgentResult v2 / Artifacts: универсальный контракт результатов и модель артефактов (Этап 6)**:
  * Реализована отдельная модель `Artifact` (`tools/agents/result.py`): поля `name`, `type`, `path`, `content`, `metadata`, свойства `is_image`, `is_document`, `is_file`, `exists()`, `size_bytes`, `mime_type`, словарный протокол `art["key"]` и `art.get()`.
  * Реализован классификатор `ArtifactType` (`image`, `document`, `file`, `text`, `code`, `audio`, `data`) с эвристикой автоопределения `guess_type` по расширениям файлов.
  * Фабричные методы `Artifact`: `from_file(path, ...)`, `from_image(path, width, height, ...)`, `from_text(content, ...)`, `from_dict(d)`.
  * Развит `AgentResult` v2: поддержка коллекции `artifacts: List[Artifact]`, двусторонняя синхронизация `created_files` $\leftrightarrow$ `artifacts`, перенос параметров генерации (`width`, `height`, `seed`) из `data` в метаданные артефактов изображений.
  * Методы выборки и фильтрации: `get_artifacts_by_type(type)`, свойство `images`, `get_artifact(name_or_index)`, `has_artifacts`, `primary_artifact`.
  * Фабричные методы добавления: `add_artifact(art, **kwargs)`, `add_file(path, **meta)`.
  * Сериализация в dict/JSON: `to_dict()`, `from_dict()`, `to_json()`, `from_json()` с полной поддержкой старого формата v1 без поля `artifacts`.
  * Экспорт `Artifact` и `ArtifactType` из пакета `tools/agents`.
  * Создан модульный тестовый набор `tests/test_agent_result_v2.py` (15 тестов, 100% pass).
  * Всего 415 тестов в `tests/` (413 unit pass + 2 integration skip by default).
* [x] **PresentationAgent v1: первый специализированный Sub-Agent создания презентаций (.pptx) (Этап 7)**:
  * Разработан легковесный движок генерации валидных презентаций Microsoft PowerPoint (`.pptx`, Office OpenXML) на чистой стандартной библиотеке Python (`zipfile`, `xml.sax.saxutils`, `io.BytesIO`) без сторонних пакетов.
  * Реализован специализированный субагент `PresentationAgent` (`tools/agents/presentation.py`), поддерживающий формат 16:9, титульные и контентные слайды, списки и цветовую палитру Modern Slate.
  * Реализован метод `parse_task(task, metadata)`: автоматическое извлечение темы, разбор многострочных планов и поддержка явного списка слайдов из метаданных.
  * Сохранение презентаций в стандартное хранилище `data/generated/presentations/pres_<timestamp>_<uuid>.pptx`.
  * В `ArtifactType` и `Artifact` добавлена поддержка типа `PRESENTATION = "presentation"` (свойство `is_presentation`, фабрика `from_presentation`, свойство `presentations` в `AgentResult`).
  * `PresentationAgent` зарегистрирован по умолчанию в `AgentRegistry` и экспортирован из `tools/agents`.
  * В `CommandRouter` (`tools/router.py`) добавлен метод `match_presentation(user_input)` для естественных команд и защита в `NON_IMAGE_TARGET_PATTERN`.
  * В `Agent.process()` подключена обработка маршрута `route_type == "presentation"` с запуском субагента и возвратом структурированного ответа.
  * В `main.py` добавлен вывод созданных презентаций в CLI REPL.
  * Создан модульный тестовый набор `tests/test_presentation_agent.py` (14 тестов, 100% pass).
  * Всего 429 тестов в `tests/` (427 unit pass + 2 integration skip by default).
* [x] **DocumentAgent v1: специализированный Sub-Agent создания документов (.docx) (Этап 8)**:
  * Разработан легковесный движок генерации валидных документов Microsoft Word (`.docx`, WordProcessingML / Office OpenXML) на чистой стандартной библиотеке Python (`zipfile`, `xml.sax.saxutils`, `io.BytesIO`) без сторонних пакетов.
  * Реализован специализированный субагент `DocumentAgent` (`tools/agents/document.py`), поддерживающий формат страницы A4, стиль заголовка (Title 26pt), подзаголовок (Subtitle 12pt italic), нумерованные разделы (Heading1 17pt), абзацы текста и маркированные списки (bullet points).
  * Реализован метод `parse_task(task, metadata)`: автоматическое извлечение темы, разбор структурированного многострочного текста задачи и поддержка явного списка разделов из метаданных `metadata["sections"]`.
  * Сохранение документов в стандартное хранилище `data/generated/documents/doc_<timestamp>_<uuid>.docx`.
  * В `Artifact` добавлена фабрика `from_document`, в `AgentResult` добавлено свойство `documents`.
  * `DocumentAgent` зарегистрирован по умолчанию в `AgentRegistry` и экспортирован из `tools/agents`.
  * В `CommandRouter` (`tools/router.py`) добавлен метод `match_document(user_input)` для естественных русскоязычных команд и явных вызовов `субагент document: ...`.
  * В `Agent.process()` подключена обработка маршрута `route_type == "document"` с запуском субагента, возвратом структурированного ответа и фиксацией в контексте диалога.
  * В `main.py` добавлен вывод созданных документов в CLI REPL.
  * Создан модульный тестовый набор `tests/test_document_agent.py` (15 тестов, 100% pass).
  * Всего 444 теста в `tests/` (442 unit pass + 2 integration skip by default).
* [x] **ResearchAgent v1: специализированный Sub-Agent сбора и анализа информации (Этап 9)**:
  * Разработан специализированный субагент `ResearchAgent` (`tools/agents/research.py`) для структурированного сбора и анализа информации без внешних зависимостей.
  * Реализован метод `parse_task(task, metadata)`: очистка от префиксов, извлечение темы, списка исследовательских вопросов (из метаданных, текста с маркерами или 3 дефолтных ключевых аспектов) и подсказок по источникам.
  * Реализован метод `gather_information(...)`: анализ переданных файлов (`context.files`), сканирование документации проекта и кодовой базы по ключевым словам, извлечение релевантных сниппетов и формирование структурированных выводов.
  * Генерация подробного аналитического отчёта в формате GitHub Flavored Markdown (`generate_report_markdown`) и сохранение в `data/generated/research/report_<timestamp>_<uuid>.md`.
  * В `Artifact` добавлены свойство `is_research` и фабричный метод `from_research`, в `AgentResult` добавлено свойство `research_reports`.
  * `ResearchAgent` зарегистрирован по умолчанию в `AgentRegistry` и экспортирован из `tools/agents`.
  * В `CommandRouter` добавлен метод `match_research(user_input)` для естественных команд и явных вызовов `субагент research: ...`, обновлен `NON_IMAGE_TARGET_PATTERN`.
  * В `Agent.process()` подключена обработка маршрута `route_type == "research"` с запуском субагента, возвратом структурированного ответа и фиксацией в контексте диалога.
  * В `main.py` добавлен вывод отчётов исследования в CLI REPL.
  * Создан модульный тестовый набор `tests/test_research_agent.py` (15 тестов, 100% pass).
  * Всего 459 тестов в `tests/` (457 unit pass + 2 integration skip by default).
* [x] **CodingAgent v1: специализированный Sub-Agent анализа и безопасного изменения кода (Этап 10)**:
  * Разработан специализированный субагент `CodingAgent` (`tools/agents/coding.py`) для анализа кода, выявления дефектов, безопасного точечного применения правок и верификации изменений.
  * Реализован метод `parse_task(task, metadata, context_files)`: извлечение целевых файлов, белого списка разрешённых файлов (`allowed_files`), структуры точечных замен `edits` (`old_str` -> `new_str`), режима (`edit` или `analyze`), флага верификации и опциональной команды тестирования `test_command`.
  * Реализован метод `analyze_files(target_files)`: валидация безопасности путей (защита от path traversal за пределы рабочей директории), проверка существования и доступности файлов, статический анализ синтаксиса Python через `tools.validation.validate_python_file`.
  * Реализован безопасный механизм `apply_edits(edits, allowed_files)`: строгая изоляция модификаций исключительно файлами из `allowed_files` (любые попытки изменить сторонние файлы отклоняются до начала записи), выполнение точечных замен через `tools.files.edit_file`.
  * Реализована целевая верификация `verify_changes(modified_files, test_command)`: автоматическая компиляция синтаксиса изменённых Python-файлов (`validate_python_file`), выполнение опциональных тестовых команд через `tools.terminal.run_command`.
  * В `Artifact` добавлены свойство `is_code` и фабрика `from_code`, в `AgentResult` добавлено свойство `code_artifacts`, обновлён `AgentResult.fail()` с поддержкой `created_files`.
  * `CodingAgent` зарегистрирован по умолчанию в `AgentRegistry` и экспортирован из `tools/agents`.
  * В `CommandRouter` (`tools/router.py`) добавлен метод `match_coding(user_input)` для естественных русскоязычных команд («кодинг: ...», «код: ...», «отредактируй файл ...», «исправь код в файле ...», «проанализируй код ...», «примени патч ...») и вызовов `субагент coding: ...`, расширен `NON_IMAGE_TARGET_PATTERN`.
  * В `Agent.process()` подключена обработка маршрута `route_type == "coding"` с запуском субагента, возвратом структурированного ответа и фиксацией в контексте диалога.
  * В `main.py` добавлен вывод артефактов кода в CLI REPL.
  * Создан модульный тестовый набор `tests/test_coding_agent.py` (18 тестов, 100% pass).
  * Всего 477 тестов в `tests/` (475 unit pass + 2 integration skip by default).
* [x] **FileAgent v1: специализированный Sub-Agent безопасных файловых операций (Этап 11)**:
  * Разработан специализированный субагент `FileAgent` (`tools/agents/file.py`) для поиска, чтения, создания, копирования, перемещения и получения метаданных файлов.
  * Реализован метод `parse_task(task, metadata, context_files)`: гибкое определение действия (`search`, `read`, `create`, `copy`, `move`, `metadata`, `delete`), извлечение путей к файлам, источников/назначений, содержимого и поисковых запросов.
  * Реализованы безопасные методы `read()`, `create()`, `copy()`, `move()`, `get_metadata()`, `search()` со строгой валидацией путей внутри рабочей директории и защитой от path traversal.
  * Реализован категорический запрет на операции удаления файлов: любые запросы `delete`/`remove`/`unlink` немедленно отклоняются политикой безопасности агента с возвратом `AgentResult.fail()`.
  * В `tools/files.py` функции `resolve_safe_path`, `read_file`, `write_file` расширены опциональным параметром `base_path` с сохранением полной обратной совместимости.
  * В `Artifact.from_file` добавлена поддержка параметра `content`, в `AgentResult` добавлено свойство `file_artifacts`.
  * `FileAgent` зарегистрирован по умолчанию в `AgentRegistry` и экспортирован из `tools/agents`.
  * В `CommandRouter` добавлен метод `match_file(user_input)` для естественных русскоязычных команд («файл: ...», «файлы: ...», «скопируй файл ...», «перемести файл ...», «метаданные файла ...», «прочитай файл ...», «создай файл ...») и вызовов `субагент file: ...`.
  * В `Agent.process()` подключена обработка маршрута `route_type == "file"` с вызовом субагента, возвратом артефактов и фиксацией в контексте диалога.
  * В `main.py` добавлен вывод созданных файлов и артефактов файловых операций в CLI REPL.
* [x] **Agent Teamwork v1: последовательный конвейер взаимодействия Sub-Agent'ов (Этап 12)**:
  * Реализован класс `PipelineStep` (`tools/teamwork.py`) с гибкой нормализацией шагов из объектов `PipelineStep`, кортежей `(agent, task[, meta])` и словарей `dict`.
  * Реализован исполнитель `TeamworkPipeline` (`tools/teamwork.py`) для последовательного выполнения цепочки из 2–3+ разнородных субагентов.
  * Наследование контекста каждого шага через `current_context.create_child_context()` с изоляцией состояния и сохранением сквозного `root_task_id`.
  * Автоматический трансфер данных между субагентами: передача `topic`, `title`, `findings` $\to$ `sections` (для `DocumentAgent`) / `slides` (для `PresentationAgent`).
  * Динамическое форматирование строки задачи через шаблоны `{previous_file}`, `{previous_message}`, `{task}` и поддержка пользовательских хуков `input_transform(context, last_result) -> context`.
  * Накопление всех артефактов `Artifact` и созданных файлов `created_files` каждого шага без дубликатов.
  * Безопасная обработка сбоев: при ошибке любого шага конвейер досрочно останавливается (`stop_on_error=True`) и возвращает `AgentResult.fail()` с сохранением всех артефактов и файлов предшествующих шагов и полной истории выполнения.
  * Минимальный публичный функциональный API: функция `run_agent_pipeline()`, метод `TeamworkCoordinator.run_pipeline()`, реэкспорт в `tools/agents/__init__.py`.
  * Сопутствующие точечные укрепления: поддержка дисков Windows (`C:\...`) и путей с пробелами в `FileAgent.parse_task`, поддержка `base_path=None` в `tools.files.edit_file` с безопасным расчетом `backup_path.relative_to`, проброс `base_path=self.project_path` в `CodingAgent`.
  * Создан модульный тестовый набор `tests/test_agent_teamwork.py` (11 тестов, 100% pass).
  * Всего 507 тестов в `tests/` (505 unit pass + 2 integration skip by default).
* [x] **Task Planner v2: структурированный план, граф зависимостей и интеграция с TeamworkPipeline (Этап 13)**:
  * Разработан класс `PlanStep` (`tools/planner.py`): типизированный шаг плана (`id`, `action`, `description`, `details`, `depends_on`, `subagent`, `target`, `command`, `query`, `task`, `files`, `metadata`), dict-like интерфейс (`__getitem__`, `get`, `__contains__`), сериализация `to_dict()`/`from_dict()` и метод трансляции `to_pipeline_step(registry=None)` в `PipelineStep`.
  * Разработан класс `TaskPlan` (`tools/planner.py`): структурированный план (`goal`, `steps`, `expected_result`, `verification`, `metadata`, `status`) с поддержкой dict-интерфейса и сериализации.
  * Реализована строгая валидация плана (`TaskPlan.validate`): проверка обязательных полей, специфичных параметров действий (`query` для `search`, `target` для `read`/`edit`/`analyze`, `command` для `command`/`git`), запрет самозависимостей, проверка существования ID зависимостей и выявление циклических зависимостей алгоритмом Кана (in-degree).
  * Реализована топологическая сортировка (`TaskPlan.get_execution_order`): гарантирует правильный порядок исполнения зависимых шагов с сохранением детерминированного порядка независимых действий.
  * Создан мост в multi-agent конвейеры (`TaskPlan.to_pipeline_steps`, `TaskPlan.to_pipeline`): прямое преобразование плана в `TeamworkPipeline` и поддержка передачи `TaskPlan` в конструктор `TeamworkPipeline(steps=plan)`.
  * Эволюция `Planner`: добавлен программный фабричный метод `create_structured_plan(steps, goal=...)`, валидатор `validate_plan()`, методы конвертации `to_pipeline_steps()` и `to_pipeline()`. Сохранена 100% обратная совместимость существующих методов `create_plan()`, `_validate_plan()`, `get_current_plan()`, `clear_plan()`.
  * Интеграция `PlanExecutor` с Sub-Agent архитектурой: авто-распаковка `TaskPlan` и `PlanStep`, распознавание субагентов по реестру и прямое исполнение шагов через `AgentContext` и `AgentRegistry` (`_execute_subagent`).
  * Ленивый экспорт `PlanStep`, `TaskPlan`, `Planner` в `tools/agents/__init__.py` через PEP 562 (`__getattr__`) для полной защиты от циклических зависимостей.
  * Создан модульный тестовый набор `tests/test_task_planner_v2.py` (19 тестов, 100% pass).
  * Всего 526 тестов в `tests/` (524 unit pass + 2 integration skip by default).
* [x] **Task Executor v2: исполнение TaskPlan v2, TeamworkPipeline и агрегация AgentResult (Этап 14)**:
  * Эволюция `PlanExecutor` (`tools/plan_executor.py`): полноценное исполнение структурированных планов `TaskPlan` v2, legacy-словарей и списков шагов с сохранением 100% обратной совместимости API (`__getitem__`, `get`, `keys`, `to_dict`, `format_task_summary`).
  * Валидация перед запуском (`plan.validate()`): предотвращение исполнения некорректных планов с немедленным возвратом `AgentResult.fail()` до совершения каких-либо действий.
  * Топологический порядок зависимостей (`plan.get_execution_order()`): шаги выполняются строго с учётом зависимостей `depends_on`.
  * Исполнение Sub-Agent шагов через `TeamworkPipeline`: изоляция шага, автоматическая трансляция контекста и результатов.
  * Агрегация артефактов и созданных файлов: все `Artifact` и пути к файлам собираются в `AgentContext` и результирующем `AgentResult`.
  * Гибкая обработка ошибок (`stop_on_error`): при `stop_on_error=True` немедленный останов; при `stop_on_error=False` продолжение выполнения независимых шагов с итоговым статусом ошибки. При сбоях после мутирующих операций (`edit`/`write`) автоматически запускается валидация синтаксиса проекта.
  * Укрепление универсального контракта `AgentResult`: поддержка мутабельного словарного протокола (`__setitem__`), сохранение произвольных пользовательских полей и безопасное чтение через `summary.py` и `teamwork.py`.
  * Добавлено свойство `artifacts` в `AgentContext` для агрегации артефактов всех предшествующих результатов.
  * Создан модульный тестовый набор `tests/test_task_executor_v2.py` (14 тестов, 100% pass).
  * Всего 540 тестов в `tests/` (538 unit pass + 2 integration skip by default).
* [x] **Self-Healing: контролируемый механизм восстановления ошибок в Task Executor (Этап 15)**:
  * Разработан модуль `tools/self_healing.py`: структурированный контекст `ErrorContext`, детерминированный классификатор `ErrorClassifier` и менеджер `SelfHealingManager`.
  * Стандартизированы категории ошибок `ErrorCategory`: `TRANSIENT`, `RESOURCE_BUSY`, `FILE_LOCKED`, `VALIDATION_SYNTAX`, `FATAL`, `USER_CANCELLED`, `SECURITY_VIOLATION`, `UNSUPPORTED`, `EXHAUSTED`, `UNKNOWN`.
  * Интеграция цикла Self-Healing в `PlanExecutor.execute()`: каждый шаг (Sub-Agent шаг через `TeamworkPipeline` или инструмент) исполняется с контролируемыми повторными попытками `attempt <= max_attempts`.
  * Перед каждым повтором история попыток фиксируется в `AgentContext.record_recovery_attempt()`, что делает процесс полностью прозрачным.
  * Защита от бесконечных циклов: строгий лимит попыток на уровне шага (`step.metadata["max_retries"]` или default) и глобальный лимит плана `max_total_recoveries`.
  * Соблюдение `stop_on_error`: при `stop_on_error=True` исполнение останавливается после исчерпания попыток или при non-recoverable ошибках; при `stop_on_error=False` независимые шаги продолжают выполняться с итоговым возвратом `AgentResult.fail()`.
  * Расширение `AgentResult`: добавлены свойства `recovery_history` и `was_recovered`, отражающие статус восстановления шагов.
  * Экспорт компонентов Self-Healing через PEP 562 в `tools/agents/__init__.py`.
  * Создан модульный тестовый набор `tests/test_self_healing.py` (18 тестов, 100% pass).
  * Всего 558 тестов в `tests/` (556 unit pass + 2 integration skip by default).
* [x] **Persistent Memory: постоянная память, структурированная модель, CRUD и интеграция с MemoryManager (Этап 16)**:
  * Разработан модуль `tools/persistent_memory.py`: изолированный слой долговременной памяти `PersistentMemory`, отделённый от `AgentContext` и сессионного контекста диалога (`short_term`).
  * Реализована структурированная модель `MemoryEntry(dict)` с наследованием `dict` для 100% нативной сериализации в `tools/backup.py` и одновременным доступом через атрибуты (`m.content`, `m.type`, `m.tags`, `m.source`, `m.metadata`) и словарные ключи/алиасы (`m["text"]`, `m["category"]`, `m["id"]`).
  * Определены классификаторы типов `MemoryType` (`FACT`, `PREFERENCE`, `RESULT`, `NOTE`, `GENERAL`, `ARTIFACT`) и источников `MemorySource` (`USER`, `AGENT`, `SUBAGENT`, `CLI`, `GUI`, `SYSTEM`).
  * Реализованы безопасные операции CRUD: `create()` с валидацией входного текста `is_valid_memory_text` (фильтрация пустых строк, трейсбеков, JSON/HTML дампов) и проверкой дубликатов `normalize_for_comparison`; `get()` по числовым и строковым ID (`1`, `#1`, `№1`); `get_all()`; `update()` с контролем дубликатов и обновлением `updated_at`; `delete()` по ID или однозначному совпадению текста; `clear()`.
  * Реализован многокритериальный поиск и фильтрация `search(query, type, tags, source)`.
  * Реализована атомарная запись (`.tmp` $\to$ `os.replace`), восстановление при сбоях и прозрачная автомиграция схемы v1 $\to$ v2.
  * Реализован метод `remember_result()` для контролируемой явной фиксации важных результатов задач (`AgentResult`) с метаданными (список созданных файлов, количество артефактов) без автоматического захламления памяти.
  * Проведена фасадная интеграция в `tools/memory.py`: `MemoryManager` сохраняет ведение скользящего окна диалога (`short_term`), а долговременное хранение полностью делегирует в `self.persistent = PersistentMemory(...)`. Свойство `self.memories` связано с `self.persistent.entries`, обеспечивая 100% обратную совместимость для `ui/views/memory.py`, `tools/backup.py` и CLI. Экспортированы методы `get_entry`, `update_entry`, `delete_entry`, `remember_result` и инструмент `update_memory`.
  * Экспорт компонентов Persistent Memory через PEP 562 в `tools/agents/__init__.py`.
  * Создан модульный тестовый набор `tests/test_persistent_memory.py` (23 теста, 100% pass).
  * Всего 581 тест в `tests/` (579 unit pass + 2 integration skip by default).
* [x] **Voice Pipeline: полноценный голосовой конвейер STT → Agent → TTS (Этап 17)**:
  * Разработан независимый модуль `voice/pipeline.py` с координатором `VoicePipeline`.
  * Реализована стандартизированная модель `VoicePipelineResult` (`status`, `recognized_text`, `cleaned_command`, `agent_result`, `spoken_text`, `duration_seconds`, `error`) с доступом по атрибутам и через словарный протокол (`res["key"]`).
  * Реализован универсальный экстрактор озвучиваемого текста `extract_speech_text(payload)`: извлечение реплики из строк, объектов `AgentResult` (приоритет `result.message`), словарей чата (`answer`, `reply`), специализированных субагентов (`image`, `presentation`, `document`, `research`, `coding`, `file`), планов (`plan_id`, `steps`), результатов инструментов и сообщений об ошибках.
  * Реализован детектор фраз выхода `is_voice_exit_command(text)` и `VOICE_EXIT_COMMANDS`.
  * Интеграция в `VoiceService`: делегирование шага голосового цикла в `VoicePipeline.run_step()`, метод `process_phrase()`, свойство `is_running`, алиас `speak_phrase = speak_text`, механизм синхронизации моков `_sync_pipeline()` и устранение race condition в `is_busy()`.
  * Экспорт всех компонентов конвейера в `voice/__init__.py`.
  * Сохранение 100% обратной совместимости с GUI, CLI, глобальным хоткеем `Ctrl+Shift+Space` и Push-to-Talk API.
  * Создан модульный тестовый набор `tests/test_voice_pipeline.py` (24 теста, 100% pass).
  * Всего 605 тестов в `tests/` (603 unit pass + 2 integration skip by default).
* [x] **Desktop Hub: GUI 2.0, децентрализация чата, состояние дня и визуализация рабочих результатов (Этап 18)**:
  * В `gui.py` реализована децентрализация командной панели: устранён принудительный переход в Чат при отправке команд, пользователь остаётся в текущем контексте (Главная, Задачи, Напоминания, Заметки, Списки, Память, Настройки), а активный экран реактивно обновляется через `refresh_current_view()`.
  * Реализован централизованный менеджер регистрации рабочих результатов `record_work_result(payload, query)`: извлечение типа, статуса, сообщения, артефактов и созданных файлов (`created_files`, `artifacts`) для всех 8 специализированных субагентов, планов, инструментов и голоса с сохранением истории в `self.recent_work_results`.
  * Эволюция главного дашборда `HomeView` (`ui/views/home.py`):
    * Блок «Состояние дня»: сводка счётчиков активных задач, ближайших событий, списков и заметок с кнопкой «⚡ Сводка дня» и 3D Neural Core.
    * Карточки задач (с быстрым чекбоксом `quick_complete_task`), ближайших событий и напоминаний (с детекцией и подсветкой наступивших событий `[Наступило!]`), списков дел.
    * Нижний блок: левая секция «⚡ Активность и рабочие результаты Акакия» (лента недавних действий со статусами, типами субагентов и бейджами файлов артефактов `📁 filename.ext`) и правая секция «📝 Последние заметки».
  * Форматирование артефактов в `ChatView` (`ui/views/chat.py`): теги `artifact`, визуальное выделение блоков сгенерированных файлов субагентов.
  * 100% сохранение существующих фасадов, словарных контрактов и обратной совместимости API.
  * Создан модульный тестовый набор `tests/test_desktop_hub_gui.py` (6 тестов, 100% pass).
  * Всего 611 тестов в `tests/` (609 unit pass + 2 integration skip by default).
* [x] **Permissions & Safety: единый слой разрешений и безопасности для действий Акакия (Этап 19)**:
  * Разработан модуль `tools/permissions.py`:
    * Шкала уровней риска `RiskLevel` (`SAFE`, `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`) и политики безопасности `SecurityPolicy` (`NORMAL`, `STRICT`, `PERMISSIVE`, `READ_ONLY`).
    * Структурированная модель оценки `PermissionAssessment` (`action_type`, `name`, `risk_level`, `requires_confirmation`, `allowed`, `reason`, `details`, `is_destructive`).
    * Централизованный сервис `PermissionManager` с методами `assess_tool`, `assess_subagent`, `check_and_confirm`, `request_confirmation`.
  * Реализован контекстный анализ опасности:
    * Файлы: проверка существования файла до записи (`write_file` / `FileAgent.create` / `FileAgent.move`), повышение уровня риска до `HIGH` при риске перезаписи и предупреждение в `details`.
    * Системные файлы: блокировка доступа/модификации `.env`, `.git/`, SSH-ключей (`allowed = False`, `RiskLevel.CRITICAL`).
    * PowerShell: безопасные проверочные команды (`git status`, `python -m py_compile ...`) получают `RiskLevel.SAFE`; деструктивные команды (`Remove-Item -Recurse`, `rm -rf`, `git reset --hard`) получают `RiskLevel.CRITICAL`.
    * Субагенты: разграничение безопасных действий (инспекция `FileAgent`, анализ `CodingAgent`, `EchoAgent`, `ResearchAgent`) и модифицирующих (создание, перезапись, перемещение файлов, применение правок кода). Удаление файлов через `FileAgent` строго заблокировано.
  * Централизация проверок строго ДО фактического выполнения действия:
    * Инструментальный слой: `tools/dispatcher.py` (`dispatch`) вызывает `PermissionManager.assess_tool()`.
    * Конвейер субагентов: `tools/teamwork.py` (`TeamworkPipeline.run()`) проверяет `perm_mgr.assess_subagent()` строго ДО вызова `agent.run(step_context)`. При отказе пользователя выполнение прерывается без изменений на диске.
    * Оркестратор агента: `tools/agent.py` (`Agent.run_subagent()`) осуществляет предварительную валидацию.
    * Планировщик и исполнитель: `tools/plan_executor.py` корректно обрабатывает прерывание и отмену пользователем шагов субагентов и инструментов.
    * Защита от дублирования: в низкоуровневых инструментах и субагентах дублирующая permission-логика исключена.
  * Сохранение обратной совместимости:
    * Сигнатуры `set_confirmation_handler()`, `get_confirmation_handler()`, `get_confirmation_details_text()` в `tools/dispatcher.py` сохранены.
    * Модальное окно подтверждения в `AkakiyGUI` (`request_confirmation`) через очередь `queue.Queue` и `messagebox.askyesno` функционирует бесшовно.
  * Создан модульный тестовый набор `tests/test_permissions_and_safety.py` (25 тестов, 100% pass).
  * Всего 636 тестов в `tests/` (634 unit pass + 2 integration skip by default).
* [x] **Akakiy 2.0 Core: финальная интеграция архитектуры Акакия в единое ядро (Этап 20)**:
  * Проведена сквозная интеграция всех ключевых подсистем: `Router → Planner → Executor → Sub-Agents → Self-Healing → Persistent Memory → Voice → GUI → Permissions`.
  * Унифицированы точки входа и контекстные потоки ядра:
    * `Agent.__init__` принимает `permission_manager` и связывает все компоненты в едином графе зависимостей.
    * Добавлен сквозной трекинг `Agent._last_result` через все типы маршрутов и методы исполнения (`execute_tool`, `run_subagent`, `execute_plan`, `TeamworkCoordinator.run`, `create_plan`).
    * Реализован фасад `Agent.remember_result()` для долговременного сохранения результатов работы в `PersistentMemory`.
    * В `tools/router.py` добавлены детерминированные паттерны для фиксации результатов («запомни результат», «сохрани результат в память», «запомни последний результат»).
    * `TeamworkImplementer` и `TeamworkCoordinator` теперь принимают и пробрасывают родительский контекст `AgentContext` в `PlanExecutor.execute(context=context)`.
    * `tools/summary.py` (`format_task_summary`) адаптирован под объекты `TaskPlan` (v2), исключая пустые отчеты для планов v2.
    * `VoicePipelineResult` в `voice/pipeline.py` расширен свойствами `created_files` и `artifacts`, обеспечивая передачу артефактов при голосовом взаимодействии.
    * В `gui.py` исправлена проверка ошибок (`bool(res_obj.get("error"))`), предотвращающая ложное отображение ошибок при успешных `AgentResult` с `error=None`.
  * Стандартизированы контракты ответов `Agent.process()` для всех типов маршрутов (`plan_execution`, `subagent`, `tool`, `memory`, `image`, `chat`) с гарантированными полями: `type`, `success`, `answer`/`message`, `created_files`, `artifacts`, `error`, `result`.
  * Сохранена 100% обратная совместимость CLI, GUI, существующих инструментов и субагентов.
  * Разработан интеграционный тестовый набор `tests/test_akakiy_core_integration.py` (11 сквозных сценариев, 100% pass).
  * Всего 647 тестов в `tests/` (645 unit pass + 2 integration skip by default).
* [x] **Multi-Agent Architecture: Foundation (Этап 21)**:
  * Заложен фундамент целевой multi-agent архитектуры Акакия (`Akakiy Agent Core → Agent Registry → [Household, Research, Coding, Memory Agents]`).
  * Создан пакет `agents/`:
    * `agents/base.py`: базовый абстрактный класс `BaseAgent` (`name`, `description`, `capabilities`, `tools`, `enabled`, `metadata`) с контрактом `execute(task, context=None, **kwargs) -> AgentResult`, методами `has_capability()`, `has_tool()`, `to_dict()`, `__repr__()`.
    * `agents/registry.py`: потокобезопасный `AgentRegistry` (`register`, `unregister`, `get`, `has`, `enable`, `disable`, `list_agents`, `find_by_capability`, `find_by_tool`, `execute`, `clear`, синглтон-методы `get_agent_registry()` и `reset_agent_registry()`) без скрытой глобальной магии.
    * `agents/__init__.py`: экспорт `BaseAgent`, `AgentRegistry`, `get_agent_registry`, `reset_agent_registry`.
  * Существующий production pipeline (`tools/agent.py`, `Router`, `Planner`, `Executor`, `SubAgents`, `GUI`, `Voice`) сохранён на 100% без изменений.
  * Разработан модульный тестовый набор `tests/test_agents_architecture.py` (17 targeted тестов, 100% pass).
* [x] **Multi-Agent Architecture: HouseholdAgent Domain Agent (Этап 22)**:
  * Реализован первый доменный агент `HouseholdAgent` (`agents/household.py`), унаследованный от `BaseAgent`.
  * Метаданные: `name = "household"`, `capabilities = ["household", "tasks", "reminders", "notes", "lists"]`, 20 бытовых инструментов.
  * Исполнение задач: метод `execute(task, context=None, **kwargs) -> AgentResult` принимает запросы на естественном языке, явные параметры `action`/`tool` или прямое имя метода.
  * Нулевое дублирование бизнес-логики: все операции делегируются существующему `HouseholdManager` с возвратом канонического `AgentResult`.
  * Разработан тестовый набор `tests/test_household_agent.py` (18 тестов, 100% pass).
* [x] **Multi-Agent Architecture: Deterministic AgentRouter (Этап 23)**:
  * Реализован верхнеуровневый маршрутизатор доменных агентов `AgentRouter` (`agents/router.py`) и модель результата `RouteResult`.
  * Принцип Open-Closed: маршрутизатор работает строго через `AgentRegistry`, не имеет жестких зависимостей и импортов конкретных классов агентов (`HouseholdAgent` не импортируется в роутер).
  * Детерминированная контекстная маршрутизация по capabilities (`tasks`, `reminders`, `notes`, `lists`, `household`) с защитой от ложных срабатываний на кодовые запросы (`список файлов проекта`).
  * Поддержка расширения без изменения кода роутера (`register_capability_rule`, метод агента `can_handle`, метаданные `patterns`).
  * Контракт: `route(task) -> RouteResult(agent, capability, confidence, reason, success, is_disabled)`.
  * Разработан тестовый набор `tests/test_agent_router.py` (14 тестов, 100% pass).
* [x] **Multi-Agent Architecture: ResearchAgent Domain Agent (Этап 24)**:
  * Реализован высокоуровневый доменный агент `ResearchAgent` (`agents/research.py`), унаследованный от `BaseAgent`.
  * Метаданные: `name = "research"`, `capabilities = ["research", "search", "analysis", "investigation", "information"]`, инструменты `["research", "gather_information", "generate_report", "search"]`.
  * Исполнение задач: метод `execute(task, context=None, **kwargs) -> AgentResult` валидирует входные параметры и передает выполнение существующему SubAgent worker (`tools/agents/research.py`) через `AgentContext`.
  * Нулевое дублирование бизнес-логики: доменный агент не создает второй поисковый движок и не повторяет логику сбора Markdown-отчетов и артефактов.
  * В `AgentRouter` добавлено capability-правило `research` без жесткого импорта класса. Разрешены конфликтные запросы (создание задач на исследование остается за `household`, поиск в заметках — за `notes`, исследование тем — за `research`).
  * Расширены тесты `tests/test_research_agent.py` (добавлен класс `TestDomainResearchAgent`, 22 теста в файле, 100% pass).
  * Обновлены тесты `tests/test_agent_router.py` (добавлен класс `TestAgentRouterMultiAgents`, 18 тестов в файле, 100% pass).
* [x] **Multi-Agent Architecture: AgentExecutor (Этап 25)**:
  * Реализован исполнительный слой `AgentExecutor` (`agents/executor.py`) multi-agent архитектуры.
  * Публичный API:
    * `execute(route_or_agent, task="", context=None, **kwargs) -> AgentResult`: поддержка как `RouteResult`, так и прямого вызова `BaseAgent`.
    * `execute_task(task, context=None, **kwargs) -> AgentResult`: удобный сквозной метод (маршрутизация `AgentRouter.route` $\to$ вызов `execute` $\to$ возврат `AgentResult`).
  * Безопасность и надежность:
    * Валидация входных аргументов, проверка статуса активности агента (`enabled`, `is_disabled`).
    * Перехват всех исключений `agent.execute(...)` с возвратом стандартизированного `AgentResult.fail`.
    * Адаптация совместимых форматов результатов (dict $\to$ `AgentResult`) и обработка непредвиденных типов.
    * Полная сохранность возвращенных данных `data`, артефактов `artifacts` и `created_files`.
    * Неразрушающая инъекция метаданных маршрута в `result.data["route"]`.
  * Принцип Open-Closed (OCP):
    * Полное отсутствие жестких связей или импортов конкретных доменных агентов в `agents/executor.py`.
    * Подключение и сквозное выполнение любого нового зарегистрированного агента без изменения кода `AgentExecutor`.
  * Экспорт `AgentExecutor` в `agents/__init__.py`.
  * Создан тестовый набор `tests/test_agent_executor.py` (14 targeted тестов, 100% pass).
  * В тестовом наборе `tests/` успешно пройдено 131 тест по multi-agent архитектуре.
* [x] **Multi-Agent Architecture: AgentService Facade Layer (Этап 26)**:
  * Реализован фасадный сервисный слой `AgentService` (`agents/service.py`) — единая высокоуровневая точка входа multi-agent архитектуры (`AgentRouter` + `AgentExecutor`).
  * Публичный API:
    * `AgentService(router=None, executor=None, registry=None)`: гибкий Dependency Injection с автоподключением проектных синглтонов (`get_agent_registry`).
    * `execute(task, context=None, **kwargs) -> AgentResult`: полный цикл исполнения (валидация $\to$ `route` $\to$ `execute` $\to$ `AgentResult`).
    * `route(task) -> RouteResult` и `preview_route(task) -> RouteResult`: предварительный просмотр и инспекция маршрута без вызова агентов.
    * `to_dict() -> Dict[str, Any]`: структурированный снимок состояния сервиса.
    * Модульные синглтоны: `get_agent_service()`, `reset_agent_service()`.
  * Принципы надежности и чистоты:
    * Нулевое дублирование логики маршрутизации и исполнения.
    * Строгий Open-Closed Principle (OCP): 0 импортов и упоминаний конкретных доменных агентов.
    * Структурированная обработка некорректных/пустых задач (`None`, `""`, whitespace, нестроковые типы).
    * Полная сохранность `data`, `artifacts`, `created_files` и обогащение метаданными маршрута.
    * 100% изоляция: текущий production pipeline (`tools/agent.py`, `tools/router.py`, GUI, Voice) не затронут.
  * Экспорт `AgentService`, `get_agent_service`, `reset_agent_service` в `agents/__init__.py`.
  * Создан модульный тестовый набор `tests/test_agent_service.py` (12 targeted тестов, 100% pass).
  * Всего в тестовом наборе multi-agent подсистемы успешно пройдено 143 теста.
* [x] **Multi-Agent Architecture: MultiAgentBridge Transitional Layer (Этап 27)**:
  * Реализован безопасный переходный слой `MultiAgentBridge` (`agents/bridge.py`) между монолитным вызовом `Agent.process()` и новой multi-agent системой (`AgentService`).
  * Публичный API:
    * `MultiAgentBridge(service=None, bypass_route_types=None, bypass_tools=None, fallback_on_disabled=False)`: Dependency Injection с дефолтным `get_agent_service()`.
    * `can_handle(user_input, legacy_route=None) -> bool`: быстрая предварительная фильтрация без исполнения задачи.
    * `try_process(user_input, legacy_route=None, context=None, **kwargs) -> Optional[Dict[str, Any]]`: основная безопасная точка интеграции.
    * `adapt_result(result, route_result=None) -> Dict[str, Any]`: адаптер канонического `AgentResult` в совместимый словарь ответа `Agent.process()`.
  * Защита и архитектурная чистота:
    * Защищенные категории старого pipeline (`memory`, `plan`, `image`, `presentation`, `document`, `coding`, `file`, `subagent`, инструменты `list_files`, `find_file`, `structure`, `search_files`) безусловно отсекаются за $O(1)$ без обращения к `AgentRouter`.
    * Строгий Open-Closed Principle (OCP): 0 жестких импортов доменных агентов в `agents/bridge.py` (проверено через AST-анализ).
    * Отказоустойчивость: любые непредвиденные исключения перехватываются внутри моста, возвращая структурированный словарь ошибки без сбоя вызывающего интерфейса (GUI, CLI, Voice).
    * Сохранность данных: список артефактов `artifacts` сериализуется через `to_dict()`, созданные файлы `created_files` и исходный объект `AgentResult` в ключе `result` сохраняются в полном объёме.
  * Экспорт `MultiAgentBridge` в `agents/__init__.py`.
* [x] **Multi-Agent Architecture: Production Integration with MultiAgentBridge (Этап 28)**:
  * Встроен переходный слой `MultiAgentBridge` в производственный конвейер оркестратора `Agent.process()` (`tools/agent.py`).
  * Реализована строгая приоритизация швов (deterministic seam ordering):
    1. Детерминированные быстрые перехваты: память (`memory`), планы (`plan`), медиа- и файловые sub-agents (`image`, `presentation`, `document`, `coding`, `file`, `subagent`).
    2. Сложные многошаговые задачи: `TeamworkCoordinator.is_complex_task(user_input)` имеет абсолютный приоритет над bridge.
    3. Проектные CLI-инструменты: `PROJECT_TOOLS = {"list_files", "find_file", "structure", "search_files"}` исполняются через legacy `execute_tool`.
    4. Точка подключения `MultiAgentBridge`: перехват доменных запросов (`household`, `research` и сторонних расширений). Запись `_last_result` и фиксация в едином контексте `_record_interaction`.
    5. Fallback: запуск legacy research-воркера и остальных инструментов при `None` от моста или отключенном агенте.
    6. Защита от сбоев: любые исключения `try_process` логируются и мягко передают управление в fallback pipeline без аварийного завершения.
  * Обеспечена 100% обратная совместимость:
    * Тип ответа `CompatibleType` совместим как со строковыми проверками capability (`'tasks'`, `'research'`), так и с legacy-проверками `type == 'tool'`.
    * Сохраняются поля `tool`, `created_files`, сериализованные `artifacts` и исходный `AgentResult` в ключе `result`.
    * Поддерживается обращение по индексам `res['result']['result']['tasks']` через `AgentResult.__getitem__`.
  * Создан тестовый набор `tests/test_agent_multi_agent_integration.py` (10 сквозных сценариев, 100% pass).
  * Регрессионная верификация: все 194 теста в репозитории проходят со 100% успехом (включая `test_command_router.py`, `test_multi_agent_bridge.py`, `test_household_agent.py`, `test_research_agent.py` и др.).
* [x] **Управление жизненным циклом локальной среды Ollama (Этап 29: OllamaManager)**:
  * Создан специализированный пакет `infrastructure/` и модуль `infrastructure/ollama_manager.py` с классом `OllamaManager`.
  * Реализовано обнаружение существующего сервера Ollama (`is_running()` -> `GET /api/tags`), проверка модели `qwen3:8b` (`check_model_available()`) без автоматического скачивания с выводом понятной инструкции пользователю.
  * Автоматический фоновый запуск процесса `ollama serve` на Windows с флагом `CREATE_NO_WINDOW`, если сервер не был запущен.
  * Отслеживание владения процессом (`started_by_akakiy`): чужой, запущенный ранее процесс Ollama никогда не завершается.
  * Ожидание готовности API с настраиваемым таймаутом и ранним перехватом падения процесса.
  * Безопасное завершение (`cleanup()`): `terminate()` -> ожидание -> `kill()` только собственного процесса. Защита от дедлоков (`threading.RLock`), полная изоляция исключений (никогда не роняет приложение при выходе), регистрация в `atexit`.
  * Интеграция в производственные точки входа: GUI (`gui.py` в `main()`, `_on_window_close()`, `destroy()`) и CLI REPL (`main.py` в `main()` с гарантией очистки в `finally: ollama_mgr.cleanup()`).
  * Разработан полный тестовый набор `tests/test_ollama_manager.py` (15 тестов, 100% pass), покрывающий все 8 обязательных сценариев, краевые случаи и интеграцию с GUI/CLI.
* [x] **Визуальное отображение жизненного цикла Domain Agents в Desktop Hub (Этап 30)**:
  * Реализован backend-механизм событий жизненного цикла Domain Agent (`before_agent`, `agent_progress`, `after_agent`) через существующий `action_observer` в `AgentExecutor`.
  * Расширен `AgentContext` (`agents/context.py`, `tools/agents/context.py`) поддержкой `report_progress()` и `progress_callback` без жесткой связности доменных агентов с UI.
  * Подключены промежуточные шаги выполнения в `HouseholdAgent` («Создаю задачу…») и `ResearchAgent` («Исследую запрос…», «Анализирую результаты…», «Формирую отчёт…»).
  * В `gui.py` встроена обработка `before_agent`, `agent_progress`, `after_agent` через `action_observed` в `_poll_queue()`.
  * В `HomeView` реализовано отображение активного доменного агента и промежуточного шага в статусе и описании Hero / Neural Core (`lbl_status_badge`, `lbl_status_desc`) во время работы и возврат в равновесие (`idle` / `success`) после завершения.
  * В блоке Recent Work Results карточки недавней активности показывают человекочитаемые бейджи доменов (`[🏠 ДОМАШНИЕ ДЕЛА]`, `[🔍 ИССЛЕДОВАНИЯ]`).
  * В `ChatView` реализовано отображение компактных меток доменного агента у ответов Акакия (`● АКАКИЙ [🏠 Домашние дела]`, `● АКАКИЙ [🔍 Исследования]`) и аккуратное оформление событий агентов (`[AGENT]` и `[STEP]`) в системном логе.
  * В `record_work_result` добавлен маппинг доменных агентов с приоритетом `display_name` и защитой от подмены Teamwork на единичный агент.
  * Разработаны модульные тесты `tests/test_domain_agent_lifecycle_events.py` (9 тестов) и `tests/test_desktop_hub_domain_agents.py` (6 тестов), 100% pass во всех 61 тестовых наборах проекта.
  * Проведена визуальная верификация со скриншотами для сценариев Household и Research агентов.
* [x] **Domain CodingAgent и интеграция с MultiAgentBridge (Этап 31)**:
  * Создан доменный агент `CodingAgent(BaseAgent)` (`agents/coding.py`, `name="coding"`, `display_name="Разработка"`).
  * Делегирует исполнение существующему воркеру `tools/agents/coding.py` без создания параллельной инструментальной системы и без дублирования правил `match_coding` (использует `CommandRouter` как первоисточник интента).
  * Реализована трансляция реальных этапов прогресса через `AgentContext.report_progress()` («Анализирую код…», «Применяю изменения…», «Проверяю результат…») строго по мере их фактического вызова воркером (без имитации невыполняемых шагов).
  * Зарегистрирован в `agents/bootstrap.py` (`ensure_default_domain_agents()`).
  * Удалён `"coding"` из `DEFAULT_BYPASS_ROUTE_TYPES` в `agents/bridge.py`, открывая сквозной путь через `MultiAgentBridge` → `AgentService` → `AgentRouter` → `CodingAgent`.
  * Обеспечен строгий приоритет швов в `tools/agent.py`: `Teamwork` (сложные составные задачи) → `Project Tools` (`list_files`, `find_file`, `structure`, `search_files`) → `MultiAgentBridge` (`Domain CodingAgent`) → Legacy fallback.
  * Дополнена детекция составных действий в `tools/teamwork.py` шаблоном `и запустить тесты`, исключая обход Teamwork задачами с coding-маркерами.
  * В `gui.py` подключено отображение бейджа `💻 Разработка` для `coding` в `HomeView`, `ChatView` и недавней активности.
  * Разработан тестовый набор `tests/test_domain_coding_agent.py` (16 тестов, 100% pass), обновлён `tests/test_agent_multi_agent_integration.py` (11 тестов, 100% pass).
  * Полный регрессионный прогон: 62 тестовых файла из 62 пройдены со 100% OK.
* [x] **Семантический компилятор промптов и обработка замечаний пользователя к изображениям (Этап 32)**:
  * Создан модуль семантической компиляции промптов `tools/prompt_compiler.py` (`PromptCompiler`, `compile_image_prompt`):
    * Выявление основного визуального объекта, грамматического числа, цвета/шерсти, позы, действий, фона, освещения и явных исключений («без белой шерсти»).
    * Формирование Positive Prompt на английском языке для SDXL-Lightning OpenCLIP с фиксацией числа объектов (`solo, single <subject>, 1<subject>`) и параметров качества.
    * Формирование контекстно-зависимого Negative Prompt: жесткий запрет лишних объектов (`multiple <subjects>, two <subjects>, extra animals, crowd`), конфликтующих оттенков (`white fur, black fur` при запросе рыжего окраса) и дефектов анатомии.
    * Обобщённая поддержка произвольных объектов и сцен (животные, архитектура, техника, люди, пейзажи).
  * Интеграция в `tools/agents/image.py` (`ImageAgent.run`): автоматическая компиляция перед постановкой задачи в ComfyUI с сохранением метаданных.
  * Реализован конвейер распознавания замечаний и ревизии генераций:
    * Метод `match_image_feedback` в `tools/router.py`: перехват критики («Ты сгенерировал двух котов, а я просил одного и рыжего», «переделай», «не тот цвет») с сохранением контекста предыдущей генерации.
    * В `tools/agent.py` сохраняется `_last_image_result`. При ревизии вызывается генерация с объединенным промптом, пользователю возвращается понятный ответ с именем файла.
    * Полностью исключены шаблонные отписки («Действие успешно завершено» / «Действие успешно выполнено»).
    * Честная обработка сбоев генерации: при ошибке воркера возвращается информативное сообщение об ошибке, без ложных утверждений об исправлении.
    * Абстрактные замечания («Мне не нравится картинка») направляются в вежливое уточнение (`image_feedback_clarify`).
  * Разработан модульный тестовый набор `tests/test_image_prompt_compiler.py` (10 тестов, 100% pass) и сквозной верификационный скрипт `scratch/test_feedback_and_false_positive_routing.py` (3 теста, 100% pass).
  * Успешно выполнен полный регрессионный прогон проекта: 65 тестовых файлов из 65 пройдены без единой ошибки.
- [x] **Универсальная архитектура редактирования изображений (Этап 34)**:
  * Система разделена на 4 ответственности:
    * **Intent Resolver (`tools/router.py`)**: универсальное распознавание интентов модификации изображений (`action: "edit"`) для широкого спектра действий (`поменяй`, `измени`, `сделай`, `добавь`, `убери`, `перекрась`, `увеличь`, `уменьши`, `осветли`, `затемни` и др.) с опорой на активный контекст сессии и фильтрацией команд задач, списков, файлов и кода (`NON_IMAGE_TARGET_PATTERN`).
    * **Image Context (`tools/image_context.py`)**: класс `ImageContextTracker` для отслеживания активного изображения (`active_image_path`), исходного оригинала (`root_image_path`), валидации файлов на диске (`is_valid_on_disk`), сохранения истории и непрерывных цепочек последовательных правок (root -> edit_1 -> edit_2) без перезаписи исходников. 100% обратная совместимость со структурой `_last_image_result`.
    * **Edit Planner (`tools/edit_planner.py`)**: семантический планировщик `EditPlanner` и модель `EditPlan`. Преобразует произвольные инструкции (формы, пропорции, свет, цвета, материалы, окружение, стили, добавление/удаление элементов) в структурированный план с выбором режима (img2img, pose_control, inpaint), адаптивным расчетом `denoise` и компиляцией промптов через `PromptCompiler`.
    * **Image Executor (`tools/agents/image.py`)**: аудит доступных моделей ComfyUI (`has_controlnet_openpose()`, `has_inpaint_model()`), честное информирование пользователя об отсутствующих компонентах с предложением реальных альтернатив (img2img-вариация или перегенерация с нуля), безопасное выполнение img2img с изоляцией входного файла в `workers/comfyui/input/` и гарантированным освобождением VRAM в блоке `finally`.
  * В `tools/agent.py` реализована сквозная поддержка цепочек последовательных правок (генерация -> правка 1 -> текст -> правка 2) с передачей параметров планировщика (`denoise`, `what_to_change`, `what_to_keep`). При отсутствии исходного изображения возвращается вежливый запрос файла.
  * Разработан расширенный набор тестов `tests/test_image_edit_routing.py` (25 тестов, 100% pass), включая тесты жизненного цикла контекста, планировщика разнообразных инструкций и интеграционного сквозного сценария цепочки правок.
  * Успешно выполнен полный регрессионный прогон тестового набора маршрутизации и генерации изображений: 101 тест из 101 пройден без ошибок.
- [x] **Укрепление универсального редактирования изображений (Этап 35)**:
  * **Этап 1 (Сквозная передача Negative Prompt)**: в `tools/router.py` передается `plan.compiled_negative`, в `tools/agent.py` проброшен параметр `negative_prompt`, в `tools/agents/image.py` негативный промпт подается в узел `"3"` (`CLIPTextEncode`) графа ComfyUI.
  * **Этап 2 (Отказоустойчивость контекста и валидация диска)**: в `tools/image_context.py` и `tools/agent.py` внедрена строгая проверка существования активного файла (`validate_disk=True`) с безопасным откатом назад по истории правок при удалении файла с диска; ошибки ComfyUI и тайм-ауты гарантированно не меняют контекст активного изображения.
  * **Этап 3 (Семантика EditPlanner и PromptCompiler)**: устранены галлюцинации ложных субъектов (`solo, single cinematic`, `solo, single wooden`) за счет каталога `NON_SUBJECT_WORDS` и расширения предметного каталога; реализована корректная обработка запросов замены («замени деревянный стол на стеклянный») с вынесением старого состояния в negative prompt и нового состояния в positive prompt; проверена обработка вечернего освещения и отражений в окне.
  * **Этап 4 (Безопасное подключение LLM)**: `self.ai` подключен к `EditPlanner` через `Agent` и `CommandRouter`; сохранен сверхбыстрый детерминированный путь (0 ms) для распознанных категорий; LLM вызывается только для нераспознанных запросов с валидацией JSON-схемы, жестким ограничением `denoise` (0.20–0.85) и безопасным fallback при сбое/тайм-ауте.
  * **Этап 5 (Верификация)**: в `tests/test_image_edit_routing.py` добавлен класс `TestUniversalImageEditHardening` (всего 30 тестов, 100% pass); успешно пройден точечный регрессионный набор из 94 тестов (`test_image_prompt_compiler.py`, `test_image_routing.py`, `test_image_agent.py`, `test_command_router.py`, `test_router_robustness.py`, `test_agent_router.py`).
- [x] **Устранение отказа редактирования при указании на отсутствующий объект и семантика ВАЗ-2121 Нива (Этап 36)**:
  * Исправлена маршрутизация запросов с фразами об отсутствующем объекте («Машины нет на картинке, отредактируй, чтобы на картинке была нива 2121», «на картинке нет машины, добавь...», «не хватает машины...») в `CommandRouter` (`tools/router.py`), исключая ложные отказы («не умею редактировать»).
  * В `EditPlanner` (`tools/edit_planner.py`) исправлено ложное срабатывание категории `style` на слове «картинке» (`картин\w*` заменено на `картина\s+маслом|живопис\w*`); расширена категория `add` для добавления/восстановления отсутствующих элементов с распознаванием появления объектов (`чтобы (на ней) появилась...`, `не хватает`, `отсутствует`).
  * Реализована автомобильная семантика ВАЗ-2121 Нива в `EditPlanner` и `PromptCompiler` (`tools/prompt_compiler.py`):
    * Positive Prompt: `VAZ-2121 Niva`, `classic Russian compact 4x4 offroad vehicle`, `rugged 3-door SUV, boxy angular body, round front headlights`, `retro small offroader parked on the coastal shore`.
    * Negative Prompt: жесткое подавление нежелательных типов техники (`UAZ-450, van, minivan, bus, truck, commercial van, bukhanka, modern sleek sportscar`) и дубликатов (`multiple cars, two cars, extra vehicles, duplicate cars`).
    * Исправлен парсинг числительных `multi_markers` в `PromptCompiler`: технические спецификации `3-door`, `4x4` больше не приводят к ошибочному определению множественного числа (`2 cars`).
    * Обогащен каталог окружения `ENVIRONMENT_CATALOG` маркерами шторма (`stormy weather`, `dark churning waves`) и побережья (`rugged coastal shore`).
  * Добавлены регрессионные тесты в `tests/test_image_edit_routing.py` (`test_missing_object_niva_edit_routing_and_semantics`). Все 31 тест в файле и 57 тестов в наборе генерации изображений проходят со 100% успехом.
  * Выполнено успешное реальное интеграционное испытание через ComfyUI SDXL-Lightning: исходный PNG `img_20261024_003216_48e00a.png` остался 100% интактным (MD5 неизменен), создан валидный PNG `img_20261024_005320_eb4c07.png`, контекст сессии корректно обновлен, сформирован сравнительный визуальный артефакт.
- [x] **Связка `qwen3:8b` + `qwen3-vl:4b` + ComfyUI Masked Inpainting и ControlNet (Этап 37)**:
  * **Шаг 1 (`a931441`)**: Реализована оркестрация изображений через Native Tool Calling (`generate_image`, `edit_image`, `get_active_image`, `select_image` в `tools/image_tools.py` и `tools/registry.py`), динамическая инъекция активного PNG в `ContextManager`, персистентность `data/image_context.json` (`ImageContextTracker`), обход regex-ограничений при английских SDXL-промптах и pre-unload LLM-перевод в `PromptCompiler`, проброс `artifacts` в `Agent.process()`, скоупинг `PermissionManager` (`bind_permission_manager`) и кнопка «✏️ Редактировать» в `ImageArtifactCard` / `HomeView` / `ChatView`.
  * **Шаг 2 (`8abee93`)**: Добавлена поддержка мультимодальных Vision-запросов (`qwen3-vl:4b`) в `OllamaClient` (`send_vision_query`, `encode_images_base64`), `AppSettings.vision_model`, `OllamaManager.check_vision_model_available`, `SettingsView`, мультимодельная выгрузка Ollama (`VRAMManager.unload_ollama(model=None)`) и безопасный инструмент `inspect_image` с нормализацией `mask_bbox` (`[x1, y1, x2, y2]` в `0..1`).
  * **Шаг 3 (`68d0877`)**: В `tools/agents/image.py`, `tools/image_tools.py` и `tools/registry.py` добавлены генерация мягких RGB-масок с feather (`generate_feathered_mask_png`), `build_inpaint_workflow()` (`LoadImageMask` + `SetLatentNoiseMask` / `InpaintModelConditioning`), `build_controlnet_workflow()` (`ControlNetLoader` + встроенный `Canny` + `ControlNetApplyAdvanced`) и аудит моделей (`has_controlnet_canny`, `find_controlnet_model`, `get_inpaint_checkpoint`) с сохранением честного `missing_model`.
  * **Стабилизация и живое GPU-испытание на RTX 4070**: Добавлены динамический скоупинг 5 image-инструментов и `MAX_SCHEMA_RETRIES = 1` + алиасы параметров в `tools/agent.py`, быстрый Vision-режим (`think=False`, JSON Schema и извлечение ответа из `message["thinking"]` для `qwen3-vl:4b`) в `ollama_client.py` и `inspect_image()`, нормализация смешанной `0..1000` сетки координат в `_normalize_bbox()`, калибровка `SetLatentNoiseMask` под `sdxl_lightning_4step` (`steps=6, cfg=2.4, denoise=0.94, feather=12`) и англ./рус. `replace`-семантика в `EditPlanner`. Сквозной 3-ходовой live-тест (`generate_image` -> `inspect_image` -> `edit_image` с `mask_bbox`) успешно выполнен на реальных моделях (`247` целевых тестов + `validate_project()` pass).
* [ ] **Опциональное дооснащение весов dedicated SDXL Inpaint / ControlNet (по запросу пользователя)**:
  * Базовый рабочий контур `qwen3:8b` + `qwen3-vl:4b` + ComfyUI SDXL-Lightning полностью подтверждён; специализированные SDXL Inpainting (`inpaint`) или ControlNet чекпоинты могут быть добавлены в `workers/comfyui/models/` отдельно для повышения качества сложных структурных замен.
* [ ] **Интеграционные E2E тесты с виртуальным микрофоном**:

  * Реализовать тестовый сценарий, прогоняющий синтезированные аудиофайлы (WAV) через живой конвейер `VoiceService` с проверкой реакции GUI.
* [x] **Очистка устаревших бэкап-файлов `*.bak` в корне и переноc edit-бэкапов в `backups/edits/`**:
  * Удалены 19 временных/устаревших файлов в корне (`_live_err_test_15.py.bak`, `_pipeline_fixture.py*`, `_temp_*.py.bak`, `main.py.bak`) и `tools/agent.py.bak`; `edit_file()` теперь сохраняет `.bak` в `backups/edits/`.
* [x] **Комплексный аудит и устранение дефектов (`T1`–`T10`, Этап 38)**:
  * **Безопасность и стабильность**: усилен `PermissionManager` (запрет compound-операторов в `SAFE`, fail-closed в non-TTY, защита секретов/файлов в `FileAgent`/`CodingAgent`/`HouseholdAgent`/`image_tools`), исправлена рекурсия `Agent.process()`, добавлен `RLock` в `Agent`/`OllamaClient`/`PersistentMemory`/`MemoryManager`/`Backup`, устранён побочный эффект `HomeView.render()` через `peek_due_reminders()`.
  * **T1–T6**: изолированы Tk `after`-таймеры (`_cancel_after_jobs`) и тестовые зависимости (`ComfyUIManager`/`OllamaManager`/`GlobalHotKeyManager`), уточнены правила `agents/router.py`, устранён дублирующий `/free` в `ImageAgent`, удалён `CompatibleType` (заменён на канонический `str` + `legacy_type == "tool"`), критические `except Exception: pass` переведены на `logger.debug`/`logger.warning`.
  * **T7–T10**: унифицированы реестры через `BaseAgentRegistry` (`agents/common.py`) и `SubAgentAdapter` (`agents/adapter.py`), `AkakiyCloud` (`ui/cloud.py`) сведён к фасаду над `AkakiyCore`, декомпозированы `tools/agents/image.py`, `tools/router.py` и `gui.py` с сохранением совместимых фасадов, удалён hardcoded-путь из `voice/stt.py`, добавлены поиск и пагинация в `ui/views/reminders.py`.
  * Добавлен тестовый набор `tests/test_audit_fixes.py`.

---

## 4. План развития v2.5 (Адаптация практик Jarvis + Hybrid LLM Gateway)

### Блок A. Быстрые локальные инструменты (без новых зависимостей)
* [x] **Этап 39: Мгновенная обработка изображений на Pillow (`Pillow Fast-Path`)**:
  * Реализован модуль `tools/image_pillow_ops.py`: поворот, отражение, обрезка (квадрат/круг), ч/б, сепия, размытие, резкость, яркость/контраст, подпись текста, коллаж (2–9 фото), очистка EXIF и конвертация форматов (`png/jpg/webp/bmp/pdf`).
  * Интегрирован в `tools/edit_planner.py`, `tools/image_tools.py`, `tools/router_image.py`, `tools/agents/image.py`, `tools/agent.py` и `tools/registry.py` (`create_collage`) без выгрузки Ollama из VRAM.
  * Тесты: `tests/test_image_pillow_ops.py` (вместе с `test_image_edit_routing.py` и `test_image_agent.py`: 55 тестов, 100% pass).
* [x] **Этап 40: Математический, инженерный и учебный модуль (`Study & Math Tools`)**:
  * Реализован `tools/study_tools.py` на базе `sympy`, `numpy`, `pillow`: безопасный калькулятор и решение уравнений (`calculate_math`), построение PNG-графиков функций (`plot_functions` через AST), конвертер величин (`convert_units`), генерация событий календаря `.ics` (`create_calendar_event`).
  * Инструменты зарегистрированы в `tools/registry.py`, добавлены fast-path маршруты в `tools/router.py` и навык `StudySkill` (`skills/study.py`, `skills/registry.py`).
  * Тесты: `tests/test_study_tools.py` (вместе с `test_skills_architecture.py` и `test_command_router.py`: 44 теста, 100% pass).
* [x] **Этап 41: Расширение `FileAgent` — ZIP-архивы, дубликаты и обратимая сортировка папок**:
  * В `tools/agents/file.py` реализованы `create_archive`, `extract_archive` (защита от Zip-Slip, ADS и лимит 1 ГБ / 2000 файлов), `find_duplicates` (SHA-256) и `sort_folder` + `undo_sorting` (атомарный журнал в `data/sort_history.json`).
  * Обновлены оценка рисков и проверки в `tools/permissions.py` и маршрутизация `match_file()` в `tools/router.py`.
  * Тесты: `tests/test_file_agent_archive_sort.py` (вместе с `test_file_agent.py` и `test_permissions_and_safety.py`: 49 тестов, 100% pass).

### Блок B. Управление Windows и системный контроль
* [x] **Этап 42: Запуск программ, управление окнами и буфер обмена (`PCControl`)**:
  * Реализован `tools/pc_control.py` (`pywin32`/`ctypes`): индексация программ, словарь русских синонимов, `open_program`/`close_program`, `list_windows`, `control_window` (`focus`, `minimize`, `maximize`, `left`, `right`), `show_desktop`, `copy_text`/`read_clipboard`, `type_text` (белый список безопасных окон).
  * Зарегистрированы инструменты в `tools/registry.py`, добавлен `SystemSkill` (`skills/system.py`), оценки рисков в `tools/permissions.py` и маршруты в `tools/router.py`.
  * Тесты: `tests/test_pc_control.py` (вместе с `test_skills_architecture.py`, `test_command_router.py`, `test_permissions_and_safety.py`: 71 тест, 100% pass).
* [x] **Этап 43: Системное управление Windows, мультимедиа и скриншоты + Vision-связка**:
  * Реализован `tools/system_tools.py`: `set_volume` (Core Audio / Win32), `control_media`, `set_windows_theme`, `open_windows_settings`, `get_system_status` (CPU/RAM/диск), `power_control` (`lock`/`shutdown`/`restart`/`cancel`), `take_screenshot` (с защитой приватных окон и синхронизацией в `ImageContextTracker` для анализа через `qwen3-vl:4b`).
  * В `tools/permissions.py` и `voice/pipeline.py` добавлен механизм `screen_only` (запрет голосового подтверждения критических действий без экранного обработчика).
  * Тесты: `tests/test_system_tools.py` (вместе с `test_voice_pipeline.py`, `test_pc_control.py`, `test_permissions_and_safety.py`: 62 теста, 100% pass).

### Блок C. Мозг, память, голос и гибридный LLM-шлюз
* [x] **Этап 44: Пользовательские макрокоманды, привычки и учёт расходов**:
  * Реализован `tools/macros.py` (`MacroAndHabitManager`): сохранение/поиск/удаление макрокоманд, разбор составных команд (`split_compound_commands`), дообучение на поправках («нет, я имел в виду...») и учёт привычек по времени суток (`data/macros.json`, `data/habits.json`).
  * В `tools/household.py`, `tools/registry.py`, `tools/permissions.py` и `tools/router.py` добавлен учёт расходов (`add_expense`, `show_expenses`) и маршрутизация макрокоманд; в `tools/agent.py` исправлена распаковка вложенных ответов инструментов.
  * Тесты: `tests/test_macros_and_habits.py` (вместе с `test_command_router.py`, `test_household_skill.py`, `test_persistent_memory.py`, `test_study_tools.py`, `test_pc_control.py`: 91 тест, 100% pass).
* [x] **Этап 45: Оффлайн ML-классификатор интентов (`IntentModel`) и слот-доуточнение**:
  * Реализован `tools/intent_classifier.py` (`IntentClassifier` на базе символьных n-грамм и `numpy`, кэш весов в `data/intent_model.npz`, онлайн-дообучение) и подключён вторым эшелоном маршрутизации в `tools/router.py`.
  * Реализован механизм слот-доуточнения (`_pending_slot`) в `tools/router.py` и `tools/agent.py` (дозапрос времени напоминания / категории расхода с поддержкой отмены и таймаута).
  * Тесты: `tests/test_intent_classifier.py`, `tests/test_pending_slots.py` (вместе с `test_command_router.py`, `test_router_robustness.py`, `test_agent_multi_agent_integration.py`: 50 тестов, 100% pass).
* [x] **Этап 46: Полировка голосового UX (мгновенные отбивки и диктофон)**:
  * Реализован `voice/cues.py` (`VoiceCuePlayer` с кэшированными неблокирующими WAV-сигналами `accepted`/`done`/`error` через `winsound`) и интегрирован в `voice/pipeline.py` (включая озвучку `macro` и вложенных ответов инструментов).
  * Реализован фоновый диктофон `voice/recorder.py` (`VoiceRecorder`, WAV 44.1 кГц моно), зарегистрированы инструменты `start_voice_recording` (`screen_only` HIGH) и `stop_voice_recording` в `tools/registry.py`, `tools/permissions.py` и `tools/router.py`.
  * Тесты: `tests/test_voice_cues.py` и `tests/test_voice_pipeline.py` (29 тестов, 100% pass).
* [x] **Этап 47: Гибридный шлюз облачных LLM (`Local-First + OpenAI-Compatible API Gateway`)**:
  * Реализован `tools/cloud_llm.py`: `OpenAICompatibleClient` (адаптация `tool_calls`, `tool_call_id`, Vision `image_url`, HTTPS-валидация URL и локализованные HTTP-ошибки `CloudLLMError`) и `HybridLLMClient` (`local_only`, `cloud_with_fallback`, `smart_hybrid`, `cloud_only`).
  * Реализован `tools/secrets.py` (`SecretsManager` на базе Windows DPAPI `win32crypt.CryptProtectData` -> `data/secrets.bin` для безопасного хранения API-ключей вне `settings.json`).
  * Добавлен фильтр приватности в `tools/agent.py` (`include_memory` по `cloud_share_memory`) и `tools/permissions.py` (`set_cloud_privacy` с повышением риска для `read_file`/`search_files`/`analyze_file`/`read_clipboard`/`take_screenshot`/`inspect_image`).
  * Обновлены `tools/settings.py`, `ui/views/settings.py`, индикатор модели `_update_llm_chip` в `gui.py` и условный старт `OllamaManager` в `gui.py`/`main.py`.
  * Тесты: `tests/test_cloud_llm_gateway.py` (вместе с `test_permissions_and_safety.py` и `test_memory_settings_views.py`: 36 тестов, 100% pass).

### Блок D. Веб-артефакты, UX Desktop Hub, Офис 2.0 и опции
* [x] **Этап 48: Генератор интерактивных HTML-приложений (`WebArtifactAgent`)**:
  * Реализован `tools/agents/web_artifact.py` (`WebArtifactAgent`): генерация локальных HTML-квизов (`quiz`), флэш-карточек (`flashcards`) и одностраничных мини-приложений (`Pomodoro`, `Калькулятор`, `Канбан-доска`) в `data/generated/web/` с обязательной `Content-Security-Policy` (`default-src 'none'`, `connect-src 'none'`) и санитайзером `sanitize_html_fragment()`.
  * Интегрирован в `tools/agents/__init__.py`, `tools/agents/registry.py`, `tools/permissions.py`, `tools/router.py` (`match_web_artifact`) и `tools/agent.py`.
  * Тесты: `tests/test_web_artifact_agent.py` (вместе с `test_command_router.py`, `test_permissions_and_safety.py`, `test_agent_multi_agent_integration.py`: 61 тест, 100% pass).
* [x] **Этап 49: Desktop Hub UX 2.5**:
  * Создан `ui/ux_extras.py` и интегрирован в `gui.py` и `ui/views/chat.py`: палитра быстрого поиска `Ctrl+K` (`CommandPaletteDialog`), меню `/` слэш-команд над Command Bar, вставка изображений из буфера (`Ctrl+V` -> `data/generated/clipboard/` + `ImageContextTracker`), кликабельные чипсы-подсказки (`set_suggestions`, `suggest_followups`) и компактный виджет Pomodoro-таймера (`PomodoroWidget`) в Topbar с корректной остановкой таймеров при закрытии.
  * Тесты: `tests/test_desktop_hub_ux_extras.py` (вместе с `test_audit_fixes.py` и `test_memory_settings_views.py`: 26 тестов, 100% pass).
* [x] **Этап 50: Офис 2.0 — Excel-таблицы, PDF-утилиты и правка `.docx` / `.pptx`**:
  * Создан `tools/agents/spreadsheet.py` (`SpreadsheetAgent` на чистой stdlib Python OpenXML: таблицы, автоширина, безопасные формулы с защитой от Formula Injection, встроенные XML-диаграммы и чтение `.xlsx`).
  * В `tools/agents/file.py` добавлены `merge_pdfs` и `extract_pdf_pages` (с поддержкой `pypdf` при наличии и pure-Python PDF parser/assembler fallback); в `tools/agents/document.py` и `tools/agents/presentation.py` добавлены чтение (`read_document` / `read_presentation`) и инкрементальная правка (`append_sections` / `append_slide` / `replace_text`) с обязательным сохранением `.bak`-копий в `backups/edits/`.
  * Тесты: `tests/test_spreadsheet_agent.py` и `tests/test_pdf_and_office_edit.py` (вместе с `test_document_agent.py`, `test_presentation_agent.py`, `test_file_agent_archive_sort.py`: 40 тестов, 100% pass).
* [x] **Этап 51: Опциональные модули (Сетевой Research и VideoAgent)**:
  * **51A (Сетевой `ResearchAgent`)**: добавлен флаг `allow_network_tools: bool = False` в `tools/settings.py` и тумблер в `ui/views/settings.py`, реализован `tools/network_research.py` с анти-SSRF валидацией (`validate_public_url`), поиском в Википедии, Open-Meteo, курсами ЦБ РФ, RSS/Atom-лентами, чтением веб-текста и Wikimedia Commons; интегрирован в `tools/agents/research.py`.
  * **51B (`VideoAgent`)**: создан `tools/agents/video.py` (`VideoAgent`: слайд-шоу с озвучкой на PyAV + WebP-фоллбек на Pillow, обрезка/склейка видео и запись экрана с `screen_only` HIGH-контролем в `tools/permissions.py`).
  * Тесты: `tests/test_network_research_and_video.py` (вместе с `test_research_agent.py`, `test_memory_settings_views.py`, `test_permissions_and_safety.py`: 49 тестов, 100% pass).




