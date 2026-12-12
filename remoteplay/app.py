"""RemotePlay V2 desktop entry point."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from remoteplay.windows import enable_dpi_awareness
from ui.main_window import MainWindow


def main() -> int:
    enable_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName("RemotePlay")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
