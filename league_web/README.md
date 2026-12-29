# Public league website

Run from the repository root (Python 3.14):

```powershell
python -m pip install -r league_web/requirements.txt
python -m league_web.server
```

The production entry point is `main.py`: it starts both the Discord bot and the
website in the same process, managed by the existing `leaguebot.service`.
The standalone command above is for website-only development; do not run it
alongside the combined service on the same port.

### Existing Ubuntu systemd service

Keep the existing unit with:

```ini
WorkingDirectory=/home/ubuntu/league-bot
ExecStart=/home/ubuntu/league-bot/venv/bin/python /home/ubuntu/league-bot/main.py
```

After deploying the updated code:

```bash
cd ~/league-bot
venv/bin/python -m pip install -r league_web/requirements.txt
sudo systemctl restart leaguebot.service
sudo systemctl status leaguebot.service --no-pager
curl --fail --silent --show-error http://127.0.0.1:7030/api/league
```

If you previously installed the separate service, run
`sudo systemctl disable --now leagueweb.service` before restarting leaguebot.
No unit edit or daemon-reload is required when the existing ExecStart points to
main.py. Systemd's pager may display that long line ending in `>`; inspect it
without truncation using `sudo systemctl cat --no-pager leaguebot.service`.

Look for `League website started at http://127.0.0.1:7030` in `bot_error.log`.
The HTTP listener opens before Discord login; bind/startup failures stop the
process rather than leaving an apparently healthy bot with no website. Both
HTTP and Discord close on shutdown. SIGTERM from systemd is handled gracefully.

`LEAGUE_WEB_PORT` changes the port, and `LEAGUE_DATA_DIR` selects the shared data
directory. The website binds only to loopback. Point the Cloudflare Tunnel at
`http://127.0.0.1:7030` on the VPS. In a Windows browser, `127.0.0.1` refers to
Windows; use the public hostname or an SSH port forward to view the VPS.

The default data path is resolved from the installed repository: on this VPS it
is `/home/ubuntu/league-bot/data`. Both bot and website now use **only league.db**
for operational state. Set the same `LEAGUE_DATA_DIR` on both processes if needed.

Before first deployment of the unified SQL version, stop both old processes,
deploy the code, and run `venv/bin/python -m league_storage` from `~/league-bot`.
Check the migration row counts, then start `leaguebot.service`. The migration
backs up the existing SQLite database as `league.before-unified-sql.db`, imports
legacy JSON once and retains the originals untouched. Future restarts ignore
those files. Do not run the old JSON-writing bot alongside the new version.
See the repository README for the complete migration notes.

The app reads fixtures, submissions, stats links, standings and season membership
from SQLite in one read-only transaction per report. Startup can initialize the
database; HTTP requests cannot change it. Fixture IDs and agreed dates come from
the stored rows rather than regenerated configuration IDs. A missing/unmigrated
database returns an error, not a fabricated empty season. Test matches have no
public fixture and are excluded. Admin standings adjustments are retained.
Ordering matches the bot: maps won, difference, wins, fewer losses, then clan name
descending. Unconfirmed scores and private Discord IDs are not published.

The rulebook remains `rulebook.json`; it is not stored in SQL.

The calendar displays agreed kickoff times in UTC; unscheduled fixtures appear
below it with their round windows. Played matches awaiting scores remain visible
in Results. Browser data refreshes every minute while the page is visible.

## Branding and rules

The site is branded The Allied Front without a visible season number. `league_config.py` provides the
league name and season number in the public report.
`static/league-logo.png` uses `ChatGPT Image Sep 20, 2026, 05_45_39 PM.png`.
`static/hero.png` uses `file_00000000f85082109a2a51b3e46eaa15.png`.
The theme uses red `#C02B10` with lighter red for readable small text. Clan logos in
`static/clans/` are copied from the bot's `cogs/clan_logos/` assets and appear in
standings and fixture/result rows.

The Rulebook tab displays the supplied Season 3 rules image directly, scaled to
fit the screen. Clicking the poster opens the original at full size.
`rulebook.json` selects the image with its `poster` field and controls publication
with `published`. The original is copied unchanged from
`data/Allied Front Rules S3_page-0001.jpg` to
`static/allied-front-rules-s3.jpg`.

Deploy `rulebook.json`, `static/app.js`, `static/app.css` and
`static/allied-front-rules-s3.jpg` together.

## Cloudflare entry challenge (required before public launch)

This is prepared for the same Cloudflare Tunnel arrangement as hllfrontline.com.
The challenge is enforced at Cloudflare, not simulated with a frontend checkbox.

1. On the host running the bot and this service, add a published application route
   to the existing remotely managed Cloudflare Tunnel: the chosen league hostname
   points to `http://127.0.0.1:7030`. If the connector is in a container, configure
   its networking so it can reach the host loopback service.
2. In that hostname's Cloudflare zone, create a WAF custom rule in the
   `http_request_firewall_custom` phase. Use the concrete rule template in
   `cloudflare-rule.json`, replacing `league.example.com` with the chosen hostname.
   Add it as a rule to the existing ruleset; do not replace other existing rules.
