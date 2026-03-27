import os
import re
import logging
from datetime import datetime, date, timedelta
import calendar
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters, ConversationHandler
)
from groq import Groq
import gspread
from google.oauth2.service_account import Credentials
from aiohttp import web

load_dotenv()
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN         = os.getenv("BOT_TOKEN")
GROQ_API_KEY      = os.getenv("GROQ_API_KEY")
SPREADSHEET_ID    = os.getenv("SPREADSHEET_ID")
OWNER_CHAT_ID     = os.getenv("OWNER_CHAT_ID")
GOOGLE_CREDS_FILE = os.getenv("GOOGLE_CREDS_FILE", "credentials.json")
WEBHOOK_URL       = os.getenv("WEBHOOK_URL", "")

# ─── СОСТОЯНИЯ ──────────────────────────────────────────
(
    MAIN_MENU,
    AI_CHAT,
    BOOKING_NAME,
    BOOKING_PHONE,
    BOOKING_DATE,
    BOOKING_TIME,
    BOOKING_HALL,
    BOOKING_CONFIRM,
    BOOKING_GUESTS,
) = range(9)

# ─── ИНФО О РЕСТОРАНЕ ───────────────────────────────────
RESTAURANT_INFO = """
Банкетный ресторан АЙСАФИ — ресторан премиум класса.
Адрес: Nauryzbay batyr 22, Kokshetau, Kazakhstan
Телефон: +7 (777) 241-31-30

ЗАЛЫ:
- Premium Hall — до 220 персон. Большой зал с шикарной акустикой, современный дизайн, хрустальные люстры.
- Benefiss Hall — до 110 персон. Обновленный зал, зеркальные столы, современные стулья, заливка зала в подарок.
- VIP King Room — до 50 персон + игровая комната. Свой гардероб, холл, туалеты, шикарная акустика, обновление 2024 года.

ПАКЕТЫ:
Пакет 1 — 16 000 тенге/персона:
  • 4 вида салата
  • 2 холодных закуски
  • Бешбармак
  • Второе горячее

Пакет 2 — 14 000 тенге/персона:
  • 3 вида салата
  • 2 холодных закуски
  • Бешбармак
  • Второе горячее

Салаты, закуски и горячее от ресторана.
Мясо на бешбармак и чайный стол от владельца банкета.
Проводим: свадьбы, тои, узату, корпоративы, юбилеи.
"""

# File IDs фото залов
PHOTO_PREMIUM  = os.getenv('PHOTO_PREMIUM',  'AgACAgIAAxkBAANlacY5p-li2W6KGVQur7mwuKy2QXoAAlsSaxs03TBKc8OlTamydykBAAMCAAN5AAM6BA')
PHOTO_BENEFISS = os.getenv('PHOTO_BENEFISS', 'AgACAgIAAxkBAANnacY5vBO8iy0GvJrzRJ18S5eRitoAAloSaxs03TBKXjdzUNUVujgBAAMCAAN5AAM6BA')
PHOTO_VIP      = os.getenv('PHOTO_VIP',      'AgACAgIAAxkBAANpacY5xWE27rqCGxT977s9PbBu7IgAAlkSaxs03TBKmK2Gd9vamewBAAMCAAN5AAM6BA')

SYSTEM_PROMPT = f"""Ты вежливый и профессиональный AI-менеджер банкетного ресторана АЙСАФИ.

{RESTAURANT_INFO}

ТВОИ ЗАДАЧИ:
1. Консультировать гостей по залам, пакетам, ценам
2. Помогать выбрать зал исходя из количества гостей
3. Рассчитывать стоимость (количество гостей умножить на цену пакета)
4. Отвечать на вопросы о меню и условиях
5. Предлагать записаться на живую консультацию

ПРАВИЛА:
- Отвечай тепло и гостеприимно
- Используй эмодзи умеренно
- Отвечай на русском, на казахском если гость пишет по-казахски
- Будь краток но информативен
- Если гость хочет записаться скажи что нужно нажать кнопку Записаться на консультацию
"""

# ─── GOOGLE SHEETS ───────────────────────────────────────

