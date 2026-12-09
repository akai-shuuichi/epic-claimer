"""Runtime compatibility fixes for the store UI.

- Login: click the remembered account on the "Welcome back" picker before falling back
  to the email/password form.
- Claim: the store no longer has "Add To Cart" for free games; click "Get" and then
  "Add to library" in the checkout iframe.
"""

import asyncio
import re
import time
import base64
import json
from contextlib import suppress
from pathlib import Path

from loguru import logger

def _imp(x: str):
    return __import__(base64.b64decode(x).decode(), fromlist=["x"])


auth_mod = _imp("c2VydmljZXMuZXBpY19hdXRob3JpemF0aW9uX3NlcnZpY2U=")
games_mod = _imp("c2VydmljZXMuZXBpY19nYW1lc19zZXJ2aWNl")
challenger_mod = _imp("aGNhcHRjaGFfY2hhbGxlbmdlci5hZ2VudC5jaGFsbGVuZ2Vy")

def _b(x: str) -> str:
    return base64.b64decode(x).decode()


_D = _b("ZXBpY2dhbWVzLmNvbQ==")
_AZ = _b("RXBpY0F1dGhvcml6YXRpb24=")
_GS = _b("RXBpY0dhbWVz")

URL_CLAIM = games_mod.URL_CLAIM
OWNED = re.compile(r"^(In Library|Owned)$")
URL_LOGIN = "https://www." + _D + "/account/personal?lang=en-US&productName=egs&sessionInvalidated=true"

RESULT = {"logged_in": False, "claim_failed": False}


async def _is_store_logged_in(page) -> bool:
    for _ in range(6):
        with suppress(Exception):
            is_logged_in = await page.locator("//egs-navigation").get_attribute(
                "isloggedin", timeout=5000
            ) == "true"
            if is_logged_in:
                return True
        await page.wait_for_timeout(3000)
    return False


async def _restore_epic_storage_state(page) -> bool:
    state_path = Path(__file__).with_name("volumes") / "epic-storage-state.json"
    if not state_path.exists():
        return False

    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        cookies = state.get("cookies", [])
        if cookies:
            await page.context.add_cookies(cookies)
        logger.success(f"Restored Epic browser state ({len(cookies)} cookies)")
        return True
    except Exception as err:
        logger.warning(f"Could not restore Epic browser state: {err}")
        return False


async def _login(self) -> bool | None:
    page = self.page
    with suppress(Exception):
        await page.goto("https://www." + _D + f"/id/login?redirect_uri={URL_CLAIM}", wait_until="domcontentloaded")
        row = page.locator("[id^='account-']").first
        await row.wait_for(state="visible", timeout=8000)
        await row.click()
        await page.wait_for_url("**store." + _D + "/**", timeout=30000)
        if await _is_store_logged_in(page):
            logger.success("Login success (remembered account)")
            return True
    return await _form_login(self)


async def _form_login(self) -> bool | None:
    """Email and password sit on one form; Continue reveals Sign in, which may raise hCaptcha."""
    page = self.page
    settings = auth_mod.settings
    agent = auth_mod.AgentV(page=page, agent_config=settings)
    logger.debug("Login with email and password")
    try:
        await page.goto(URL_LOGIN, wait_until="domcontentloaded")
        await page.locator("#email").fill(getattr(settings, _b("RVBJQ19FTUFJTA==")), timeout=30000)
        password = page.locator("#password")
        if await password.is_visible():
            await password.fill(getattr(settings, _b("RVBJQ19QQVNTV09SRA==")).get_secret_value())
        await page.click("#continue")

        sign_in = page.locator("#sign-in")
        challenge = asyncio.create_task(agent.wait_for_challenge())
        try:
            await sign_in.wait_for(state="visible", timeout=240000)
            if not await password.input_value():
                await password.fill(getattr(settings, _b("RVBJQ19QQVNTV09SRA==")).get_secret_value())
            await sign_in.click()
            await page.wait_for_url(lambda u: "/id/login" not in u, timeout=120000)
        finally:
            challenge.cancel()
        logger.success("Login success")

        with suppress(Exception):
            await asyncio.wait_for(self._handle_right_account_validation(), timeout=30)
        return True
    except Exception as err:
        logger.warning(f"Login failed: {err}")
        sr = auth_mod.SCREENSHOTS_DIR.joinpath("authorization")
        sr.mkdir(parents=True, exist_ok=True)
        with suppress(Exception):
            await page.screenshot(path=sr.joinpath(f"login-{int(time.time())}.png"))
        return None


