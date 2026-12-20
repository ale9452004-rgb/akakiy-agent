"""
Нормализация и форматирование результатов работы агентов для Desktop Hub (UI).
"""

from pathlib import Path
import time
from typing import Any, Dict, List, Optional


_TITLES_MAP: Dict[str, str] = {
    "household": "Домашние дела",
    "tasks": "Управление задачами",
    "reminders": "Напоминания",
    "notes": "Заметки",
    "lists": "Списки дел и покупок",
    "research": "Аналитическое исследование",
    "image": "Генерация изображения",
    "presentation": "Создание презентации",
    "document": "Создание документа",
    "coding": "Задача по коду",
    "file": "Файловая операция",
    "plan": "Планирование задач",
    "plan_execution": "Исполнение плана",
    "chat": "Диалог с ассистентом",
}


def build_work_result_entry(
    payload: Any,
    query: str = "",
    active_agent_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Формирует унифицированную карточку результата выполнения команды/агента
    для отображения в HomeView и ChatView.
    """
    t_str = time.strftime("%H:%M:%S")
    r_type = "chat"
    title = "Выполнение команды"
    message = ""
    success = True
    artifacts: List[Dict[str, Any]] = []
    created_files: List[str] = []
    error: Optional[str] = None
    domain_badge: Optional[str] = None

    if isinstance(payload, dict) or hasattr(payload, "get"):
        r_type = payload.get("type", "chat")
        tool_name = payload.get("tool", "")
        if tool_name and r_type == "tool":
            r_type = tool_name

        if payload.get("success") is False or payload.get("error"):
            success = False
            error = payload.get("error") or "Ошибка выполнения"

        res_obj = payload.get("result")
        if isinstance(res_obj, dict) or hasattr(res_obj, "get"):
            if res_obj.get("success") is False or bool(res_obj.get("error")):
                success = False
                error = res_obj.get("error") or res_obj.get("message")
            inner_res = res_obj.get("result")
            if isinstance(inner_res, dict) or hasattr(inner_res, "get"):
                if inner_res.get("success") is False or bool(inner_res.get("error")):
                    success = False
                    error = inner_res.get("error") or inner_res.get("message")
        elif hasattr(res_obj, "success") and not res_obj.success:
            success = False
            error = getattr(res_obj, "error", None) or getattr(res_obj, "message", None)

        ans = payload.get("answer")
        if not ans and (isinstance(res_obj, dict) or hasattr(res_obj, "get")):
            ans = res_obj.get("message") or res_obj.get("summary") or res_obj.get("error")
        elif not ans and hasattr(res_obj, "message"):
            ans = getattr(res_obj, "message", None)
        message = str(ans or "")

        c_files = payload.get("created_files") or []
        if isinstance(c_files, list):
            for f in c_files:
                f_str = str(f)
                if f_str not in created_files:
                    created_files.append(f_str)

        arts = payload.get("artifacts") or []
        if isinstance(arts, list):
            for a in arts:
                if isinstance(a, dict):
                    artifacts.append(a)
                elif hasattr(a, "to_dict"):
                    artifacts.append(a.to_dict())
                elif isinstance(a, str):
                    artifacts.append({"name": Path(a).name, "path": a})

        if res_obj and hasattr(res_obj, "artifacts"):
            for a in res_obj.artifacts:
                a_dict = a.to_dict() if hasattr(a, "to_dict") else {"name": getattr(a, "name", str(a))}
                if a_dict not in artifacts:
                    artifacts.append(a_dict)
        if res_obj and hasattr(res_obj, "created_files"):
            for f in res_obj.created_files:
                f_str = str(f)
                if f_str not in created_files:
                    created_files.append(f_str)

        title = _TITLES_MAP.get(r_type, f"Действие: {r_type}")

        if r_type not in ("plan", "plan_execution"):
            d_name = payload.get("display_name") if isinstance(payload, dict) else None
            if not d_name and res_obj:
                if isinstance(res_obj, dict):
                    d_name = res_obj.get("display_name") or res_obj.get("data", {}).get("display_name")
                elif hasattr(res_obj, "data") and isinstance(res_obj.data, dict):
                    d_name = res_obj.data.get("display_name")
            if not d_name:
                d_name = active_agent_name

            if d_name:
                d_lower = d_name.lower()
                if "домашн" in d_lower or "household" in d_lower:
                    domain_badge = "🏠 Домашние дела"
                elif "исследован" in d_lower or "research" in d_lower:
                    domain_badge = "🔍 Исследования"
                elif "разработк" in d_lower or "coding" in d_lower:
                    domain_badge = "💻 Разработка"
                else:
                    domain_badge = d_name
            elif r_type in ("household", "tasks", "reminders", "notes", "lists"):
                domain_badge = "🏠 Домашние дела"
            elif r_type == "research":
                domain_badge = "🔍 Исследования"
            elif r_type in ("coding", "code"):
                domain_badge = "💻 Разработка"
    elif isinstance(payload, str):
        message = payload
    else:
        message = str(payload)

    if not message:
        message = "Действие успешно завершено." if success else (error or "Ошибка обработки запроса.")

    return {
        "type": r_type,
        "title": title,
        "domain_badge": domain_badge,
        "message": message,
        "query": query,
        "success": success,
        "error": error,
        "created_files": created_files,
        "artifacts": artifacts,
        "time": t_str,
    }
