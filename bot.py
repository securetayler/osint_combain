import os
import asyncio
import json
import logging
import sqlite3
import time
from pathlib import Path
from fastapi import FastAPI, Request, Response
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, Update, KeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.filters import CommandStart, Command
from contextlib import asynccontextmanager

from config import BOT_TOKEN, ACCESS_PASSWORD, is_allowed
from agent import osint_search, init_cache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# === НАДЕЖНОЕ ХРАНИЛИЩЕ (с блокировками записи) ===
STATE_FILE = Path("user_states.json")
BLOCK_FILE = Path("user_blocks.json")

def read_json(path):
    if path.exists():
        try:
            return json.loads(path.read_text())
        except:
            return {}
    return {}

def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False))

def get_state(uid):
    return read_json(STATE_FILE).get(str(uid))

def set_state(uid, state):
    data = read_json(STATE_FILE)
    data[str(uid)] = state
    write_json(STATE_FILE, data)

def clear_state(uid):
    data = read_json(STATE_FILE)
    data.pop(str(uid), None)
    write_json(STATE_FILE, data)

def is_blocked(uid):
    blocks = read_json(BLOCK_FILE)
    b = blocks.get(str(uid))
    if not b: return False, ""
    if time.time() < b.get("expires", 0):
        rem = int((b["expires"] - time.time()) / 3600)
        return True, f"{rem} ч."
    # Блок истек
    blocks.pop(str(uid), None)
    write_json(BLOCK_FILE, blocks)
    return False, ""

def block_user(uid):
    blocks = read_json(BLOCK_FILE)
    blocks[str(uid)] = {"expires": time.time() + 48*3600, "fails": 3}
    write_json(BLOCK_FILE, blocks)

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
    if u in blocks:
        blocks[u]["fails"] = 0
        write_json(BLOCK_FILE, blocks)

MENU = ["👤 Никнейм", "📧 Email", "📱 Телефон", "🌐 Домен/IP", "📜 История", "🛡 OpSec", "❓ Помощь"]
KEYBOARD = ReplyKeyboardBuilder()
KEYBOARD.row(KeyboardButton(text="👤 Никнейм"), KeyboardButton(text="📧 Email"))
KEYBOARD.row(KeyboardButton(text="📱 Телефон"), KeyboardButton(text="🌐 Домен/IP"))
KEYBOARD.row(KeyboardButton(text="📜 История"), KeyboardButton(text="🛡 OpSec"))
KEYBOARD.row(KeyboardButton(text="❓ Помощь"))
KB = KEYBOARD.as_markup(resize_keyboard=True)

@asynccontextmanager
async def lifespan(app: FastAPI):
    bot = app.state.bot
    url = os.environ.get("RENDER_EXTERNAL_URL", "")
    if url:
        await bot.set_webhook(f"{url}/{BOT_TOKEN}")
        logger.info(f"✅ Webhook: {url}/{BOT_TOKEN[:10]}...")
    logger.info("🚀 OSINT v5.6 STARTED")
    yield
    await bot.session.close()

app = FastAPI(lifespan=lifespan)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
app.state.bot = bot
init_cache()

async def delete_later(msg, sec=300):
    try:
        await asyncio.sleep(sec)
        await msg.delete()
    except: pass

@dp.message(CommandStart())
async def start(m: Message):
    clear_state(m.from_user.id)
    await m.answer("🕵️ **OSINT COMBAIН v5.6**\n\nВыбери модуль:", reply_markup=KB, parse_mode="Markdown")

@dp.message(Command("cancel"))
async def cancel(m: Message):
    clear_state(m.from_user.id)
    await m.answer("✅ Сброшено.", reply_markup=KB)

