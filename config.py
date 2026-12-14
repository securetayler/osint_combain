import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
MASTER_PASSWORD = os.getenv("MASTER_PASSWORD")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
DB_ENCRYPTION_KEY = os.getenv("DB_ENCRYPTION_KEY", "default_key_change_me_32ch!")

# Парсинг ALLOWED_USER_IDS
raw_ids = os.getenv("ALLOWED_USER_IDS", "")
ALLOWED_USER_IDS = set(int(x.strip()) for x in raw_ids.split(",") if x.strip().isdigit())

def is_allowed(uid: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True  # Если список пуст — разрешаем всем (для теста)
    return uid in ALLOWED_USER_IDS