import asyncio
import logging
import datetime
import time
import json
import os
import threading
import shutil
from pathlib import Path

from telethon import TelegramClient, events
from telethon.errors import (
    FloodWaitError, SessionPasswordNeededError, PhoneCodeInvalidError,
    PhoneNumberBannedError, UserDeactivatedBanError, ChatWriteForbiddenError
)
from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument
import telegram.error
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# Настройка логирования - только важные сообщения
logging.basicConfig(
    format='%(asctime)s - %(levelname)s - %(message)s',
    level=logging.WARNING
)

logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('telegram').setLevel(logging.WARNING)
logging.getLogger('telethon').setLevel(logging.WARNING)

BOT_TOKEN = "8450275503:AAGK7JxrhN_Oqfplnvnpsro5JAuegLYsEHI"
OWNER_ID = 8481446988
API_ID = 23012670
API_HASH = "452ee0e6f207ec490a91917155224b8c"

SESSIONS_DIR = "sessions"
USERS_FILE = "users_data.json"
CHATS_FILE = "chats_data.json"
ACCOUNTS_FILE = "accounts_ownership.json"
LOGS_FILE = "user_activity.json"

Path(SESSIONS_DIR).mkdir(parents=True, exist_ok=True)

def load_json(filename):
    if os.path.exists(filename):
        with open(filename, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def save_json(data, filename):
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def log_activity(user_id, username, action, details=""):
    """Логирует действия пользователей"""
    activity = load_json(LOGS_FILE)
    
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    log_entry = {
        "timestamp": timestamp,
        "user_id": user_id,
        "username": username,
        "action": action,
        "details": details
    }
    
    if "logs" not in activity:
        activity["logs"] = []
    
    activity["logs"].append(log_entry)
    
    if len(activity["logs"]) > 1000:
        activity["logs"] = activity["logs"][-1000:]
    
    save_json(activity, LOGS_FILE)
    
    print(f"👤 [{timestamp}] {username} (ID: {user_id}) - {action} {details}")

users = load_json(USERS_FILE)
chat_folders = load_json(CHATS_FILE)
accounts_ownership = load_json(ACCOUNTS_FILE)

# Если админа нет в users, добавляем его автоматически
if str(OWNER_ID) not in users:
    users[str(OWNER_ID)] = {
        'subscription_end': '2099-12-31T23:59:59',
        'username': 'Admin'
    }
    save_json(users, USERS_FILE)

user_states = {}
broadcast_status = {"running": False, "progress": 0, "total": 0}

def get_session_path(phone):
    clean = phone.replace("+", "").replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    return os.path.join(SESSIONS_DIR, f"session_{clean}.session")

def get_all_sessions():
    sessions = []
    if os.path.exists(SESSIONS_DIR):
        for f in os.listdir(SESSIONS_DIR):
            if f.startswith("session_") and f.endswith(".session"):
                phone_part = f.replace("session_", "").replace(".session", "")
                sessions.append("+" + phone_part)
    return sessions

def get_user_accounts(user_id):
    """Возвращает аккаунты, доступные пользователю."""
    if user_id == OWNER_ID:
        return get_all_sessions()
    return accounts_ownership.get(str(user_id), [])

def add_account_to_user(user_id, phone):
    """Добавляет аккаунт пользователю."""
    if str(user_id) not in accounts_ownership:
        accounts_ownership[str(user_id)] = []
    if phone not in accounts_ownership[str(user_id)]:
        accounts_ownership[str(user_id)].append(phone)
        save_json(accounts_ownership, ACCOUNTS_FILE)

def get_main_keyboard(user_id):
    my_accounts = get_user_accounts(user_id)

    keyboard = [
        [InlineKeyboardButton("👤 Мой профиль", callback_data="profile")],
        [InlineKeyboardButton("📢 Рассылка", callback_data="broadcast")],
        [InlineKeyboardButton("📁 Мои чаты", callback_data="chat_folders")],
        [InlineKeyboardButton("📱 Мои аккаунты", callback_data="my_accounts")],
    ]

    if user_id == OWNER_ID:
        keyboard.append([InlineKeyboardButton("👑 Админ-панель", callback_data="admin_panel")])

    keyboard.append([InlineKeyboardButton("👨‍💻 Разработчик", callback_data="developer")])
    return InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.full_name
    log_activity(user_id, username, "Запустил бота", "/start")

    # Проверяем доступ
    if str(user_id) not in users and user_id != OWNER_ID:
        log_activity(user_id, username, "Отказано в доступе", "Нет подписки")
        await update.message.reply_text(
            "👋 Добро пожаловать! Для доступа оплатите подписку.\n"
            "Обратитесь к владельцу бота.\n\n"
            f"Ваш ID: `{user_id}`",
            parse_mode='Markdown'
        )
        return

    my_accounts = get_user_accounts(user_id)

    if user_id == OWNER_ID:
        welcome = (
            f"👑 Админ-панель\n\n"
            f"📱 Всего аккаунтов в системе: {len(get_all_sessions())}\n"
            f"👥 Пользователей: {len(users)}\n\n"
            f"Выберите действие:"
        )
    else:
        welcome = (
            f"🎉 Добро пожаловать, {username}!\n\n"
            f"📱 Ваших аккаунтов: {len(my_accounts)}\n\n"
            f"Выберите действие:"
        )

    await update.message.reply_text(welcome, reply_markup=get_main_keyboard(user_id))

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    username = query.from_user.username or query.from_user.full_name

    if str(user_id) not in users and user_id != OWNER_ID:
        await query.edit_message_text("❌ Доступ не предоставлен. Обратитесь к администратору.")
        return

    action_map = {
        "profile": "Открыл профиль",
        "broadcast": "Начал рассылку",
        "chat_folders": "Управление чатами",
        "my_accounts": "Просмотр аккаунтов",
        "admin_panel": "Админ-панель",
        "developer": "Информация о разработчике",
        "grant_access_menu": "Меню выдачи доступа",
        "admin_accounts": "Просмотр всех аккаунтов",
        "admin_broadcast": "Массовая рассылка",
        "list_users": "Список пользователей"
    }
    
    action = action_map.get(query.data, query.data)
    log_activity(user_id, username, "Нажал кнопку", action)

    if query.data == "profile":
        await show_profile(query, user_id)
    elif query.data == "broadcast":
        await start_broadcast(query, context)
    elif query.data == "chat_folders":
        await manage_chat_folders(query, context)
    elif query.data == "my_accounts":
        await show_my_accounts(query, user_id)
    elif query.data == "admin_panel":
        await show_admin_panel(query)
    elif query.data == "admin_accounts":
        await show_all_accounts_admin(query)
    elif query.data == "admin_broadcast":
        await admin_broadcast_all(query, context)
    elif query.data == "developer":
        await show_developer(query, user_id)
    elif query.data == "grant_access_menu":
        await show_grant_access_menu(query)
    elif query.data == "list_users":
        await list_users(query)

async def show_admin_panel(query):
    """Показывает админ-панель"""
    keyboard = [
        [InlineKeyboardButton("📱 Все аккаунты", callback_data="admin_accounts")],
        [InlineKeyboardButton("📢 Массовая рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton("👥 Выдать доступ", callback_data="grant_access_menu")],
        [InlineKeyboardButton("👤 Список пользователей", callback_data="list_users")],
        [InlineKeyboardButton("⬅ Назад", callback_data="profile")]
    ]
    
    await query.edit_message_text(
        "👑 **Админ-панель**\n\n"
        "Выберите действие:",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def show_grant_access_menu(query):
    """Показывает меню выдачи доступа"""
    await query.edit_message_text(
        "👑 **Выдача доступа**\n\n"
        "Используйте команду:\n"
        "`/grant ID_пользователя количество_дней`\n\n"
        "Например:\n"
        "`/grant 123456789 30` - доступ на 30 дней\n"
        "`/grant 123456789` - доступ навсегда\n\n"
        "Пользователь может узнать свой ID отправив /start боту",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📋 Список пользователей", callback_data="list_users")],
            [InlineKeyboardButton("⬅ Назад", callback_data="admin_panel")]
        ])
    )

async def show_profile(query, user_id):
    user_id_str = str(user_id)
    if user_id_str in users:
        user_data = users[user_id_str]
        end_date = datetime.datetime.fromisoformat(user_data['subscription_end'])
        days_left = (end_date - datetime.datetime.now()).days
        subscription_status = f"{max(days_left, 0)} дней" if days_left > 0 else "❌ Истекла"
    else:
        subscription_status = "👑 Администратор"
        days_left = "∞"

    my_accounts = get_user_accounts(user_id)

    await query.edit_message_text(
        f"👤 **Профиль**\n\n"
        f"Имя: {query.from_user.full_name}\n"
        f"Username: @{query.from_user.username or 'Нет'}\n"
        f"ID: `{user_id}`\n"
        f"Подписка: {subscription_status}\n"
        f"Аккаунтов: {len(my_accounts)}",
        parse_mode='Markdown',
        reply_markup=get_main_keyboard(user_id)
    )

async def show_my_accounts(query, user_id):
    my_accounts = get_user_accounts(user_id)
    if not my_accounts:
        await query.edit_message_text(
            "📱 У вас нет аккаунтов.\n\n"
            "Добавьте командой:\n"
            "/addaccount +79991234567",
            reply_markup=get_main_keyboard(user_id)
        )
        return

    account_list = "\n".join([f"📱 {acc}" for acc in my_accounts])
    keyboard = [
        [InlineKeyboardButton("➕ Добавить аккаунт", callback_data="add_account")],
        [InlineKeyboardButton("⬅ Назад", callback_data="profile")]
    ]
    await query.edit_message_text(
        f"📱 **Ваши аккаунты**\n\n{account_list}\n\n"
        f"Добавить: /addaccount +79991234567 пароль_2фа",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def show_all_accounts_admin(query):
    """Админ видит ВСЕ аккаунты в системе."""
    all_sessions = get_all_sessions()
    ownership_map = {}
    for user_id_str, phones in accounts_ownership.items():
        for phone in phones:
            ownership_map[phone] = int(user_id_str)

    lines = []
    for phone in all_sessions:
        owner = ownership_map.get(phone, "Без владельца")
        lines.append(f"📱 {phone} → ID: {owner}")

    account_list = "\n".join(lines) if lines else "Нет аккаунтов"

    keyboard = [
        [InlineKeyboardButton("📢 Рассылка с выбранного", callback_data="admin_broadcast")],
        [InlineKeyboardButton("⬅ Назад", callback_data="admin_panel")]
    ]
    await query.edit_message_text(
        f"👑 **Все аккаунты в системе**\n\n{account_list}",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def list_users(query):
    """Показывает список всех пользователей"""
    if not users:
        await query.edit_message_text(
            "📋 **Список пользователей пуст**",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅ Назад", callback_data="grant_access_menu")]
            ])
        )
        return

    users_list = []
    for user_id_str, user_data in users.items():
        user_id = int(user_id_str)
        if user_id == OWNER_ID:
            continue
        end_date = datetime.datetime.fromisoformat(user_data['subscription_end'])
        days_left = (end_date - datetime.datetime.now()).days
        status = "✅" if days_left > 0 else "❌"
        users_list.append(f"{status} ID: `{user_id}` - {max(days_left, 0)} дн.")

    users_text = "\n".join(users_list) if users_list else "Нет пользователей"
    
    await query.edit_message_text(
        f"📋 **Пользователи**\n\n{users_text}\n\n"
        f"Всего: {len(users_list)}",
        parse_mode='Markdown',
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅ Назад", callback_data="admin_panel")]
        ])
    )