@dp.message(F.text.in_(MENU))
async def menu_click(m: Message):
    uid = m.from_user.id
    txt = m.text
    
    blocked, time_str = is_blocked(uid)
    if blocked:
        await m.answer(f"🚫 БЛОК: {time_str}", reply_markup=KB)
        return

    clear_state(uid)
    reset_fails(uid)

    if txt == "🛡 OpSec":
        await m.answer("🛡 Используй 2FA и уникальные пароли.", reply_markup=KB)
        return
    if txt == "❓ Помощь":
        await m.answer("📖 Меню → Пароль → Данные.\n⚠️ 3 ошибки = бан 48ч.", reply_markup=KB)
        return
    if txt == "📜 История":
        try:
            conn = sqlite3.connect("cache.db")
            rows = conn.execute("SELECT query, created_at FROM cache ORDER BY rowid DESC LIMIT 10").fetchall()
            conn.close()
            text = "📜 **История:**\n\n" + "\n".join([f"{i}. `{r[0]}`" for i,r in enumerate(rows,1)]) if rows else "📭 Пусто."
        except Exception as e:
            text = f"❌ {e}"
        await m.answer(text, reply_markup=KB, parse_mode="Markdown")
        return

    # Запрос поиска
    action_map = {"👤 Никнейм": "user", "📧 Email": "email", "📱 Телефон": "phone", "🌐 Домен/IP": "domain"}
    set_state(uid, {"step": "pass", "act": action_map.get(txt, "user")})
    await m.answer("🔒 **Пароль:**", reply_markup=KB, parse_mode="Markdown")

@dp.message(F.text)
async def handler(m: Message):
    uid = m.from_user.id
    txt = m.text.strip()
    
    blocked, time_str = is_blocked(uid)
    if blocked:
        await m.answer(f"🚫 БЛОК: {time_str}", reply_markup=KB)
        return

    state = get_state(uid)
    
    # ЕСЛИ НЕТ СОСТОЯНИЯ - ИГНОРИМ (или можно сделать авто-старт)
    if not state:
        return 

    # ШАГ 1: ПАРОЛЬ
    if state.get("step") == "pass":
        if txt == ACCESS_PASSWORD:
            reset_fails(uid)
            act = state.get("act", "user")
            labels = {"user": "никнейм", "email": "email", "phone": "телефон", "domain": "домен/IP"}
            set_state(uid, {"step": "data", "act": act})
            await m.answer(f"✅ OK. Введите {labels.get(act, 'данные')}:", reply_markup=KB, parse_mode="Markdown")
        else:
            fails = add_fail(uid)
            if fails >= 3:
                block_user(uid)
                clear_state(uid)
                await m.answer("🚫 **БАН 48 ЧАСОВ** (3 ошибки)", reply_markup=KB, parse_mode="Markdown")
            else:
                await m.answer(f"❌ Неверно. Осталось: {3-fails}", reply_markup=KB)
        return

    # ШАГ 2: ДАННЫЕ (ПОИСК)
    if state.get("step") == "data":
        clear_state(uid) # Сразу очищаем, чтобы не зациклить
        
        progress = await m.answer("🧠 Думаю...", reply_markup=KB)
        try:
            res = await osint_search(txt)
            out = f"🕵️ **{txt}**\n\n"
            if res.get("ai_summary"): out += f"🧠 {res['ai_summary'][:400]}\n\n"
            if res.get("github"):
                out += "🐙 **GitHub:**\n"
                for k,v in res["github"].items():
                    if v and v not in ("N/A", "Скрыт"): out += f"• {k}: `{v}`\n"
                out += "\n"
            if res.get("sources"):
                out += "🔗 **Ссылки:**\n"
                for s in res["sources"][:5]:
                    out += f"• [{s.get('title','Link')[:40]}]({s.get('url','')})\n"
            
            await progress.delete()
            ans = await m.answer(out, reply_markup=KB, parse_mode="Markdown", disable_web_page_preview=True)
            delete_later(ans)
        except Exception as e:
            await progress.delete()
            await m.answer(f"❌ Error: {str(e)[:100]}", reply_markup=KB)
        return

@app.post(f"/{BOT_TOKEN}")
async def webhook(req: Request):
    try:
        data = await req.json()
        upd = Update.model_validate(data, context={"bot": bot})
        if upd.message and upd.message.from_user:
            if not is_allowed(upd.message.from_user.id):
                return Response(content="no", status_code=403)
        await dp.feed_update(bot, upd)
        return Response(content="ok")
    except Exception as e:
        logger.error(f"ERR: {e}")
        return Response(content="err", status_code=500)

@app.get("/")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))