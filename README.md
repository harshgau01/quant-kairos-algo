# Quant Kairos Live Algo V7 — Demo + Real + daily Excel report

## Windows start
Use a new extracted folder. Stop the previous process (Ctrl+C). Copy existing
manual_orders.sqlite3, algo_signals.sqlite3 and kairos_risk.sqlite3 from the old
folder if you want to preserve history and daily blocks. Do not copy a running
SQLite database without its WAL/SHM; stop old process first. Never commit DBs or keys.

PowerShell:
    python -m pip install -r requirements.txt
    $env:DASHBOARD_PASSWORD = Read-Host "Set strong dashboard password"
    python app.py

Open http://127.0.0.1:5000 ; user harshgau01. Localhost only, single account per
process. No public tunnel without strong access controls. Credentials stay in
server memory and are cleared on Disconnect/restart. Wallet auth does not prove
trading permission. The display label is user supplied, not verified exchange
profile name: GET /v2/profile no longer supports API-key auth as of 19 Aug 2026
(https://docs.delta.exchange/). Wallet user_id is used as verified identity.

## Demo and Real mode (V7)
Choose Demo to use a separate persistent local virtual account with USD 10,000
starting balance, no API key required. Choose Real to authenticate Delta.
Mode changes stop current scanner and automatic submissions, invalidate manual
tickets and clear the active exchange client. Start Algo is explicit in both modes.
No automatic order can be sent to the real exchange through DemoBroker: it
permits only local simulated account/order calls and public contract metadata GET.
A public WebSocket supplies trade ticks; scanner logic, seven gates, RR, sizing,
leverage and loss checks are shared in both modes.

Demo fills an entire GTC limit order at its limit when a subsequent valid public
trade crosses the limit. Stops close using the observed tick (including gaps);
targets use the trigger price. P&L uses actual public linear USD contract
multiplier and public taker fee rate on both legs. Leverage is a virtual initial
margin check only: financing, funding, liquidation, queue priority, spread,
partial fills and market impact are not modeled. Demo and live executions can
differ; virtual profit is not an indication of real profit.
One virtual order or position at a time across supported contracts. Virtual
entries/exits continue on the separate public trade socket while the process
runs, even after switching to Real or stopping the scanner. If computer/network
is offline, missed market ticks are not reconstructed. Persistent demo_wallet,
demo_orders and demo_risk databases remain separate from real wallet settings.
Existing real orders remain with Delta and are never cancelled on mode switch.

## Daily Excel
Trade records & Excel report: select IST date and Download Excel · Demo + Real.
The workbook contains Summary, Demo trades (virtual order/fill/exit and net P&L),
Real orders (local submission and latest reconciled order snapshots, not a complete
exchange fills or realized-P&L ledger), Confirmed signals by mode/account, and
Demo failed requests. Demo report includes orders created, filled or exited on
the selected date. Summary demo P&L is the net lifecycle P&L of trades closed on
that date, not the per-day wallet cashflow total for trades spanning midnight.
No actual profit is invented for real orders. Old V6 real rows without account/TF
metadata are labeled legacy/unknown. New signal and order contexts are persisted.
All data belongs to the one local operator; there is no multi-tenant account
isolation for commercial SaaS. Do not share this localhost login or expose it
publicly. Keep manual_orders.sqlite3, kairos_risk.sqlite3, algo_signals.sqlite3,
demo_wallet.sqlite3, demo_orders.sqlite3, demo_risk.sqlite3 when upgrading.
Stop previous process before copying any database.

## Scanner
Select contract, whole quantity, leverage, daily realized USD loss limit,
and 1m/5m/15m/30m/75m/1H timeframes; click Start scanner. REST historical price,
volume, OI (OI:SYMBOL) and CLV display on closed candles during warm-up.
Historical 1-minute rows are aggregated for each timeframe, including UTC-epoch
aligned 75-minute intervals; missing sub-bars do not get invented. REST refresh
is approximately every 30 seconds plus network time. CVD is signed buyer-role
trade volume (taker buy positive; maker buy negative), NOT 24-hour ticker data.
CVD delta in contracts is cumulative CVD change over that candle; CVD/volume %
is normalized delta, NOT percentage change of CVD. Historical REST does not
supply trade aggressor volume; missing CVD is WAIT. Historical values are display
only. Signals require two consecutive fully observed live candles, including
a valid OI sample within 15 seconds before each close. Startup partial candles
are excluded. Reconnects reset live warm-up; 75m can take over 150 minutes.
No actual feed coverage guarantee (no documented sequence on public trade event).
REST refresh failures and missing data are reported rather than converted to 0.
Signals are evaluated only at close + 8 seconds (late message allowance).
Per timeframe: close vs previous close, positive OI and volume change for
both sides, signed CVD delta, strict CLV > 50 or < -50, current high AND low
higher/lower than previous high/low, closing price beyond previous high/low.
All seven gates must be true. Signals logged once per symbol/timeframe/close.
V4 required prior structure across three candles; V5 changed to current-vs-
previous HH+HL / LH+LL to match supplied table.

## Risk/reward and automatic orders (V6)
Choose risk:reward 1:1, 1:1.5, 1:2 or 1:5. Choose SL basis: current signal
candle low (LONG) / high (SHORT), previous candle low/high, or user-entered
SL distance %. A ratio by itself cannot define the stop loss; no ratio or
SL basis is selected by default. Entry is a GTC limit at the closed candle
price rounded to tick. The stop is rounded away from entry to the nearest
valid tick; target = entry +/- ratio * abs(entry - stop), rounded outward.
The requested ratio is calculated on order prices, before fees and slippage,
not the actual realized fill ratio.

Start Algo (LIVE) gives one startup confirmation and starts continuous real
order execution for subsequent NEW, full closed-candle 7/7 signals. No per-order
confirmation or Arm button. Scan only is read-only with no automatic submissions.
Stop Algo disables execution and scanner but does not cancel existing orders or
close positions. Restarting the program does not auto-start trading.

Every signal is claimed once per account/symbol/timeframe/close. Only one actual
attempt per symbol and close across timeframes; if simultaneous signals qualify,
the shorter timeframe is considered first. Existing open/pending orders or a
position in that product cause subsequent signals to be skipped, not queued.
A filled or cancelled previous automatic order is reconciled using its client
order ID and a fresh position/open-order check before new submission. Durable
tracking stays in manual_orders.sqlite3. Unknown or inconsistent order/bracket
response stops execution; check Delta before any restart. If prior order lookup
cannot establish a definitive response, startup fails closed; do not delete the
database to bypass this check. An in-flight API call cannot be revoked.

The worker checks current settings, account and realized loss guard, product
tick size, leverage, position/pending orders and signal freshness. Signals older
than 30 seconds at submission are skipped. The risk guard is enforced before
every attempted entry; daily loss display polls separately. No guarantee of
price, fill or protection. Verify actual exchange orders and protective orders.
No automatic retry of orders. Manual review remains available when live algo is
stopped; manual orders do not use RR mode. Continuous execution depends on
running local process, network, API access, and safety checks. 
## Daily loss guard
USD settlement wallet net realized trading ledger from midnight IST, including
documented trading fees, funding, settlements and cashflow. Unknown entries,
incomplete ledger, account mismatch or API errors block new submissions.
Once breached, sticky account block through midnight IST. Existing positions,
unrealized P&L, orders outside the app and open orders are not managed by this
guard; price gaps, slippage, API delay and fills may exceed the configured limit.
Do not infer guaranteed cap on loss.

## Verification
    python -m unittest test_scanner test_risk test_v5 test_v6 test_v7 -v

Build validation: 25 offline synthetic/mocked tests (including continuous worker, demo fills and daily Excel export); Python and dashboard JS
syntax checks. Flask dependencies were not installed in this build environment,
so Flask HTTP runtime, actual Delta public feed and live private API calls have
not been verified. No live orders submitted. Before any money order, verify
historical timestamps/units against exchange, check account and testnet behavior.

## V8 — Trade outcomes and continuous execution fix
Stop the old server first (Ctrl+C). Back up the complete V7 folder and copy
the V8 source files over the V7 folder without deleting any .sqlite3 files.
Do not delete the SQLite tracking database to reset an unknown order.
Start as before and reconnect the matching real account. A read-only
background monitor checks logged orders using client order ID and actual
exchange fills. It continues even when the scanner is stopped, while Real
mode is connected and the app stays running. The monitor is started by
python app.py (the supported localhost run command).

Signal history and journal now show actual entry fill, planned SL/target,
exit fill, trade outcome and matched net USD P&L. Excel includes these
columns plus gross P&L and commissions. Real P&L uses actual linear USD
fills minus reported commissions, excluding funding and other wallet
charges. Wallet-level daily loss remains separate. Exit attribution
requires an identifiable flat-to-flat fill cycle with position-after
metadata, no unrelated additions/reversals, and a verified closing order
type. Ambiguous or incomplete evidence stays unverified; no price-based
guesses. Older V7 trades can be recovered only when the original local
order and account context rows remain available and Delta returns enough
history. Legacy signals without matching order context are not attributed.
Polling is batched and may take time, especially for larger histories.

Known closed/cancelled prior entries no longer require stale bracket
prices once the contract is verified flat with no working orders.
Open positions/orders still block subsequent entry until a later fresh
signal. Read-only/pre-submission checks that fail skip the signal and
recheck on future signals, with the reason displayed; the configured
daily loss block and unknown submission outcome still stop the algo.
Never automatically retry an uncertain POST. No strategy gates changed.
All real trades require the same existing explicit Start Algo confirmation.

Validation: 31 offline mocked/synthetic tests, including real fill matching
and closed-order continuation, plus Python and dashboard JavaScript syntax
checks. No actual Delta API credentials or live trades were used in testing.

## V9 — Sidebar Algo Dashboard

Back up your complete V8 folder, stop the running process, and extract the
new source files into that same folder, replacing source files but retaining
every existing SQLite database. Do not run two instances or delete tracking
records. Reconnect your API after starting.

The sidebar now has Overview, Real Account, Demo Account, Trading Setup,
Manual Order, Trades and Download Trades. Navigating does not change modes,
stop the scanner or place an order. Activating a different account mode
requires confirmation; the existing V8 single active mode behavior remains.
Switching modes stops the scanner, but does not cancel existing orders.
Stop Algo is accessible in the top bar. Use Signal opens the manual ticket.

Overview shows today's local real and demo records separately. Trades
supports Today, Yesterday and any saved date, and mode filters. Real
summaries explicitly cover all locally saved real accounts on this
single-operator installation; the account ID is in the table. Figures
are verified closed-trade net fill P&L excluding funding/other charges.
They are not unrealized or full wallet P&L. Real data is last saved if
the real account is disconnected or Demo mode is selected. Unverified
orders and results are not invented. Historical trade rows show their
latest saved state, not a historical as-of state.

Download Trades supports any inclusive past/current IST date range with
Today, Yesterday and Last 7 days shortcuts, including Real and Demo tabs
in one workbook. Existing single-day API remains supported.
Only locally retained records are available. No strategy, entry/exit,
leverage or risk limit algorithm was changed in V9.

Verification: all 33 Python offline tests and the mocked DOM UI test
(`node test_ui_v9.js`) passed, plus HTML ID audit and JS/Python syntax
checks. Excel workbook tested with openpyxl. Full browser visual/runtime
test unavailable in this build environment because the installed Chromium
launcher has no browser executable. Flask/requests and live Delta
credentials are not available in the build environment; no live trades
were used to test V9.

## V10 — Render demo deployment + environment configuration

Use a fresh folder for this deployment. V9 user's local SQLite data should be
backed up rather than uploaded into Git. V10 stores hosted profile data under
`KAIROS_DATA_DIR/virtual` or `KAIROS_DATA_DIR/testnet`; the two never share
order tracking files. For plain V9-style local operation set
`KAIROS_PROFILE=local` and preserve the existing local SQLite files.

### Two demo profiles (never real trading on Render)
1. **virtual** (default Render Blueprint): existing local virtual broker using
   the public Delta India market feeds. Does not need a private key or allowlist.
   All production private API requests and Real mode are blocked. This is
   simulated execution; it does not send an order to Delta.
2. **testnet**: uses only official Delta India testnet REST
   (https://cdn-ind.testnet.deltaex.org) and testnet public WebSocket. Put the
   actual **demo-account** key/secret into DEMO_DELTA_API_KEY and
   DEMO_DELTA_API_SECRET. The key is not submitted via the browser or changed
   during scanning. Production keys must not be used. Testnet authentication
   or trading may still require IP allowlisting, and the testnet market data
   differs from production. A failure blocks trading; no fallback to production.
   The testnet implementation was tested with mock responses, not with a
   real testnet account. Verify supported symbols and exchange behavior first.

Both profiles retain the existing strategy/risk rules. The overview offers
Today / All saved trades, verified net P&L, number of wins/losses, win rate
(positive net P&L trades / verified closed trades), and profit factor (sum of
positive net trade P&L / absolute sum of negative net trade P&L). The factor
is blank until there is a losing closed trade. Funding is excluded from trade
P&L. The workbook contains these metrics for the chosen date range.

### Local environment file
The V11 package includes .env.example; copy it to .env only for a new local setup. Preserve any existing .env file. Fill your own
password (at least 6 characters; prefer a long random password). Do NOT share
or commit the filled .env. Use `git check-ignore .env` and check
`git status --short` before pushing. If a key was previously committed,
revoke it and issue a new one. Username remains harshgau01.

### Render deployment (one instance only)
Use a private GitHub repository. Push only source files, requirements.txt,
render.yaml, .env.example and .gitignore. In Render, create a Blueprint
from the repository (render.yaml specifies a paid Starter web service +
1 GB persistent disk; review the plan and charges before approving).
Set DASHBOARD_PASSWORD privately. Alternatively create a Python Web Service:
Build Command: pip install -r requirements.txt
Start Command: python app.py
Health check: /healthz
Disk mount path: /var/data (paid service; 1 GB)
Environment: KAIROS_PROFILE=virtual, KAIROS_DATA_DIR=/var/data,
DASHBOARD_PASSWORD=<your strong password>, DEMO_AUTOSTART=false
On the service Environment page, add testnet key/secret only if choosing
KAIROS_PROFILE=testnet. Do not set any production API key on Render.
The app uses a single Waitress process, listens on Render PORT, and starts
the appropriate demo account without browser credential input. A local
Run uses 127.0.0.1:5000. Do not use multiple server processes or replicas.

Render free Web Services sleep after 15 minutes without inbound traffic
and do not support persistent disks. That means algo scanning can stop and
SQLite history can be lost on restarts or redeploys. Free is suitable for
short interactive tests only, not a reliable 24/7 experiment. For a free
manual deployment omit KAIROS_DATA_DIR=/var/data and the disk/Starter
Blueprint configuration. Export results regularly. Paid service/disk still
does not guarantee uninterrupted exchange connectivity. Never use artificial
keep-alive traffic to circumvent plan limits.

### Start or restart automatic demo
By default DEMO_AUTOSTART=false. Open the dashboard, select your own setup
and click Start Algo once. Server processing does not require the dashboard
tab to remain open while the server stays up. It stops on app restart,
explicit stop or safety block.
For automatic startup on each deployment/restart, set DEMO_AUTOSTART=true
and fill all DEMO_SYMBOL, DEMO_TFS (comma-separated minutes),
DEMO_QTY, DEMO_LEVERAGE, DEMO_DAILY_LOSS, DEMO_RR (1, 1.5, 2, 5),
DEMO_SL_RULE (signal, previous, percent) and DEMO_SL_PCT only for percent.
No settings are guessed. Existing daily risk checks and duplicate claims
apply. To prevent automatic restart after clicking Stop Algo, set
DEMO_AUTOSTART=false in Render. Stopping the algo does not cancel existing
orders/positions. Missed ticks during downtime are not reconstructed.
If the testnet connection fails, check demo API credentials and exchange IP
rules; for the virtual profile no private key is needed.

Official references:
- https://docs.delta.exchange/ (production vs testnet APIs and IP allowlisting)
- https://render.com/docs/free
- https://render.com/docs/disks
- https://render.com/docs/configure-environment-variables

Checks: 41 offline test cases (some inherited fixtures repeat), including
host-environment separation, direct private request block, fixed testnet
URL/key, explicit startup settings, profit factor, and testnet report labels.
Mocked UI and syntax tests also passed. No actual Render deployment or
authenticated Delta calls were performed; a live public feed or testnet
API response was not verified here.

## V11 — Consistent dashboard password setup
All profiles now accept a configured password of at least six characters.
No password is bundled or defaulted. The same validation is used at startup
and for every authenticated route. Missing/short configuration starts only
the locked server with clear setup guidance; hosted auto-trading is not
started. Configure DASHBOARD_PASSWORD in Render Environment, save/redeploy,
then log in as harshgau01 using the chosen password. For localhost, the
terminal environment overrides a local .env value. A six-character
password is supported by request but is weak for public deployment; use a
long random password when possible. Never reuse 123456 or an exposed API
secret as a public password. Render TLS still protects transport; do not
share the URL with untrusted users. Hosted login uses a single-account
cooldown after six rejected credential submissions in a 60-second window.
The cooldown lasts 60 seconds and can temporarily affect all clients; it
resets on process restart. This is not a complete production auth system.
The health check remains public and does not expose account or trading data.
All trade logic and demo-only hosting restrictions remain unchanged.

## V12 — localhost Real Algo start diagnostics

- Start errors are visible next to Start Algo and remain visible during scanner polling, with the failing preflight stage. The terminal also logs the sanitized reason.
- Scan only can collect public market data even when private account verification fails; it does not place orders or save unverified risk settings.
- Real orders still require successful risk and exchange checks. No guard is bypassed. Unknown previous-order outcomes must be verified before submitting a new order.
- Local Windows PowerShell: stop the previous process (Ctrl+C), extract the update into the existing project folder without removing .env or SQLite files, then run:
  `$env:KAIROS_PROFILE="local"` followed by `python app.py`. Refresh the browser and reconnect.
- Tests use mock exchange responses, never real orders. An account-specific API failure still needs diagnosis using the displayed error.

## V13 — wallet transaction ID compatibility

Delta's Transaction schema (https://docs.delta.exchange/#transaction) marks id optional and defines balance as the net balance after the transaction. When any ledger record lacks id, validate all records' amount, balance, asset, time and transaction type, reject ambiguous duplicates, and verify the continuous wallet balance chain before using realized P&L. No ledger rows are ignored. At the same timestamp, apply debits first for conservative limit enforcement. Daily blocks remain persisted; do not delete risk databases. Incomplete or inconsistent wallet data still blocks new real orders. Tested with synthetic wallet responses, not the user's live account.

## V14 — previous order lookup recovery

On Delta order_not_found for a client order ID, first try a verified saved exchange order ID, then matching closed/cancelled order history with pagination. Only exact client ID, account, symbol, side, quantity and (when available) product ID matches are accepted. A terminal entry releases tracking only after exchange positions and active orders confirm no exposure. The saved trade history and daily loss controls are not deleted. If the order cannot be found or verified, new orders stay blocked and the dashboard shows the reference suffix for exchange review. This update uses simulated API tests; no live account access or order submission was performed.

## V15 — daily-loss pause and next-day resume

If the already-started automatic worker detects the daily realized-loss guard has blocked a new entry, it remains armed but pauses all entries until the next midnight IST. The UI indicates Daily loss pause. On/after that boundary, it discards previously closed signals and waits for a fresh 7/7 close; standard wallet, order, position and leverage checks still run before every submission. Stop, disconnect, mode switch, process shutdown, scanner termination and unverified order submission outcomes do not auto-resume. This feature requires the process, scanner and connection to remain alive. If the daily loss is already breached when pressing Start, startup remains blocked rather than arming for tomorrow. Guard is based on realized ledger data, not a guaranteed account-loss ceiling; existing orders are not canceled. Strategy and single-contract exposure rules are unchanged. Synthetic worker tests cover midnight pause, fresh signal only and Stop preventing resume.

## V16 — Render virtual demo dashboard

Render now uses the virtual public-market simulator even if a legacy KAIROS_PROFILE=testnet is still set. A production/local profile on Render remains explicitly rejected. Outside Render, the previous profiles are unchanged. In virtual mode the familiar Real Account sidebar tab is visible but information-only: it never displays the API credentials form or enables live orders. The Demo Account, Trading Setup, Manual Order, Trades and Download Trades retain the localhost layout. The hosted footer identifies Render. Set KAIROS_PROFILE=virtual and remove DEMO_DELTA_API_KEY and DEMO_DELTA_API_SECRET from the Render environment; no authenticated exchange calls are required. Existing testnet records are not migrated into the virtual database. Daily loss pause/resume and strategy remain unchanged. Tests use mocked networking; actual Render deployment and market connectivity have not been tested here.

## V17 — hosted demo connection initialization

Bind the hosted virtual demo wallet before opening the web server listener. The existing background startup uses the same idempotent binding rather than stopping and resetting the scanner. An explicit Start Algo or Scan only click also rebinds a missing hosted virtual wallet before risk preflight. Real/local accounts never reconnect implicitly. No API key or private exchange call is needed in the virtual profile. All existing risk checks, single-position rules and daily-loss pause/resume remain active. Keep one Render instance and use python app.py. Tests simulate startup and route behavior; actual Render account state, redeploy and live market connectivity are not independently verified.
