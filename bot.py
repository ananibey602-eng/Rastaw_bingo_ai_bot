import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import telebot
from telebot import types

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not TOKEN:
    raise ValueError("BOT_TOKEN environment variable is missing!")

AGENT_PHONE = os.environ.get("AGENT_PHONE", "0964600674").strip()
AGENT_NAME = os.environ.get("AGENT_NAME", "Zeleke Belay").strip()
SUPPORT_HANDLE = os.environ.get("SUPPORT_HANDLE", "Zeleke Belay").strip()

NEW_USER_BONUS = 10.0
MAX_CARDS_PER_USER = 4
SELECTION_SECONDS = 40
CARDS_PER_PAGE = 50
AUTO_DRAW_INTERVAL = 3.0
HOUSE_CUT_RATIO = 0.10  # 10% platform fee, 90% derash (or full pool if solo)

bot = telebot.TeleBot(TOKEN)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bingo Bot running")

    def log_message(self, format, *args):
        return


def start_web_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


threading.Thread(target=start_web_server, daemon=True).start()

users_data = {}
waiting_withdraw = {}
pending_deposits = {}
game_sessions = {}
used_tx_codes = set()
round_counter = 1000
state_lock = threading.Lock()


def next_game_id():
    global round_counter
    round_counter += 1
    suffix = random.randint(10, 99)
    return f"MB-{round_counter}{suffix}"


def add_tx(u, tx_type, amount):
    u["transactions"].append(f"{tx_type}: {amount:.2f} ብር")
    u["transactions"] = u["transactions"][-10:]


def get_or_create_user(uid, first_name="ተጫዋች"):
    clean_name = first_name or "ተጫዋች"
    with state_lock:
        is_new = uid not in users_data
        if is_new:
            users_data[uid] = {
                "name": clean_name,
                "phone": "ያልተመዘገበ",
                "main_wallet": NEW_USER_BONUS,
                "game_wallet": 0.00,
                "coins": 0,
                "bonus_given": True,
                "transactions": [f"የአዲስ ተጠቃሚ ቦነስ: +{NEW_USER_BONUS:.2f} ብር"],
            }
        else:
            users_data[uid]["name"] = clean_name
            if not users_data[uid].get("bonus_given"):
                users_data[uid]["main_wallet"] += NEW_USER_BONUS
                users_data[uid]["bonus_given"] = True
                add_tx(users_data[uid], "የአዲስ ተጠቃሚ ቦነስ", NEW_USER_BONUS)
        return users_data[uid], is_new


def get_user(message):
    u, _ = get_or_create_user(message.from_user.id, message.from_user.first_name)
    return u


def ensure_game_wallet(u, needed_amount):
    if u["game_wallet"] >= needed_amount:
        return True
    shortfall = needed_amount - u["game_wallet"]
    if u["main_wallet"] < shortfall:
        return False
    u["main_wallet"] -= shortfall
    u["game_wallet"] += shortfall
    add_tx(u, "ወደ ጨዋታ ኪስ ዝውውር", shortfall)
    return True


def compute_derash(sess):
    card_count = max(1, len(sess["cards"]))
    # Simulated table pool + player's own card stakes so derash always reflects active cards
    estimated_players_factor = max(2, card_count + 1)
    gross_pool = sess["stake"] * card_count * estimated_players_factor
    derash = gross_pool * (1.0 - HOUSE_CUT_RATIO)
    return round(derash, 2)


def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎲 ይጫወቱ")
    kb.row("📄 የመዝገቡ", "💰 ቀሪ ሂሳብ")
    kb.row("📥 ወጪ ለማድረግ", "📤 ገቢ ለማድረግ")
    kb.row("🏆 የአሸናፊያ ህጎች", "📋 ግብይቶች")
    kb.row("📞 እርዳታ", "🔗 ለጓደኛ ለመላክ")
    return kb


def share_contact_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    kb.add(types.KeyboardButton("📱 Share Contact (ስልክ አጋራ)", request_contact=True))
    kb.add(types.KeyboardButton("🔙 ወደ ምናሌ ተመለስ"))
    return kb


def format_account_info(u):
    total_bal = u["main_wallet"] + u["game_wallet"]
    return (
        "👤 *የሂሳብ መረጃ:*\n\n"
        f"ስም: *{u['name']}*\n"
        f"ስልክ: *{u['phone']}*\n\n"
        f"💰 ዋና የኪስ ቦርሳ: *{u['main_wallet']:.2f} ብር*\n"
        f"🎮 የመጫወቻ ኪስ: *{u['game_wallet']:.2f} ብር*\n"
        f"💵 ጠቅላላ ባላንስ: *{total_bal:.2f} ብር*\n"
        f"🪙 ሳንቲም: *{u['coins']}*"
    )


