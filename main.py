from commands import (
    show_help,
    show_status,
    show_files,
    read_file,
    handle_cli_command
)
from tools.agent import Agent
from tools.image_context import DEFAULT_IMAGE_CONTEXT_PATH
from cli_formatters import (
    print_step_result,
    print_plan,
    print_tool_result
)
from infrastructure.ollama_manager import get_ollama_manager
from infrastructure.comfyui_manager import get_comfyui_manager


def main():
    import sys
    if len(sys.argv) > 1 and sys.argv[1].lower() in ("--native-gpu-core", "--native-core", "native-core"):
        from ui.native_visual_core import launch_native_preview
        print("Запуск аппаратного Native GPU Visual Core (OpenGL 4.6 / GLSL / WGL)...", flush=True)
        launch_native_preview()
        return

    if len(sys.argv) > 1 and sys.argv[1].lower() in ("--preview-core", "--core", "preview-core"):
        from ui.web_visual_core import AkakiyVisualBridge
        bridge = AkakiyVisualBridge()
        print("Запуск аппаратного Akakiy Visual Core 2.0 (WebGL2 / Edge)...")
        p = bridge.launch_preview()
        print("Окно калибровки открыто. Закройте окно или нажмите Ctrl+C для выхода.")
        try:
            if p:
                p.wait()
            else:
                import time
                while True:
                    time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            bridge.stop()
        return

    if len(sys.argv) > 1 and sys.argv[1].lower() in ("--hud", "--web-gui", "hud"):
        from ui.web_hud import launch_hud
        launch_hud(start_backends=True)
        return

    if len(sys.argv) > 1 and sys.argv[1].lower() in ("--gui", "-g", "gui"):
        from gui import main as gui_main
        gui_main()
        return

    from tools.settings import get_app_settings
    _settings = get_app_settings()
    ollama_mgr = None
    if getattr(_settings, "llm_mode", "local_only") == "cloud_only":
        print("\n[LLM] Активен режим cloud_only — локальный запуск Ollama пропущен.\n")
    else:
        ollama_mgr = get_ollama_manager()
        success, msg = ollama_mgr.start_or_connect()
        if not success:
            print(f"\n[Ollama] Предупреждение: {msg}\n")
        else:
            print(f"\n[Ollama] {msg}\n")

    comfyui_mgr = get_comfyui_manager()
    comfyui_mgr.start_async()

    try:
        _run_cli()
    finally:
        try:
            comfyui_mgr.cleanup()
        except Exception:
            pass
        try:
            if ollama_mgr is not None:
                ollama_mgr.cleanup()
        except Exception:
            pass


def _run_cli():
    agent = Agent(image_context_path=DEFAULT_IMAGE_CONTEXT_PATH, enable_llm_image_routing=True)

    print("Акакий запущен.")
    print(
        "Я могу общаться, работать с файлами проекта "
        "и выполнять команды."
    )
    print(
        "Команды: 'помощь' (:help) — список команд, "
        "'статус' (:status) — состояние Акакия, "
        "':files' — файлы проекта, ':read <файл>' — чтение файла, "
        "'выход' (:quit) — завершить работу."
    )

    while True:

        user_input = input(
            "\nТы: "
        ).strip()

        if not user_input:
            continue

        if user_input.lower() in ("выход", "exit", "quit", ":exit", ":quit", ":q"):

            print(
                "Акакий завершает работу."
            )

            break

        if handle_cli_command(user_input):
            continue

        try:

            result = agent.process(
                user_input
            )

            # =============================================
            # Обычный чат
            # =============================================

            if result["type"] == "chat":

                print(
                    f"\nАкакий:\n"
                    f"{result['answer']}"
                )
                created_files = result.get("created_files") or []
                if created_files:
                    if len(created_files) == 1:
                        print(f"\nФайл сохранён: {created_files[0]}")
                    else:
                        print(f"\nСохранено файлов: {len(created_files)}")
                        for idx, fpath in enumerate(created_files, 1):
                            print(f"  {idx}. {fpath}")

            # =============================================
            # Выполнение плана
            # =============================================

            elif result["type"] == "plan_execution":

                execution_result = result.get(
                    "result"
                )

                print("\nАкакий:")

                if not isinstance(
                    execution_result,
                    dict
                ):

                    print(
                        execution_result
                    )

                    continue

                summary = execution_result.get("summary")
                if summary:
                    print(f"\n{summary}")
                    continue

                results = execution_result.get(
                    "results",
                    []
                )

                if not execution_result.get(
                    "success"
                ):

                    print(
                        f"Ошибка: "
                        f"{execution_result.get('message')}"
                    )

                    if results:

                        print(
                            "\nВыполненные шаги:"
                        )

                        for step_result in results:
                            print_step_result(
                                step_result
                            )

                    continue

                print(
                    "✓ План выполнен."
                )

                print(
                    f"\nВыполнено шагов: "
                    f"{len(results)}"
                )

                for step_result in results:

                    print_step_result(
                        step_result
                    )

                continue

            # =============================================
            # План
            # =============================================

            elif result["type"] == "plan":

                print_plan(
                    result.get("result"),
                    result.get("tool")
                )

                continue

            # =============================================
            # Обычный инструмент
            # =============================================

            elif result["type"] == "tool" or result.get("legacy_type") == "tool":

                if "tool" in result:
                    print_tool_result(
                        result["tool"],
                        result["result"]
                    )
                else:
                    print(f"\nАкакий:\n{result.get('answer') or result.get('message', '')}")

                continue

            # =============================================
            # Генерация контента, кода и файлов (Image / Presentation / Document / Research / Coding / File)
            # =============================================

            elif result["type"] in ("image", "presentation", "document", "research", "coding", "file"):

                print("\nАкакий:")
                answer = result.get("answer") or ""
                print(answer)

                created_files = result.get("created_files") or []
                if not created_files and hasattr(result.get("result"), "created_files"):
                    created_files = result["result"].created_files

                if created_files:
                    if len(created_files) == 1:
                        print(f"\nФайл сохранён: {created_files[0]}")
                    else:
                        print(f"\nСохранено файлов: {len(created_files)}")
                        for idx, fpath in enumerate(created_files, 1):
                            print(f"  {idx}. {fpath}")

                continue

        except Exception as error:

            print(
                f"\nОшибка Акакия: "
                f"{error}"
            )


if __name__ == "__main__":
    main()