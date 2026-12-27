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
    window.show()
    for index in range(len(app.PAGES)):
        window.nav.setCurrentRow(index)
        qt.processEvents()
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