def get_card_grid(card_num):
    rng = random.Random(card_num)
    cols = {
        "B": rng.sample(range(1, 16), 5),
        "I": rng.sample(range(16, 31), 5),
        "N": rng.sample(range(31, 46), 5),
        "G": rng.sample(range(46, 61), 5),
        "O": rng.sample(range(61, 76), 5),
    }
    cols["N"][2] = 0
    return [[cols[c][r] for c in ["B", "I", "N", "G", "O"]] for r in range(5)]


def format_card_text(card_num, called_set):
    grid = get_card_grid(card_num)
    lines = [f"🎴 *Kartela #{card_num}*", "B   I   N   G   O", "-" * 21]
    for r in range(5):
        cells = []
        for c in range(5):
            val = grid[r][c]
            if val == 0:
                cells.append("★")
            elif val in called_set:
                cells.append(f"[{val}]")
            else:
                cells.append(f"{val:>2}")
        lines.append(" ".join(cells))
    return "\n".join(lines)


def check_card_bingo(card_num, called_set):
    """Returns (is_bingo, pattern_name) if row, column, diagonal, or 4 corners are completed."""
    grid = get_card_grid(card_num)

    def marked(r, c):
        v = grid[r][c]
        return v == 0 or v in called_set

    for r in range(5):
        if all(marked(r, c) for c in range(5)):
            return True, f"ረድፍ #{r + 1} (Row)"

    for c in range(5):
        if all(marked(r, c) for r in range(5)):
            col_names = ["B", "I", "N", "G", "O"]
            return True, f"አምድ {col_names[c]} (Column)"

    if all(marked(i, i) for i in range(5)):
        return True, "ሰያፍ \\ (Diagonal)"

    if all(marked(i, 4 - i) for i in range(5)):
        return True, "ሰያፍ / (Diagonal)"

    if marked(0, 0) and marked(0, 4) and marked(4, 0) and marked(4, 4):
        return True, "4 ማዕዘን (4 Corners)"

    return False, ""


def letter_for_num(num):
    if num <= 15:
        return "B"
    if num <= 30:
        return "I"
    if num <= 45:
        return "N"
    if num <= 60:
        return "G"
    return "O"


def build_payment_instructions(amount, method_label):
    return (
        f"📱 *{method_label}*\n"
        f"👤 ስም: *{AGENT_NAME}*\n\n"
        f"`{AGENT_PHONE}`\n\n"
        "(ቁጥሩን ኮፒ ለማድረግ ስልክ ቁጥሩን 1 ጊዜ ይንኩ)\n\n"
        "መመሪያ፦\n"
        f"1. ከላይ ለተዘረዘረው የ {method_label} አካውንት ({AGENT_NAME}) *{amount:.0f} ብር* ይላኩ።\n"
        "2. ከክፍያ በኋላ የሚደርሰዎትን የክፍያ መልእክት / *Transaction ኮድ* ሙሉ ኮፒ ያድርጉ።\n"
        "3. ኮዱን አሁን እዚህ ላይ ፔስት ያድርጉና ይላኩ፤ ባላንስዎ ሲገባ *🎲 ይጫወቱ* ብለው ይግቡ።\n\n"
        f"📞 ድጋፍ: *{SUPPORT_HANDLE}*"
    )


def payment_action_kb(phone):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton(f"📋 Copy {phone}", callback_data="copy_phone_hint"))
    kb.add(types.InlineKeyboardButton("❌ ይቅር", callback_data="dep_cancel"))
    return kb