async def start_broadcast(query, context):
    user_id = query.from_user.id
    username = query.from_user.username or query.from_user.full_name
    my_accounts = get_user_accounts(user_id)

    if not my_accounts:
        await query.edit_message_text(
            "❌ У вас нет аккаунтов для рассылки.",
            reply_markup=get_main_keyboard(user_id)
        )
        return

    log_activity(user_id, username, "Настройка рассылки", f"Аккаунтов: {len(my_accounts)}")

    user_states[user_id] = {
        'state': 'awaiting_broadcast_text',
        'selected_accounts': my_accounts
    }

    chats = chat_folders.get(str(user_id), [])
    await query.edit_message_text(
        f"📢 **Рассылка**\n\n"
        f"Аккаунтов: {len(my_accounts)}\n"
        f"Чатов: {len(chats)}\n\n"
        f"Отправьте сообщение (текст/фото/видео):",
        parse_mode='Markdown'
    )

async def admin_broadcast_all(query, context):
    """Админ запускает рассылку со ВСЕХ аккаунтов."""
    username = query.from_user.username or query.from_user.full_name
    all_sessions = get_all_sessions()
    if not all_sessions:
        await query.edit_message_text("❌ Нет аккаунтов в системе.")
        return

    all_chats = []
    for user_id_str, chats in chat_folders.items():
        all_chats.extend(chats)
    all_chats = list(set(all_chats))

    if not all_chats:
        await query.edit_message_text("❌ Нет чатов для рассылки.")
        return

    log_activity(OWNER_ID, username, "Админ-рассылка", f"Аккаунтов: {len(all_sessions)}, Чатов: {len(all_chats)}")

    user_states[OWNER_ID] = {
        'state': 'awaiting_admin_broadcast',
        'selected_accounts': all_sessions,
        'selected_chats': all_chats
    }

    await query.edit_message_text(
        f"👑 **Массовая рассылка**\n\n"
        f"Аккаунтов: {len(all_sessions)}\n"
        f"Чатов: {len(all_chats)}\n\n"
        f"Отправьте сообщение:",
        parse_mode='Markdown'
    )

