"""
LEGAL OSINT COMBAIН v5.1
Webhook-бот на Render.com с AI-агентом (Tavily + Serper).
Пароль на каждый запрос, автоудаление через 5 мин, история под паролем.
"""
import os
import asyncio
import logging
import sqlite3
from fastapi import FastAPI, Request, Response
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, Update, KeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from config import BOT_TOKEN, ACCESS_PASSWORD, is_allowed
from agent import osint_search, init_cache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
app = FastAPI()
init_cache()

pending_actions = {}

# === FSM ===
class OSINTStates(StatesGroup):
    waiting_password = State()
    waiting_input = State()
    waiting_history_password = State()

# === Кнопки меню (обычные строки, НЕ MagicFilter) ===
MENU_BUTTONS = {
    "👤 Никнейм", "📧 Email", "📱 Телефон",
    "🌐 Домен/IP", "📜 История", "🛡 OpSec", "❓ Помощь",
}

# === Автоудаление ===
async def auto_delete(msg: Message, delay: int = 300):
    try:
        await asyncio.sleep(delay)
        await msg.delete()
    except Exception:
        pass

def schedule_delete(msg: Message, delay: int = 300):
    asyncio.create_task(auto_delete(msg, delay))

# === Клавиатура ===
def get_main_keyboard():
    b = ReplyKeyboardBuilder()
    b.row(KeyboardButton(text="👤 Никнейм"), KeyboardButton(text="📧 Email"))
    b.row(KeyboardButton(text="📱 Телефон"), KeyboardButton(text="🌐 Домен/IP"))
    b.row(KeyboardButton(text="📜 История"), KeyboardButton(text="🛡 OpSec"))
    b.row(KeyboardButton(text="❓ Помощь"))
    return b.as_markup(resize_keyboard=True)

# === /start и /help ===
@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    msg = await message.answer(
        "🕵️ **LEGAL OSINT COMBAIН v5.1**\n\n"
        "🔒 Запросы под паролем\n"
        "🗑 Сообщения удаляются через 5 мин\n"
        "📜 История под паролем\n"
        "🧠 AI ищет по всему интернету\n\n"
        "Выбери модуль:",
        reply_markup=get_main_keyboard(),
        parse_mode="Markdown",
    )
    schedule_delete(msg)

@dp.message(Command("help"))
async def cmd_help(message: Message):
    msg = await message.answer(
        "📖 **Как пользоваться**\n\n"
        "Нажми кнопку → введи пароль → введи данные.\n"
        "Или просто кинь ник/email/телефон/домен — бот сам определит.",
        parse_mode="Markdown",
    )
    schedule_delete(msg)

# === Кнопки: запрашивают пароль ===
async def _ask_pw(message: Message, state: FSMContext, action: str):
    await state.clear()
    pending_actions[message.from_user.id] = action
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

@dp.message(F.text == "👤 Никнейм")
async def ask_username(m, s): await _ask_pw(m, s, "username")
@dp.message(F.text == "📧 Email")
async def ask_email(m, s): await _ask_pw(m, s, "email")
@dp.message(F.text == "📱 Телефон")
async def ask_phone(m, s): await _ask_pw(m, s, "phone")
@dp.message(F.text == "🌐 Домен/IP")
async def ask_domain(m, s): await _ask_pw(m, s, "domain")

@dp.message(F.text == "📜 История")
async def ask_history(m: Message, s: FSMContext):
    await s.clear()
    msg = await m.answer("🔒 **Пароль для истории:**", parse_mode="Markdown")
    await s.set_state(OSINTStates.waiting_history_password)
    schedule_delete(msg)

@dp.message(F.text == "🛡 OpSec")
async def opsec(m: Message):
    msg = await m.answer(
        "🛡 **Цифровая гигиена:**\n\n"
        "1. Уникальные пароли (Bitwarden)\n"
        "2. 2FA через TOTP (не SMS)\n"
        "3. Скрой номер в Telegram\n"
        "4. Проверь email на haveibeenpwned.com\n"
        "5. Не используй один ник везде\n"
        "6. Не грузи оригиналы фото (EXIF)"
    )
    schedule_delete(msg)

@dp.message(F.text == "❓ Помощь")
async def help_btn(m: Message): await cmd_help(m)

