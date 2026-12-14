import os
import asyncio
import json
import logging
import time
import hmac
import hashlib
from pathlib import Path
from fastapi import FastAPI, Request, Response, HTTPException
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, Update, KeyboardButton, FSInputFile
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.filters import Command
from contextlib import asynccontextmanager
from slowapi import Limiter, _rate_limit_exceeded
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from config import BOT_TOKEN, MASTER_PASSWORD, WEBHOOK_SECRET, is_allowed
import agent

# === НАСТРОЙКИ ===
STATE_FILE = Path("user_states.json")
BLOCK_FILE = Path("user_blocks.json")
SECURITY_LOG = Path("security.log")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Rate limiter
limiter = Limiter(key_func=get_remote_address)
app = FastAPI()
app.state.limiter = limiter

def log_security(event: str, details: str):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(SECURITY_LOG, "a") as f:
        f.write(f"[{timestamp}] {event}: {details}\n")

# --- Утилиты ---
def read_json(path):
    if path.exists():
        try: return json.loads(path.read_text())
        except: return {}
    return {}

def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False))

def get_state(uid): return read_json(STATE_FILE).get(str(uid))
def set_state(uid, state):
    d = read_json(STATE_FILE); d[str(uid)] = state; write_json(STATE_FILE, d)
def clear_state(uid):
    d = read_json(STATE_FILE); d.pop(str(uid), None); write_json(STATE_FILE, d)

def is_blocked(uid):
    blocks = read_json(BLOCK_FILE)
    b = blocks.get(str(uid))
    if not b: return False, ""
    if time.time() < b.get("expires", 0):
        rem = int((b["expires"] - time.time()) / 3600)
        return True, f"{rem} ч."
    blocks.pop(str(uid), None); write_json(BLOCK_FILE, blocks)
    return False, ""

def block_user(uid):
    blocks = read_json(BLOCK_FILE)
    blocks[str(uid)] = {"expires": time.time() + 48*3600, "fails": 3}
    write_json(BLOCK_FILE, blocks)
    log_security("USER_BLOCKED", f"uid={uid}")

def add_fail(uid):
    blocks = read_json(BLOCK_FILE)
    u = str(uid)
    if u not in blocks: blocks[u] = {"fails": 0, "expires": 0}
    blocks[u]["fails"] = blocks[u].get("fails", 0) + 1
    write_json(BLOCK_FILE, blocks)
    return blocks[u]["fails"]

def reset_fails(uid):
    blocks = read_json(BLOCK_FILE)
    u = str(uid)
    if u in blocks: blocks[u]["fails"] = 0; write_json(BLOCK_FILE, blocks)

# --- Клавиатура ---
MENU = ["👤 Никнейм", "📧 Email", "📱 Телефон/IP", "📜 Мои Досье", "🛡 OpSec", "❓ Помощь"]
KB = ReplyKeyboardBuilder()
KB.row(KeyboardButton(text="👤 Никнейм"), KeyboardButton(text="📧 Email"))
KB.row(KeyboardButton(text="📱 Телефон/IP"), KeyboardButton(text="📜 Мои Досье"))
KB.row(KeyboardButton(text="🛡 OpSec"), KeyboardButton(text="❓ Помощь"))
KB_MARKUP = KB.as_markup(resize_keyboard=True)

# --- Lifespan ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    bot = app.state.bot
    url = os.environ.get("RENDER_EXTERNAL_URL", "")
    if url:
        webhook_url = f"{url}/{BOT_TOKEN}"
        await bot.set_webhook(webhook_url, secret_token=WEBHOOK_SECRET if WEBHOOK_SECRET else None)
        logger.info(f"✅ Webhook set with secret validation")
    agent.init_db()
    logger.info("🚀 OSINT v7.0 SECURITY STARTED")
    yield
    await bot.session.close()

app = FastAPI(lifespan=lifespan)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
app.state.bot = bot

async def delete_msg(msg):
    try: await msg.delete()
    except: pass