def save_to_sheets(data: dict):
    import json as _json
    try:
        # Нужны оба scope — spreadsheets + drive
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]

        if not SPREADSHEET_ID:
            logger.error("Sheets error: SPREADSHEET_ID не задан в .env")
            return False

        creds_json = os.getenv("GOOGLE_CREDENTIALS_JSON")
        if creds_json:
            creds_info = _json.loads(creds_json)
            creds = Credentials.from_service_account_info(creds_info, scopes=scopes)
            logger.info(f"Sheets: используем JSON из env, аккаунт: {creds_info.get('client_email','?')}")
        elif os.path.exists(GOOGLE_CREDS_FILE):
            creds = Credentials.from_service_account_file(GOOGLE_CREDS_FILE, scopes=scopes)
            with open(GOOGLE_CREDS_FILE) as f:
                info = _json.load(f)
            logger.info(f"Sheets: используем файл {GOOGLE_CREDS_FILE}, аккаунт: {info.get('client_email','?')}")
        else:
            logger.error(f"Sheets error: файл {GOOGLE_CREDS_FILE} не найден и GOOGLE_CREDENTIALS_JSON не задан")
            return False

        client = gspread.authorize(creds)
        sheet = client.open_by_key(SPREADSHEET_ID).sheet1
        logger.info(f"Sheets: открыта таблица {SPREADSHEET_ID}, лист: {sheet.title}")

        # Заголовок только если первая строка пустая
        if not sheet.row_values(1):
            sheet.append_row(["Дата записи", "Имя", "Телефон", "Дата консультации", "Время", "Зал", "Статус"])

        row = [
            datetime.now().strftime("%d.%m.%Y %H:%M"),
            data.get("name", ""),
            data.get("phone", ""),
            data.get("date", ""),
            data.get("time", ""),
            data.get("hall", ""),
            "Новая заявка",
        ]
        sheet.append_row(row)
        logger.info(f"Sheets: строка добавлена -> {row}")
        return True

    except _json.JSONDecodeError as e:
        logger.error(f"Sheets error: невалидный JSON в GOOGLE_CREDENTIALS_JSON — {e}")
        return False
    except gspread.exceptions.SpreadsheetNotFound:
        logger.error(f"Sheets error: таблица {SPREADSHEET_ID} не найдена — проверь ID и доступ сервисного аккаунта")
        return False
    except gspread.exceptions.APIError as e:
        logger.error(f"Sheets API error: {e.response.status_code} — {e.response.text}")
        return False
    except Exception as e:
        logger.error(f"Sheets error: {type(e).__name__}: {e}")
        return False

# ─── KEYBOARDS ───────────────────────────────────────────

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Задать вопрос", callback_data="ai_chat")],
        [InlineKeyboardButton("📋 Залы и пакеты", callback_data="show_info")],
        [InlineKeyboardButton("🧮 Калькулятор стоимости", callback_data="calculator")],
        [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
        [InlineKeyboardButton("📍 Адрес и контакты", callback_data="contacts")],
    ])

def hall_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👑 Premium Hall (до 220 чел.)", callback_data="hall_premium")],
        [InlineKeyboardButton("🌟 Benefiss Hall (до 110 чел.)", callback_data="hall_benefis")],
        [InlineKeyboardButton("💎 VIP King Room (до 50 чел.)", callback_data="hall_vip")],
    ])

def halls_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👑 Premium Hall", callback_data="view_premium")],
        [InlineKeyboardButton("🌟 Benefiss Hall", callback_data="view_benefiss")],
        [InlineKeyboardButton("💎 VIP King Room", callback_data="view_vip")],
        [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
    ])

def time_keyboard():
    times = ["10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00"]
    rows = []
    row = []
    for i, t in enumerate(times):
        row.append(InlineKeyboardButton(t, callback_data=f"time_{t}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)

def back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")]])

def cancel_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("❌ Отмена", callback_data="main_menu")]])

