import os
from pathlib import Path
import py_compile

from config import PROJECT_PATH

IGNORED_VALIDATION_DIRS = {
    ".venv",
    "__pycache__",
    ".git",
    "workers",
    "data",
    "models",
    "backups",
    "scratch",
    "node_modules",
}


def validate_project():
    """
    Проверяет Python-файлы проекта (исключая внешние воркеры, окружения и данные)
    на синтаксические ошибки.
    """
    python_files = []

    for dirpath, dirnames, filenames in os.walk(PROJECT_PATH):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_VALIDATION_DIRS)
        for fname in filenames:
            if fname.endswith(".py"):
                python_files.append(Path(dirpath) / fname)

    python_files.sort()

    if not python_files:
        return {
            "success": True,
            "files_checked": 0,
            "errors": [],
            "message": "Python-файлы для проверки не найдены."
        }

    errors = []

    for file_path in python_files:
        try:
            py_compile.compile(str(file_path), doraise=True)
        except py_compile.PyCompileError as error:
            errors.append({
                "file": str(file_path.relative_to(PROJECT_PATH)),
                "error": str(error.msg or error).strip()
            })
        except Exception as error:
            errors.append({
                "file": str(file_path.relative_to(PROJECT_PATH)),
                "error": str(error)
            })

    if errors:
        return {
            "success": False,
            "files_checked": len(python_files),
            "errors": errors,
            "message": (
                f"Проверка завершена. "
                f"Найдено ошибок: {len(errors)}."
            )
        }

    return {
        "success": True,
        "files_checked": len(python_files),
        "errors": [],
        "message": (
            f"Проверка завершена успешно. "
            f"Проверено Python-файлов: {len(python_files)}."
        )
    }