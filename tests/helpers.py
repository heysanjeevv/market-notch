from marketnotch.chart.model import Candle


def path(prices, spread=1.0):
    """Candles whose closes follow `prices`: open = previous close, wicks `spread` beyond the body."""
    out = []
    prev = prices[0]
    for p in prices:
        o, c = prev, p
        out.append(Candle(o, max(o, c) + spread, min(o, c) - spread, c))
        prev = p
    return out


def zigzag(points, steps=4, spread=0.5):
    """Linear legs between pivot prices, `steps` candles per leg."""
    prices = []
    for a, b in zip(points, points[1:]):
        for i in range(1, steps + 1):
            prices.append(a + (b - a) * i / steps)
    return path([points[0]] + prices, spread)
