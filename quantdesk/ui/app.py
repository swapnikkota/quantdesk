from __future__ import annotations

import os
import sys


def main(argv: list[str] | None = None) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from quantdesk import __version__
    from quantdesk.core import REGISTRY

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("QuantDesk")
    app.setOrganizationName("QuantDesk")
    app.setApplicationVersion(__version__)
    from . import theme

    theme.apply(app)
    REGISTRY.discover()
    from .main_window import MainWindow

    smoke = os.environ.get("QUANTDESK_SMOKE_TEST")
    if smoke:  # used by CI to check a packaged build starts and finds its plugins
        os.environ["QUANTDESK_NO_UPDATE_CHECK"] = "1"
    win = MainWindow()
    win.show()
    if smoke:
        def report():
            from quantdesk import updater

            bad = [p.name for p in REGISTRY.plugins if not p.ok]
            certs = len(updater._ssl_context().get_ca_certs())
            print(f"QuantDesk {__version__} smoke test: {len(REGISTRY.strategies)} strategies, "
                  f"{len(REGISTRY.datasources)} data sources, {len(REGISTRY.panels)} panels, "
                  f"{certs} trusted certificates, failed={bad}", flush=True)
            app.exit(1 if bad or len(REGISTRY.strategies) < 8 or len(REGISTRY.panels) < 3 or certs < 50 else 0)
        QTimer.singleShot(1500, report)
    return app.exec()
