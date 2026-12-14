"""
LEGAL OSINT COMBAIН v5.0
Telegram-бот с AI-агентом (Tavily + Serper)
Webhook для деплоя на Render.com

Функции:
- AI-поиск по всему интернету (один запрос → всё)
- Парольная защита каждого запроса
- Автоудаление сообщений через 5 минут
- История запросов под паролем
- Поддержка нескольких пользователей
- Кэш для экономии API-лимитов
"""
import os
import asyncio
import logging
from datetime import datetime
from fastapi import FastAPI, Request, Response
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, Update
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from config import BOT_TOKEN, ACCESS_PASSWORD, ALLOWED_USER_IDS, is_allowed
from agent import osint_search, init_cache

# Логирование
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Инициализация
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
app = FastAPI()

# Инициализируем кэш при старте
init_cache()

# Временное хранилище действий (до ввода пароля)
pending_actions = {}

# === FSM STATES ===
class OSINTStates(StatesGroup):
    waiting_password = State()
    waiting_input = State()
    waiting_history_password = State()

# === АВТОУДАЛЕНИЕ ===
async def auto_delete(message: Message, delay: int = 300):
    """Удаляет сообщение через delay секунд"""
    try:
        await asyncio.sleep(delay)
        await message.delete()
    except:
        pass

def schedule_delete(msg: Message, delay: int = 300):
    """Запускает автоудаление в фоне"""
    asyncio.create_task(auto_delete(msg, delay))

# === ОБРАБОТЧИКИ ===

@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    """Команда /start"""
    await state.clear()
    msg = await message.answer(
        "🕵️ **LEGAL OSINT COMBAIН v5.0**\n\n"
        "AI-powered OSINT-инструмент.\n\n"
        "🔒 Все запросы под паролем\n"
        "🗑 Сообщения удаляются через 5 мин\n"
        "📜 История под отдельным паролем\n"
        "🧠 AI ищет по всему интернету\n\n"
        "**Как использовать:**\n"
        "1. Нажми кнопку модуля\n"
        "2. Введи пароль\n"
        "3. Введи данные (ник/email/телефон/домен)\n\n"
        "Выбери модуль:",
        reply_markup=get_main_keyboard(),
        parse_mode="Markdown"
    )
    schedule_delete(msg)

@dp.message(Command("help"))
async def cmd_help(message: Message):
    """Команда /help"""
    msg = await message.answer(
        "📖 **Справка**\n\n"
        "Бот ищет информацию по:\n"
        "• 👤 Никнеймам (соцсети, GitHub, форумы)\n"
        "• 📧 Email (утечки, профили)\n"
        "• 📱 Телефонам (оператор, мессенджеры)\n"
        "• 🌐 Доменам/IP (инфраструктура)\n\n"
        "AI сам решает, где искать.\n"
        "Результат за 10-30 секунд."
    )
    schedule_delete(msg)

# === КЛАВИАТУРА ===
def get_main_keyboard():
    """Главное меню"""
    from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
    from aiogram.utils.keyboard import ReplyKeyboardBuilder
    
    builder = ReplyKeyboardBuilder()
    builder.row(
        KeyboardButton(text="👤 Никнейм"),
        KeyboardButton(text="📧 Email")
    )
    builder.row(
        KeyboardButton(text="📱 Телефон"),
        KeyboardButton(text="🌐 Домен/IP")
    )
    builder.row(
        KeyboardButton(text="📜 История"),
        KeyboardButton(text="🛡 OpSec")
    )
    builder.row(
        KeyboardButton(text="❓ Помощь")
    )
    return builder.as_markup(resize_keyboard=True)

# === ОБРАБОТЧИКИ КНОПОК (запрашивают пароль) ===

@dp.message(F.text == "👤 Никнейм")
async def ask_password_username(message: Message, state: FSMContext):
    await state.clear()
    pending_actions[message.from_user.id] = "username"
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

@dp.message(F.text == "📧 Email")
async def ask_password_email(message: Message, state: FSMContext):
    await state.clear()
    pending_actions[message.from_user.id] = "email"
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

@dp.message(F.text == "📱 Телефон")
async def ask_password_phone(message: Message, state: FSMContext):
    await state.clear()
    pending_actions[message.from_user.id] = "phone"
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

@dp.message(F.text == "🌐 Домен/IP")
async def ask_password_domain(message: Message, state: FSMContext):
    await state.clear()
    pending_actions[message.from_user.id] = "domain"
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

