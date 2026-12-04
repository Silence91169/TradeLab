const TOPICS = [
  ['What is a stock?', [
    'A stock is a tiny piece of a company. When many people want to buy it, the price goes up. When many want to sell, it goes down.',
    'NSE is the stock exchange in India where these pieces are bought and sold, from 9:15 am to 3:30 pm on working days.',
  ]],
  ['What is a candle?', [
    'A candle is one bar on a price chart. It shows four prices for a slice of time, like 5 minutes: where the price started (open), its highest point (high), its lowest point (low) and where it ended (close).',
    'Green means it ended higher than it started. Red means it ended lower. TradeLab also uses ▲ and ▼ so you never need colours.',
  ]],
  ['What is a strategy?', [
    'A strategy is a fixed rule, like “buy when the short average climbs above the long average”. The computer follows it exactly, without feelings.',
    'TradeLab has many ready-made ideas. Different versions of one idea (other settings, extra checks) are not new ideas, so TradeLab counts them separately.',
  ]],
  ['What does “test it” (a backtest) do?', [
    'It pretends you followed the rule on past prices, with pretend money, and adds up what would have happened.',
    'It acts on the NEXT candle after a signal, adds estimated charges and slippage, and never peeks at prices from the future.',
    'A good past result is NOT a promise. Prices change their behaviour, and a rule that looked great can stop working.',
  ]],
  ['Why does luck matter so much?', [
    'If you try 100 rules, a few will look good just by luck, the way a few people win a coin-flip contest.',
    'That is why the Strategy Finder chooses on earlier days and checks on later days it has not seen, compares every result with random coin-flip strategies, and throws out results that depend on one or two lucky trades.',
    'With fewer than about 30 trades, you cannot tell skill from luck at all.',
  ]],
  ['Stop loss and target', [
    'A stop loss closes a trade automatically when the price moves against you by a set amount. It keeps one bad trade small.',
    'A target closes the trade when it has made a set profit. 0 means no target.',
  ]],
  ['How much to buy (position size)', [
    'Decide first how much you can lose on one trade, for example 1% of your money. Then the distance to your stop loss tells you how many shares.',
    'Example: ₹1,00,000 and 1% risk = ₹1,000. If the stop is ₹2 below the price, buy 500 shares. The calculator in Practise does this for you.',
  ]],
  ['Leverage and short selling', [
    'Leverage is borrowed buying power. It makes wins AND losses bigger. TradeLab allows at most 5×.',
    'Short selling means selling first and buying back later, to gain if the price falls. Losses can grow if the price keeps rising.',
  ]],
  ['Charges', [
    'Every real trade pays brokerage, taxes and exchange fees. On small, quick trades they can eat most of the profit.',
    'TradeLab’s charges are estimates. Check them against your broker’s contract note.',
  ]],
  ['Practise before real money', [
    'Practise uses pretend money with live prices. Set a daily loss limit and a most-trades-per-day limit, and keep a note of why you took each trade.',
    'After a few weeks, the journal shows which strategies, times of day and weekdays went badly for you.',
  ]],
  ['Signals are not advice', [
    '“Your rule says BUY” only means the rule you picked has fired. It is not a recommendation, and TradeLab never places real orders.',
    'Demo prices are made up. Only trust anything after checking real data against your broker’s chart (see DATA_CHECK.md).',
  ]],
];

export default function Learn({ go }) {
  return (
    <section className="step">
      <header className="step-head">
        <h2>Learn</h2>
        <p className="lead">The ideas behind TradeLab, in simple words. Open any question.</p>
      </header>
      <div className="learn">
        {TOPICS.map(([q, paras], i) => (
          <details key={q} className="advanced" open={i === 0}>
            <summary>{q}</summary>
            {paras.map((p) => <p key={p}>{p}</p>)}
          </details>
        ))}
      </div>
      <div className="next">
        <span>Ready? Start with a stock.</span>
        <button className="primary" onClick={() => go('stock')}>Go to step 1: pick a stock →</button>
      </div>
    </section>
  );
}
