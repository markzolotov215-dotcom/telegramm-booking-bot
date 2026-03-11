import telebot
import sqlite3
import calendar
from datetime import datetime, timedelta, timezone
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup

TOKEN = "8731038556:AAFGzDxx-G8cU3QPYJLLgV7iZBrLzKZ_qwM"
GROUP_ID = -5206892788

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# ---------------- БАЗА ----------------

conn = sqlite3.connect("restaurant.db", check_same_thread=False)
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS bookings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT,
    time TEXT,
    table_num TEXT,
    people TEXT,
    client TEXT,
    staff TEXT,
    deposit INTEGER DEFAULT 0,
    daily_number INTEGER
)
""")

# Добавляем поля, если их нет
for column, definition in [("deposit", "INTEGER DEFAULT 0"), ("daily_number", "INTEGER")]:
    try:
        cursor.execute(f"ALTER TABLE bookings ADD COLUMN {column} {definition}")
        conn.commit()
    except sqlite3.OperationalError:
        pass

user_data = {}

# ---------------- АВТООЧИСТКА СТАРЫХ БРОНЕЙ ----------------

def cleanup_old_bookings():
    now_utc = datetime.now(timezone.utc)
    today = now_utc.date()
    threshold_date = today - timedelta(days=3)
    threshold_str = threshold_date.strftime("%Y-%m-%d")

    cursor.execute("DELETE FROM bookings WHERE date < ?", (threshold_str,))
    deleted_count = cursor.rowcount
    conn.commit()

    if deleted_count > 0:
        print(f"[AUTO-CLEANUP] Удалено {deleted_count} старых броней (до {threshold_str})")
        # Если хочешь уведомление в группу — раскомментируй:
        # bot.send_message(GROUP_ID, f"🧹 Очищено {deleted_count} броней старше 3 дней (до {threshold_str})")

# ---------------- МЕНЮ ----------------

def main_menu():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add("📅 Новая бронь")
    kb.add("📊 Статистика")
    kb.add("✏ Редактировать бронь", "❌ Удалить бронь")
    return kb

# ---------------- КАЛЕНДАРЬ ----------------

def create_calendar(year, month):
    markup = InlineKeyboardMarkup(row_width=7)
    month_name = f"{calendar.month_name[month]} {year}"
    markup.row(
        InlineKeyboardButton("⬅", callback_data=f"prev_{year}_{month}"),
        InlineKeyboardButton(month_name, callback_data="ignore"),
        InlineKeyboardButton("➡", callback_data=f"next_{year}_{month}")
    )
    days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    markup.row(*[InlineKeyboardButton(d, callback_data="ignore") for d in days])

    cal = calendar.monthcalendar(year, month)
    for week in cal:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(" ", callback_data="ignore"))
            else:
                date_str = f"{year}-{month:02d}-{day:02d}"
                row.append(InlineKeyboardButton(str(day), callback_data=f"date_{date_str}"))
        markup.row(*row)
    return markup

# ---------------- START ----------------

@bot.message_handler(commands=['start'])
def start(message):
    bot.send_message(message.chat.id, "Добро пожаловать", reply_markup=main_menu())

# ---------------- НОВАЯ БРОНЬ ----------------

@bot.message_handler(func=lambda m: m.text == "📅 Новая бронь")
def new_booking(message):
    now = datetime.now()
    bot.send_message(
        message.chat.id,
        "Выберите дату",
        reply_markup=create_calendar(now.year, now.month)
    )

@bot.callback_query_handler(func=lambda c: c.data.startswith("prev_") or c.data.startswith("next_"))
def switch_month(call):
    action, year_str, month_str = call.data.split("_")
    year, month = int(year_str), int(month_str)

    if action == "next":
        month += 1
        if month > 12:
            month = 1
            year += 1
    else:
        month -= 1
        if month < 1:
            month = 12
            year -= 1

    bot.edit_message_reply_markup(
        call.message.chat.id,
        call.message.message_id,
        reply_markup=create_calendar(year, month)
    )

@bot.callback_query_handler(func=lambda c: c.data.startswith("date_"))
def choose_date(call):
    date = call.data.split("_")[1]
    user_data[call.from_user.id] = {"date": date}
    bot.send_message(call.message.chat.id, "Введите время (пример 19:30)")
    bot.register_next_step_handler(call.message, get_time)

# ---------------- ЦЕПОЧКА ВВОДА ----------------

def is_menu_button(text):
    return text in ["📅 Новая бронь", "📊 Статистика", "✏ Редактировать бронь", "❌ Удалить бронь"]

def get_time(message):
    if is_menu_button(message.text): return
    user_data[message.from_user.id]["time"] = message.text
    bot.send_message(message.chat.id, "Введите номер стола (1-15)")
    bot.register_next_step_handler(message, get_table)

def get_table(message):
    if is_menu_button(message.text): return
    user_data[message.from_user.id]["table"] = message.text
    bot.send_message(message.chat.id, "Введите количество человек")
    bot.register_next_step_handler(message, get_people)

def get_people(message):
    if is_menu_button(message.text): return
    user_data[message.from_user.id]["people"] = message.text
    bot.send_message(message.chat.id, "Введите имя клиента")
    bot.register_next_step_handler(message, get_client)

def get_client(message):
    if is_menu_button(message.text): return
    user_data[message.from_user.id]["client"] = message.text
    bot.send_message(message.chat.id, "Введите имя сотрудника")
    bot.register_next_step_handler(message, get_staff)

def get_staff(message):
    if is_menu_button(message.text): return
    user_data[message.from_user.id]["staff"] = message.text
    confirm_booking(message)

# ---------------- ПОДТВЕРЖДЕНИЕ ----------------

def confirm_booking(message):
    uid = message.from_user.id
    if uid not in user_data:
        bot.send_message(message.chat.id, "Сессия устарела. Начните заново.")
        return

    data = user_data[uid]

    cursor.execute(
        "SELECT 1 FROM bookings WHERE date=? AND time=? AND table_num=?",
        (data["date"], data["time"], data["table"])
    )
    if cursor.fetchone():
        bot.send_message(message.chat.id, "❌ Этот стол уже забронирован на это время")
        user_data.pop(uid, None)
        return

    text = f"""
