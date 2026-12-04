// Plain words for every term the app shows. Keep each hint to one short line.

export const TERMS = {
  stock: 'A small piece of a company that people buy and sell on the stock exchange (NSE).',
  symbol: 'The short name of a stock, like RELIANCE or TCS.',
  strategy: 'A fixed rule that decides when to buy and when to sell.',
  candle: 'One bar on the chart: the open, high, low and close price for a time slice, like 5 minutes.',
  capital: 'How much pretend money the test starts with.',
  stop_pct: 'Stop loss: sell automatically if the price falls this much, so a loss stays small.',
  target_pct: 'Target: take the profit when the price rises this much. 0 means no target.',
  risk_pct: 'The most you are willing to lose on one trade, as a % of your money.',
  leverage: 'Borrowed buying power. 1 means no borrowing. Higher means bigger wins and bigger losses.',
  slippage_bps: 'Real orders fill a little worse than the chart price. 1 bp = 0.01%.',
  product: 'Intraday: every trade is closed by 3:15 pm the same day. Delivery: you can hold for days.',
  allow_short: 'Short selling: sell first and buy back later, to profit if the price falls.',
  days: 'How many past market days to test on. More days give a fairer test.',
  drawdown: 'Biggest drop: the largest fall from a high point before it recovered.',
  win_rate: 'Out of all trades, how many made money.',
  charges: 'Estimated broker fees and taxes. Check them against your broker’s contract note.',
  buy_hold: 'What you would have made by buying on day one and just holding.',
  profit_factor: 'Money won ÷ money lost. Above 1 means wins were bigger than losses.',
  expectancy: 'The average profit or loss per trade, after charges.',
  sharpe: 'Return compared with how bumpy the ride was. Higher is smoother. Needs 20+ days.',
  paper: 'Practise with pretend money. Nothing is really bought or sold.',
  qty: 'How many shares to buy (or sell short).',
  stop_price: 'If the price reaches this, close the trade to limit the loss. Empty means none.',
  target_price: 'If the price reaches this, close the trade and keep the profit. Empty means none.',
  grid: 'Tries every mix of the values you type on the first 70% of days, then checks them on the last 30% the test never saw.',
  stale: 'The market is closed or this candle is old, so the signal is not current.',
};

export const CANDLE_ADJ = { '1m': '1-minute', '5m': '5-minute', '15m': '15-minute', '30m': '30-minute', '1d': 'daily' };
export const CANDLES = { '1m': '1 minute', '5m': '5 minutes', '15m': '15 minutes', '30m': '30 minutes', '1d': '1 day' };

/** What the rule says, in words and with an icon, so meaning never depends on colour. */
export function ruleSays(action) {
  switch (action) {
    case 'BUY': return { icon: '▲', text: 'Your rule says BUY', kind: 'buy' };
    case 'SHORT': return { icon: '▼', text: 'Your rule says SELL SHORT', kind: 'sell' };
    case 'SELL / EXIT LONG': return { icon: '✕', text: 'Your rule says SELL (exit a buy)', kind: 'sell' };
    case 'COVER SHORT': return { icon: '✕', text: 'Your rule says BUY BACK (exit a short)', kind: 'buy' };
    case 'WAIT': return { icon: '⏸', text: 'Your rule says WAIT', kind: 'wait' };
    case 'NO DATA': return { icon: '…', text: 'Not enough candles yet', kind: 'wait' };
    case 'ERROR': return { icon: '!', text: 'Could not check this stock', kind: 'error' };
    default: return { icon: '?', text: action || 'Unknown', kind: 'wait' };
  }
}

export const REASONS = { signal: 'Rule said exit', stop: 'Stop loss hit', target: 'Target hit',
  'square-off': 'Closed at 3:15 pm', 'end of data': 'Test ended' };
