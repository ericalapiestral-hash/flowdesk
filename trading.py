import csv
import io
import math
import re
from datetime import date, timedelta

DEMO_SYMBOL = "DEMO"
SAMPLE_POINTS = [
    100, 101, 98, 102, 101, 108, 107, 111, 108, 115, 111, 115, 118, 115, 121,
    118, 123, 129, 126, 133, 130, 127, 132, 135, 133, 141, 139, 147, 140, 144,
    144, 153, 156, 152, 158, 162, 160, 166, 164, 169, 168, 175, 172, 180, 177,
]


def demo_prices(end_date):
    closes = []
    for index in range(90):
        day = end_date - timedelta(days=89 - index)
        point = SAMPLE_POINTS[index // 2]
        if index % 2:
            point = (point + SAMPLE_POINTS[min(index // 2 + 1, 44)]) / 2 + math.sin(index * 1.4) * 1.5
        closes.append({"date": day.isoformat(), "close": round(point * 500, 2)})
    return closes


def parse_prices(symbol, source, today):
    symbol = symbol.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,14}", symbol) or symbol == DEMO_SYMBOL:
        raise ValueError("샘플과 다른 종목 코드를 영문 또는 숫자로 입력하세요.")
    reader = csv.DictReader(io.StringIO(source.lstrip("\ufeff")))
    fields = {name.strip().lower(): name for name in reader.fieldnames or []}
    if not fields.keys() >= {"date", "close"}:
        raise ValueError("CSV 첫 줄에는 date,close 열이 필요합니다.")
    prices = {}
    for line, row in enumerate(reader, start=2):
        try:
            date_text = row[fields["date"]].strip()
            day = date.fromisoformat(date_text)
            close = float(row[fields["close"]].strip().replace(",", ""))
            if day.isoformat() != date_text or day > today or day in prices or not math.isfinite(close) or not 0 < close <= 1e9:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise ValueError(f"CSV {line}행의 날짜 또는 종가를 확인하세요.") from None
        prices[day] = close
        if len(prices) > 5000:
            raise ValueError("CSV에는 최대 5,000개의 종가를 넣을 수 있습니다.")
    if len(prices) < 2:
        raise ValueError("날짜가 다른 종가를 2개 이상 입력하세요.")
    return symbol, [{"date": day.isoformat(), "close": prices[day]} for day in sorted(prices)]


def simulate(prices, settings):
    capital = settings["capital"]
    short_window, long_window = settings["shortWindow"], settings["longWindow"]
    allocation = settings["allocation"] / 100
    cash = capital
    shares = 0
    history = []
    trades = []
    closes = [price["close"] for price in prices]
    for index, price in enumerate(prices):
        close = price["close"]
        # Use only previous closes to decide the trade at this bar's close.
        if index >= long_window:
            short_avg = sum(closes[index - short_window:index]) / short_window
            long_avg = sum(closes[index - long_window:index]) / long_window
            if short_avg > long_avg and shares == 0:
                quantity = int(cash * allocation / close)
                if quantity:
                    shares = quantity
                    cash -= shares * close
                    trades.append({"date": price["date"], "side": "buy", "shares": shares, "price": close})
            elif short_avg <= long_avg and shares:
                cash += shares * close
                trades.append({"date": price["date"], "side": "sell", "shares": shares, "price": close})
                shares = 0
        history.append({"date": price["date"], "value": round(cash + shares * close, 2)})
    value = history[-1]["value"]
    return {
        "symbol": settings["symbol"], "value": value, "return": round(100 * (value - capital) / capital, 2),
        "cash": round(cash, 2), "shares": shares, "capital": capital, "history": history,
        "trades": trades, "lastClose": prices[-1]["date"], "priceCount": len(prices),
    }