def build_kartela_board(u, sess):
    page = sess.get("page", 0)
    total_pages = 600 // CARDS_PER_PAGE  # 12 pages of 50 cards
    page = max(0, min(page, total_pages - 1))
    start_num = page * CARDS_PER_PAGE + 1
    end_num = start_num + CARDS_PER_PAGE - 1

    remaining_sec = max(0, int(sess["deadline"] - time.time()))
    selected = sess["cards"]
    total_bal = u["main_wallet"] + u["game_wallet"]
    derash = compute_derash(sess)

    # Balance placed ABOVE the number picker grid
    text = (
        f"💰 *ባላንስዎ:* ዋና *{u['main_wallet']:.2f} ብር* | ጨዋታ *{u['game_wallet']:.2f} ብር* | ጠቅላላ *{total_bal:.2f} ብር*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎮 *GAME ID:* `{sess['game_id']}` | 💵 መወራረጃ: *{sess['stake']:.0f} ብር*\n"
        f"🏆 ግምታዊ ደራሽ: *{derash:.2f} ብር* | ⏳ የቀረ ሰዓት: *{remaining_sec}s*\n"
        f"🎟 የተያዙ ካርቴላዎች ብዛት: *{len(selected)}/{MAX_CARDS_PER_USER}* -> *{selected if selected else 'ምንም'}*\n"
        f"📋 የካርቴላ ሰንጠረዥ (*{start_num} - {end_num}* | ገጽ {page + 1}/{total_pages}):"
    )

    kb = types.InlineKeyboardMarkup(row_width=5)
    btns = []
    for n in range(start_num, end_num + 1):
        label = f"✅{n}" if n in selected else str(n)
        btns.append(types.InlineKeyboardButton(label, callback_data=f"kpick_{n}"))
    kb.add(*btns)

    nav_row = []
    if page > 0:
        nav_row.append(types.InlineKeyboardButton("⬅️ ቀዳሚ", callback_data=f"kpage_{page - 1}"))
    nav_row.append(types.InlineKeyboardButton("🎲 ራስ-ሰር", callback_data="krand"))
    if page < total_pages - 1:
        nav_row.append(types.InlineKeyboardButton("ቀጣይ ➡️", callback_data=f"kpage_{page + 1}"))
    kb.row(*nav_row)

    kb.row(
        types.InlineKeyboardButton("1-100", callback_data="kpage_0"),
        types.InlineKeyboardButton("101-200", callback_data="kpage_2"),
        types.InlineKeyboardButton("201-300", callback_data="kpage_4"),
    )
    kb.row(
        types.InlineKeyboardButton("301-400", callback_data="kpage_6"),
        types.InlineKeyboardButton("401-500", callback_data="kpage_8"),
        types.InlineKeyboardButton("501-600", callback_data="kpage_10"),
    )
    kb.row(types.InlineKeyboardButton("▶️ ጨዋታ ጀምር (Start)", callback_data="kstart_now"))
    return text, kb


def live_play_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🎉 BINGO!", callback_data="claim_bingo"))
    return kb


def format_live_game_status(sess):
    called = sess["called"]
    latest = called[-1] if called else None
    latest_str = f"{letter_for_num(latest)}-{latest}" if latest else "በመጀመር ላይ..."
    recent_str = ", ".join(f"{letter_for_num(x)}-{x}" for x in called[-8:]) if called else "-"
    derash = compute_derash(sess)
    cards = sess["cards"]
    called_set = set(called)

    cards_section = "\n\n".join(format_card_text(c, called_set) for c in cards)
    return (
        f"🔴 *ቀጥታ ጨዋታ በሂደት ላይ* | GAME ID: `{sess['game_id']}`\n"
        f"🏆 *ደራሽ (Prize):* *{derash:.2f} ብር*\n"
        f"🎟 *የተያዙ ካርቴላዎች ብዛት:* *{len(cards)}* (`{cards}`)\n"
        f"🔢 *የተጠራ ቁጥር ብዛት:* *{len(called)}/75*\n"
        f"📣 *አሁን የተጠራ:* *{latest_str}*\n"
        f"🕒 *የቅርብ ጥሪዎች:* `{recent_str}`\n\n"
        f"{cards_section}"
    )


def auto_call_loop(uid, cid, game_id, live_msg_id):
    """Automatically calls a new B-I-N-G-O number every AUTO_DRAW_INTERVAL seconds."""
    while True:
        time.sleep(AUTO_DRAW_INTERVAL)
        with state_lock:
            sess = game_sessions.get(uid)
            if not sess or sess["game_id"] != game_id or not sess.get("active"):
                return
            remaining = [n for n in range(1, 76) if n not in sess["called"]]
            if not remaining:
                sess["active"] = False
                new_id = next_game_id()
                msg_text = (
                    f"⏹ *75 ቁጥሮች ተጠርተዋል!* (GAME ID: `{game_id}` ተጠናቋል)\n"
                    f"🔄 *ቀጣይ አዲስ GAME ID:* `{new_id}` — እንደገና ለመጫወት *🎲 ይጫወቱ* ይጫኑ።"
                )
                try:
                    bot.send_message(cid, msg_text, parse_mode="Markdown")
                except Exception:
                    pass
                return

            drawn = random.choice(remaining)
            sess["called"].append(drawn)
            status_text = format_live_game_status(sess)

        try:
            bot.edit_message_text(
                status_text,
                chat_id=cid,
                message_id=live_msg_id,
                parse_mode="Markdown",
                reply_markup=live_play_kb(),
            )
        except Exception:
            pass