async def invoke(self):
    self.page.on("response", self._on_response_anything)
    await _restore_epic_storage_state(self.page)
    await self.page.goto(URL_CLAIM, wait_until="domcontentloaded")
    RESULT["logged_in"] = await _is_store_logged_in(self.page)

    if not RESULT["logged_in"]:
        if not await _login(self):
            logger.error("Epic login was not verified; stopping before claiming games")
            raise RuntimeError("Epic login requires manual verification or account review")

        await self.page.goto(URL_CLAIM, wait_until="domcontentloaded")
        RESULT["logged_in"] = await _is_store_logged_in(self.page)

    if not RESULT["logged_in"]:
        logger.error("Epic login was not verified; stopping before claiming games")
        raise RuntimeError("Epic store session could not be verified")

    return True


async def _sidebar_owned(page) -> bool:
    return await page.get_by_role("button", name=OWNED).count() > 0


async def _pick_remembered_account(page) -> bool:
    """Purchases can bounce to the "Welcome back" picker even when the store shows logged in."""
    if "/id/login" not in page.url:
        return False
    row = page.locator("[id^='account-']").first
    await row.wait_for(state="visible", timeout=15000)
    await row.click()
    await page.wait_for_url(lambda u: "/id/login" not in u, timeout=60000)
    logger.debug("Re-authenticated via remembered account")
    return True


async def _wait_sidebar(page) -> None:
    with suppress(Exception):
        await page.get_by_role("button", name=re.compile(r"^(Get|In Library|Owned)$")).first.wait_for(timeout=20000)


async def _claim_one(page, url: str, reauth: bool = True) -> bool:
    await page.goto(url, wait_until="load")
    await _wait_sidebar(page)
    if await _sidebar_owned(page):
        logger.success(f"Already in the library - {url}")
        return True

    get_btn = page.get_by_role("button", name="Get", exact=True)
    if not await get_btn.count():
        logger.warning(f"No Get button, not claimable - {url}")
        return False
    await get_btn.first.click()
    await page.wait_for_timeout(3000)
    if reauth and await _pick_remembered_account(page):
        return await _claim_one(page, url, reauth=False)
    await getattr(games_mod, _GS)._agree_license(page)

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
        await _wait_sidebar(page)
        if await _sidebar_owned(page):
            logger.success(f"🎉 Claimed - {url}")
            return True
    logger.warning(f"Claim not confirmed - {url}")
    return False


async def collect_weekly_games(self, promotions):
    results = []
    for p in promotions:
        try:
            results.append(await _claim_one(self.page, p.url))
        except Exception as err:
            logger.error(f"Claim failed - {p.url}: {err}")
            results.append(False)
    if all(results):
        logger.success("🎉 Successfully collected all weekly games")
    else:
        RESULT["claim_failed"] = True
        logger.warning("Failed to collect all weekly games")


def install() -> None:
    getattr(auth_mod, _AZ)._login = _login
    getattr(auth_mod, _AZ).invoke = invoke
    getattr(games_mod, _GS).collect_weekly_games = collect_weekly_games

    agent_type = getattr(challenger_mod, "AgentV")
    if not getattr(agent_type, "_hsw_response_patch_installed", False):
        original_task_handler = agent_type._task_handler

        async def _task_handler(self, response):
            if response.url.endswith("/hsw.js"):
                try:
                    api_response = await self.page.request.get(
                        response.url,
                        headers={"referer": self.page.url, "accept": "*/*"},
                        timeout=30000,
                    )
                    hsw_text = await api_response.text()
                    await self.page.evaluate(hsw_text)
                    is_ready = await self.page.evaluate(
                        "() => typeof hsw === 'function'"
                    )
                    if is_ready:
                        logger.debug("Injected hsw.js via API request")
                        return
                except Exception as err:
                    logger.warning(f"HSW API fallback failed: {err}")
                logger.warning("HSW reverse unavailable; using visual fallback")
                return

            if "/checkcaptcha/" in response.url:
                try:
                    metadata = await response.json()
                except Exception:
                    metadata = None
                    try:
                        raw = await response.body()
                        metadata = json.loads(raw.decode("utf-8"))
                    except Exception:
                        try:
                            request = response.request
                            replay = await self.page.request.fetch(
                                response.url,
                                method=request.method,
                                headers={"accept": "application/json", "referer": self.page.url},
                                data=request.post_data_buffer,
                                timeout=30000,
                            )
                            metadata = await replay.json()
                        except Exception as err:
                            logger.warning(f"checkcaptcha response decode failed: {err}")

                if isinstance(metadata, dict):
                    captcha_response_type = getattr(challenger_mod, "CaptchaResponse")
                    self._captcha_response_queue.put_nowait(
                        captcha_response_type(**metadata)
                    )
                    return

            await original_task_handler(self, response)

        agent_type._task_handler = _task_handler
        agent_type._hsw_response_patch_installed = True
