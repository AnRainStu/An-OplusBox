"""跨平台打包入口（PyInstaller）。"""

import os
import sys
from pathlib import Path

from ans_oplusbox import app

if sys.argv[1:] == ["--smoke-test"]:
    from ans_oplusbox.core import rootpatch, tools

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    qt = app.QApplication([])
    app.apply_theme(qt, "light")
    window = app.MainWindow(poll=False)
    window.resize(820, 565)
    window.show()
    for mode in ("light", "dark"):
        if mode == "dark":
            app.apply_theme(qt, mode)
            app.bus.theme_changed.emit()
        for index in range(len(app.PAGES)):
            window.nav.setCurrentRow(index)
            qt.processEvents()
            if (
                window.stack.currentIndex() != index
                or window.selector.isVisible()
                == isinstance(window.stack.currentWidget(), app.EdlPage)
            ):
                raise RuntimeError(f"Navigation failed: {mode}, page {index}")
        if window.grab().isNull() or window.centralWidget()._dark != (mode == "dark"):
            raise RuntimeError(f"Could not render {mode} theme")
    for name in ("adb", "fastboot", "scrcpy", "ksud", "qdl"):
        path = tools.which(name)
        if not path or not any(
            Path(path).is_relative_to(d) for d in tools._frozen_tool_dirs()
        ):
            raise RuntimeError(f"Missing bundled tool: {name}")
    if not rootpatch.finasu_modules():
        raise RuntimeError("Missing FinaSU modules")
    app.QTimer.singleShot(500, qt.quit)
    raise SystemExit(qt.exec())

raise SystemExit(app.main())