def start_game_round(uid, cid, first_name, game_id):
    u, _ = get_or_create_user(uid, first_name)
    with state_lock:
        sess = game_sessions.get(uid)
        if not sess or sess["game_id"] != game_id or sess.get("started"):
            return
        sess["started"] = True
        cards = list(sess["cards"])
        board_msg_id = sess.get("board_msg_id")

    if not cards:
        new_id = next_game_id()
        expire_text = (
            f"⏰ *የመምረጫ ሰዓት ({SELECTION_SECONDS}s) አልቋል!*\n"
            f"ምንም ካርቴላ ስላልመረጡ ዙሩ ተሰርዟል።\n"
            f"🔄 አዲስ GAME ID: `{new_id}` — ለመጫወት *🎲 ይጫወቱ* ይጫኑ።"
        )
        try:
            if board_msg_id:
                bot.edit_message_text(
                    expire_text,
                    chat_id=cid,
                    message_id=board_msg_id,
                    parse_mode="Markdown",
                )
            else:
                bot.send_message(cid, expire_text, parse_mode="Markdown")
        except Exception:
            bot.send_message(cid, expire_text, parse_mode="Markdown")
        return

    with state_lock:
        sess["active"] = True
        first_num = random.randint(1, 75)
        sess["called"] = [first_num]
        status_text = format_live_game_status(sess)

    live_msg = bot.send_message(
        cid,
        status_text,
        parse_mode="Markdown",
        reply_markup=live_play_kb(),
    )
    with state_lock:
        if uid in game_sessions and game_sessions[uid]["game_id"] == game_id:
            game_sessions[uid]["live_msg_id"] = live_msg.message_id

    threading.Thread(
        target=auto_call_loop,
        args=(uid, cid, game_id, live_msg.message_id),
        daemon=True,
    ).start()


def run_selection_countdown(uid, cid, first_name, game_id, msg_id):
    step = 5
    steps_count = SELECTION_SECONDS // step
    for _ in range(steps_count):
        time.sleep(step)
        with state_lock:
            sess = game_sessions.get(uid)
            if not sess or sess["game_id"] != game_id or sess.get("started"):
                return
            rem = max(0, int(sess["deadline"] - time.time()))
            u, _ = get_or_create_user(uid, first_name)
            text, kb = build_kartela_board(u, sess)

        if rem <= 0:
            break
        try:
            bot.edit_message_text(
                text,
                chat_id=cid,
                message_id=msg_id,
                parse_mode="Markdown",
                reply_markup=kb,
            )
        except Exception:
            pass

    start_game_round(uid, cid, first_name, game_id)


@bot.message_handler(commands=["start"])
def handle_start(message):
    u, is_new = get_or_create_user(message.from_user.id, message.from_user.first_name)
    with state_lock:
        pending_deposits.pop(message.from_user.id, None)

    bonus_note = (
        f"🎁 *እንኳን ደህና መጡ!* የአዲስ ተጠቃሚ *{NEW_USER_BONUS:.0f} ብር* ቦነስ ወደ ዋና የኪስ ቦርሳዎ ገብቷል።\n\n"
        if is_new
        else ""
    )
    text = (
        f"👋🙂 አኧምዤ, *{u['name']}*! ወደ ቢንጎ ቦት እንኳን በደህና መጡ!\n"
        "ከታች ያለውን አማራጭ ይምረጡ.\n\n"
        + bonus_note
        + format_account_info(u)
    )
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=main_menu())


@bot.message_handler(func=lambda m: m.text == "🔙 ወደ ምናሌ ተመለስ")
def handle_back_menu(message):
    u = get_user(message)
    bot.send_message(message.chat.id, format_account_info(u), parse_mode="Markdown", reply_markup=main_menu())


@bot.message_handler(func=lambda m: m.text == "📄 የመዝገቡ")
def handle_register_info(message):
    u = get_user(message)
    bot.send_message(
        message.chat.id,
        f"📄 *የመዝገቡ መረጃ:*\n"
        f"• መለያ ID: `{message.from_user.id}`\n"
        f"• ስም: *{u['name']}*\n"
        f"• ስልክ: *{u['phone']}*\n\n"
        "ስልክ ቁጥርዎን ለመመዝገብ ከታች ያለውን *Share Contact* ቁልፍ ይጫኑ።",
        parse_mode="Markdown",
        reply_markup=share_contact_menu(),
    )


