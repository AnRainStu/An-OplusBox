"""跨平台打包入口（PyInstaller）。"""

import os
import sys
from pathlib import Path

from ans_oplusbox import app

if sys.argv[1:] == ["--smoke-test"]:
    from ans_oplusbox.core import rootpatch, tools
    from ans_oplusbox.ui.theme import current

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    qt = app.QApplication([])
    app.apply_theme(qt, "light")
    window = app.MainWindow(poll=False)
    window.resize(820, 565)
    window.show()
    app.bus.log.emit("✓ 测试完成")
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
        image = window.grab().toImage()
        if image.isNull() or (image.pixelColor(4, 4).lightness() < 128) != (
            mode == "dark"
        ):
            raise RuntimeError(f"Could not render {mode} theme")
        formats = window.log.document().firstBlock().layout().formats()
        if (
            not formats
            or formats[0].format.foreground().color().name() != current["ok_text"]
        ):
            raise RuntimeError(f"Incorrect log color: {mode}")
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
