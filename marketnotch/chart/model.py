"""Plain data types shared by the detectors."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class Candle:
    """One candle. Prices are in chart units (rupees for NSE). x/width are image pixels, if known."""
    open: float
    high: float
    low: float
    close: float
    x: Optional[float] = None
    width: Optional[float] = None
    body_seen: bool = True     # False: solid bar on screen, open/close are the bar's ends (not exact)

    @property
    def up(self) -> bool:
        return self.close >= self.open


@dataclass
class PixelCandle:
    """A candle as found in the image. y grows downward (image coordinates)."""
    x0: int
    x1: int
    top: int            # wick top    -> high
    body_top: int
    body_bottom: int
    bottom: int         # wick bottom -> low
    up: bool
    body_seen: bool = True   # False when the bar is solid (zoomed far out): open/close cannot be told from the wick

    @property
    def x(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def width(self) -> int:
        return self.x1 - self.x0 + 1


@dataclass
class Calibration:
    """price = slope * y + intercept   (or exp(...) when log scale). y is the image row of a label's centre."""
    slope: float
    intercept: float
    log: bool
    n_labels: int
    residual_px: float
    axis_x0: int                       # left edge of the price-axis labels (plot ends before this)
    axis_side: str = "right"
    label_h: float = 10.0               # median label height in pixels
    label_top: float = 0.0              # y of the highest label used
    label_bottom: float = 0.0           # y of the lowest label used
    label_step: float = 0.0             # median pixel gap between neighbouring labels
    border_x: Optional[int] = None      # the plot/axis border line, when one is drawn

    @property
    def plot_edge(self) -> int:
        """Where the plot ends next to the axis: labels sit about one label height inside the axis border,
        and the last-price tag spans the whole axis, so keep clear of both."""
        if self.border_x is not None:
            return self.border_x - 1 if self.axis_side == "right" else self.border_x + 2
        m = int(round(0.75 * self.label_h)) + 1
        return self.axis_x0 - m if self.axis_side == "right" else self.axis_x0 + m

    def price(self, y: float) -> float:
        import math
        v = self.slope * y + self.intercept
        return math.exp(v) if self.log else v

    def y(self, price: float) -> float:
        import math
        v = math.log(price) if self.log else price
        return (v - self.intercept) / self.slope

    def per_px(self, at_price: Optional[float] = None) -> float:
        """Rupees per pixel (at a price, for log scale)."""
        if not self.log:
            return abs(self.slope)
        p = at_price if at_price else self.price(0)
        return abs(self.slope) * p


@dataclass
class Swing:
    index: int
    price: float
    kind: str           # "high" | "low"
    label: str = ""     # HH, LH, HL, LL (empty for the first of its kind)


@dataclass
class StructureEvent:
    index: int          # candle that closed beyond the swing
    kind: str           # "BOS" | "CHoCH"
    direction: str      # "bull" | "bear"
    level: float        # the swing price that was broken
    swing_index: int
    scope: str = "internal"   # "swing" (main structure, big swings) | "internal" (small k=2 swings)


@dataclass
class Zone:
    kind: str           # "FVG" | "OB" | "Breaker" | "Zone" (major horizontal zone)
    direction: str      # "bull" | "bear"
    top: float
    bottom: float
    index: int          # candle where the zone starts
    status: str = "fresh"   # fresh | partial | filled | mitigated | invalidated
    filled_index: Optional[int] = None
    start_index: Optional[int] = None    # breakers: the candle that broke the order block
    move_atr: Optional[float] = None     # key zones: biggest move away from the zone, in ATR
    reactions: int = 0                   # key zones: turning points inside the band (major and minor)
    strength: Optional[float] = None     # key zones: score used to choose the bands (see zones.py)
    scope: str = ""                      # OBs: "swing" or "internal", from the structure break that made it

    @property
    def active(self) -> bool:
        return self.status in ("fresh", "partial")

    def contains(self, price: float) -> bool:
        return self.bottom <= price <= self.top


@dataclass
class Level:
    kind: str           # "support" | "resistance"
    price: float
    touches: int
    last_index: int
    was: Optional[str] = None     # "resistance"/"support" when a broken level flipped role (old highs now below)


@dataclass
class Bias:
    bias: str                     # bullish | bearish | neutral
    score: float                  # -100..+100
    confidence: int               # 0..100 (rule agreement, NOT a probability)
    reasons: list[str] = field(default_factory=list)
    components: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def to_dict(obj) -> dict:
    return asdict(obj)