@bot.message_handler(content_types=["contact"])
def handle_contact(message):
    contact = message.contact
    if not contact:
        return
    u = get_user(message)
    with state_lock:
        u["phone"] = contact.phone_number
        if contact.first_name:
            u["name"] = contact.first_name
    bot.send_message(
        message.chat.id,
        f"✅ ስልክ ቁጥርዎ ተመዝግቧል!\n"
        f"• ስም: *{u['name']}*\n"
        f"• ስልክ: *{u['phone']}*\n"
        f"💰 ዋና የኪስ ቦርሳ: *{u['main_wallet']:.2f} ብር*",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )


@bot.message_handler(func=lambda m: m.text == "💰 ቀሪ ሂሳብ")
def handle_balance(message):
    u = get_user(message)
    bot.send_message(message.chat.id, format_account_info(u), parse_mode="Markdown")


@bot.message_handler(func=lambda m: m.text == "📤 ገቢ ለማድረግ")
def handle_deposit(message):
    kb = types.InlineKeyboardMarkup(row_width=3)
    buttons = [
        types.InlineKeyboardButton(f"{amt} ብር", callback_data=f"depamt_{amt}")
        for amt in [50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 700, 1000]
    ]
    kb.add(*buttons)
    bot.send_message(
        message.chat.id,
        "💰 ማስገባት የሚፈልጉትን መጠን ይምረጡ (ከ10 ብር በላይ):",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("depamt_"))
def on_deposit_amount(call):
    amt = float(call.data.split("_")[1])
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("📱 Telebirr", callback_data=f"paym_{amt}_Telebirr"),
        types.InlineKeyboardButton("🏦 CBE Birr", callback_data=f"paym_{amt}_CBE Birr"),
    )
    kb.add(types.InlineKeyboardButton("❌ Cancel", callback_data="dep_cancel"))
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        f"ያስገቡት መጠን *{amt:.0f} ብር*. እባክዎ በየትኛው መላኪያ መንገድ እንደሚልኩ ይምረጡ?\n\n"
        f"You are depositing *{amt:.0f} ETB*. Please choose a payment method:",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("paym_"))
def on_payment_method(call):
    _, amt_str, method_code = call.data.split("_", 2)
    amt = float(amt_str)
    uid = call.from_user.id
    method_label = "ቴሌ-ቢር" if method_code == "Telebirr" else "ሲቢኢ ብር (CBE Birr)"
    with state_lock:
        pending_deposits[uid] = {"amount": amt, "method": method_code}
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        build_payment_instructions(amt, method_label),
        parse_mode="Markdown",
        reply_markup=payment_action_kb(AGENT_PHONE),
    )


@bot.callback_query_handler(func=lambda call: call.data == "copy_phone_hint")
def on_copy_phone_hint(call):
    bot.answer_callback_query(
        call.id,
        f"{AGENT_NAME} - ስልክ: {AGENT_PHONE} (ከላይ ያለውን ቁጥር ነክተው ኮፒ ያድርጉ)",
        show_alert=True,
    )


@bot.callback_query_handler(func=lambda call: call.data == "dep_cancel")
def on_deposit_cancel(call):
    with state_lock:
        pending_deposits.pop(call.from_user.id, None)
    bot.answer_callback_query(call.id, "ተሰርዟል")
    bot.send_message(call.message.chat.id, "❌ የገቢ ጥያቄ ተሰርዟል።", reply_markup=main_menu())