<b>Подтвердить бронь?</b>

Дата:   {data['date']}
Время:  {data['time']}
Стол:   {data['table']}
Гостей: {data['people']}

Клиент:    {data['client']}
Сотрудник: {data['staff']}
"""

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("✅ Внесена предоплата", callback_data="deposit_yes"),
        InlineKeyboardButton("✖ Без предоплаты",    callback_data="deposit_no")
    )

    bot.send_message(message.chat.id, text, reply_markup=markup)

# ---------------- ОБРАБОТКА ПРЕДОПЛАТЫ ----------------

@bot.callback_query_handler(func=lambda c: c.data in ["deposit_yes", "deposit_no"])
def process_deposit_choice(call):
    uid = call.from_user.id
    if uid not in user_data or "date" not in user_data[uid]:
        bot.answer_callback_query(call.id, "Сессия устарела. Начните заново.", show_alert=True)
        return

    data = user_data[uid]

    cursor.execute(
        "SELECT 1 FROM bookings WHERE date=? AND time=? AND table_num=?",
        (data["date"], data["time"], data["table"])
    )
    if cursor.fetchone():
        bot.answer_callback_query(call.id, "Стол уже занят!", show_alert=True)
        user_data.pop(uid, None)
        return

    if call.data == "deposit_no":
        deposit_amount = 0

        cursor.execute("SELECT COUNT(*) FROM bookings WHERE date = ?", (data["date"],))
        count = cursor.fetchone()[0]
        daily_number = count + 1

        cursor.execute(
            """INSERT INTO bookings 
               (date, time, table_num, people, client, staff, deposit, daily_number)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["date"], data["time"], data["table"], data["people"],
             data["client"], data["staff"], deposit_amount, daily_number)
        )
        conn.commit()

        dep_text = "Без предоплаты"

        confirm_text = f"""
<b>Бронь создана</b>

Номер на {data['date']}: #{daily_number}

{data['date']} {data['time']}
Стол {data['table']} • {data['people']} чел.
Клиент: {data['client']}
Сотрудник: {data['staff']}
{dep_text}
"""

        bot.send_message(call.message.chat.id, confirm_text, parse_mode="HTML")
        bot.send_message(GROUP_ID, confirm_text, parse_mode="HTML")
        bot.answer_callback_query(call.id, f"Бронь #{daily_number} сохранена")
        user_data.pop(uid, None)
        return

    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, "Введите сумму предоплаты (руб):")
    bot.register_next_step_handler_by_chat_id(
        call.message.chat.id,
        lambda m: process_deposit_amount(m, uid)
    )

