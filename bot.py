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
from contextlib import asynccontextmanager

from config import BOT_TOKEN, ACCESS_PASSWORD, is_allowed
from agent import osint_search, init_cache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

pending_actions = {}
MENU_BUTTONS = {"👤 Никнейм", "📧 Email", "📱 Телефон", "🌐 Домен/IP", "📜 История", "🛡 OpSec", "❓ Помощь"}

@asynccontextmanager
async def lifespan(app: FastAPI):
    bot_instance = app.state.bot
    url = os.environ.get("RENDER_EXTERNAL_URL", "")
    if url:
        webhook_url = f"{url}/{BOT_TOKEN}"
        await bot_instance.set_webhook(webhook_url)
        logger.info(f"✅ Webhook установлен: {webhook_url}")
    logger.info("🚀 LEGAL OSINT COMBAIН v5.3 запущен")
    yield
    await bot_instance.session.close()

app = FastAPI(lifespan=lifespan)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
app.state.bot = bot
init_cache()

async def auto_delete(msg: Message, delay: int = 300):
    try:
        await asyncio.sleep(delay)
        await msg.delete()
    except Exception:
        pass

def schedule_delete(msg: Message, delay: int = 300):
    asyncio.create_task(auto_delete(msg, delay))

def get_main_keyboard():
    b = ReplyKeyboardBuilder()
    b.row(KeyboardButton(text="👤 Никнейм"), KeyboardButton(text="📧 Email"))
    b.row(KeyboardButton(text="📱 Телефон"), KeyboardButton(text="🌐 Домен/IP"))
    b.row(KeyboardButton(text="📜 История"), KeyboardButton(text="🛡 OpSec"))
    b.row(KeyboardButton(text="❓ Помощь"))
    return b.as_markup(resize_keyboard=True)

@dp.message(CommandStart())
async def cmd_start(message: Message):
    msg = await message.answer(
        "🕵️ **LEGAL OSINT COMBAIН v5.3**\n\n"
        "🔒 Запросы под паролем\n"
        "🗑 Сообщения удаляются через 5 мин\n"
        "🧠 AI ищет по всему интернету\n\n"
        "Выбери модуль:",
        reply_markup=get_main_keyboard(),
        parse_mode="Markdown",
    )
    schedule_delete(msg)

# === УПРОЩЕННАЯ ЛОГИКА ПАРОЛЯ (БЕЗ FSM) ===
@dp.message(F.text.in_(list(MENU_BUTTONS)))
async def menu_handler(message: Message):
    text = message.text
    if text == "🛡 OpSec":
        msg = await message.answer("🛡 Используй уникальные пароли и 2FA.")
        schedule_delete(msg)
        return
    if text == "❓ Помощь":
        msg = await message.answer("📖 Нажми кнопку → введи пароль → введи данные.")
        schedule_delete(msg)
        return
    if text == "📜 История":
        # Для истории тоже нужен пароль, но обработаем отдельно
        pending_actions[message.from_user.id] = "history_pw"
        msg = await message.answer("🔒 **Введите пароль для истории:**", parse_mode="Markdown")
        schedule_delete(msg)
        return
    
    # Для всех остальных модулей
    action_map = {
        "👤 Никнейм": "username", "📧 Email": "email",
        "📱 Телефон": "phone", "🌐 Домен/IP": "domain"
    }
    pending_actions[message.from_user.id] = action_map.get(text, "username")
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    schedule_delete(msg)

@dp.message(F.text)
async def catch_all(message: Message):
    uid = message.from_user.id
    text = message.text.strip()
    
    # 1. Проверяем, ждем ли мы пароль
    if uid in pending_actions and pending_actions[uid].endswith("_pw"):
        if text == ACCESS_PASSWORD:
            pending_actions.pop(uid)
            # Показываем историю
            try:
                conn = sqlite3.connect("cache.db")
                rows = conn.execute('SELECT query, created_at FROM cache ORDER BY created_at DESC LIMIT 10').fetchall()
                conn.close()
                if not rows:
                    out = "📭 История пуста."
                else:
                    out = "📜 **Последние запросы:**\n\n"
                    for i, (q, ts) in enumerate(rows, 1):
                        out += f"{i}. `{q}`\n   🕐 {ts[:16]}\n\n"
            except Exception as e:
                out = f"❌ Ошибка: {e}"
            msg = await message.answer(out, parse_mode="Markdown")
            schedule_delete(msg)
        else:
            msg = await message.answer("❌ Неверный пароль.")
            pending_actions.pop(uid)
            schedule_delete(msg)
        return

    if uid in pending_actions:
        action = pending_actions.pop(uid)
        if text == ACCESS_PASSWORD:
            prompts = {
                "username": "✅ Пароль принят.\n\nВведите **никнейм**:",
                "email": "✅ Пароль принят.\n\nВведите **email**:",
                "phone": "✅ Пароль принят.\n\nВведите **номер телефона**:",
                "domain": "✅ Пароль принят.\n\nВведите **домен или IP**:",
            }
            msg = await message.answer(prompts.get(action, "✅ Принят.\n\nВведите данные:"), parse_mode="Markdown")
            # Сохраняем, что теперь ждем данные
            pending_actions[uid] = f"data_{action}"
            schedule_delete(msg)
        else:
            msg = await message.answer("❌ Неверный пароль. Попробуй снова.")
            schedule_delete(msg)
        return

    # 2. Проверяем, ждем ли мы данные для поиска
    if uid in pending_actions and pending_actions[uid].startswith("data_"):
        action = pending_actions.pop(uid).replace("data_", "")
        progress = await message.answer("🧠 **AI анализирует...**\n\n_10-30 секунд_")
        try:
            result = await osint_search(text)
            resp = f"🕵️ **Результат: `{text}`**\n\n"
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
            out_msg = await message.answer(resp, parse_mode="Markdown", disable_web_page_preview=True)
            schedule_delete(out_msg)
        except Exception as e:
            await progress.delete()
            err = await message.answer(f"❌ Ошибка поиска: {str(e)[:200]}")
            schedule_delete(err)
        return

    # 3. Авто-роутер (если просто кинули текст без меню)
    from agent import detect_target_type
    ttype = detect_target_type(text)
    pending_actions[uid] = ttype
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    schedule_delete(msg)

@app.post(f"/{BOT_TOKEN}")
async def webhook(request: Request):
    try:
        data = await request.json()
        update = Update.model_validate(data, context={"bot": bot})
        if update.message and update.message.from_user:
            if not is_allowed(update.message.from_user.id):
                logger.warning(f"🚫 BLOCKED: {update.message.from_user.id}")
                return Response(content="blocked", status_code=403)
        await dp.feed_update(bot, update)
        return Response(content="ok", status_code=200)
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        return Response(content="error", status_code=500)

@app.get("/")
async def health():
    return {"status": "ok", "bot": "LEGAL OSINT COMBAIН v5.3"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