# === ОБРАБОТЧИКИ ===

@dp.message(F.text)
async def global_handler(m: Message):
    uid = m.from_user.id
    txt = m.text.strip()
    
    await delete_msg(m)

    blocked, time_str = is_blocked(uid)
    if blocked:
        ans = await m.answer(f"🚫 БЛОК: {time_str}", reply_markup=KB_MARKUP)
        await asyncio.sleep(5); await delete_msg(ans)
        return

    state = get_state(uid)

    # АВТОРИЗАЦИЯ
    if not state or state.get("step") == "auth":
        if txt == MASTER_PASSWORD:
            reset_fails(uid)
            set_state(uid, {"step": "menu"})
            ans = await m.answer("✅ Доступ разрешен.", reply_markup=KB_MARKUP)
            await asyncio.sleep(2); await delete_msg(ans)
        else:
            fails = add_fail(uid)
            log_security("FAILED_AUTH", f"uid={uid} attempt={fails}")
            if fails >= 3:
                block_user(uid); clear_state(uid)
                ans = await m.answer("🚫 БАН 48 ЧАСОВ", reply_markup=KB_MARKUP)
            else:
                ans = await m.answer(f"❌ ({fails}/3)", reply_markup=KB_MARKUP)
            await asyncio.sleep(3); await delete_msg(ans)
        return

    # МЕНЮ
    if state.get("step") == "menu":
        if txt not in MENU:
            ans = await m.answer("⚠️ Кнопки.", reply_markup=KB_MARKUP)
            await asyncio.sleep(3); await delete_msg(ans)
            return
            
        if txt == "🛡 OpSec":
            ans = await m.answer("🛡 2FA, уникальные пароли.", reply_markup=KB_MARKUP)
            await asyncio.sleep(10); await delete_msg(ans)
            return
        if txt == "❓ Помощь":
            ans = await m.answer("📖 v7.0 Security. Жди отчёты.", reply_markup=KB_MARKUP)
            await asyncio.sleep(5); await delete_msg(ans)
            return
            
        if txt == "📜 Мои Досье":
            conn = sqlite3.connect(agent.DB_FILE)
            rows = conn.execute("SELECT target, type, search_count FROM dossiers ORDER BY updated_at DESC LIMIT 10").fetchall()
            conn.close()
            if not rows:
                text = "📭 Пусто."
            else:
                text = "📜 **Цели:**\n\n" + "\n".join([f"• `{r[0]}` ({r[1]}) ×{r[2]}" for r in rows])
            ans = await m.answer(text, reply_markup=KB_MARKUP, parse_mode="Markdown")
            await asyncio.sleep(15); await delete_msg(ans)
            return

        action_map = {"👤 Никнейм": "username", "📧 Email": "email", "📱 Телефон/IP": "phone_ip"}
        act = action_map.get(txt)
        if act:
            set_state(uid, {"step": "input", "act": act})
            labels = {"username": "никнейм", "email": "email", "phone_ip": "телефон/IP"}
            ans = await m.answer(f"🔎 {labels[act]}:", reply_markup=KB_MARKUP)
            await asyncio.sleep(10); await delete_msg(ans)
        return

    # ВВОД ДАННЫХ
    if state.get("step") == "input":
        act = state.get("act")
        clear_state(uid)
        
        status_msg = await m.answer(f"🕵️ Сканирую: `{txt}`...", reply_markup=KB_MARKUP, parse_mode="Markdown")
        asyncio.create_task(run_full_osint(uid, txt, act, status_msg))
        return

