# U2 strategy, equity, orders, backtests

Worker routes, each returning an empty payload plus `error` when the table is missing:

- `GET /api/strategies` joins `exec_controls` with the latest `backtest_runs` and the promotion sample / drawdown limits.
- `GET /api/equity?strategy=`
- `GET /api/orders`
- `GET /api/backtests`

The STRATEGIES lane (key `4`) shows sleeve controls, samples still required, drawdown against the limit, an equity curve with the drawdown gap shaded, the backtest list, and an order blotter that expands `quote_snapshot`.
