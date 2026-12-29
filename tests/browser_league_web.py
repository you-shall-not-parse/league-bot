"""Optional browser smoke test: start the site, install Playwright, then run this file."""
import asyncio
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from playwright.async_api import async_playwright, expect


async def main(base_url="http://127.0.0.1:7030"):
    output = Path(tempfile.gettempdir()) / "allied-front-previews"
    output.mkdir(exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 1100})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        async def navigate(section):
            if await page.locator('#nav-toggle').get_attribute('aria-expanded') == 'false':
                await page.locator('#nav-toggle').click()
            await page.locator(f'.tabs a[href="#{section}"]').click()
            await expect(page.locator('.season-art')).to_have_attribute('src', f'/assets/season4/{section}.webp')
            await page.locator('.season-art').evaluate('img => img.decode()')
            if page.viewport_size["width"] <= 1080:
                await expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded', 'false')

        await page.goto(base_url, wait_until="networkidle")
        report = await (await page.request.get(base_url.rstrip("/") + "/api/league")).json()
        await page.locator("table").first.wait_for()
        assert await page.locator("tbody tr").count() == 10
        await expect(page).to_have_title("The Allied Front")
        await expect(page.locator("tbody .clan-logo")).to_have_count(sum(r["name"] in report["clan_logos"] for d in report["divisions"] for r in d["rows"]))
        await page.wait_for_function("Array.from(document.querySelectorAll('.league-logo, .clan-logo')).every(img => img.complete && img.naturalWidth > 0)")
        for removed in ("SEASON 3", "Season 3", "PUBLIC LEAGUE BOARD", "COMMUNITY COMPETITION", "Follow the campaign.", "Independent community league"):
            await expect(page.locator("body")).not_to_contain_text(removed)
        await expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded', 'true')
        await page.locator('#nav-toggle').click()
        await expect(page.locator('#hub-nav')).to_have_attribute('inert', '')
        await page.locator('#nav-toggle').click()
        await page.evaluate('document.fonts.ready')
        await page.screenshot(path=str(output / "preview-desktop.png"), full_page=True, animations="disabled")
        await navigate('fixtures')
        upcoming = [f for f in report['fixtures'] if f['status'] not in
                    ('confirmed', 'disputed', 'score_submitted', 'played_awaiting_score')]
        await expect(page.locator('.tabs a[href="#results"] span')).to_have_text('Results')
        await expect(page.locator(".match")).to_have_count(len(upcoming))
        await expect(page.locator('.match .score')).to_have_count(0)
        await page.locator("#division").select_option("Allied Division")
        await expect(page.locator(".match")).to_have_count(sum(f["division"] == "Allied Division" for f in upcoming))
        await page.locator("#round").select_option("1")
        await expect(page.locator(".match")).to_have_count(sum(f["division"] == "Allied Division" and f["round"] == 1 for f in upcoming))
        await page.locator("#query").fill("OFIN")
        await expect(page.locator(".match")).to_have_count(sum(f["division"] == "Allied Division" and f["round"] == 1 and "OFIN" in (f["a"], f["b"]) for f in upcoming))
        await page.locator("#calendar-view").click()
        await expect(page.locator(".day")).to_have_count(42)
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        dated = [f for f in report["fixtures"] if f["division"] == "Allied Division" and f["round"] == 1
                 and "OFIN" in (f["a"], f["b"]) and (f.get("scheduled_at") or "").startswith(month)]
        if dated:
            await expect(page.locator(".calendar-event")).to_have_count(len(dated))
            await expect(page.locator(".calendar-event").first).to_contain_text("OFIN")
        label = await page.locator(".calendar-bar h3").inner_text()
        await page.locator("#next").click()
        await expect(page.locator(".calendar-bar h3")).not_to_have_text(label)
        await navigate('results')
        results = [f for f in report["fixtures"] if f["division"] == "Allied Division" and f["round"] == 1
                   and "OFIN" in (f["a"], f["b"]) and f["status"] in ("confirmed", "disputed", "score_submitted", "played_awaiting_score")]
        if results:
            await expect(page.locator(".match")).to_have_count(len(results))
            for result in results:
                if result["status"] == "confirmed":
                    await expect(page.locator(".score")).to_contain_text(f'{result["score_a"]} : {result["score_b"]}')
        else:
            await expect(page.locator("#content")).to_contain_text("No played matches")
        await navigate('rulebook')
        if report['rulebook']['published']:
            await expect(page.locator(".rulebook-poster img")).to_be_visible()
        else:
            await expect(page.locator("#content")).to_contain_text("not been published")
        await navigate('leaderboard')
        await expect(page.locator('h2')).to_have_text('Player Leaderboard')
        board = report.get('player_leaderboard', {})
        if board.get('rows'):
            await expect(page.locator('.player-table tbody tr')).to_have_count(len(board['rows']))
            await expect(page.locator('.player-table tbody tr').first).to_contain_text(board['rows'][0]['name'])
            await expect(page.locator('.leaderboard-coverage')).to_contain_text(f"{board['imported']} of {board['confirmed']}")
            await expect(page.locator('.combat-awards article')).to_have_count(len(board["top_weapons"])+1)
            await expect(page.locator('.combat-awards article').last).to_contain_text('Matches played')
            await page.locator('.award-section').screenshot(path=str(output / 'combat.png'))
            await page.locator('[data-group="Specialists"]').click()
            await expect(page.locator('.player-table')).to_contain_text('Artillery')
            await page.locator('[data-sort="vehicles_destroyed"]').click()
            await page.locator('[data-group="HLL Records"]').click()
            await expect(page.locator('.player-table')).to_contain_text('Infantry ELO')
            await expect(page.locator('.improvements article')).to_have_count(3)
            await page.locator('.award-section').screenshot(path=str(output / 'improved.png'))
            if any((r.get('hscore_gain') or 0)>0 for r in board['rows']):
                await page.locator('.improvements article').first.locator('button').first.click()
                await expect(page.locator('#board-search')).not_to_have_value('')
                await page.locator('#board-search').fill('')
            await page.locator('[data-group="Combat"]').click()
            await page.locator('#board-search').fill(board['rows'][0]['name'])
            await expect(page.locator('.player-table tbody tr')).to_have_count(1)
            await page.locator('#board-search').fill('')
            await page.locator('#board-period').select_option('round')
            await expect(page.locator('.leaderboard-coverage')).to_contain_text('Round 1')
            await page.locator('#board-period').select_option('season')
            await expect(page.locator('.leaderboard-coverage')).to_contain_text('Season')
        await navigate('trophy-room')
        await expect(page.locator('.trophy-card')).to_have_count(3)
        await expect(page.locator('.trophy-card').first).to_contain_text('RMC')
        await expect(page.locator('.trophy-card').nth(1)).to_contain_text('HG')
        await expect(page.locator('.trophy-card').nth(1)).to_contain_text('Axis Division Champions')
        await expect(page.locator('.trophy-card').last).to_contain_text('7PD')
        await expect(page.locator('.trophy-card').last).to_contain_text('Allied Division Champions')
        if report.get('season_archives'):
            await expect(page.locator('.season-archive')).to_have_count(len(report['season_archives']))
            await expect(page.locator('.season-archive').first).to_contain_text('Season 2')
            await page.screenshot(path=str(output / 'preview-trophy-archive.png'), full_page=True)
        await page.reload(wait_until='networkidle')
        await expect(page.locator('.trophy-card')).to_have_count(3)
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.locator('#nav-toggle').click()
        await expect(page.locator('#nav-shade')).to_be_visible()
        await page.screenshot(path=str(output / "preview-menu.png"), animations="disabled")
        await page.keyboard.press('Escape')
        await expect(page.locator('#nav-shade')).to_be_hidden()
        await navigate('standings')
        await expect(page.locator("table")).to_have_count(2)
        await page.screenshot(path=str(output / "preview-mobile.png"), full_page=True, animations="disabled")
        assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        await expect(page.locator('#metrics')).to_have_count(0)
        await expect(page.locator('.hero .eyebrow')).to_have_count(0)
        await expect(page.locator('.brand small')).to_have_text('HELL LET LOOSE CONSOLE COMPETITION')
        for width in (390, 320):
            await page.set_viewport_size({"width": width, "height": 844})
            await navigate('results')
            for card in await page.locator('.match-teams').all():
                boxes = [await item.bounding_box() for item in await card.locator(':scope > span').all()]
                centers = [b['y'] + b['height']/2 for b in boxes]
                assert max(centers) - min(centers) < 2, boxes
                assert await card.evaluate('(el) => el.scrollWidth <= el.clientWidth')
            winners = [f['a'] if f['score_a'] > f['score_b'] else f['b'] for f in results
                       if f['status'] == 'confirmed' and f.get('score_a') is not None
                       and f.get('score_b') is not None and f['score_a'] != f['score_b']]
            for winner in winners:
                if winner in report.get('clan_logos', {}):
                    assert await page.locator('.winner-art').evaluate_all(
                        '(images, src) => images.some(img => img.getAttribute("src") === src)',
                        report['clan_logos'][winner])
            await page.screenshot(path=str(output / f'preview-results-{width}.png'), full_page=True)
            await navigate('fixtures')
            await page.locator('#calendar-view').click()
            await page.locator('#today').click()
            assert await page.locator('.calendar').evaluate('(el) => el.scrollWidth <= el.clientWidth')
            assert await page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            if dated:
                await page.locator('.calendar-event').first.click()
                await expect(page.locator('#calendar-detail .match')).to_have_count(len(dated))
                if dated[0].get("draw"):
                    assert "sides_decided_by" not in dated[0]["draw"]
                    details = page.locator('#calendar-detail .fixture-draw').first
                    for value in ("Foy", "WEST BEND", "Allies KRTS", "Axis OFIN", "Server host OFIN"):
                        await expect(details).to_contain_text(value)
            await page.screenshot(path=str(output / f'preview-calendar-{width}.png'), full_page=True)
        await navigate('leaderboard')
        assert await page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        await page.screenshot(path=str(output / 'preview-player-leaderboard-mobile.png'), full_page=True)
        await navigate('standings')
        await page.route("**/api/league", lambda route: route.fulfill(status=503, json={"error": "Unavailable"}))
        await page.locator("#refresh").click()
        await page.locator("#error").wait_for(state="visible")
        assert await page.locator("table").count() == 2
        assert not errors, errors
        print("PASS: desktop/mobile, six tabs, filters, calendar navigation, refresh failure; no JS errors.")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