async def manage_chat_folders(query, context):
    user_id = query.from_user.id
    username = query.from_user.username or query.from_user.full_name
    log_activity(user_id, username, "Управление чатами", "Открыл редактор чатов")
    
    user_states[user_id] = {'state': 'awaiting_chats'}
    context.user_data['chats'] = []
    current = chat_folders.get(str(user_id), [])
    chat_list = "\n".join(current) if current else "Пусто"

    await query.edit_message_text(
        f"📁 **Чаты для рассылки**\n\n{chat_list}\n\n"
        f"Отправьте ссылки через запятую:\n"
        f"@chat1, @chat2, https://t.me/chat3\n"
        f"/done — сохранить",
        parse_mode='Markdown'
    )

async def show_developer(query, user_id):
    await query.edit_message_text(
        f"👨‍💻 **О боте**\n\n"
        f"Версия: 1.0\n"
        f"Разработчик: @your_username",
        parse_mode='Markdown',
        reply_markup=get_main_keyboard(user_id)
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.full_name
    text = update.message.text

    if str(user_id) not in users and user_id != OWNER_ID:
        await update.message.reply_text("❌ Нет доступа. Обратитесь к администратору.")
        return

    state_data = user_states.get(user_id, {})
    state = state_data.get('state')

    if state == 'awaiting_broadcast_text':
        log_activity(user_id, username, "Отправил сообщение для рассылки", f"Текст: {text[:50]}...")
        await process_user_broadcast(update, context, user_id)
    elif state == 'awaiting_admin_broadcast':
        log_activity(user_id, username, "Админ отправил сообщение для рассылки", f"Текст: {text[:50]}...")
        await process_admin_broadcast(update, context)
    elif state == 'awaiting_chats':
        await process_chat_input(update, context, user_id)

async def process_user_broadcast(update, context, user_id):
    """Обычный юзер: рассылка только со своих аккаунтов."""
    broadcast_msg = update.message
    selected_accounts = user_states[user_id].get('selected_accounts', [])
    chats = chat_folders.get(str(user_id), [])

    if not chats:
        await update.message.reply_text("❌ Нет чатов. Добавьте в разделе 'Мои чаты'.")
        return

    await update.message.reply_text(
        f"🚀 Рассылка запущена!\n"
        f"Аккаунтов: {len(selected_accounts)}\n"
        f"Чатов: {len(chats)}"
    )

    threading.Thread(
        target=run_broadcast_thread,
        args=(selected_accounts, chats, broadcast_msg, user_id),
        daemon=True
    ).start()

    user_states[user_id] = {}

async def process_admin_broadcast(update, context):
    """Админ: рассылка со ВСЕХ аккаунтов по ВСЕМ чатам."""
    broadcast_msg = update.message
    state = user_states.get(OWNER_ID, {})
    selected_accounts = state.get('selected_accounts', get_all_sessions())
    selected_chats = state.get('selected_chats', [])

    if not selected_chats:
        for uid, chats in chat_folders.items():
            selected_chats.extend(chats)
        selected_chats = list(set(selected_chats))

    await update.message.reply_text(
        f"👑 Массовая рассылка запущена!\n"
        f"Аккаунтов: {len(selected_accounts)}\n"
        f"Чатов: {len(selected_chats)}"
    )

    threading.Thread(
        target=run_broadcast_thread,
        args=(selected_accounts, selected_chats, broadcast_msg, OWNER_ID),
        daemon=True
    ).start()

    user_states[OWNER_ID] = {}

async def process_chat_input(update, context, user_id):
    text = update.message.text
    username = update.effective_user.username or update.effective_user.full_name
    
    if text == '/done':
        saved_chats = context.user_data.get('chats', [])
        chat_folders[str(user_id)] = saved_chats
        save_json(chat_folders, CHATS_FILE)
        user_states[user_id] = {}
        log_activity(user_id, username, "Сохранил чаты", f"Количество: {len(saved_chats)}")
        await update.message.reply_text("✅ Чаты сохранены!", reply_markup=get_main_keyboard(user_id))
    else:
        chats = text.replace('@', '').replace('https://t.me/', '').replace('t.me/', '').split(',')
        for chat in chats:
            chat = chat.strip()
            if chat and chat not in context.user_data.get('chats', []):
                if 'chats' not in context.user_data:
                    context.user_data['chats'] = []
                context.user_data['chats'].append(chat)
        log_activity(user_id, username, "Добавил чаты", f"Добавлено: {len(chats)}")
        await update.message.reply_text(f"📁 Добавлено: {len(chats)}")

def run_broadcast_thread(accounts, chats, broadcast_msg, user_id):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(perform_broadcast(accounts, chats, broadcast_msg, user_id))

async def perform_broadcast(accounts, chats, broadcast_msg, user_id):
    global broadcast_status
    broadcast_status = {"running": True, "progress": 0, "total": len(accounts) * len(chats)}

    tasks = [process_account(phone, chats, broadcast_msg) for phone in accounts]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    broadcast_status["running"] = False

    username = "Admin" if user_id == OWNER_ID else str(user_id)
    success_count = len([r for r in results if r and "✅" in str(r)])
    log_activity(user_id, username, "Завершил рассылку", f"Успешно: {success_count}/{len(results)}")

    await notify_user(user_id, results)

async def process_account(phone, chats, broadcast_msg):
    session_file = get_session_path(phone)
    if not os.path.exists(session_file):
        return f"❌ {phone}: сессия не найдена"

    client = TelegramClient(session_file, API_ID, API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            return f"⚠️ {phone}: нужна авторизация"

        sent = 0
        me = await client.get_me()
        name = me.first_name or phone

        for chat in chats:
            try:
                entity = await client.get_entity(chat)
                if broadcast_msg.photo:
                    await client.send_file(entity, broadcast_msg.photo[-1].file_id, caption=broadcast_msg.caption or broadcast_msg.text or "")
                elif broadcast_msg.video:
                    await client.send_file(entity, broadcast_msg.video.file_id, caption=broadcast_msg.caption or "")
                else:
                    await client.send_message(entity, broadcast_msg.text)
                broadcast_status["progress"] += 1
                sent += 1
                await asyncio.sleep(10)
            except FloodWaitError as e:
                await asyncio.sleep(e.seconds + 1)
            except:
                continue

        await client.disconnect()
        return f"✅ {name} ({phone}): {sent}/{len(chats)}"
    except Exception as e:
        try:
            await client.disconnect()
        except:
            pass
        return f"❌ {phone}: {str(e)}"

async def notify_user(user_id, results):
    from telegram import Bot
    bot = Bot(token=BOT_TOKEN)
    success = [r for r in results if r and "✅" in str(r)]
    errors = [r for r in results if r and ("❌" in str(r) or "⚠️" in str(r))]
    msg = f"📊 **Отчёт о рассылке**\n\n✅ Успешно: {len(success)}\n❌ Ошибок: {len(errors)}\n\n" + "\n".join((success + errors)[:15])
    try:
        await bot.send_message(chat_id=user_id, text=msg[:4096], parse_mode='Markdown')
    except:
        pass

async def add_account_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.full_name
    
    if str(user_id) not in users and user_id != OWNER_ID:
        await update.message.reply_text("❌ Нет доступа.")
        return
    try:
        phone = context.args[0]
        password = context.args[1] if len(context.args) > 1 else None
    except IndexError:
        await update.message.reply_text("/addaccount +79991234567 [пароль_2фа]")
        return

    log_activity(user_id, username, "Добавляет аккаунт", f"Телефон: {phone}")

    session_file = get_session_path(phone)
    client = TelegramClient(session_file, API_ID, API_HASH)
    try:
        await client.connect()
        await client.send_code_request(phone)
        context.user_data['auth_client'] = client
        context.user_data['auth_phone'] = phone
        context.user_data['auth_password'] = password
        await update.message.reply_text(f"📱 Код отправлен. Отправьте: /code {phone} <код>")
    except Exception as e:
        await client.disconnect()
        await update.message.reply_text(f"❌ {e}")

async def code_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.full_name
    
    try:
        phone = context.args[0]
        code = context.args[1]
    except IndexError:
        await update.message.reply_text("/code +79991234567 12345")
        return

    client = context.user_data.get('auth_client')
    password = context.user_data.get('auth_password')
    if not client:
        await update.message.reply_text("❌ Нет активной авторизации.")
        return

    try:
        try:
            await client.sign_in(phone, code)
        except SessionPasswordNeededError:
            if password:
                await client.sign_in(password=password)
            else:
                await update.message.reply_text("🔐 Нужен 2FA пароль.")
                return

        me = await client.get_me()
        add_account_to_user(user_id, phone)
        log_activity(user_id, username, "Добавил аккаунт", f"Успешно: {phone} ({me.first_name})")
        await update.message.reply_text(
            f"✅ {me.first_name} (@{me.username or 'нет'}) привязан к вам!\n"
            f"Сессия сохранена."
        )
    except Exception as e:
        log_activity(user_id, username, "Ошибка добавления аккаунта", f"{phone}: {str(e)}")
        await update.message.reply_text(f"❌ {e}")
    finally:
        await client.disconnect()
        context.user_data.pop('auth_client', None)
        context.user_data.pop('auth_phone', None)
        context.user_data.pop('auth_password', None)

async def grant_access(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        await update.message.reply_text("❌ Нет прав.")
        return
    try:
        target_id = str(context.args[0])
        days = int(context.args[1]) if len(context.args) > 1 else 365
        
        if days == 0:
            # Бессрочный доступ
            end = '2099-12-31T23:59:59'
            days_text = "навсегда"
        else:
            end = (datetime.datetime.now() + datetime.timedelta(days=days)).isoformat()
            days_text = f"на {days} дней"
        
        users[target_id] = {
            'subscription_end': end,
            'username': f'user_{target_id}',
            'granted_by': OWNER_ID,
            'granted_date': datetime.datetime.now().isoformat()
        }
        save_json(users, USERS_FILE)
        
        log_activity(user_id, "Admin", "Выдал доступ", f"Пользователь: {target_id}, {days_text}")
        await update.message.reply_text(f"✅ Доступ для ID `{target_id}` выдан {days_text}!", parse_mode='Markdown')
        
        # Пытаемся уведомить пользователя
        try:
            await context.bot.send_message(
                chat_id=int(target_id),
                text=f"✅ Вам выдан доступ к боту {days_text}!\n"
                     f"Отправьте /start для начала работы."
            )
        except:
            pass
            
    except (IndexError, ValueError):
        await update.message.reply_text(
            "❌ Неверный формат.\n"
            "Используйте: `/grant ID_пользователя [дни]`\n"
            "Примеры:\n"
            "`/grant 123456789 30` - доступ на 30 дней\n"
            "`/grant 123456789` - доступ навсегда",
            parse_mode='Markdown'
        )

def main():
    print("=" * 50)
    print("🤖 БОТ ЗАПУЩЕН")
    print("=" * 50)
    print(f"📁 Папка сессий: {os.path.abspath(SESSIONS_DIR)}")
    print(f"📱 Всего сессий: {len(get_all_sessions())}")
    print(f"👑 Админ ID: {OWNER_ID}")
    print(f"👥 Пользователей: {len(users)}")
    print(f"📝 Логи активности: {LOGS_FILE}")
    print("=" * 50)
    print("👤 Ожидание пользователей...")
    print()

    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("grant", grant_access))
    application.add_handler(CommandHandler("addaccount", add_account_command))
    application.add_handler(CommandHandler("code", code_command))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    application.run_polling()

if __name__ == '__main__':
    main()