# === ФОНОВЫЙ ДВИЖОК ===
async def run_full_osint(uid, target, act_type, status_msg):
    bot = app.state.bot
    
    async def update_status(text):
        try: 
            await bot.edit_message_text(text, chat_id=status_msg.chat.id, message_id=status_msg.message_id)
        except: pass

    try:
        results = await agent.full_osint_search(target, act_type, update_status)
        
        # Сохраняем в БД
        merged = agent.save_dossier(target, act_type, results)
        
        # Формируем отчёт
        report = f"🕵️ **ДОСЬЕ: `{target}`**\n"
        report += f"📊 Поисков: {merged.get('search_count', 1)}\n\n"
        
        if "github" in results:
            g = results["github"]
            report += f"💻 **GITHUB**\n"
            if g.get('name'): report += f"• Имя: {g['name']}\n"
            if g.get('location'): report += f"• Локация: {g['location']}\n"
            if g.get('email'): report += f"• Email: {g['email']}\n"
            if g.get('company'): report += f"• Компания: {g['company']}\n"
            report += f"• Репозиториев: {g.get('repos', 0)}\n"
            if g.get('twitter'): report += f"• Twitter: @{g['twitter']}\n"
            report += "\n"
        
        if "maigret" in results:
            report += f"🌐 **СОЦСЕТИ ({len(results['maigret'])})**\n"
            for link in results["maigret"][:15]:
                report += f"• [{link['site']}]({link['url']})\n"
            report += "\n"
            
        if "holehe" in results:
            report += f"📧 **EMAIL АККАУНТЫ**\n"
            for acc in results["holehe"]:
                report += f"• {acc}\n"
            report += "\n"

        if "geo" in results:
            geo = results["geo"]
            report += f"🌍 **ГЕО IP**\n"
            report += f"• Страна: {geo.get('country')}\n"
            report += f"• Город: {geo.get('city')}\n"
            report += f"• Провайдер: {geo.get('isp')}\n"
            report += f"• [Карта]({geo.get('map_link')})\n\n"

        if "wayback" in results:
            report += f"📜 **АРХИВ ({len(results['wayback'])})**\n"
            for arc in results["wayback"][:5]:
                report += f"• [{arc['url'][:50]}]({arc['url']})\n"
            report += "\n"

        if len(report.split('\n')) < 5:
            report += "\n⚠️ Минимум данных в открытых источниках."

        await bot.delete_message(status_msg.chat.id, status_msg.message_id)
        
        if len(report) > 4000:
            filename = f"dossier_{target}_{int(time.time())}.txt"
            with open(filename, "w", encoding='utf-8') as f: 
                f.write(report)
            await bot.send_document(uid, FSInputFile(filename), reply_markup=KB_MARKUP)
            os.remove(filename)
        else:
            await bot.send_message(uid, report, reply_markup=KB_MARKUP, 
                                 parse_mode="Markdown", disable_web_page_preview=True)

    except Exception as e:
        logger.error(f"OSINT Error: {e}")
        try: 
            await bot.edit_message_text(f"❌ Ошибка: {str(e)[:100]}", 
                                       chat_id=status_msg.chat.id, 
                                       message_id=status_msg.message_id)
        except: pass

# === WEBHOOK С ЗАЩИТОЙ ===
@app.post(f"/{BOT_TOKEN}")
async def webhook(req: Request):
    # Rate limiting
    try:
        limiter.check(req)
    except RateLimitExceeded:
        log_security("RATE_LIMIT", f"ip={req.client.host}")
        return Response(content="rate limited", status_code=429)
    
    # Валидация secret token от Telegram
    if WEBHOOK_SECRET:
        telegram_secret = req.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(telegram_secret, WEBHOOK_SECRET):
            log_security("INVALID_SECRET", f"ip={req.client.host}")
            raise HTTPException(status_code=403, detail="Invalid secret")
    
    try:
        data = await req.json()
        upd = Update.model_validate(data, context={"bot": bot})
        if upd.message and upd.message.from_user:
            if not is_allowed(upd.message.from_user.id):
                log_security("BLOCKED_USER", f"uid={upd.message.from_user.id}")
                return Response(content="blocked", status_code=403)
        await dp.feed_update(bot, upd)
        return Response(content="ok")
    except Exception as e:
        logger.error(f"Webhook ERR: {e}")
        return Response(content="err", status_code=500)

@app.get("/")
async def health():
    return {"status": "ok", "version": "7.0-security"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))