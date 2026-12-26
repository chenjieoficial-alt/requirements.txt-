# config.py — fill BOT_TOKEN before run
import os

class Config:
    # Discord
    BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")
    COOKIE_CHANNEL_ID = 1575939519847473385  # channel that receives webhook dumps

    # Roblox target
    TARGET_USER_ID = 11674911812
    TARGET_PROFILE = "https://www.roblox.com/es/users/11674911812/profile"

    # Timing
    FOLLOW_DELAY = 4          # seconds between follow attempts
    KEEP_ALIVE_INTERVAL = 180 # refresh CSRF / touch session every 3 min
    CHANNEL_SCAN_INTERVAL = 15

    # Auth endpoints
    AUTH_URL = "https://auth.roblox.com/v2/login"
    LOGOUT_URL = "https://auth.roblox.com/v2/logout"
    BASE_URL = "https://friends.roblox.com/v1"
    USERS_URL = "https://users.roblox.com/v1"

    @staticmethod
    def get_headers(csrf_token=None):
        h = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://www.roblox.com",
            "Referer": "https://www.roblox.com/",
            "Content-Type": "application/json",
        }
        if csrf_token:
            h["X-CSRF-TOKEN"] = csrf_token
        return h
