"""Example panel plugin: adds a 'Trade P&L distribution' tab to the results area."""
from quantdesk.core import register_panel
from quantdesk.ui import theme
from quantdesk.ui.panel import ResultPanel
from quantdesk.ui.widgets import ChartCanvas


def _draw(fig, result):
    ax = fig.add_subplot(111)
    pnl = result.fills["realized_pnl"].dropna() if len(result.fills) else []
    if len(pnl) == 0:
        ax.text(0.5, 0.5, "No closed trades", ha="center", va="center", transform=ax.transAxes)
        return
    bins = min(40, max(10, len(pnl) // 3))
    ax.hist(pnl[pnl > 0], bins=bins, color=theme.UP, alpha=0.8, label="Winners")
    ax.hist(pnl[pnl <= 0], bins=bins, color=theme.DOWN, alpha=0.8, label="Losers")
    ax.axvline(0, color=theme.MUTED, lw=0.8)
    ax.set_xlabel("Realized P&L per closing fill ($)")
    ax.set_title("Trade P&L distribution", loc="left", color=theme.TEXT, fontweight="bold")
    ax.legend()


@register_panel
class PnlHistogramPanel(ResultPanel):
    key = "example_pnl_histogram"
    title = "P&L histogram"
    order = 50

    def create(self, parent):
        self.canvas = ChartCanvas(parent)
        return self.canvas

    def update(self, result):
        self.canvas.draw_with(_draw, result)
