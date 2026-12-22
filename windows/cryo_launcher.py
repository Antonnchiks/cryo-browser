"""Точка входа для PyInstaller: запускает Браузер Крио.

`CryoBrowser.exe --selftest файл.txt` — проверка собранной программы без участия человека:
пишет в файл результат (у оконной программы нет консоли) и завершается с кодом 0/1.
"""
import os
import sys

HERE = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "cryo_browser")
if not os.path.isdir(HERE):
    HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cryo_browser")
sys.path.insert(0, HERE)


def selftest(out_path):
    import threading
    import traceback

    lines = []

    def finish(ok, note=""):
        lines.append(("SELFTEST OK" if ok else "SELFTEST FAILED") + (f": {note}" if note else ""))
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os._exit(0 if ok else 1)

    threading.Timer(120, lambda: finish(False, "таймаут 120 секунд")).start()
    try:
        # 1. все модули программы и их зависимости собраны в пакет
        import main
        import dialogs, engine, filters, importer, newtab, profile_sync, reader, state, theme, vault  # noqa: F401
        from cryptography.fernet import Fernet
        lines.append("modules ok")

        # 2. шифрование (менеджер паролей и перенос профиля)
        key = Fernet.generate_key()
        assert Fernet(key).decrypt(Fernet(key).encrypt(b"x")) == b"x"
        lines.append("cryptography ok")

        # 3. движок блокировки
        e = engine.FilterEngine()
        e.add_line("||ads.example.com^")
        e.add_line("/banner/*.gif")
        assert e.domain_blocked("ads.example.com"), "правило по домену не сработало"
        assert e.match_network("https://x.org/banner/a.gif", "x.org", "x.org", engine.IMAGE), "правило по адресу не сработало"
        assert not e.match_network("https://x.org/photo.jpg", "x.org", "x.org", engine.IMAGE), "лишняя блокировка"
        lines.append("engine ok")

        # 4. окно, страница Qt WebEngine (в том числе процесс QtWebEngineProcess из пакета) и скрипт на странице
        from PyQt6.QtCore import QEventLoop, QTimer, QUrl
        from PyQt6.QtWidgets import QApplication
        from adblock import AdBlocker
        app = QApplication(sys.argv[:1] or ["CryoBrowser"])
        blocker = AdBlocker()
        win = main.CryoWindow(blocker, urls=None)
        main.WINDOWS.append(win)
        win.show()
        view = win.current_view()

        def wait(cond, sec):
            loop = QEventLoop()
            t = QTimer()
            t.timeout.connect(lambda: loop.quit() if cond() else None)
            t.start(100)
            QTimer.singleShot(int(sec * 1000), loop.quit)
            loop.exec()
            t.stop()
            return cond()

        done = []
        view.loadFinished.connect(lambda ok: done.append(ok))
        assert wait(lambda: done, 40), "стартовая страница не загрузилась"
        assert main.is_newtab(view.url()), f"стартовая страница не распознана: {view.url().toString()}"
        lines.append("newtab ok: " + view.url().toString())
        res = []
        view.page().runJavaScript("1 + 1", lambda r: res.append(r))
        assert wait(lambda: res, 15) and res[0] == 2, "JavaScript на странице не выполнился"
        lines.append("webengine ok")
        # 5. данные профиля лежат там, где ожидается
        assert state.HOME.exists(), "папка данных не создана"
        lines.append(f"data dir: {state.HOME}")
        finish(True)
    except BaseException:
        lines.append(traceback.format_exc())
        finish(False)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
    else:
        import main
        main.main()
