"""
Конфигурация LEGAL OSINT COMBAIН v5.0
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Telegram
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Безопасность
ACCESS_PASSWORD = os.getenv("ACCESS_PASSWORD", "default")

# Пользователи
raw_ids = os.getenv("ALLOWED_USER_IDS", "")
ALLOWED_USER_IDS = set()
for item in raw_ids.split(","):
    item = item.strip()
    if item.isdigit():
        ALLOWED_USER_IDS.add(int(item))

# AI-поиск
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")

# Специализированные API
TGSTAT_API_KEY = os.getenv("TGSTAT_API_KEY", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")

def is_allowed(user_id: int) -> bool:
    """Проверка whitelist"""
    return user_id in ALLOWED_USER_IDS