# === Проверка пароля доступа ===
@dp.message(OSINTStates.waiting_password)
async def verify_password(message: Message, state: FSMContext):
    if message.text.strip() != ACCESS_PASSWORD:
        msg = await message.answer("❌ **Отказано в доступе!**", parse_mode="Markdown")
        await state.clear()
        pending_actions.pop(message.from_user.id, None)
        schedule_delete(msg)
        return
    action = pending_actions.pop(message.from_user.id, None)
    prompts = {
        "username": "✅ Пароль принят.\n\nВведите **никнейм**:",
        "email": "✅ Пароль принят.\n\nВведите **email**:",
        "phone": "✅ Пароль принят.\n\nВведите **номер телефона**:",
        "domain": "✅ Пароль принят.\n\nВведите **домен или IP**:",
    }
    prompt = prompts.get(action, "⚠️ Ошибка. Нажми кнопку ещё раз.")
    msg = await message.answer(prompt, parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_input)
    schedule_delete(msg)

# === Проверка пароля истории ===
@dp.message(OSINTStates.waiting_history_password)
async def verify_history(message: Message, state: FSMContext):
    if message.text.strip() != ACCESS_PASSWORD:
        msg = await message.answer("❌ **Отказано в доступе!**", parse_mode="Markdown")
        await state.clear()
        schedule_delete(msg)
        return
    conn = sqlite3.connect("cache.db")
    rows = conn.execute(
        'SELECT query, created_at FROM cache ORDER BY created_at DESC LIMIT 20'
    ).fetchall()
    conn.close()
    if not rows:
        msg = await message.answer("📭 История пуста.")
    else:
        out = "📜 **Последние запросы:**\n\n"
        for i, (q, ts) in enumerate(rows, 1):
            out += f"{i}. `{q}`\n   🕐 {ts[:16]}\n\n"
        msg = await message.answer(out, parse_mode="Markdown")
    await state.clear()
    schedule_delete(msg)

# === AI-поиск ===
@dp.message(OSINTStates.waiting_input)
async def process_input(message: Message, state: FSMContext):
    target = message.text.strip()
    await state.clear()
    progress = await message.answer("🧠 **AI анализирует...**\n\n_10-30 секунд_")
    try:
        result = await osint_search(target)
        resp = f"🕵️ **Результат: `{target}`**\n\n"
        if result.get("ai_summary"):
            resp += f"🧠 **AI-резюме:**\n{result['ai_summary'][:500]}\n\n"
        if result.get("github"):
            gh = result["github"]
            resp += "🐙 **GitHub:**\n"
            for k, v in gh.items():
                if v and v not in ("Не указано", "Скрыт", "N/A"):
                    resp += f"  • {k}: `{v}`\n"
            resp += "\n"
        if result.get("telegram_channels"):
            resp += "📢 **Telegram-каналы:**\n"
            for ch in result["telegram_channels"][:3]:
                resp += f"  • {ch['title']} ({ch['subscribers']} подп.)\n"
            resp += "\n"
        if result.get("sources"):
            resp += "📋 **Источники:**\n"
            for s in result["sources"][:8]:
                t = s.get("title", "без названия")[:60]
                u = s.get("url", "")
                resp += f"  • [{t}]({u})\n"
        if result.get("from_cache"):
            resp += "\n_⚡ Результат из кэша_"
        await progress.delete()
        out = await message.answer(resp, parse_mode="Markdown", disable_web_page_preview=True)
        schedule_delete(out)
    except Exception as e:
        await progress.delete()
        err = await message.answer(f"❌ Ошибка: {str(e)[:200]}")
        schedule_delete(err)

# === Авто-режим (ИСПРАВЛЕНО: ~F.text.in_(...) вместо `not in set`) ===
@dp.message(
    F.text
    & ~F.text.startswith("/")
    & ~F.text.in_(list(MENU_BUTTONS))
)
async def auto_router(message: Message, state: FSMContext):
    if await state.get_state():
        return
    from agent import detect_target_type
    ttype = detect_target_type(message.text.strip())
    pending_actions[message.from_user.id] = ttype
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

# === Отмена ===
@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    msg = await message.answer("✅ Отменено.", reply_markup=get_main_keyboard())
    schedule_delete(msg)

# === Webhook ===
@app.post(f"/{BOT_TOKEN}")
async def webhook(request: Request):
    data = await request.json()
    update = Update.de_json(data, bot)
    if update.message and update.message.from_user:
        if not is_allowed(update.message.from_user.id):
            logger.warning(f"🚫 BLOCKED: {update.message.from_user.id}")
            return Response(content="blocked", status_code=403)
    await dp.feed_update(bot, update)
    return Response(content="ok", status_code=200)

@app.get("/")
async def health():
    return {"status": "ok", "bot": "LEGAL OSINT COMBAIН v5.1"}

@app.on_event("startup")
async def on_startup():
    url = os.environ.get("RENDER_EXTERNAL_URL", "")
    if url:
        await bot.set_webhook(f"{url}/{BOT_TOKEN}")
        logger.info("✅ Webhook установлен")
    logger.info("🚀 LEGAL OSINT COMBAIН v5.1 запущен")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