3. Use the **Managed Challenge** action. The hostname-only expression covers
   the page, assets and API. Do not exempt `/api/league`: that would bypass entry
   protection for the public data. Check that earlier Skip rules do not skip it.
4. Enable Always Use HTTPS, set Challenge Passage (for example 30 minutes), and
   keep the origin private behind the tunnel. Do not forward port 7030 publicly.
5. Test from a fresh browser session at the real hostname, confirm the edge rule
   is evaluated, then verify all tabs and API refresh work after clearance. Test
   again after clearance expires; Refresh/reload guidance handles challenge HTML
   returned to a background API request. Managed Challenge may pass legitimate
   visitors automatically rather than always showing an interactive puzzle.

This repository does not activate a Cloudflare rule: a hostname and account access
are required. Localhost intentionally has no challenge. Do not claim production
entry protection is active until the edge rule is deployed and checked.

Cloudflare references:
- https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/create-custom-rule/
- https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/challenge-passage/

## Validation

```powershell
python -m unittest discover -s tests -p test_league_web.py
```

Run the complete migration and bot regression suite with
`python -m unittest discover -s tests`. With Playwright and Edge installed,
`python tests/browser_sql_league.py` checks an isolated SQLite-backed season,
including a confirmed result and dated calendar event, on desktop and mobile.
It does not modify production data.


## Player leaderboard

Tab 06 includes searchable and sortable combat, specialist and HLL Records
tables. The default is season kills. The /api/league endpoint also accepts one
of week=07/12/2026, month=2026-12 or round=2. Only aggregate results and display
names reach the player tables. Weapon breakdowns and T17 IDs remain internal.

The player leaderboard uses the stats links attached to confirmed
current-season fixtures. CRCON `/games/<id>` and Bifrost `/hll/<map>/<uuid>`
(with or without `/crcon`) are supported. Player IDs join records across providers;
display names are not used as identity. Tied kill totals share a rank.

The website service imports in the background on startup and checks every five
minutes. Successful exports are refreshed daily; failures retry after 15 minutes.
No external requests are made while serving a page. `player_stat_imports` and
`player_match_stats` are created automatically inside the existing `data/league.db`.
No new JSON files or manual migration commands are needed. Deploy the Python files
as well as static assets, then restart `leaguebot.service`.

The page reports imported/confirmed coverage, missing links and duplicate links.
Unsupported or unavailable links remain unimported. Failed refreshes retain the
last successful totals and show a stale-data notice. Corrected links and revoked
confirmations are excluded from totals immediately; repeated imports replace rows.
One export linked to multiple fixtures is excluded until the links are corrected.
A previously archived fixture can still use its saved totals if its URL disappears.
The first successful refresh stores weapon counts, scores and the recorded match
time in league_exports. Older kills remain available if that backfill fails.

Each fixture currently supplies one stats link, covering one map. Multi-map match
support requires storing a link for each map; the current coverage counts imported
fixture links, not a verification that every map in a series has been supplied.
Clan attribution is omitted because exports identify sides, not reliably league clans.
K/D uses total kills divided by total deaths (dash when deaths are zero).

Import URLs must resolve to public addresses. Redirects are disabled, downloads
are limited to 8 MiB and requests time out after 30 seconds. Import failures are
logged with `Player stats import failed`; fix the source link/export and the next
retry will import it.


## Season 2 archive and October Season 3 rollover

The July 20-September 27 competition was previously labelled `2026-s3` in SQL.
The rollover corrects it to `2026-s2`, retaining its division membership, standings,
fixtures, results and imported player stats. Trophy Room reads these archived tables.
Historical names and division assignments are preserved exactly as stored.

Stop the bot **before deploying this update**, deploy the full repository code and
assets (preserve the VPS `.env` and `data/league.db`), then run on the VPS:

```bash
cd ~/league-bot
venv/bin/python -m season_rollover
venv/bin/python -m season_rollover --apply
```

The first command previews the change. The second creates
`data/league.before-season3-october-2026.db`, archives the old competition in a
transaction, and initializes 20 fresh fixtures and zero standings for October 5
through December 13. Restart only after the command completes successfully:

```bash
sudo systemctl start leaguebot.service
```

Rerunning rollover after success does not reset new results. Normal startup refuses
to mix the old July season with the new configuration until rollover has completed.
Organiser threads and streamer requests are removed from active tracking but retained
in archive SQL namespaces. Existing board message IDs are reused. Old Discord threads
are not deleted. On first board refresh the bot scans its latest 500 channel messages,
recovers missing round-message IDs and deletes only duplicate bot control-board posts;
it requires Read Message History access. Round refreshes are serialized.

New clans: SoV (`1545832802010800239`, `:SoV:`), 50A
(`1552446051926147102`, `:50a:`). ZR48 retains role `1462558355166986261`
and the existing `:48th:` emoji and logo. PG60 and 7CIE are excluded from the new
roster. Optional new logo files are `SoV.png` and `50A.png` in both
`cogs/clan_logos/` and `league_web/static/clans/`.
