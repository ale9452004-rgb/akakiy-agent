"""
Модуль специализированного Sub-Agent'а безопасной работы с файлами (FileAgent).

Обеспечивает:
- приём задач по поиску, чтению, созданию, копированию, перемещению и получению метаданных файлов через AgentContext;
- безопасную валидацию путей в пределах рабочей директории и защиту от path traversal;
- явный запрет на удаление файлов;
- возврат стандартизированного AgentResult с моделью Artifact для созданных и прочитанных файлов.
"""

from datetime import datetime
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple, Union
import zipfile

from config import PROJECT_PATH
from tools.agents.base import SubAgent
from tools.agents.context import AgentContext
from tools.agents.result import AgentResult, Artifact, ArtifactType
from tools.files import (
    find_file,
    list_files,
    read_file,
    resolve_safe_path,
    search_files,
    write_file,
)


class FileAgent(SubAgent):
    """
    Специализированный Sub-Agent для безопасных операций с файловой системой.
    """

    name: str = "file"
    description: str = "Специализированный sub-agent для безопасной работы с файлами (поиск, чтение, создание, копирование, перемещение, метаданные)."
    capabilities: List[str] = [
        "file",
        "files",
        "search",
        "read",
        "create",
        "write",
        "copy",
        "move",
        "metadata",
        "stat",
        "archive",
        "zip",
        "extract",
        "duplicates",
        "sort",
    ]

    MAX_ARCHIVE_FILES = 2000
    MAX_ARCHIVE_BYTES = 1024 ** 3
    MAX_DUPLICATE_FILES = 20_000
    COPY_BLOCK_BYTES = 1024 * 1024
    SORT_GROUPS: Dict[str, set] = {
        "картинки": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
        "видео": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
        "музыка": {".mp3", ".wav", ".flac", ".ogg", ".m4a"},
        "документы": {
            ".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".xls", ".xlsx", ".csv",
            ".ods", ".ppt", ".pptx", ".odp", ".ics",
        },
        "архивы": {".zip", ".rar", ".7z", ".tar", ".gz"},
        "код": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".xml"},
    }

    def __init__(
        self,
        project_path: Optional[Union[str, Path]] = None,
        enabled: bool = True,
        sort_history_path: Optional[Union[str, Path]] = None,
    ):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
            enabled=enabled
        )
        self.project_path = (
            Path(project_path).resolve()
            if project_path
            else PROJECT_PATH.resolve()
        )
        self.sort_history_path = (
            Path(sort_history_path).resolve()
            if sort_history_path
            else (self.project_path / "data" / "sort_history.json")
        )

    # =========================================================================
    # Разрешение путей
    # =========================================================================

    def resolve_path(self, filename: str) -> Tuple[Optional[Path], Optional[Dict[str, Any]]]:
        """
        Проверяет и возвращает безопасный путь внутри рабочей директории.
        """
        return resolve_safe_path(filename, base_path=self.project_path)

    @staticmethod
    def _is_protected_target(filename: str) -> bool:
        """Проверяет, относится ли путь к защищённым системным файлам или секретам."""
        from tools.permissions import get_permission_manager
        return get_permission_manager()._is_protected_file(filename)

    # =========================================================================
    # Разбор задачи и параметров
    # =========================================================================

    def parse_task(
        self,
        task: str,
        metadata: Optional[Dict[str, Any]] = None,
        context_files: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Определяет файловое действие и извлекает целевые аргументы.
        """
        meta = dict(metadata or {})
        task_str = task.strip()

        action = meta.get("action")
        target_file = (
            meta.get("filename")
            or meta.get("file")
            or meta.get("path")
            or meta.get("target_file")
        )
        source = meta.get("source") or meta.get("src")
        destination = meta.get("destination") or meta.get("dst")
        content = meta.get("content")
        query = meta.get("query")
        search_content = bool(meta.get("search_content", False))

        if action:
            act_norm = str(action).lower().strip()
            if act_norm in ("file", "files", "run", "do"):
                action = None
            else:
                action_map = {
                    "find": "search",
                    "search": "search",
                    "read": "read",
                    "cat": "read",
                    "view": "read",
                    "create": "create",
                    "write": "create",
                    "copy": "copy",
                    "cp": "copy",
                    "move": "move",
                    "mv": "move",
                    "rename": "move",
                    "metadata": "metadata",
                    "stat": "metadata",
                    "info": "metadata",
                    "delete": "delete",
                    "remove": "delete",
                    "unlink": "delete",
                    "archive": "archive",
                    "zip": "archive",
                    "extract": "extract",
                    "unzip": "extract",
                    "duplicates": "duplicates",
                    "dedup": "duplicates",
                    "sort": "sort",
                    "undo_sort": "undo_sort",
                    "undo_sorting": "undo_sort",
                }
                action = action_map.get(act_norm, act_norm)

        sources = meta.get("sources")
        if isinstance(sources, str):
            sources = [s.strip() for s in sources.split(",") if s.strip()]

        # Если действие не задано явно в метаданных, парсим из текста задачи
        if not action:
            # 1. Запрещённые операции удаления
            if re.search(r"^(?:удали|удалить|сотри|стереть|delete|remove|unlink)\b", task_str, re.IGNORECASE):
                action = "delete"

            # 1.1 Отмена сортировки
            elif re.search(r"^(?:отмени|отменить|верни)\s+(?:последнюю\s+)?сортировк\w*", task_str, re.IGNORECASE):
                action = "undo_sort"

            # 1.2 Сортировка папки
            elif re.search(r"^(?:отсортируй|отсортировать|разложи|упорядочи)\b", task_str, re.IGNORECASE):
                action = "sort"
                st_m = re.match(
                    r"^(?:отсортируй|отсортировать|разложи|упорядочи)\s+(?:файлы\s+в\s+папке\s+|файлы\s+в\s+|папку\s+|директорию\s+)?(.+?)(?:\s+по\s+типам)?$",
                    task_str,
                    re.IGNORECASE,
                )
                if st_m:
                    target_file = target_file or st_m.group(1).strip().strip("\"'")

            # 1.25 Склейка PDF
            elif re.search(r"^(?:объедини|склей|слей|merge)\s+pdf\b", task_str, re.IGNORECASE):
                action = "merge_pdfs"
                mp_m = re.match(
                    r"^(?:объедини|склей|слей|merge)\s+pdf\s+(?:файлы\s+)?(.+?)\s+(?:в|to|как)\s+(.+)$",
                    task_str,
                    re.IGNORECASE,
                )
                if mp_m:
                    sources = sources or [s.strip().strip("\"'") for s in re.split(r"[,;]+", mp_m.group(1)) if s.strip()]
                    destination = destination or mp_m.group(2).strip().strip("\"'")

            # 1.26 Извлечение страниц PDF
            elif re.search(r"^(?:извлеки|вырежи|разбей|extract)\s+(?:страниц\w*\s+)?(?:из\s+)?pdf\b", task_str, re.IGNORECASE):
                action = "extract_pdf_pages"
                ep_m = re.match(
                    r"^(?:извлеки|вырежи|разбей|extract)\s+(?:страниц\w*\s+)?(?:([0-9,\-\s]+)\s+)?(?:из\s+)?(?:pdf\s+)?([^\s\"']+\.pdf)(?:\s+(?:в|to)\s+([^\s\"']+\.pdf))?$",
                    task_str,
                    re.IGNORECASE,
                )
                if ep_m:
                    if ep_m.group(1) and not meta.get("pages"):
                        meta["pages"] = ep_m.group(1).strip()
                    source = source or ep_m.group(2).strip().strip("\"'")
                    if ep_m.group(3):
                        destination = destination or ep_m.group(3).strip().strip("\"'")

            # 1.3 Поиск дубликатов
            elif re.search(r"\b(?:дубликат\w*|одинаков\w*\s+файл\w*)\b", task_str, re.IGNORECASE):
                action = "duplicates"
                dup_m = re.search(
                    r"(?:в\s+папке|в\s+директории|в)\s+([^\s\"']+|\"[^\"]+\"|'[^']+')\s*$",
                    task_str,
                    re.IGNORECASE,
                )
                if dup_m:
                    target_file = target_file or dup_m.group(1).strip().strip("\"'")
                elif not target_file:
                    target_file = "."

            # 1.4 Распаковка архива
            elif re.search(r"^(?:распакуй|распаковать|извлеки|unzip|extract)\b", task_str, re.IGNORECASE):
                action = "extract"
                ex_m = re.match(
                    r"^(?:распакуй|распаковать|извлеки|unzip|extract)\s+(?:архив\s+)?(.+?)(?:\s+(?:в|to)\s+(.+))?$",
                    task_str,
                    re.IGNORECASE,
                )
                if ex_m:
                    source = source or ex_m.group(1).strip().strip("\"'")
                    if ex_m.group(2):
                        destination = destination or ex_m.group(2).strip().strip("\"'")

            # 1.5 Упаковка в ZIP-архив
            elif re.search(r"^(?:упакуй|заархивируй|архивируй|сделай\s+архив|создай\s+(?:zip|архив)|zip)\b", task_str, re.IGNORECASE):
                action = "archive"
                arc_m = re.match(
                    r"^(?:упакуй|заархивируй|архивируй|сделай\s+архив|создай\s+(?:zip|архив)|zip)\s+(.+?)\s+(?:в|to|как)\s+(?:архив\s+|файл\s+)?(.+)$",
                    task_str,
                    re.IGNORECASE,
                )
                if arc_m:
                    raw_srcs = [s.strip().strip("\"'") for s in re.split(r"[,;]+", arc_m.group(1)) if s.strip()]
                    sources = sources or raw_srcs
                    destination = destination or arc_m.group(2).strip().strip("\"'")

            # 2. Копирование: скопируй [файл] <src> в [файл] <dst>
            elif re.search(r"^(?:скопируй|скопировать|копируй|копировать|copy|cp)\b", task_str, re.IGNORECASE):
                action = "copy"
                cp_m = re.match(
                    r"^(?:скопируй|скопировать|копируй|копировать|copy|cp)\s+(?:файл\s+)?(.+?)\s+(?:в|to|в\s+файл)\s+(.+)$",
                    task_str,
                    re.IGNORECASE
                )
                if cp_m:
                    source = source or cp_m.group(1).strip().strip("\"'")
                    destination = destination or cp_m.group(2).strip().strip("\"'")

            # 3. Перемещение / переименование: перемести [файл] <src> в <dst>
            elif re.search(r"^(?:перемести|переместить|переименуй|переименовать|move|mv|rename)\b", task_str, re.IGNORECASE):
                action = "move"
                mv_m = re.match(
                    r"^(?:перемести|переместить|переименуй|переименовать|move|mv|rename)\s+(?:файл\s+)?(.+?)\s+(?:в|to|на|в\s+файл)\s+(.+)$",
                    task_str,
                    re.IGNORECASE
                )
                if mv_m:
                    source = source or mv_m.group(1).strip().strip("\"'")
                    destination = destination or mv_m.group(2).strip().strip("\"'")

            # 4. Метаданные / stat / info: метаданные [файла] <path>
            elif re.search(r"^(?:метаданные|информация|инфо|статистика|stat|metadata|info)\b", task_str, re.IGNORECASE):
                action = "metadata"
                st_m = re.match(
                    r"^(?:метаданные|информация|инфо|статистика|stat|metadata|info)\s+(?:о\s+файле\s+|файла\s+|файл\s+)?(.+)$",
                    task_str,
                    re.IGNORECASE
                )
                if st_m:
                    target_file = target_file or st_m.group(1).strip().strip("\"'")

            # 5. Создание / запись: создай [файл] <path> [: <content> / с содержимым <content>]
            elif re.search(r"^(?:создай|создать|запиши|записать|create|write)\b", task_str, re.IGNORECASE):
                action = "create"
                # Сначала проверяем явный разделитель 'с содержимым' / 'содержимое'
                cr_m_content = re.match(
                    r"^(?:создай|создать|запиши|записать|create|write)\s+(?:файл\s+)?(.+?)\s+(?:с\s+содержимым|содержимое)\s+(.+)$",
                    task_str,
                    re.IGNORECASE | re.DOTALL
                )
                if cr_m_content:
                    target_file = target_file or cr_m_content.group(1).strip().strip("\"'")
                    content = content if content is not None else cr_m_content.group(2).strip()
                else:
                    # Разделитель ':' с поддержкой Windows диска C:\...
                    cr_m_colon = re.match(
                        r"^(?:создай|создать|запиши|записать|create|write)\s+(?:файл\s+)?((?:[a-zA-Z]:[\\/][^:]+|[^:]+))\s*:\s*(.+)$",
                        task_str,
                        re.IGNORECASE | re.DOTALL
                    )
                    if cr_m_colon:
                        target_file = target_file or cr_m_colon.group(1).strip().strip("\"'")
                        content = content if content is not None else cr_m_colon.group(2).strip()
                    else:
                        cr_single = re.match(
                            r"^(?:создай|создать|create)\s+файл\s+(.+)$",
                            task_str,
                            re.IGNORECASE
                        )
                        if cr_single:
                            target_file = target_file or cr_single.group(1).strip().strip("\"'")

            # 6. Чтение: прочитай [файл] <path>
            elif re.search(r"^(?:прочитай|прочитать|чтение|read|покажи\s+содержимое|содержимое)\b", task_str, re.IGNORECASE):
                action = "read"
                rd_m = re.match(
                    r"^(?:прочитай|прочитать|чтение|read|покажи\s+содержимое|содержимое)\s+(?:файла\s+|файл\s+)?(.+)$",
                    task_str,
                    re.IGNORECASE
                )
                if rd_m:
                    target_file = target_file or rd_m.group(1).strip().strip("\"'")

            # 7. Поиск: найди [файл] <query> / поиск <query>
            elif re.search(r"^(?:найди|найти|поиск|search|find)\b", task_str, re.IGNORECASE):
                action = "search"
                if re.search(r"\b(?:текст|в\s+файлах|строку|код)\b", task_str, re.IGNORECASE):
                    search_content = True
                sr_m = re.match(
                    r"^(?:найди|найти|поиск|search|find)\s+(?:мне\s+)?(?:в\s+проекте\s+)?(?:файл\s+|файлы\s+|текст\s+)?(.+)$",
                    task_str,
                    re.IGNORECASE
                )
                if sr_m:
                    query = query or sr_m.group(1).strip()

            # 8. Fallback
            else:
                if context_files:
                    target_file = target_file or context_files[0]
                    action = "read"
                else:
                    action = "search"
                    query = query or task_str

        # Подстановка целевого файла из контекста при необходимости
        if not target_file and context_files:
            target_file = context_files[0]

        return {
            "action": action,
            "file": target_file,
            "source": source,
            "sources": sources,
            "destination": destination,
            "content": content if content is not None else "",
            "query": query or task_str,
            "search_content": search_content
        }

    # =========================================================================
    # Операции с файлами
    # =========================================================================

    def search(
        self,
        query: str,
        search_content: bool = False,
        max_results: int = 50
    ) -> AgentResult:
        """
        Выполняет поиск файлов по имени или поиск текста в файлах.
        """
        q = query.strip()
        if not q:
            return AgentResult.fail(
                error="Поисковый запрос пуст.",
                message="Поисковый запрос не может быть пустым."
            )

        matches: List[Dict[str, Any]] = []
        artifacts: List[Artifact] = []

        if search_content:
            # Поиск текста внутри файлов проекта
            res = search_files(q)
            if not res.get("success"):
                return AgentResult.fail(
                    error=res.get("error", "Ошибка поиска текста."),
                    message=f"Ошибка поиска: {res.get('error')}"
                )
            all_matches = res.get("matches", [])[:max_results]
            for m in all_matches:
                matches.append(m)
            msg = f"Поиск текста '{q}': найдено {len(matches)} совпадений."
        else:
            # Поиск файлов по имени / маске
            normalized_q = q.replace("\\", "/").strip("/").lower()
            count = 0
            for p in self.project_path.rglob("*"):
                if not p.is_file():
                    continue
                if any(ignored in p.parts for ignored in (".venv", "__pycache__", ".git")):
                    continue
                try:
                    rel = str(p.relative_to(self.project_path)).replace("\\", "/")
                except Exception:
                    continue

                if normalized_q in rel.lower() or normalized_q == p.name.lower():
                    matches.append({
                        "file": rel,
                        "name": p.name,
                        "size_bytes": p.stat().st_size
                    })
                    count += 1
                    if len(artifacts) < 5:
                        artifacts.append(
                            Artifact.from_file(
                                path=str(p),
                                name=p.name,
                                type=ArtifactType.guess_type(p)
                            )
                        )
                    if count >= max_results:
                        break

            msg = f"Поиск файлов по запросу '{q}': найдено {len(matches)} файлов."

        return AgentResult.ok(
            message=msg,
            artifacts=artifacts,
            data={
                "query": q,
                "search_content": search_content,
                "matches": matches,
                "count": len(matches)
            }
        )

    def read(self, filename: str) -> AgentResult:
        """
        Безопасно читает содержимое файла и возвращает Artifact.
        """
        if not filename or not str(filename).strip():
            return AgentResult.fail(
                error="Имя файла не может быть пустым.",
                message="Имя файла не задано."
            )

        if self._is_protected_target(filename):
            return AgentResult.fail(
                error=f"Доступ запрещён: операция с защищённым файлом '{filename}' заблокирована политикой безопасности.",
                message=f"Доступ к защищённому файлу запрещён: {filename}"
            )

        fpath, err = self.resolve_path(filename)
        if err:
            return AgentResult.fail(
                error=err.get("error", f"Ошибка пути: {filename}"),
                message=f"Не удалось прочитать файл: {err.get('error')}"
            )

        if not fpath.exists():
            return AgentResult.fail(
                error=f"Файл не найден: {filename}",
                message=f"Файл не найден: {filename}"
            )

        if not fpath.is_file():
            return AgentResult.fail(
                error=f"Указанный путь не является файлом: {filename}",
                message=f"Указанный путь не является файлом: {filename}"
            )

        try:
            content = fpath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                content = fpath.read_text(encoding="utf-8-sig")
            except Exception:
                return AgentResult.fail(
                    error=f"Файл '{filename}' содержит бинарные данные и не может быть прочитан как текст UTF-8.",
                    message=f"Файл '{filename}' содержит бинарные данные."
                )
        except Exception as ex:
            return AgentResult.fail(
                error=f"Ошибка чтения файла '{filename}': {ex}",
                message=f"Ошибка чтения файла: {ex}"
            )

        art = Artifact.from_file(
            path=str(fpath),
            name=fpath.name,
            type=ArtifactType.guess_type(fpath),
            content=content
        )

        lines = content.splitlines()
        msg = f"Файл '{filename}' успешно прочитан ({len(content)} симв., {len(lines)} строк)."

        return AgentResult.ok(
            message=msg,
            artifacts=[art],
            data={
                "filename": filename,
                "path": str(fpath),
                "content": content,
                "size_bytes": len(content.encode("utf-8")),
                "lines_count": len(lines)
            }
        )

    def create(self, filename: str, content: str = "") -> AgentResult:
        """
        Безопасно создаёт или перезаписывает файл в рабочей директории.
        """
        if not filename or not str(filename).strip():
            return AgentResult.fail(
                error="Имя файла не может быть пустым.",
                message="Имя файла не задано."
            )

        if self._is_protected_target(filename):
            return AgentResult.fail(
                error=f"Доступ запрещён: операция с защищённым файлом '{filename}' заблокирована политикой безопасности.",
                message=f"Доступ к защищённому файлу запрещён: {filename}"
            )

        fpath, err = self.resolve_path(filename)
        if err:
            return AgentResult.fail(
                error=err.get("error", f"Ошибка пути: {filename}"),
                message=f"Не удалось создать файл: {err.get('error')}"
            )

        try:
            fpath.parent.mkdir(parents=True, exist_ok=True)
            fpath.write_text(content, encoding="utf-8")
        except Exception as ex:
            return AgentResult.fail(
                error=f"Ошибка записи файла '{filename}': {ex}",
                message=f"Ошибка записи файла: {ex}"
            )

        art = Artifact.from_file(
            path=str(fpath),
            name=fpath.name,
            type=ArtifactType.guess_type(fpath),
            content=content
        )

        rel_path = (
            str(fpath.relative_to(self.project_path))
            if fpath.is_relative_to(self.project_path)
            else str(fpath)
        )

        return AgentResult.ok(
            message=f"Файл '{filename}' успешно создан.",
            created_files=[str(fpath)],
            artifacts=[art],
            data={
                "filename": filename,
                "path": str(fpath),
                "relative_path": rel_path,
                "size_bytes": len(content.encode("utf-8"))
            }
        )

    def copy(self, source: str, destination: str) -> AgentResult:
        """
        Безопасно копирует файл в пределах рабочей директории.
        """
        if not source or not str(source).strip():
            return AgentResult.fail(
                error="Путь к исходному файлу не задан.",
                message="Путь к исходному файлу пуст."
            )
        if not destination or not str(destination).strip():
            return AgentResult.fail(
                error="Путь назначения не задан.",
                message="Путь назначения пуст."
            )

        if self._is_protected_target(source) or self._is_protected_target(destination):
            return AgentResult.fail(
                error="Доступ запрещён: копирование с участием защищённого файла заблокировано политикой безопасности.",
                message="Операция с защищённым файлом запрещена."
            )

        src_path, src_err = self.resolve_path(source)
        if src_err:
            return AgentResult.fail(
                error=src_err.get("error", f"Ошибка пути источника: {source}"),
                message=f"Не удалось скопировать файл: {src_err.get('error')}"
            )

        dst_path, dst_err = self.resolve_path(destination)
        if dst_err:
            return AgentResult.fail(
                error=dst_err.get("error", f"Ошибка пути назначения: {destination}"),
                message=f"Не удалось скопировать файл: {dst_err.get('error')}"
            )

        if not src_path.exists():
            return AgentResult.fail(
                error=f"Исходный файл не найден: {source}",
                message=f"Исходный файл не найден: {source}"
            )

        if not src_path.is_file():
            return AgentResult.fail(
                error=f"Исходный путь не является файлом: {source}",
                message=f"Исходный путь не является файлом: {source}"
            )

        try:
            if dst_path.exists() and dst_path.is_dir():
                target_file = dst_path / src_path.name
            else:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                target_file = dst_path

            shutil.copy2(str(src_path), str(target_file))
        except Exception as ex:
            return AgentResult.fail(
                error=f"Ошибка копирования '{source}' -> '{destination}': {ex}",
                message=f"Ошибка копирования: {ex}"
            )

        art = Artifact.from_file(
            path=str(target_file),
            name=target_file.name,
            type=ArtifactType.guess_type(target_file)
        )

        return AgentResult.ok(
            message=f"Файл '{source}' успешно скопирован в '{destination}'.",
            created_files=[str(target_file)],
            artifacts=[art],
            data={
                "source": str(src_path),
                "destination": str(target_file),
                "size_bytes": target_file.stat().st_size
            }
        )

    def move(self, source: str, destination: str) -> AgentResult:
        """
        Безопасно перемещает или переименовывает файл в пределах рабочей директории.
        """
        if not source or not str(source).strip():
            return AgentResult.fail(
                error="Путь к исходному файлу не задан.",
                message="Путь к исходному файлу пуст."
            )
        if not destination or not str(destination).strip():
            return AgentResult.fail(
                error="Путь назначения не задан.",
                message="Путь назначения пуст."
            )

        if self._is_protected_target(source) or self._is_protected_target(destination):
            return AgentResult.fail(
                error="Доступ запрещён: копирование с участием защищённого файла заблокировано политикой безопасности.",
                message="Операция с защищённым файлом запрещена."
            )

        src_path, src_err = self.resolve_path(source)
        if src_err:
            return AgentResult.fail(
                error=src_err.get("error", f"Ошибка пути источника: {source}"),
                message=f"Не удалось переместить файл: {src_err.get('error')}"
            )

        dst_path, dst_err = self.resolve_path(destination)
        if dst_err:
            return AgentResult.fail(
                error=dst_err.get("error", f"Ошибка пути назначения: {destination}"),
                message=f"Не удалось переместить файл: {dst_err.get('error')}"
            )

        if not src_path.exists():
            return AgentResult.fail(
                error=f"Исходный файл не найден: {source}",
                message=f"Исходный файл не найден: {source}"
            )

        try:
            if dst_path.exists() and dst_path.is_dir():
                target_file = dst_path / src_path.name
            else:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                target_file = dst_path

            shutil.move(str(src_path), str(target_file))
        except Exception as ex:
            return AgentResult.fail(
                error=f"Ошибка перемещения '{source}' -> '{destination}': {ex}",
                message=f"Ошибка перемещения: {ex}"
            )

        art = Artifact.from_file(
            path=str(target_file),
            name=target_file.name,
            type=ArtifactType.guess_type(target_file)
        )

        return AgentResult.ok(
            message=f"Файл '{source}' успешно перемещён в '{destination}'.",
            created_files=[str(target_file)],
            artifacts=[art],
            data={
                "source": str(src_path),
                "destination": str(target_file),
                "size_bytes": target_file.stat().st_size
            }
        )

    def get_metadata(self, filename: str) -> AgentResult:
        """
        Возвращает структурированные метаданные файла и Artifact.
        """
        if not filename or not str(filename).strip():
            return AgentResult.fail(
                error="Имя файла не может быть пустым.",
                message="Имя файла не задано."
            )

        if self._is_protected_target(filename):
            return AgentResult.fail(
                error=f"Доступ запрещён: операция с защищённым файлом '{filename}' заблокирована политикой безопасности.",
                message=f"Доступ к защищённому файлу запрещён: {filename}"
            )

        fpath, err = self.resolve_path(filename)
        if err:
            return AgentResult.fail(
                error=err.get("error", f"Ошибка пути: {filename}"),
                message=f"Не удалось получить метаданные: {err.get('error')}"
            )

        if not fpath.exists():
            return AgentResult.fail(
                error=f"Файл не найден: {filename}",
                message=f"Файл не найден: {filename}"
            )

        try:
            st = fpath.stat()
            mime_type, _ = mimetypes.guess_type(str(fpath))
            is_file = fpath.is_file()
            is_dir = fpath.is_dir()
            rel_path = (
                str(fpath.relative_to(self.project_path))
                if fpath.is_relative_to(self.project_path)
                else str(fpath)
            )

            meta: Dict[str, Any] = {
                "name": fpath.name,
                "filename": filename,
                "path": str(fpath),
                "relative_path": rel_path,
                "exists": True,
                "is_file": is_file,
                "is_dir": is_dir,
                "size_bytes": st.st_size,
                "extension": fpath.suffix.lower(),
                "mime_type": mime_type or "application/octet-stream",
                "created_at": datetime.fromtimestamp(st.st_ctime).isoformat(),
                "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(),
            }

            artifacts: List[Artifact] = []
            if is_file:
                clean_meta = {k: v for k, v in meta.items() if k not in ("path", "name", "type")}
                art = Artifact.from_file(
                    path=str(fpath),
                    name=fpath.name,
                    type=ArtifactType.guess_type(fpath),
                    **clean_meta
                )
                artifacts.append(art)

            return AgentResult.ok(
                message=f"Метаданные файла '{filename}' получены ({meta['size_bytes']} байт).",
                artifacts=artifacts,
                data=meta
            )
        except Exception as ex:
            return AgentResult.fail(
                error=f"Ошибка получения метаданных '{filename}': {ex}",
                message=f"Ошибка получения метаданных: {ex}"
            )

    # =========================================================================
    # Главный метод исполнения SubAgent API
    # =========================================================================

    def run(self, context: AgentContext) -> AgentResult:
        """
        Исполняет файловую задачу в соответствии с контрактом AgentContext.
        """
        if not self.enabled:
            return AgentResult.fail(
                error=f"Субагент '{self.name}' отключён.",
                message="FileAgent отключён в конфигурации."
            )

        task_str = (context.instruction or context.task or "").strip()
        metadata = dict(context.metadata or {})
        if "metadata" in metadata and isinstance(metadata["metadata"], dict):
            metadata = {**metadata["metadata"], **metadata}
        context_files = list(context.files or [])

        # Парсим задачу и аргументы
        parsed = self.parse_task(
            task=task_str,
            metadata=metadata,
            context_files=context_files
        )
        action = parsed.get("action")

        # 1. Запрет на удаление файлов
        if action == "delete":
            return AgentResult.fail(
                error="Удаление файлов запрещено политикой безопасности FileAgent.",
                message="Удаление файлов запрещено."
            )

        # 2. Поиск файлов или текста
        if action == "search":
            query = parsed.get("query") or task_str
            search_content = parsed.get("search_content", False)
            return self.search(query=query, search_content=search_content)

        # 3. Чтение файла
        if action == "read":
            target_file = parsed.get("file")
            if not target_file:
                return AgentResult.fail(
                    error="Не указан файл для чтения.",
                    message="Целевой файл для чтения не определён."
                )
            return self.read(filename=target_file)

        # 4. Создание файла
        if action == "create":
            target_file = parsed.get("file")
            content = parsed.get("content", "")
            if not target_file:
                return AgentResult.fail(
                    error="Не указано имя создаваемого файла.",
                    message="Целевой файл для создания не определён."
                )
            return self.create(filename=target_file, content=content)

        # 5. Копирование файла
        if action == "copy":
            source = parsed.get("source")
            destination = parsed.get("destination")
            if not source or not destination:
                return AgentResult.fail(
                    error="Для копирования необходимо указать source и destination.",
                    message="Недостаточно параметров для копирования файла."
                )
            return self.copy(source=source, destination=destination)

        # 6. Перемещение / переименование файла
        if action == "move":
            source = parsed.get("source")
            destination = parsed.get("destination")
            if not source or not destination:
                return AgentResult.fail(
                    error="Для перемещения необходимо указать source и destination.",
                    message="Недостаточно параметров для перемещения файла."
                )
            return self.move(source=source, destination=destination)

        # 7. Получение метаданных
        if action == "metadata":
            target_file = parsed.get("file")
            if not target_file:
                return AgentResult.fail(
                    error="Не указан файл для получения метаданных.",
                    message="Целевой файл для метаданных не определён."
                )
            return self.get_metadata(filename=target_file)

        # 8. Упаковка в ZIP-архив
        if action == "archive":
            sources_list = parsed.get("sources") or ([parsed["source"]] if parsed.get("source") else [])
            archive_dst = parsed.get("destination") or parsed.get("file")
            if not sources_list or not archive_dst:
                return AgentResult.fail(
                    error="Для создания архива укажите источники (sources) и путь архива (destination).",
                    message="Недостаточно параметров для создания архива."
                )
            return self.create_archive(sources=sources_list, archive_path=archive_dst)

        # 9. Распаковка ZIP-архива
        if action == "extract":
            archive_src = parsed.get("source") or parsed.get("file")
            if not archive_src:
                return AgentResult.fail(
                    error="Не указан путь к архиву для распаковки.",
                    message="Путь к архиву не указан."
                )
            return self.extract_archive(archive_path=archive_src, destination_dir=parsed.get("destination"))

        # 10. Поиск дубликатов
        if action == "duplicates":
            folder = parsed.get("file") or parsed.get("source") or "."
            return self.find_duplicates(folder=folder)

        # 11. Сортировка папки
        if action == "sort":
            folder = parsed.get("file") or parsed.get("source")
            if not folder:
                return AgentResult.fail(
                    error="Не указана папка для сортировки.",
                    message="Папка для сортировки не определена."
                )
            return self.sort_folder(folder=folder)

        # 12. Отмена последней сортировки
        if action == "undo_sort":
            return self.undo_sorting()

        # 13. Объединение PDF
        if action == "merge_pdfs":
            sources_list = parsed.get("sources") or meta.get("sources") or []
            dst_pdf = parsed.get("destination") or parsed.get("file") or meta.get("destination")
            if not sources_list or not dst_pdf:
                return AgentResult.fail(error="Укажите список PDF-файлов (sources) и итоговый путь (destination).")
            return self.merge_pdfs(sources=sources_list, output_path=dst_pdf)

        # 14. Извлечение страниц из PDF
        if action == "extract_pdf_pages":
            src_pdf = parsed.get("source") or parsed.get("file") or meta.get("source")
            pages_spec = meta.get("pages") or parsed.get("pages") or "1"
            dst_pdf = parsed.get("destination") or meta.get("destination")
            if not src_pdf:
                return AgentResult.fail(error="Укажите исходный PDF-файл.")
            return self.extract_pdf_pages(source=src_pdf, pages=pages_spec, output_path=dst_pdf)

        return AgentResult.fail(
            error=f"Неизвестное действие FileAgent: '{action}'.",
            message=f"Неизвестное действие '{action}'."
        )

    # =========================================================================
    # Архивы, поиск дубликатов и обратимая сортировка папок (Этап 41)
    # =========================================================================

    @staticmethod
    def _free_target_path(path: Path) -> Path:
        candidate = path
        idx = 2
        while candidate.exists():
            candidate = path.with_name(f"{path.stem}_{idx}{path.suffix}")
            idx += 1
        return candidate

    def create_archive(self, sources: List[str], archive_path: str) -> AgentResult:
        """Собирает указанные файлы и директории в безопасный ZIP-архив."""
        if not sources:
            return AgentResult.fail(error="Список источников для архивации пуст.")

        dst_name = str(archive_path or "").strip()
        if not dst_name:
            return AgentResult.fail(error="Не указан путь назначения архива.")
        if not dst_name.lower().endswith(".zip"):
            dst_name += ".zip"
        if self._is_protected_target(dst_name):
            return AgentResult.fail(error=f"Запрещено сохранять архив в защищённый путь: '{dst_name}'.")

        dst_path, dst_err = self.resolve_path(dst_name)
        if dst_err or dst_path is None:
            return AgentResult.fail(error=(dst_err or {}).get("error", f"Недопустимый путь архива '{dst_name}'."))

        items_to_pack: List[Tuple[Path, str]] = []
        total_bytes = 0
        for raw_src in sources:
            src_str = str(raw_src or "").strip()
            if not src_str:
                continue
            if self._is_protected_target(src_str):
                return AgentResult.fail(error=f"Запрещено архивировать защищённый путь: '{src_str}'.")
            src_path, src_err = self.resolve_path(src_str)
            if src_err or src_path is None:
                return AgentResult.fail(error=(src_err or {}).get("error", f"Недопустимый источник '{src_str}'."))
            if not src_path.exists():
                return AgentResult.fail(error=f"Источник для архивации не найден: '{src_str}'.")

            if src_path.is_file():
                if not src_path.is_symlink():
                    sz = src_path.stat().st_size
                    total_bytes += sz
                    items_to_pack.append((src_path, src_path.name))
            else:
                src_root = src_path.resolve()
                for child in sorted(src_path.rglob("*")):
                    if child.is_file() and not child.is_symlink():
                        c_res = child.resolve()
                        if not c_res.is_relative_to(src_root):
                            continue
                        if self._is_protected_target(str(child)):
                            continue
                        total_bytes += child.stat().st_size
                        items_to_pack.append((child, str(child.relative_to(src_path.parent))))
                        if len(items_to_pack) > self.MAX_ARCHIVE_FILES:
                            return AgentResult.fail(error="Превышен лимит числа файлов в одном архиве (2000).")

        if not items_to_pack:
            return AgentResult.fail(error="Не найдено файлов для упаковки в архив.")
        if total_bytes > self.MAX_ARCHIVE_BYTES:
            return AgentResult.fail(error="Суммарный размер файлов превышает лимит 1 ГБ.")

        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = dst_path.with_suffix(".zip.tmp")
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for file_p, arc_name in items_to_pack:
                    zf.write(file_p, arcname=arc_name)
            os.replace(tmp_path, dst_path)

            rel = str(dst_path.relative_to(self.project_path))
            art = Artifact.from_file(
                path=str(dst_path),
                name=dst_path.name,
                type=ArtifactType.FILE,
                files_count=len(items_to_pack),
                total_bytes=total_bytes,
            )
            return AgentResult.ok(
                message=f"Архив '{rel}' создан ({len(items_to_pack)} файлов).",
                created_files=[str(dst_path)],
                artifacts=[art],
                data={"archive": rel, "files_count": len(items_to_pack), "total_bytes": total_bytes},
            )
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка создания ZIP-архива: {exc}")

    def extract_archive(self, archive_path: str, destination_dir: Optional[str] = None) -> AgentResult:
        """Безопасно распаковывает ZIP-архив с защитой от Zip-Slip, ADS и zip-бомб."""
        src_str = str(archive_path or "").strip()
        if not src_str:
            return AgentResult.fail(error="Не указан путь к ZIP-архиву.")
        src_path, src_err = self.resolve_path(src_str)
        if src_err or src_path is None:
            return AgentResult.fail(error=(src_err or {}).get("error", f"Недопустимый путь архива '{src_str}'."))
        if not src_path.is_file():
            return AgentResult.fail(error=f"Архив не найден: '{src_str}'.")

        dest_str = str(destination_dir or "").strip() or str(src_path.with_suffix(""))
        if self._is_protected_target(dest_str):
            return AgentResult.fail(error=f"Запрещено распаковывать в защищённый путь: '{dest_str}'.")
        dest_path, dest_err = self.resolve_path(dest_str)
        if dest_err or dest_path is None:
            return AgentResult.fail(error=(dest_err or {}).get("error", f"Недопустимая директория назначения '{dest_str}'."))

        if dest_path.exists():
            dest_path = self._free_target_path(dest_path)

        extracted_files: List[str] = []
        remaining = self.MAX_ARCHIVE_BYTES
        try:
            with zipfile.ZipFile(src_path, "r") as zf:
                members = [m for m in zf.infolist() if not m.is_dir()]
                if len(members) > self.MAX_ARCHIVE_FILES:
                    return AgentResult.fail(error="В архиве слишком много файлов (> 2000).")

                dest_path.mkdir(parents=True, exist_ok=True)
                dest_root = dest_path.resolve()

                for member in members:
                    raw_name = member.filename
                    # Защита от Zip-Slip, абсолютных путей, Windows ADS (:) и симлинков
                    if (
                        not raw_name
                        or raw_name.startswith(("/", "\\"))
                        or ":" in raw_name
                        or ".." in Path(raw_name).parts
                        or ((member.external_attr >> 16) & 0o170000) == 0o120000
                    ):
                        raise ValueError(f"Обнаружен опасный путь в архиве: {raw_name}")

                    target_p = (dest_root / raw_name).resolve()
                    if not target_p.is_relative_to(dest_root) or target_p == dest_root:
                        raise ValueError(f"Выход за пределы целевой директории: {raw_name}")

                    target_p.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member, "r") as src_stream, open(target_p, "wb") as dst_stream:
                        while True:
                            chunk = src_stream.read(self.COPY_BLOCK_BYTES)
                            if not chunk:
                                break
                            remaining -= len(chunk)
                            if remaining < 0:
                                raise ValueError("Распакованный объём превышает безопасный лимит 1 ГБ.")
                            dst_stream.write(chunk)
                    extracted_files.append(str(target_p))

            rel_dest = str(dest_path.relative_to(self.project_path))
            return AgentResult.ok(
                message=f"Архив '{src_path.name}' распакован в '{rel_dest}' ({len(extracted_files)} файлов).",
                created_files=extracted_files,
                data={"destination": rel_dest, "files_count": len(extracted_files)},
            )
        except Exception as exc:
            shutil.rmtree(dest_path, ignore_errors=True)
            return AgentResult.fail(error=f"Ошибка распаковки архива '{src_path.name}': {exc}")

    def find_duplicates(self, folder: str = ".") -> AgentResult:
        """Ищет файлы с одинаковым содержимым (по размеру и SHA-256), не изменяя диск."""
        folder_str = str(folder or ".").strip() or "."
        target_dir, err = self.resolve_path(folder_str)
        if err or target_dir is None:
            return AgentResult.fail(error=(err or {}).get("error", f"Недопустимый путь '{folder_str}'."))
        if not target_dir.is_dir():
            return AgentResult.fail(error=f"Директория не найдена: '{folder_str}'.")

        ignored_dirs = {".git", ".venv", "__pycache__", "node_modules"}
        by_size: Dict[int, List[Path]] = {}
        scanned = 0

        for root, dirs, files in os.walk(target_dir):
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            for fname in files:
                fpath = Path(root) / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                scanned += 1
                if scanned > self.MAX_DUPLICATE_FILES:
                    break
                try:
                    sz = fpath.stat().st_size
                except OSError:
                    continue
                by_size.setdefault(sz, []).append(fpath)
            if scanned > self.MAX_DUPLICATE_FILES:
                break

        groups: List[Dict[str, Any]] = []
        wasted_bytes = 0
        for sz, candidates in by_size.items():
            if len(candidates) < 2:
                continue
            by_hash: Dict[str, List[str]] = {}
            for cand in candidates:
                try:
                    h = hashlib.sha256()
                    with open(cand, "rb") as fh:
                        while chunk := fh.read(self.COPY_BLOCK_BYTES):
                            h.update(chunk)
                    digest = h.hexdigest()
                    rel = str(cand.relative_to(self.project_path))
                    by_hash.setdefault(digest, []).append(rel)
                except OSError:
                    continue
            for digest, paths_list in by_hash.items():
                if len(paths_list) > 1:
                    sorted_paths = sorted(paths_list)
                    groups.append({
                        "sha256": digest,
                        "size_bytes": sz,
                        "files": sorted_paths,
                    })
                    wasted_bytes += sz * (len(sorted_paths) - 1)

        if not groups:
            return AgentResult.ok(
                message=f"В '{folder_str}' дубликатов файлов не найдено (проверено файлов: {scanned}).",
                data={"scanned_files": scanned, "groups": [], "wasted_bytes": 0},
            )

        lines = [f"Найдено групп дубликатов: {len(groups)} (лишних байт: {wasted_bytes}):"]
        for g in groups[:10]:
            lines.append(f"- ({g['size_bytes']} байт): " + ", ".join(g["files"]))
        return AgentResult.ok(
            message="\n".join(lines),
            data={"scanned_files": scanned, "groups": groups, "wasted_bytes": wasted_bytes},
        )

    def _load_sort_history(self) -> List[Dict[str, Any]]:
        if not self.sort_history_path.is_file():
            return []
        try:
            data = json.loads(self.sort_history_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_sort_history(self, entries: List[Dict[str, Any]]) -> None:
        self.sort_history_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.sort_history_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.sort_history_path)

    def sort_folder(self, folder: str) -> AgentResult:
        """Раскладывает файлы указанной папки по подпапкам-категориям с сохранением журнала отката."""
        folder_str = str(folder or "").strip()
        if not folder_str or folder_str in (".", "/", "\\"):
            return AgentResult.fail(error="Укажите конкретную подпапку для сортировки (сортировка корня проекта запрещена).")
        if self._is_protected_target(folder_str):
            return AgentResult.fail(error=f"Запрещено сортировать защищённую директорию: '{folder_str}'.")

        target_dir, err = self.resolve_path(folder_str)
        if err or target_dir is None:
            return AgentResult.fail(error=(err or {}).get("error", f"Недопустимый путь '{folder_str}'."))
        if target_dir.resolve() == self.project_path.resolve():
            return AgentResult.fail(error="Сортировка корневой директории проекта запрещена.")
        if not target_dir.is_dir():
            return AgentResult.fail(error=f"Папка не найдена: '{folder_str}'.")

        moves: List[Dict[str, str]] = []
        for entry in sorted(target_dir.iterdir()):
            if not entry.is_file() or entry.is_symlink() or entry.name.startswith((".", "~$")):
                continue
            if self._is_protected_target(str(entry)):
                continue
            ext = entry.suffix.lower()
            category = None
            for grp, exts in self.SORT_GROUPS.items():
                if ext in exts:
                    category = grp
                    break
            if not category:
                continue

            cat_dir = target_dir / category
            cat_dir.mkdir(exist_ok=True)
            dst_p = self._free_target_path(cat_dir / entry.name)
            try:
                entry.rename(dst_p)
                moves.append({"source": str(entry.resolve()), "target": str(dst_p.resolve())})
            except OSError:
                continue

        if not moves:
            return AgentResult.ok(
                message=f"В папке '{folder_str}' нет файлов, требующих сортировки.",
                data={"folder": folder_str, "moved_count": 0, "moves": []},
            )

        history = self._load_sort_history()
        history.append({
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "folder": str(target_dir.resolve()),
            "moves": moves,
        })
        self._save_sort_history(history[-20:])

        return AgentResult.ok(
            message=f"Папка '{folder_str}' отсортирована: перемещено файлов {len(moves)}.",
            created_files=[m["target"] for m in moves],
            data={"folder": folder_str, "moved_count": len(moves), "moves": moves},
        )

    def undo_sorting(self) -> AgentResult:
        """Отменяет последнюю операцию сортировки папки, возвращая файлы на исходные места."""
        history = self._load_sort_history()
        if not history:
            return AgentResult.fail(error="Нет сохранённых операций сортировки для отката.")

        last_batch = history.pop()
        moves = last_batch.get("moves") or []
        restored = 0
        touched_dirs = set()

        for item in reversed(moves):
            src = Path(item["source"])
            dst = Path(item["target"])
            touched_dirs.add(dst.parent)
            try:
                if dst.is_file() and not src.exists():
                    src.parent.mkdir(parents=True, exist_ok=True)
                    dst.rename(src)
                    restored += 1
            except OSError:
                continue

        for d in touched_dirs:
            try:
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
            except OSError:
                continue

        self._save_sort_history(history)
        return AgentResult.ok(
            message=f"Сортировка отменена: восстановлено файлов {restored}.",
            data={"restored_count": restored, "folder": last_batch.get("folder")},
        )

    # =========================================================================
    # PDF-утилиты: склейка и извлечение страниц (Этап 50)
    # =========================================================================

    @staticmethod
    def _parse_page_spec(pages: Union[str, List[int], Tuple[int, ...]], max_pages: Optional[int] = None) -> List[int]:
        """Разбирает спецификацию страниц '1,3-5' -> отсортированный список 1-based индексов."""
        if isinstance(pages, (list, tuple)):
            indices = [int(x) for x in pages if int(x) >= 1]
        else:
            indices = []
            for part in str(pages or "").split(","):
                part = part.strip()
                if not part:
                    continue
                if "-" in part:
                    a_str, b_str = part.split("-", 1)
                    a, b = int(a_str.strip()), int(b_str.strip())
                    step = 1 if b >= a else -1
                    indices.extend(range(a, b + step, step))
                else:
                    indices.append(int(part))
        if not indices:
            raise ValueError("Не указаны номера страниц для извлечения.")
        if max_pages is not None:
            for p_num in indices:
                if p_num < 1 or p_num > max_pages:
                    raise ValueError(f"Страница {p_num} вне диапазона (1..{max_pages}).")
        return indices

    @staticmethod
    def _parse_classic_pdf_pages(raw: bytes) -> Tuple[Dict[int, bytes], List[int]]:
        """
        Разбирает классический PDF (объекты 'N G obj ... endobj') и возвращает (objs_by_id, leaf_page_ids).
        Используется как pure-Python fallback, если pypdf не установлен.
        """
        if b"/ObjStm" in raw:
            raise RuntimeError("PDF использует сжатые объектные потоки (/ObjStm); для него требуется пакет pypdf.")
        objs: Dict[int, bytes] = {}
        for m in re.finditer(rb"(?:^|[\r\n])\s*(\d+)\s+\d+\s+obj\b(.*?)endobj", raw, re.DOTALL):
            objs[int(m.group(1))] = m.group(2).strip()
        if not objs:
            raise RuntimeError("Не удалось прочитать объекты PDF-документа.")

        root_id = None
        for oid, body in objs.items():
            if re.search(rb"/Type\s*/Catalog\b", body):
                pm = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", body)
                if pm:
                    root_id = int(pm.group(1))
                    break
        if root_id is None:
            for oid, body in objs.items():
                if re.search(rb"/Type\s*/Pages\b", body):
                    root_id = oid
                    break
        if root_id is None:
            raise RuntimeError("Не найден узел /Pages в PDF.")

        leaf_pages: List[int] = []

        def walk_pages(node_id: int) -> None:
            node_body = objs.get(node_id, b"")
            kids_m = re.search(rb"/Kids\s*\[(.*?)\]", node_body, re.DOTALL)
            if kids_m and re.search(rb"/Type\s*/Pages\b", node_body):
                for ref_m in re.finditer(rb"(\d+)\s+\d+\s+R", kids_m.group(1)):
                    walk_pages(int(ref_m.group(1)))
            else:
                leaf_pages.append(node_id)

        walk_pages(root_id)
        if not leaf_pages:
            raise RuntimeError("В PDF не обнаружено страниц.")
        return objs, leaf_pages

    @staticmethod
    def _assemble_classic_pdf(selected: List[Tuple[Dict[int, bytes], int]], out_path: Path) -> None:
        """Собирает валидный PDF из выбранных (objs_dict, page_obj_id) с перенумерацией ссылок."""
        next_id = 3  # 1 = Catalog, 2 = Pages
        collected_bodies: Dict[int, bytes] = {}
        new_page_ids: List[int] = []

        for src_objs, src_page_id in selected:
            remap: Dict[int, int] = {}

            def alloc_subtree(old_id: int) -> int:
                if old_id in remap:
                    return remap[old_id]
                raw_body = src_objs.get(old_id, b"<<>>")
                new_id = next_id
                nonlocal_next = new_id + 1
                remap[old_id] = new_id
                return_id = new_id
                # Update next_id via closure list/nonlocal:
                nonlocal_box[0] = nonlocal_next

                # Убираем старую ссылку /Parent, чтобы не тянуть исходное дерево страниц
                cleaned = re.sub(rb"/Parent\s+\d+\s+\d+\s+R", b"", raw_body)
                deps = [int(m.group(1)) for m in re.finditer(rb"(\d+)\s+\d+\s+R", cleaned)]
                for d_id in deps:
                    if d_id in src_objs and not re.search(rb"/Type\s*/Pages\b", src_objs[d_id]):
                        alloc_subtree(d_id)

                def _sub_ref(match: re.Match) -> bytes:
                    old_ref = int(match.group(1))
                    mapped = remap.get(old_ref, old_ref)
                    return f"{mapped} 0 R".encode("ascii")

                rewritten = re.sub(rb"(\d+)\s+\d+\s+R", _sub_ref, cleaned)
                if return_id == new_page_id_holder[0]:
                    rewritten = re.sub(rb"<<", b"<< /Parent 2 0 R ", rewritten, count=1)
                collected_bodies[return_id] = rewritten
                return return_id

            nonlocal_box = [next_id]
            new_page_id_holder = [next_id]
            new_pid = alloc_subtree(src_page_id)
            next_id = nonlocal_box[0]
            new_page_ids.append(new_pid)

        kids_str = " ".join(f"{pid} 0 R" for pid in new_page_ids)
        collected_bodies[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        collected_bodies[2] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(new_page_ids)} >>".encode("ascii")

        chunks = [b"%PDF-1.4\n"]
        offsets: Dict[int, int] = {}
        cur_off = len(chunks[0])
        for oid in range(1, next_id):
            body = collected_bodies.get(oid, b"<<>>")
            entry = f"{oid} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
            offsets[oid] = cur_off
            chunks.append(entry)
            cur_off += len(entry)

        xref_pos = cur_off
        xref_lines = [f"xref\n0 {next_id}\n0000000000 65535 f \n".encode("ascii")]
        for oid in range(1, next_id):
            xref_lines.append(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))
        trailer = (
            f"trailer\n<< /Size {next_id} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".tmp")
        tmp.write_bytes(b"".join(chunks + xref_lines + [trailer]))
        os.replace(tmp, out_path)

    def merge_pdfs(self, sources: List[str], output_path: str) -> AgentResult:
        """Объединяет несколько PDF-файлов в один (использует pypdf при наличии или pure-Python сборку)."""
        if not sources or len(sources) < 2:
            return AgentResult.fail(error="Для объединения PDF укажите минимум два файла.")
        if self._is_protected_target(output_path):
            return AgentResult.fail(error=f"Доступ запрещён к защищённому пути '{output_path}'.")

        dst_path, err = self.resolve_path(output_path)
        if err or dst_path is None:
            return AgentResult.fail(error=(err or {}).get("error", "Некорректный путь вывода."))

        resolved_srcs: List[Path] = []
        for src in sources:
            if self._is_protected_target(src):
                return AgentResult.fail(error=f"Доступ запрещён: '{src}'.")
            sp, s_err = self.resolve_path(src)
            if s_err or sp is None or not sp.is_file():
                return AgentResult.fail(error=f"Исходный PDF не найден: '{src}'.")
            resolved_srcs.append(sp)

        try:
            try:
                import pypdf
                writer = pypdf.PdfWriter()
                total_pages = 0
                for sp in resolved_srcs:
                    reader = pypdf.PdfReader(str(sp))
                    for pg in reader.pages:
                        writer.add_page(pg)
                        total_pages += 1
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                with open(dst_path, "wb") as fh:
                    writer.write(fh)
            except ImportError:
                selected: List[Tuple[Dict[int, bytes], int]] = []
                for sp in resolved_srcs:
                    objs, leaf_pages = self._parse_classic_pdf_pages(sp.read_bytes())
                    for pid in leaf_pages:
                        selected.append((objs, pid))
                self._assemble_classic_pdf(selected, dst_path)
                total_pages = len(selected)
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка объединения PDF: {exc}")

        art = Artifact.from_file(path=str(dst_path), name=dst_path.name, type=ArtifactType.DOCUMENT)
        return AgentResult.ok(
            message=f"Объединено {len(resolved_srcs)} PDF ({total_pages} стр.) в '{dst_path.name}'.",
            created_files=[str(dst_path)],
            artifacts=[art],
            data={"output_path": str(dst_path), "total_pages": total_pages, "sources_count": len(resolved_srcs)},
        )

    def extract_pdf_pages(
        self,
        source: str,
        pages: Union[str, List[int]] = "1",
        output_path: Optional[str] = None,
    ) -> AgentResult:
        """Извлекает указанный диапазон страниц ('1,3-4') из PDF в новый файл."""
        if self._is_protected_target(source):
            return AgentResult.fail(error=f"Доступ запрещён: '{source}'.")
        src_path, s_err = self.resolve_path(source)
        if s_err or src_path is None or not src_path.is_file():
            return AgentResult.fail(error=f"Исходный PDF не найден: '{source}'.")

        out_str = output_path or str(src_path.with_name(f"{src_path.stem}_pages.pdf"))
        if self._is_protected_target(out_str):
            return AgentResult.fail(error=f"Доступ запрещён к '{out_str}'.")
        dst_path, d_err = self.resolve_path(out_str)
        if d_err or dst_path is None:
            return AgentResult.fail(error=(d_err or {}).get("error", "Некорректный путь вывода."))

        try:
            try:
                import pypdf
                reader = pypdf.PdfReader(str(src_path))
                idx_list = self._parse_page_spec(pages, max_pages=len(reader.pages))
                writer = pypdf.PdfWriter()
                for p_num in idx_list:
                    writer.add_page(reader.pages[p_num - 1])
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                with open(dst_path, "wb") as fh:
                    writer.write(fh)
            except ImportError:
                objs, leaf_pages = self._parse_classic_pdf_pages(src_path.read_bytes())
                idx_list = self._parse_page_spec(pages, max_pages=len(leaf_pages))
                selected = [(objs, leaf_pages[p_num - 1]) for p_num in idx_list]
                self._assemble_classic_pdf(selected, dst_path)
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка извлечения страниц PDF: {exc}")

        art = Artifact.from_file(path=str(dst_path), name=dst_path.name, type=ArtifactType.DOCUMENT)
        return AgentResult.ok(
            message=f"Извлечены страницы ({len(idx_list)}) в '{dst_path.name}'.",
            created_files=[str(dst_path)],
            artifacts=[art],
            data={"output_path": str(dst_path), "extracted_pages": idx_list},
        )
