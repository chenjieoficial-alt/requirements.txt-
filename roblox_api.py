# roblox_api.py
import requests
import time
import logging
from config import Config

logger = logging.getLogger(__name__)


class RobloxAPI:
    def __init__(self, proxies=None):
        self.session = requests.Session()
        self.headers = Config.get_headers()
        self.csrf_token = None
        self.proxies = proxies
        self.cookie = None
        self.user_id = None
        if proxies:
            self.session.proxies = proxies

    def set_cookie(self, roblosecurity: str) -> bool:
        """Load .ROBLOSECURITY and validate it lives."""
        cookie = roblosecurity.strip()
        if cookie.startswith(".ROBLOSECURITY="):
            cookie = cookie.split("=", 1)[1]
        # keep full WARNING blob — Roblox expects the whole string
        self.cookie = cookie
        self.session.cookies.set(".ROBLOSECURITY", cookie, domain=".roblox.com")
        if not self.get_csrf_token():
            logger.error("CSRF failed — cookie dead or blocked")
            return False
        # confirm identity
        try:
            r = self.session.get(
                f"{Config.USERS_URL}/users/authenticated",
                headers=Config.get_headers(self.csrf_token),
                timeout=15,
            )
            if r.status_code == 200:
                data = r.json()
                self.user_id = data.get("id")
                logger.info(f"cookie live → userId={self.user_id} name={data.get('name')}")
                return True
            logger.error(f"auth check {r.status_code}: {r.text[:200]}")
            return False
        except Exception as e:
            logger.error(f"auth check failed: {e}")
            return False

    def get_csrf_token(self) -> bool:
        try:
            self.session.cookies.set(".ROBLOSECURITY", self.cookie, domain=".roblox.com")
            headers = Config.get_headers()
            headers["Cookie"] = f".ROBLOSECURITY={self.cookie}"
            r = self.session.post(Config.LOGOUT_URL, headers=headers, timeout=12)
            token = r.headers.get("x-csrf-token") or r.headers.get("X-CSRF-TOKEN")
            if token:
                self.csrf_token = token
                logger.debug("CSRF refreshed")
                return True
            logger.error(
                f"no x-csrf-token (status={r.status_code} body={r.text[:120]!r})"
            )
            return False
        except Exception as e:
            logger.error(f"CSRF error: {e}")
            return False

    def keep_alive(self) -> bool:
        """Touch authenticated endpoint + refresh CSRF so cookie stays warm."""
        if not self.cookie:
            return False
        ok = self.get_csrf_token()
        if not ok:
            return False
        try:
            r = self.session.get(
                f"{Config.USERS_URL}/users/authenticated",
                headers=Config.get_headers(self.csrf_token),
                timeout=12,
            )
            if r.status_code == 200:
                logger.debug("keep-alive ok")
                return True
            logger.warning(f"keep-alive status {r.status_code}")
            return False
        except Exception as e:
            logger.error(f"keep-alive: {e}")
            return False

    def is_following(self, target_id: int) -> bool:
        """Check if already following."""
        url = f"{Config.BASE_URL}/users/{self.user_id}/friends/following?limit=100"
        try:
            r = self.session.get(url, headers=Config.get_headers(self.csrf_token), timeout=12)
            if r.status_code != 200:
                return False
            data = r.json()
            for u in data.get("data", []):
                if u.get("id") == target_id:
                    return True
            return False
        except Exception:
            return False

    def follow_user(self, user_id: int) -> bool:
        """POST follow. Returns True on success / already following."""
        if not self.csrf_token and not self.get_csrf_token():
            return False
        url = f"{Config.BASE_URL}/users/{user_id}/follow"
        headers = Config.get_headers(self.csrf_token)
        headers["Cookie"] = f".ROBLOSECURITY={self.cookie}"
        try:
            r = self.session.post(url, headers=headers, json={}, timeout=12)
            if r.status_code in (200, 201):
                logger.info(f"followed {user_id}")
                return True
            if r.status_code == 400:
                body = r.text.lower()
                if "already" in body or "following" in body:
                    logger.info(f"already following {user_id}")
                    return True
                logger.warning(f"follow 400: {r.text[:180]}")
                return False
            if r.status_code == 401:
                logger.error("401 — cookie expired")
                return False
            if r.status_code == 429:
                logger.warning("rate limited")
                return False
            logger.warning(f"follow {r.status_code}: {r.text[:180]}")
            return False
        except Exception as e:
            logger.error(f"follow error: {e}")
            return False

    def ensure_following(self, target_id: int, max_attempts: int = 5) -> bool:
        for i in range(max_attempts):
            if self.is_following(target_id):
                logger.info(f"already following {target_id}")
                return True
            if self.follow_user(target_id):
                time.sleep(1.5)
                if self.is_following(target_id):
                    return True
            time.sleep(Config.FOLLOW_DELAY)
        return False
