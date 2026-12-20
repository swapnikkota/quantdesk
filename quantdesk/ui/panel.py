"""Base class for result panels (extra tabs in the results area).

    from quantdesk.core import register_panel
    from quantdesk.ui.panel import ResultPanel

    @register_panel
    class MyPanel(ResultPanel):
        key = "my_panel"
        title = "My analysis"

        def create(self, parent):
            self.label = QLabel(parent)
            return self.label

        def update(self, result):
            self.label.setText(f"{len(result.fills)} fills")
"""
from __future__ import annotations


class ResultPanel:
    key = "panel"
    title = "Panel"
    order = 100  # tabs are sorted by this

    def create(self, parent):
        raise NotImplementedError

    def update(self, result) -> None:
        raise NotImplementedError