def guests_keyboard():
    counts = [50, 70, 100, 110, 150, 180, 200, 220]
    rows = []
    row = []
    for n in counts:
        row.append(InlineKeyboardButton(str(n), callback_data=f"calc_{n}"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("✏️ Ввести своё число", callback_data="calc_custom")])
    rows.append([InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")])
    return InlineKeyboardMarkup(rows)

# ─── ВАЛИДАЦИЯ ───────────────────────────────────────────

def validate_phone(phone: str) -> str | None:
    """Возвращает нормализованный номер или None если невалидный."""
    digits = re.sub(r'\D', '', phone)
    if len(digits) == 11 and digits[0] in ('7', '8'):
        return '+7' + digits[1:]
    if len(digits) == 10 and digits[0] == '7':
        return '+7' + digits
    return None

# ─── КАЛЕНДАРЬ ───────────────────────────────────────────

MONTHS_RU = [
    '', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'
]
DAYS_RU = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']

def calendar_keyboard(year: int, month: int) -> InlineKeyboardMarkup:
    today = date.today()
    rows = []

    # Заголовок с месяцем и навигацией
    prev_month = month - 1 if month > 1 else 12
    prev_year  = year if month > 1 else year - 1
    next_month = month + 1 if month < 12 else 1
    next_year  = year if month < 12 else year + 1

    rows.append([
        InlineKeyboardButton("◀️", callback_data=f"cal_nav_{prev_year}_{prev_month}"),
        InlineKeyboardButton(f"{MONTHS_RU[month]} {year}", callback_data="cal_ignore"),
        InlineKeyboardButton("▶️", callback_data=f"cal_nav_{next_year}_{next_month}"),
    ])

    # Дни недели
    rows.append([InlineKeyboardButton(d, callback_data="cal_ignore") for d in DAYS_RU])

    # Дни месяца
    cal = calendar.monthcalendar(year, month)
    for week in cal:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(" ", callback_data="cal_ignore"))
            else:
                d = date(year, month, day)
                if d < today:
                    row.append(InlineKeyboardButton("✖️", callback_data="cal_ignore"))
                elif d == today:
                    row.append(InlineKeyboardButton(f"·{day}·", callback_data=f"cal_day_{year}_{month}_{day}"))
                else:
                    row.append(InlineKeyboardButton(str(day), callback_data=f"cal_day_{year}_{month}_{day}"))
        rows.append(row)

    rows.append([InlineKeyboardButton("❌ Отмена", callback_data="main_menu")])
    return InlineKeyboardMarkup(rows)

# ─── HANDLERS ────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    text = (
        "🎊 *Добро пожаловать в банкетный ресторан АЙСАФИ!*\n\n"
        "Организуем незабываемые торжества.\n\n"
        "👑 Premium Hall — до 220 персон\n"
        "🌟 Benefis Hall — до 100 персон\n"
        "💎 VIP Hall — до 50 персон\n\n"
        "Чем могу помочь?"
    )
    if update.message:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_keyboard())
    else:
        await update.callback_query.edit_message_text(text, parse_mode="Markdown", reply_markup=main_keyboard())
    return MAIN_MENU

async def show_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    text = (
        "🏛 *Залы АЙСАФИ:*\n\n"
        "👑 *Premium Hall* — до 220 персон\n"
        "🌟 *Benefis Hall* — до 100 персон\n"
        "💎 *VIP Hall* — до 50 персон\n\n"
        "━━━━━━━━━━━━━━━━━━━\n"
        "🍽 *Пакет 1 — 16 000 тг/персона:*\n"
        "• 4 вида салата\n"
        "• 2 холодных закуски\n"
        "• Бешбармак\n"
        "• Второе горячее\n\n"
        "🍽 *Пакет 2 — 14 000 тг/персона:*\n"
        "• 3 вида салата\n"
        "• 2 холодных закуски\n"
        "• Бешбармак\n"
        "• Второе горячее\n\n"
        "━━━━━━━━━━━━━━━━━━━\n"
        "_Салаты, закуски и горячее от ресторана._\n"
        "_Мясо на бешбармак и чайный стол от вас._"
    )
    await q.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Задать вопрос", callback_data="ai_chat")],
        [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
    ]))
    return MAIN_MENU


async def view_hall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    hall = q.data.replace("view_", "")

    halls = {
        "premium": {
            "photo": PHOTO_PREMIUM,
            "text": "\U0001f451 *Premium Hall*\n\n\U0001f465 До *220 персон*\n\u2728 Шикарная акустика\n\U0001f4a0 Хрустальные люстры\n\nИдеально для свадеб и больших торжеств.",
        },
        "benefiss": {
            "photo": PHOTO_BENEFISS,
            "text": "\U0001f31f *Benefiss Hall*\n\n\U0001f465 До *110 персон*\n\U0001fab9 Зеркальные столы\n\U0001fa91 Современные стулья\n\U0001f381 Заливка зала в подарок!\n\nОтличный выбор для тоев и юбилеев.",
        },
        "vip": {
            "photo": PHOTO_VIP,
            "text": "\U0001f48e *VIP King Room*\n\n\U0001f465 До *50 персон* + игровая\n\U0001f9e5 Гардероб, холл, туалеты\n\U0001f50a Шикарная акустика\n\u2705 Обновление 2024 года\n\nУютный зал для камерных мероприятий.",
        },
    }

    h = halls.get(hall, {})
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📅 Записаться", callback_data="start_booking")],
        [InlineKeyboardButton("◀️ Все залы", callback_data="show_info")],
        [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
    ])

    if h.get("photo"):
        await q.message.reply_photo(photo=h["photo"], caption=h["text"], parse_mode="Markdown", reply_markup=kb)
        await q.message.delete()
    else:
        await q.edit_message_text(h.get("text", "Зал не найден"), parse_mode="Markdown", reply_markup=kb)
    return MAIN_MENU

