"""Estimated NSE equity charges. Verify against your broker's contract note; rates change."""
RATES = {
    "intraday": {"brokerage_pct": 0.0003, "brokerage_cap": 20.0, "stt_buy": 0.0, "stt_sell": 0.00025,
                 "stamp_buy": 0.00003},
    "delivery": {"brokerage_pct": 0.0, "brokerage_cap": 0.0, "stt_buy": 0.001, "stt_sell": 0.001,
                 "stamp_buy": 0.00015},
}
EXCHANGE_TXN = 0.0000307   # NSE transaction charge
SEBI_FEE = 0.000001        # Rs 10 per crore
GST = 0.18


def charges(buy_value: float, sell_value: float, product: str = "intraday") -> float:
    r = RATES[product]
    turnover = buy_value + sell_value
    brokerage = sum(min(v * r["brokerage_pct"], r["brokerage_cap"]) for v in (buy_value, sell_value))
    txn, sebi = turnover * EXCHANGE_TXN, turnover * SEBI_FEE
    stt = buy_value * r["stt_buy"] + sell_value * r["stt_sell"]
    stamp = buy_value * r["stamp_buy"]
    return round(brokerage + txn + sebi + stt + stamp + GST * (brokerage + txn + sebi), 2)
