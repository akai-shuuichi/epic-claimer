"""Runtime fixes for epic-awesome-gamer against the current Epic Store UI.

- Login: click the remembered account on the "Welcome back" picker before falling back
  to the email/password form.
- Claim: the store no longer has "Add To Cart" for free games; click "Get" and then
  "Add to library" in the checkout iframe.
"""

import asyncio
import re
from contextlib import suppress

from loguru import logger

from services import epic_authorization_service as auth_mod
from services import epic_games_service as games_mod

URL_CLAIM = games_mod.URL_CLAIM
OWNED = re.compile(r"^(In Library|Owned)$")


async def _is_store_logged_in(page) -> bool:
    with suppress(Exception):
        return await page.locator("//egs-navigation").get_attribute("isloggedin", timeout=15000) == "true"
    return False


_orig_login = auth_mod.EpicAuthorization._login


async def _login(self) -> bool | None:
    page = self.page
    with suppress(Exception):
        await page.goto(f"https://www.epicgames.com/id/login?redirect_uri={URL_CLAIM}", wait_until="domcontentloaded")
        row = page.locator("[id^='account-']").first
        await row.wait_for(state="visible", timeout=8000)
        await row.click()
        await page.wait_for_url("**store.epicgames.com/**", timeout=30000)
        if await _is_store_logged_in(page):
            logger.success("Login success (remembered account)")
            return True
    return await _orig_login(self)


async def _sidebar_owned(page) -> bool:
    return await page.get_by_role("button", name=OWNED).count() > 0


async def _claim_one(page, url: str) -> bool:
    await page.goto(url, wait_until="load")
    await page.wait_for_timeout(3000)
    if await _sidebar_owned(page):
        logger.success(f"Already in the library - {url}")
        return True

    get_btn = page.get_by_role("button", name="Get", exact=True)
    if not await get_btn.count():
        logger.warning(f"No Get button, not claimable - {url}")
        return False
    await get_btn.first.click()
    await games_mod.EpicGames._agree_license(page)

    checkout = page.frame_locator("iframe[src*='/checkout']")
    add_btn = checkout.get_by_role("button", name=re.compile(r"Add to library|Place Order", re.I))
    await add_btn.first.wait_for(timeout=30000)
    await page.wait_for_timeout(2000)
    await add_btn.first.click()
    logger.debug(f"Clicked add to library - {url}")

    agent = games_mod.AgentV(page=page, agent_config=games_mod.settings)
    with suppress(Exception):
        await asyncio.wait_for(agent.wait_for_challenge(), timeout=90)

    for _ in range(6):
        await page.wait_for_timeout(5000)
        await page.goto(url, wait_until="load")
        await page.wait_for_timeout(3000)
        if await _sidebar_owned(page):
            logger.success(f"🎉 Claimed - {url}")
            return True
    logger.warning(f"Claim not confirmed - {url}")
    return False


async def collect_weekly_games(self, promotions):
    results = [await _claim_one(self.page, p.url) for p in promotions]
    if all(results):
        logger.success("🎉 Successfully collected all weekly games")
    else:
        logger.warning("Failed to collect all weekly games")


def install() -> None:
    auth_mod.EpicAuthorization._login = _login
    games_mod.EpicGames.collect_weekly_games = collect_weekly_games