async def calculator(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text(
        "🧮 *Калькулятор стоимости*\n\n"
        "Выберите количество гостей:",
        parse_mode="Markdown",
        reply_markup=guests_keyboard()
    )
    return MAIN_MENU

async def calc_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    if q.data == "calc_custom":
        context.user_data["awaiting_guests"] = True
        await q.edit_message_text(
            "✏️ Введите количество гостей числом:",
            reply_markup=back_keyboard()
        )
        return BOOKING_GUESTS

    guests = int(q.data.replace("calc_", ""))
    await q.edit_message_text(
        _calc_text(guests),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
            [InlineKeyboardButton("🔄 Другое количество", callback_data="calculator")],
            [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
        ])
    )
    return MAIN_MENU

async def calc_custom_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        guests = int(update.message.text.strip())
        if guests < 1 or guests > 500:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "❌ Введите число от 1 до 500:",
            reply_markup=back_keyboard()
        )
        return BOOKING_GUESTS

    await update.message.reply_text(
        _calc_text(guests),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
            [InlineKeyboardButton("🔄 Другое количество", callback_data="calculator")],
            [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
        ])
    )
    return MAIN_MENU

def _calc_text(guests: int) -> str:
    p1 = guests * 16000
    p2 = guests * 14000

    if guests <= 50:
        hall = "💎 VIP King Room (до 50 чел.)"
    elif guests <= 110:
        hall = "🌟 Benefiss Hall (до 110 чел.)"
    elif guests <= 220:
        hall = "👑 Premium Hall (до 220 чел.)"
    else:
        hall = "⚠️ Уточните у менеджера — гостей больше 220"

    return (
        f"🧮 *Расчёт стоимости на {guests} гостей:*\n\n"
        f"🏛 Рекомендуемый зал: *{hall}*\n\n"
        f"🍽 *Пакет 1* — 16 000 тг/чел:\n"
        f"   Итого: *{p1:,} тенге*\n\n"
        f"🍽 *Пакет 2* — 14 000 тг/чел:\n"
        f"   Итого: *{p2:,} тенге*\n\n"
        f"_Мясо на бешбармак и чайный стол — от вас._\n"
        f"_Точную стоимость уточняйте у менеджера._"
    ).replace(",", " ")

async def contacts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text(
        "📍 *АЙСАФИ — контакты:*\n\n"
        "🗺 Адрес: *Наурызбай батыра 22*\n"
        "🕐 Работаем: 9:00 — 22:00\n\n"
        "[📍 Открыть на 2GIS](https://2gis.kz/search/Наурызбай%20батыра%2022)",
        parse_mode="Markdown",
        reply_markup=back_keyboard(),
        disable_web_page_preview=True
    )
    return MAIN_MENU

# ─── AI CHAT ─────────────────────────────────────────────

async def ai_chat_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["chat_history"] = []
    await q.edit_message_text(
        "💬 *Спросите что угодно об АЙСАФИ*\n\n"
        "_Например: сколько стоит зал на 150 человек?_",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
            [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
        ])
    )
    return AI_CHAT

async def ai_chat_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_text = update.message.text
    history = context.user_data.get("chat_history", [])
    msg = await update.message.reply_text("⏳ Думаю...")
    try:
        client = Groq(api_key=GROQ_API_KEY)
        history.append({"role": "user", "content": user_text})
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history[-10:]
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            temperature=0.5,
            max_tokens=800,
        )
        answer = response.choices[0].message.content
        history.append({"role": "assistant", "content": answer})
        context.user_data["chat_history"] = history
        await msg.edit_text(answer, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📅 Записаться на консультацию", callback_data="start_booking")],
            [InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")],
        ]))
    except Exception as e:
        logger.error(f"AI error: {e}")
        await msg.edit_text("Извините, ошибка. Попробуйте ещё раз.", reply_markup=back_keyboard())
    return AI_CHAT