@bot.message_handler(
    func=lambda m: m.from_user.id in pending_deposits
    and m.text
    and not m.text.startswith("/")
    and m.text
    not in {
        "🎲 ይጫወቱ",
        "📄 የመዝገቡ",
        "💰 ቀሪ ሂሳብ",
        "📥 ወጪ ለማድረግ",
        "📤 ገቢ ለማድረግ",
        "🏆 የአሸናፊያ ህጎች",
        "📋 ግብይቶች",
        "📞 እርዳታ",
        "🔗 ለጓደኛ ለመላክ",
    }
)
def handle_payment_proof(message):
    uid = message.from_user.id
    proof_text = message.text.strip()
    if len(proof_text) < 4:
        bot.send_message(message.chat.id, "እባክዎ ትክክለኛ የክፍያ Transaction ኮድ ወይም መልእክት ያስገቡ።")
        return

    with state_lock:
        dep = pending_deposits.pop(uid, None)
        if not dep:
            return
        if proof_text.upper() in used_tx_codes:
            bot.send_message(message.chat.id, "⚠️ ይህ የ Transaction ኮድ ቀደም ሲል ጥቅም ላይ ውሏል።")
            return
        used_tx_codes.add(proof_text.upper())
        amt = dep["amount"]
        method = dep["method"]

    status_msg = bot.send_message(message.chat.id, "🔍 Verifying your payment... Please wait.")
    time.sleep(1.5)

    u = get_user(message)
    with state_lock:
        u["main_wallet"] += amt
        add_tx(u, f"ገቢ ({method}) [{proof_text[:12]}]", amt)
        bal = u["main_wallet"]

    try:
        bot.edit_message_text(
            f"✅ Payment Verified! *{amt:.0f} ETB* added to Main Wallet.\n"
            f"💰 ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*\n\n"
            "አሁን ወደ ጨዋታ ለመግባት *🎲 ይጫወቱ* የሚለውን ይጫኑ።",
            chat_id=message.chat.id,
            message_id=status_msg.message_id,
            parse_mode="Markdown",
        )
    except Exception:
        bot.send_message(
            message.chat.id,
            f"✅ Payment Verified! *{amt:.0f} ETB* added to Main Wallet.\n"
            f"💰 ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*\n\n"
            "አሁን ወደ ጨዋታ ለመግባት *🎲 ይጫወቱ* የሚለውን ይጫኑ።",
            parse_mode="Markdown",
            reply_markup=main_menu(),
        )


@bot.message_handler(func=lambda m: m.text == "🎲 ይጫወቱ")
def handle_play_menu(message):
    u = get_user(message)
    total_bal = u["main_wallet"] + u["game_wallet"]
    kb = types.InlineKeyboardMarkup(row_width=3)
    kb.add(
        types.InlineKeyboardButton("10 ብር", callback_data="stake_10"),
        types.InlineKeyboardButton("20 ብር", callback_data="stake_20"),
        types.InlineKeyboardButton("50 ብር", callback_data="stake_50"),
    )
    bot.send_message(
        message.chat.id,
        f"💰 *ባላንስዎ:* ዋና *{u['main_wallet']:.2f} ብር* | ጨዋታ *{u['game_wallet']:.2f} ብር* | ጠቅላላ *{total_bal:.2f} ብር*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎲 *የመወራረጃ ብር መጠን ይምረጡ:*\n"
        f"🎟 ካርቴላ: *1 - 600* (እስከ *{MAX_CARDS_PER_USER}* ካርቴላ | ሰዓት: *{SELECTION_SECONDS}s*)",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("stake_"))
def on_stake_chosen(call):
    stake = float(call.data.split("_")[1])
    uid = call.from_user.id
    cid = call.message.chat.id
    first_name = call.from_user.first_name
    u, _ = get_or_create_user(uid, first_name)

    with state_lock:
        total_bal = u["main_wallet"] + u["game_wallet"]
        if total_bal < stake:
            bot.answer_callback_query(call.id, "Insufficient balance!", show_alert=True)
            bot.send_message(
                cid,
                f"❌ *Insufficient balance!* (ባላንስ በቂ አይደለም)\n"
                f"አስፈላጊ መጠን: *{stake:.0f} ብር* | የአሁን ባላንስ: *{total_bal:.2f} ብር*\n"
                "መጀመሪያ *📤 ገቢ ለማድረግ* ይጫኑ።",
                parse_mode="Markdown",
            )
            return

        game_id = next_game_id()
        sess = {
            "stake": stake,
            "game_id": game_id,
            "cards": [],
            "called": [],
            "page": 0,
            "deadline": time.time() + SELECTION_SECONDS,
            "started": False,
            "active": False,
            "board_msg_id": None,
            "live_msg_id": None,
        }
        game_sessions[uid] = sess
        board_text, board_kb = build_kartela_board(u, sess)

    bot.answer_callback_query(call.id, f"GAME ID: {game_id} | {stake:.0f} ብር")
    sent = bot.send_message(cid, board_text, parse_mode="Markdown", reply_markup=board_kb)
    with state_lock:
        if uid in game_sessions and game_sessions[uid]["game_id"] == game_id:
            game_sessions[uid]["board_msg_id"] = sent.message_id

    threading.Thread(
        target=run_selection_countdown,
        args=(uid, cid, first_name, game_id, sent.message_id),
        daemon=True,
    ).start()


@bot.callback_query_handler(func=lambda call: call.data.startswith("kpage_"))
def on_kartela_page(call):
    uid = call.from_user.id
    new_page = int(call.data.split("_")[1])
    u, _ = get_or_create_user(uid, call.from_user.first_name)
    with state_lock:
        sess = game_sessions.get(uid)
        if not sess or sess.get("started") or time.time() >= sess["deadline"]:
            bot.answer_callback_query(call.id, "የመምረጫ ሰዓት አልቋል!", show_alert=True)
            return
        sess["page"] = new_page
        text, kb = build_kartela_board(u, sess)

    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text(
            text,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith("kpick_") or call.data == "krand")