@dp.message(F.text == "📜 История")
async def ask_history_password(message: Message, state: FSMContext):
    await state.clear()
    msg = await message.answer("🔒 **Пароль для истории:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_history_password)
    schedule_delete(msg)

@dp.message(F.text == "🛡 OpSec")
async def opsec_tips(message: Message):
    """Советы по цифровой гигиене"""
    msg = await message.answer(
        "🛡 **Цифровая гигиена:**\n\n"
        "1. Уникальные пароли (Bitwarden)\n"
        "2. 2FA через TOTP (не SMS)\n"
        "3. Отключи номер в Telegram\n"
        "4. Проверь email на haveibeenpwned.com\n"
        "5. Не используй один ник везде\n"
        "6. Не загружай оригиналы фото (EXIF)"
    )
    schedule_delete(msg)

@dp.message(F.text == "❓ Помощь")
async def help_btn(message: Message):
    await cmd_help(message)

# === ПРОВЕРКА ПАРОЛЯ ===

@dp.message(OSINTStates.waiting_password)
async def verify_password(message: Message, state: FSMContext):
    """Проверяет пароль и запрашивает данные"""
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

@dp.message(OSINTStates.waiting_history_password)
async def verify_history_password(message: Message, state: FSMContext):
    """Проверяет пароль истории"""
    if message.text.strip() != ACCESS_PASSWORD:
        msg = await message.answer("❌ **Отказано в доступе!**", parse_mode="Markdown")
        await state.clear()
        schedule_delete(msg)
        return
    
    # Показываем историю из кэша
    import sqlite3
    conn = sqlite3.connect("cache.db")
    cursor = conn.execute(
        'SELECT query, created_at FROM cache ORDER BY created_at DESC LIMIT 20'
    )
    rows = cursor.fetchall()
    conn.close()
    
    if not rows:
        msg = await message.answer("📭 История пуста.")
    else:
        response = "📜 **Последние запросы:**\n\n"
        for i, (query, created_at) in enumerate(rows, 1):
            response += f"{i}. `{query}`\n   🕐 {created_at[:16]}\n\n"
        msg = await message.answer(response, parse_mode="Markdown")
    
    await state.clear()
    schedule_delete(msg)

# === ОБРАБОТКА ДАННЫХ (AI-поиск) ===

@dp.message(OSINTStates.waiting_input)
async def process_input(message: Message, state: FSMContext):
    """Запускает AI-поиск по введённым данным"""
    target = message.text.strip()
    await state.clear()
    
    # Прогресс
    progress = await message.answer("🧠 **AI анализирует...**\n\n_Это займёт 10-30 секунд_")
    
    # Запуск поиска
    try:
        result = await osint_search(target)
        
        # Формируем ответ
        response = f"🕵️ **Результат: `{target}`**\n\n"
        
        # AI-резюме
        if result.get("ai_summary"):
            response += f"🧠 **AI-резюме:**\n{result['ai_summary'][:500]}\n\n"
        
        # GitHub профиль
        if result.get("github"):
            gh = result["github"]
            response += "🐙 **GitHub:**\n"
            for k, v in gh.items():
                if v and v != "Не указано" and v != "Скрыт":
                    response += f"  • {k}: `{v}`\n"
            response += "\n"
        
        # Telegram каналы
        if result.get("telegram_channels"):
            response += "📢 **Telegram-каналы:**\n"
            for ch in result["telegram_channels"][:3]:
                response += f"  • {ch['title']} ({ch['subscribers']} подп.)\n"
            response += "\n"
        
        # Источники
        if result.get("sources"):
            response += "📋 **Источники:**\n"
            for s in result["sources"][:8]:
                title = s.get("title", "Без названия")[:60]
                url = s.get("url", "")
                response += f"  • [{title}]({url})\n"
        
        # Отметка о кэше
        if result.get("from_cache"):
            response += "\n_⚡ Результат из кэша_"
        
        # Отправляем
        await progress.delete()
        result_msg = await message.answer(response, parse_mode="Markdown", disable_web_page_preview=True)
        schedule_delete(result_msg)
        
    except Exception as e:
        await progress.delete()
        error_msg = await message.answer(f"❌ Ошибка: {str(e)[:200]}")
        schedule_delete(error_msg)

# === АВТО-РЕЖИМ (если пользователь просто кидает данные) ===

@dp.message(F.text and ~F.text.startswith('/') and F.text not in 
          {"👤 Никнейм", "📧 Email", "📱 Телефон", "🌐 Домен/IP", "📜 История", "🛡 OpSec", "❓ Помощь"})
async def auto_router(message: Message, state: FSMContext):
    """Если пользователь просто кидает данные — запрашиваем пароль"""
    current_state = await state.get_state()
    if current_state:
        return  # Не перехватываем
    
    # Определяем тип и сохраняем действие
    from agent import detect_target_type
    target_type = detect_target_type(message.text.strip())
    pending_actions[message.from_user.id] = target_type
    
    msg = await message.answer("🔒 **Введите пароль доступа:**", parse_mode="Markdown")
    await state.set_state(OSINTStates.waiting_password)
    schedule_delete(msg)

# === ОТМЕНА ===

@dp.message(Command("cancel"))
async def cancel_handler(message: Message, state: FSMContext):
    """Отмена операции"""
    await state.clear()
    msg = await message.answer("✅ Отменено.", reply_markup=get_main_keyboard())
    schedule_delete(msg)

# === WEBHOOK ===

@app.post(f"/{BOT_TOKEN}")
async def webhook(request: Request):
    """Webhook от Telegram"""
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
    """Health check"""
    return {"status": "ok", "bot": "LEGAL OSINT COMBAIН v5.0"}

@app.on_event("startup")
async def on_startup():
    """Установка webhook при старте"""
    public_url = os.environ.get("RENDER_EXTERNAL_URL", "")
    if public_url:
        webhook_url = f"{public_url}/{BOT_TOKEN}"
        await bot.set_webhook(webhook_url)
        logger.info(f"✅ Webhook: {webhook_url}")
    logger.info("🚀 LEGAL OSINT COMBAIН v5.0 запущен")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)