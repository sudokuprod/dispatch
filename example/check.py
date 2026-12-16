"""The complete check for the tiny Tidepool sample app."""

from html.parser import HTMLParser
from pathlib import Path


class TideChart(HTMLParser):
    def __init__(self):
        super().__init__()
        self.labels = []
        self.markers = set()
        self.variant = None
        self.chart = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "html":
            self.variant = attributes["class"]
        if tag == "svg":
            self.chart = attributes.get("aria-label")
        if tag == "circle":
            self.markers.add(int(attributes["cx"]))

    def handle_data(self, data):
        self.labels.append(data.strip())


chart = TideChart()
chart.feed(Path("public/index.html").read_text(encoding="utf-8"))
chart.close()
if chart.variant not in {"high-tide", "tidal-range"} or not chart.chart:
    raise SystemExit("Missing tide view or chart description.")
if not {"High at 15:00", "2.4 m range", "0.8 – 3.2 m"}.issubset(chart.labels):
    raise SystemExit("Unexpected forecast.")
if chart.markers != {180, 300}:
    raise SystemExit("Expected markers at 09:00 and 15:00.")