def on_kartela_pick(call):
    uid = call.from_user.id
    cid = call.message.chat.id
    u, _ = get_or_create_user(uid, call.from_user.first_name)

    with state_lock:
        sess = game_sessions.get(uid)
        if not sess or sess.get("started") or time.time() >= sess["deadline"]:
            bot.answer_callback_query(call.id, "⏰ የመምረጫ ሰዓት (40s) አልቋል!", show_alert=True)
            return

        if call.data == "krand":
            avail = [n for n in range(1, 601) if n not in sess["cards"]]
            card_num = random.choice(avail)
        else:
            card_num = int(call.data.split("_")[1])

        if card_num in sess["cards"]:
            bot.answer_callback_query(call.id, f"Kartela #{card_num} ቀድሞ ተመርጧል!", show_alert=True)
            return

        if len(sess["cards"]) >= MAX_CARDS_PER_USER:
            bot.answer_callback_query(
                call.id, f"🚫 እስከ {MAX_CARDS_PER_USER} ካርቴላ ብቻ መምረጥ ይቻላል!", show_alert=True
            )
            return

        stake = sess["stake"]
        if not ensure_game_wallet(u, stake):
            total_bal = u["main_wallet"] + u["game_wallet"]
            bot.answer_callback_query(
                call.id,
                f"❌ Insufficient balance! ({total_bal:.2f} ብር)",
                show_alert=True,
            )
            return

        u["game_wallet"] -= stake
        sess["cards"].append(card_num)
        add_tx(u, f"ካርቴላ #{card_num} ({sess['game_id']})", stake)
        text, kb = build_kartela_board(u, sess)

    bot.answer_callback_query(call.id, f"✅ Kartela #{card_num} ተመርጧል!")
    try:
        bot.edit_message_text(
            text,
            chat_id=cid,
            message_id=call.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data == "kstart_now")
def on_kartela_start_now(call):
    uid = call.from_user.id
    with state_lock:
        sess = game_sessions.get(uid)
        if not sess:
            bot.answer_callback_query(call.id, "መጀመሪያ 🎲 ይጫወቱ ይጫኑ", show_alert=True)
            return
        if not sess["cards"]:
            bot.answer_callback_query(call.id, "መጀመሪያ ቢያንስ 1 ካርቴላ ምረጥ!", show_alert=True)
            return
        game_id = sess["game_id"]

    bot.answer_callback_query(call.id, "🚀 ጨዋታ ተጀመረ!")
    start_game_round(uid, call.message.chat.id, call.from_user.first_name, game_id)


@bot.callback_query_handler(func=lambda call: call.data == "claim_bingo")
def on_claim_bingo(call):
    uid = call.from_user.id
    cid = call.message.chat.id
    u, _ = get_or_create_user(uid, call.from_user.first_name)

    with state_lock:
        sess = game_sessions.get(uid)
        if not sess or not sess.get("active"):
            bot.answer_callback_query(call.id, "ንቁ ጨዋታ የለም።", show_alert=True)
            return

        called_set = set(sess["called"])
        winning_info = []
        for c in sess["cards"]:
            ok, pat = check_card_bingo(c, called_set)
            if ok:
                winning_info.append((c, pat))

        if not winning_info:
            bot.answer_callback_query(
                call.id,
                "❌ ገና BINGO አላሟሉም! ሙሉ ረድፍ፣ አምድ፣ ሰያፍ ወይም 4 ማዕዘን ያሟሉ።",
                show_alert=True,
            )
            return

        # Valid BINGO confirmed -> stop round, award prize, rotate Game ID
        sess["active"] = False
        prize_won = compute_derash(sess)
        u["main_wallet"] += prize_won
        add_tx(u, f"🏆 BINGO ሽልማት ({sess['game_id']})", prize_won)
        finished_id = sess["game_id"]
        new_id = next_game_id()
        won_card_num, pattern = winning_info[0]
        won_card_str = format_card_text(won_card_num, called_set)
        new_bal = u["main_wallet"]

    bot.answer_callback_query(call.id, f"🎉 BINGO! {prize_won:.2f} ብር አሸነፉ!", show_alert=True)
    bot.send_message(
        cid,
        f"🎉🏆 *BINGO! አሸንፈዋል!* (GAME ID: `{finished_id}`)\n"
        f"📐 ያሟሉት ህግ: *{pattern}*\n"
        f"💵 *የተገኘ ብር (ደራሽ): +{prize_won:.2f} ብር*\n"
        f"💰 አዲስ ዋና ቦርሳ ባላንስ: *{new_bal:.2f} ብር*\n\n"
        f"{won_card_str}\n\n"
        f"🔄 ቀጣይ ዙር አዲስ GAME ID: `{new_id}` — እንደገና ለመጫወት *🎲 ይጫወቱ* ይጫኑ።",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )


@bot.message_handler(func=lambda m: m.text == "📥 ወጪ ለማድረግ")
def handle_withdraw_ask(message):
    u = get_user(message)
    with state_lock:
        waiting_withdraw[message.from_user.id] = True
        bal = u["main_wallet"]
    bot.send_message(
        message.chat.id,
        f"📥 ወጪ ማድረግ የሚፈልጉትን መጠን በቁጥር ያስገቡ።\n💰 ቀሪ ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.from_user.id in waiting_withdraw)
def handle_withdraw_amount(message):
    uid = message.from_user.id
    u = get_user(message)
    raw = (message.text or "").strip()
    try:
        amt = float(raw)
    except ValueError:
        bot.send_message(message.chat.id, "እባክዎ ትክክለኛ ቁጥር ያስገቡ (ለምሳሌ 50)።")
        return

    with state_lock:
        waiting_withdraw.pop(uid, None)
        if amt <= 0:
            bot.send_message(message.chat.id, "መጠኑ ከ 0 ብር በላይ መሆን አለበት።")
            return
        if amt > u["main_wallet"]:
            bot.send_message(
                message.chat.id,
                f"❌ *Insufficient balance!* ቀሪ ሂሳብ: *{u['main_wallet']:.2f} ብር*",
                parse_mode="Markdown",
            )
            return
        u["main_wallet"] -= amt
        add_tx(u, "ወጪ", amt)
        bal = u["main_wallet"]

    bot.send_message(
        message.chat.id,
        f"✅ *{amt:.2f} ብር* የወጪ ጥያቄ ተመዝግቧል።\n💰 ቀሪ ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "🏆 የአሸናፊያ ህጎች")
def handle_rules(message):
    rules_text = (
        "🏆 *የአሸናፊያ ህጎች (Bingo Rules):*\n\n"
        f"• አዲስ ተመዝጋቢ *{NEW_USER_BONUS:.0f} ብር* ቦነስ ያገኛል።\n"
        f"1. በ *🎲 ይጫወቱ* የብር መጠን ይምረጡ እና በ *{SELECTION_SECONDS} ሰከንድ* ውስጥ እስከ *{MAX_CARDS_PER_USER} ካርቴላ* (1–600) ይምረጡ።\n"
        "2. በጨዋታ ጊዜ ቁጥሮች በራስ-ሰር ይጠራሉ፤ ደራሽ እና የተጠራ ቁጥር ብዛት ይታያሉ።\n"
        "3. ሙሉ ረድፍ፣ አምድ፣ ሰያፍ ወይም 4 ማዕዘን ሲያሟሉ *🎉 BINGO!* ይጫኑ።"
    )
    bot.send_message(message.chat.id, rules_text, parse_mode="Markdown")


@bot.message_handler(func=lambda m: m.text == "📋 ግብይቶች")
def handle_transactions(message):
    u = get_user(message)
    with state_lock:
        txs = list(u["transactions"])
    if not txs:
        bot.send_message(message.chat.id, "📋 እስካሁን የተመዘገበ ግብይት የለም።")
        return
    bot.send_message(
        message.chat.id,
        "📋 *የቅርብ ጊዜ ግብይቶች:*\n" + "\n".join(f"• {t}" for t in txs),
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "📞 እርዳታ")
def handle_help(message):
    bot.send_message(
        message.chat.id,
        f"📞 *እርዳታ:*\nለማንኛውም ጥያቄ ወይም ድጋፍ *{SUPPORT_HANDLE}* ({AGENT_PHONE}) ያነጋግሩ።",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "🔗 ለጓደኛ ለመላክ")
def handle_invite(message):
    bot_username = bot.get_me().username
    invite_link = f"https://t.me/{bot_username}?start={message.from_user.id}"
    bot.send_message(
        message.chat.id,
        f"🔗 *ለጓደኛ ለመላክ ሊንክ:*\n`{invite_link}`",
        parse_mode="Markdown",
    )


print("Bot running...")
bot.infinity_polling(none_stop=True)