# ─── BOOKING ─────────────────────────────────────────────

async def start_booking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["booking"] = {}
    await q.edit_message_text(
        "📅 *Запись на консультацию*\n\nШаг 1/5 — Введите ваше *имя:*",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard()
    )
    return BOOKING_NAME

async def booking_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["booking"]["name"] = update.message.text.strip()
    await update.message.reply_text(
        "📱 Шаг 2/5 — Введите *номер телефона:*",
        parse_mode="Markdown", reply_markup=cancel_keyboard()
    )
    return BOOKING_PHONE

async def booking_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    normalized = validate_phone(raw)
    if not normalized:
        await update.message.reply_text(
            "❌ Неверный формат номера. Введите казахстанский номер:\n"
            "_Например: +77001234567 или 87001234567_",
            parse_mode="Markdown", reply_markup=cancel_keyboard()
        )
        return BOOKING_PHONE
    context.user_data["booking"]["phone"] = normalized
    today = date.today()
    await update.message.reply_text(
        "📆 Шаг 3/5 — Выберите *дату консультации:*",
        parse_mode="Markdown",
        reply_markup=calendar_keyboard(today.year, today.month)
    )
    return BOOKING_DATE

async def booking_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка навигации по календарю и выбора дня."""
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "cal_ignore":
        return BOOKING_DATE

    if data.startswith("cal_nav_"):
        _, _, year, month = data.split("_")
        await q.edit_message_text(
            "📆 Шаг 3/5 — Выберите *дату консультации:*",
            parse_mode="Markdown",
            reply_markup=calendar_keyboard(int(year), int(month))
        )
        return BOOKING_DATE

    if data.startswith("cal_day_"):
        _, _, year, month, day = data.split("_")
        chosen = date(int(year), int(month), int(day))
        if chosen < date.today():
            await q.answer("Нельзя выбрать прошедшую дату!", show_alert=True)
            return BOOKING_DATE
        context.user_data["booking"]["date"] = chosen.strftime("%d.%m.%Y")
        await q.edit_message_text(
            "🕐 Шаг 4/5 — Выберите *удобное время:*",
            parse_mode="Markdown", reply_markup=time_keyboard()
        )
        return BOOKING_TIME

    return BOOKING_DATE

async def booking_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["booking"]["time"] = q.data.replace("time_", "")
    await q.edit_message_text(
        "🏛 Шаг 5/5 — Выберите *интересующий зал:*",
        parse_mode="Markdown", reply_markup=hall_keyboard()
    )
    return BOOKING_HALL

async def booking_hall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    hall_map = {
        "hall_premium": "👑 Premium Hall (до 220 чел.)",
        "hall_benefis": "🌟 Benefis Hall (до 100 чел.)",
        "hall_vip":     "💎 VIP Hall (до 50 чел.)",
    }
    context.user_data["booking"]["hall"] = hall_map.get(q.data, q.data)
    b = context.user_data["booking"]
    await q.edit_message_text(
        f"✅ *Проверьте данные:*\n\n"
        f"👤 Имя: *{b['name']}*\n"
        f"📱 Телефон: *{b['phone']}*\n"
        f"📆 Дата: *{b['date']}*\n"
        f"🕐 Время: *{b['time']}*\n"
        f"🏛 Зал: *{b['hall']}*\n\nВсё верно?",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Подтвердить", callback_data="confirm_yes")],
            [InlineKeyboardButton("❌ Отменить", callback_data="confirm_no")],
        ])
    )
    return BOOKING_CONFIRM

async def booking_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "confirm_no":
        await q.edit_message_text("❌ Запись отменена.", reply_markup=back_keyboard())
        return MAIN_MENU
    b = context.user_data["booking"]
    saved = save_to_sheets(b) if SPREADSHEET_ID else False
    if OWNER_CHAT_ID:
        try:
            await q.get_bot().send_message(
                chat_id=OWNER_CHAT_ID,
                text=(
                    f"🔔 *Новая запись на консультацию!*\n\n"
                    f"👤 {b['name']}\n"
                    f"📱 {b['phone']}\n"
                    f"📆 {b['date']} в {b['time']}\n"
                    f"🏛 {b['hall']}"
                ),
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"Owner notify error: {e}")
    if not saved:
        logger.warning(f"Sheets: не удалось сохранить запись. Данные: {b}")
        if OWNER_CHAT_ID:
            try:
                await q.get_bot().send_message(
                    chat_id=OWNER_CHAT_ID,
                    text="⚠️ *Ошибка записи в Google Sheets!*\nПроверь логи бота.",
                    parse_mode="Markdown"
                )
            except Exception:
                pass
    sheets_note = "\n✅ Запись сохранена в таблице." if saved else "\n⚠️ Не удалось сохранить в таблицу — менеджер уведомлён."
    await q.edit_message_text(
        f"🎉 *Запись подтверждена!*\n\n"
        f"Ждём вас {b['date']} в {b['time']}.\n"
        f"Адрес: Наурызбай батыра 22\n\n"
        f"Менеджер свяжется с вами по номеру *{b['phone']}*{sheets_note}",
        parse_mode="Markdown",
        reply_markup=back_keyboard()
    )
    return MAIN_MENU

async def main_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    return await start(update, context)

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Отменено. /start", reply_markup=main_keyboard())
    return MAIN_MENU

# ─── WEBHOOK ─────────────────────────────────────────────

async def health(request):
    return web.Response(text="OK")

async def webhook_handler(request):
    ptb = request.app["ptb_app"]
    data = await request.json()
    update = Update.de_json(data, ptb.bot)
    await ptb.process_update(update)
    return web.Response(text="ok")

async def on_startup(aio_app):
    ptb = aio_app["ptb_app"]
    await ptb.initialize()
    await ptb.bot.set_webhook(url=f"{WEBHOOK_URL}/webhook", allowed_updates=Update.ALL_TYPES)
    await ptb.start()
    logger.info(f"Webhook: {WEBHOOK_URL}/webhook")

async def on_shutdown(aio_app):
    ptb = aio_app["ptb_app"]
    await ptb.bot.delete_webhook()
    await ptb.stop()
    await ptb.shutdown()

# ─── MAIN ────────────────────────────────────────────────

def build_app(use_webhook: bool):
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN не задан в .env")
    if not GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY не задан в .env")

    if use_webhook:
        app = Application.builder().token(BOT_TOKEN).updater(None).build()
    else:
        app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            MAIN_MENU: [
                CallbackQueryHandler(show_info,          pattern="^show_info$"),
                CallbackQueryHandler(view_hall,          pattern="^view_"),
                CallbackQueryHandler(contacts,           pattern="^contacts$"),
                CallbackQueryHandler(ai_chat_start,      pattern="^ai_chat$"),
                CallbackQueryHandler(start_booking,      pattern="^start_booking$"),
                CallbackQueryHandler(calculator,         pattern="^calculator$"),
                CallbackQueryHandler(calc_result,        pattern="^calc_"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            AI_CHAT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ai_chat_message),
                CallbackQueryHandler(start_booking,      pattern="^start_booking$"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, booking_name),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_PHONE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, booking_phone),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_DATE: [
                CallbackQueryHandler(booking_date, pattern="^cal_"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_TIME: [
                CallbackQueryHandler(booking_time, pattern="^time_"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_HALL: [
                CallbackQueryHandler(booking_hall, pattern="^hall_"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_CONFIRM: [
                CallbackQueryHandler(booking_confirm, pattern="^confirm_"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
            BOOKING_GUESTS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, calc_custom_input),
                CallbackQueryHandler(calculator,         pattern="^calculator$"),
                CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        per_user=True,
        allow_reentry=True,
    )
    app.add_handler(conv)
    return app


def main():
    use_webhook = bool(WEBHOOK_URL)

    if use_webhook:
        logger.info(f"Webhook: {WEBHOOK_URL}")
        aio_app = web.Application()
        aio_app["ptb_app"] = build_app(use_webhook=True)
        aio_app.router.add_get("/",        health)
        aio_app.router.add_get("/health",  health)
        aio_app.router.add_post("/webhook", webhook_handler)
        aio_app.on_startup.append(on_startup)
        aio_app.on_shutdown.append(on_shutdown)
        port = int(os.getenv("PORT", 8080))
        logger.info(f"Бот АЙСАФИ запущен на порту {port}")
        web.run_app(aio_app, host="0.0.0.0", port=port)
    else:
        logger.info("Polling режим (локальный тест)")
        app = build_app(use_webhook=False)
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
