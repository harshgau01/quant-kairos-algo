# Quant Kairos Algo — starter prototype
Deploy the contents to a Git repository, then create a Render Blueprint using render.yaml. Paid Starter service is selected; confirm charges before provisioning. No API keys required for this public monitor. The service does not send orders.

engine.py contains the independent closed-candle strategy evaluator. Input candles must be consecutive, fully closed and from the same timeframe, with actual closing OI snapshots and signed aggressor trade volume (delta). CVD change is the sum of signed volume during the candle. The current implementation defines HH/HL and LH/LL as three consecutive candle highs/lows, and breakout/breakdown as close beyond previous candle high/low. These are provisional definitions.

The dashboard polls public ticker data only. It deliberately does not generate signals from incomplete data. The evaluator is not connected to a candle collector yet. No order execution, risk sizing, historical persistence, stop-loss, target, or backtesting is implemented. Public API compatibility has not been tested against the live service here. Before adding execution, implement complete trade-stream aggregation, gap recovery, closed candle OI snapshots, durable storage, order reconciliation, exchange-side protective exits, authentication, and explicit risk settings. Use an India-based outbound IP for individual Delta India authenticated trading.

Run local tests: python -m unittest test_engine.py