def process_deposit_amount(message, uid):
    if uid not in user_data:
        bot.send_message(message.chat.id, "Сессия устарела.")
        return

    data = user_data[uid]

    try:
        amount = int(message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        bot.send_message(message.chat.id, "Введите положительное число.")
        bot.register_next_step_handler_by_chat_id(
            message.chat.id,
            lambda m: process_deposit_amount(m, uid)
        )
        return

    cursor.execute("SELECT COUNT(*) FROM bookings WHERE date = ?", (data["date"],))
    count = cursor.fetchone()[0]
    daily_number = count + 1

    cursor.execute(
        """INSERT INTO bookings 
           (date, time, table_num, people, client, staff, deposit, daily_number)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (data["date"], data["time"], data["table"], data["people"],
         data["client"], data["staff"], amount, daily_number)
    )
    conn.commit()

    dep_text = f"Предоплата: {amount} ₽"

    confirm_text = f"""
<b>Бронь создана</b>

Номер на {data['date']}: #{daily_number}

{data['date']} {data['time']}
Стол {data['table']} • {data['people']} чел.
Клиент: {data['client']}
Сотрудник: {data['staff']}
{dep_text}
"""

    bot.send_message(message.chat.id, confirm_text, parse_mode="HTML")
    bot.send_message(GROUP_ID, confirm_text, parse_mode="HTML")
    user_data.pop(uid, None)

# ---------------- СТАТИСТИКА ----------------

@bot.message_handler(func=lambda m: m.text == "📊 Статистика")
def statistics(message):
    cleanup_old_bookings()  # ← здесь происходит очистка старых броней

    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(InlineKeyboardButton("Сегодня",         callback_data="stats_today"))
    markup.add(InlineKeyboardButton("Текущая неделя (UTC)", callback_data="stats_week"))
    markup.add(InlineKeyboardButton("Произвольный диапазон", callback_data="stats_range"))

    bot.send_message(message.chat.id, "Выберите период:", reply_markup=markup)

@bot.callback_query_handler(func=lambda c: c.data == "stats_today")
def stats_today(call):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cursor.execute(
        "SELECT id, daily_number, time, table_num, people, client, staff, deposit "
        "FROM bookings WHERE date = ? ORDER BY time",
        (today,)
    )
    rows = cursor.fetchall()

    if not rows:
        bot.send_message(call.message.chat.id, f"Сегодня ({today}) броней нет")
        return

    text = f"<b>Брони на {today}</b>\n\n"
    markup = InlineKeyboardMarkup(row_width=1)

    for r in rows:
        dep = f" | пред. {r[7]}₽" if r[7] > 0 else ""
        line = f"#{r[1]} | {r[2]} | стол {r[3]} | {r[4]} чел | {r[5]} | {r[6]}{dep}"
        text += line + "\n"
        markup.add(InlineKeyboardButton(line, callback_data=f"show_booking_{r[0]}"))

    bot.send_message(call.message.chat.id, text, reply_markup=markup, parse_mode="HTML")

@bot.callback_query_handler(func=lambda c: c.data == "stats_week")
def stats_week(call):
    now_utc = datetime.now(timezone.utc)
    today = now_utc.date()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)

    start_str = monday.strftime("%Y-%m-%d")
    end_str = sunday.strftime("%Y-%m-%d")

    cursor.execute(
        """SELECT id, daily_number, date, time, table_num, people, client, staff, deposit 
           FROM bookings WHERE date BETWEEN ? AND ? ORDER BY date, time""",
        (start_str, end_str)
    )
    rows = cursor.fetchall()

    if not rows:
        bot.send_message(call.message.chat.id, f"За неделю ({start_str} — {end_str}) броней нет")
        return

    text = f"<b>Брони за неделю (UTC) {start_str} — {end_str}</b>\n\n"
    markup = InlineKeyboardMarkup(row_width=1)

    for r in rows:
        dep = f" | пред. {r[8]}₽" if r[8] > 0 else ""
        line = f"#{r[1]} | {r[2]} {r[3]} | стол {r[4]} | {r[5]} чел | {r[6]} | {r[7]}{dep}"
        text += line + "\n"
        markup.add(InlineKeyboardButton(line, callback_data=f"show_booking_{r[0]}"))

    bot.send_message(call.message.chat.id, text, reply_markup=markup, parse_mode="HTML")

@bot.callback_query_handler(func=lambda c: c.data.startswith("show_booking_"))
def show_booking_detail(call):
    try:
        bid = int(call.data.split("_")[2])
    except:
        bot.answer_callback_query(call.id, "Ошибка", show_alert=True)
        return

    cursor.execute("SELECT * FROM bookings WHERE id = ?", (bid,))
    row = cursor.fetchone()
    if not row:
        bot.send_message(call.message.chat.id, "Бронь не найдена")
        return

    dep_text = f"\nПредоплата: {row[7]} ₽" if row[7] > 0 else "\nБез предоплаты"

    text = f"""
<b>Бронь #{row[8]} на {row[1]}</b> (глобальный ID: {row[0]})

Дата:   {row[1]}
Время:  {row[2]}
Стол:   {row[3]}
Гостей: {row[4]}

Клиент:    {row[5]}
Сотрудник: {row[6]}
{dep_text}
"""
    bot.send_message(call.message.chat.id, text, parse_mode="HTML")

# ---------------- ДИАПАЗОН ----------------

@bot.callback_query_handler(func=lambda c: c.data == "stats_range")
def stats_range(call):
    bot.send_message(call.message.chat.id, "Введите диапазон дат\nпример: 2026-03-10 2026-03-17")
    bot.register_next_step_handler(call.message, show_range)

def show_range(message):
    try:
        start, end = message.text.split()
    except:
        bot.send_message(message.chat.id, "Неверный формат. Пример: 2026-03-10 2026-03-17")
        return

    cursor.execute(
        """SELECT daily_number, date, time, table_num, people, client, staff, deposit 
           FROM bookings WHERE date BETWEEN ? AND ? ORDER BY date, time""",
        (start, end)
    )
    rows = cursor.fetchall()

    if not rows:
        bot.send_message(message.chat.id, f"За {start} — {end} броней нет")
        return

    text = f"<b>Брони за период {start} — {end}</b>\n\n"
    for r in rows:
        dep = f" | пред. {r[7]}₽" if r[7] > 0 else ""
        text += f"#{r[0]} | {r[1]} {r[2]} | стол {r[3]} | {r[4]} чел | {r[5]} | {r[6]}{dep}\n"

    bot.send_message(message.chat.id, text, parse_mode="HTML")

# ---------------- УДАЛЕНИЕ / РЕДАКТИРОВАНИЕ ----------------

@bot.message_handler(func=lambda m: m.text == "❌ Удалить бронь")
def delete_booking(message):
    bot.send_message(message.chat.id, "Введите глобальный ID брони")
    bot.register_next_step_handler(message, delete_by_id)

def delete_by_id(message):
    try:
        bid = int(message.text)
        cursor.execute("DELETE FROM bookings WHERE id=?", (bid,))
        conn.commit()
        bot.send_message(message.chat.id, f"Бронь удалена" if cursor.rowcount > 0 else "Не найдена")
    except:
        bot.send_message(message.chat.id, "Введите число — глобальный ID")

@bot.message_handler(func=lambda m: m.text == "✏ Редактировать бронь")
def edit_booking(message):
    bot.send_message(message.chat.id, "Введите глобальный ID брони")
    bot.register_next_step_handler(message, edit_id)

def edit_id(message):
    try:
        bid = int(message.text)
        user_data[message.from_user.id] = {"edit_id": bid}
        bot.send_message(message.chat.id, "Введите новое время (пример 19:30)")
        bot.register_next_step_handler(message, save_edit)
    except:
        bot.send_message(message.chat.id, "Ошибка. Введите число")

def save_edit(message):
    uid = message.from_user.id
    if uid not in user_data or "edit_id" not in user_data[uid]:
        return
    bid = user_data[uid]["edit_id"]
    new_time = message.text.strip()

    cursor.execute("UPDATE bookings SET time=? WHERE id=?", (new_time, bid))
    conn.commit()
    bot.send_message(message.chat.id, "Время обновлено" if cursor.rowcount > 0 else "Бронь не найдена")
    user_data.pop(uid, None)

# ---------------- ЗАПУСК ----------------

print("BOT STARTED")
bot.infinity_polling(skip_pending=True)
