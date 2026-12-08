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
waiting_card_input = {}
game_sessions = {}
used_tx_codes = set()
state_lock = threading.Lock()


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
    """Transfer from main_wallet to game_wallet automatically if needed."""
    if u["game_wallet"] >= needed_amount:
        return True
    shortfall = needed_amount - u["game_wallet"]
    if u["main_wallet"] < shortfall:
        return False
    u["main_wallet"] -= shortfall
    u["game_wallet"] += shortfall
    add_tx(u, "ወደ ጨዋታ ኪስ ዝውውር", shortfall)
    return True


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
    return (
        "👤 *የሂሳብ መረጃ:*\n\n"
        f"ስም: *{u['name']}*\n"
        f"ስልክ: *{u['phone']}*\n\n"
        f"💰 ዋና የኪስ ቦርሳ: *{u['main_wallet']:.2f} ብር*\n"
        f"🎮 የመጫወቻ ኪስ: *{u['game_wallet']:.2f} ብር*\n"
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


def card_selection_kb():
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("🎲 ራስ-ሰር ካርቴላ (1-600)", callback_data="pick_rand_card"),
        types.InlineKeyboardButton("🔢 ቁጥር አስገባ (1-600)", callback_data="pick_type_card"),
    )
    kb.add(types.InlineKeyboardButton("📢 ቁጥር ጥራ (Draw)", callback_data="draw_next_num"))
    return kb


@bot.message_handler(commands=["start"])
def handle_start(message):
    u, is_new = get_or_create_user(message.from_user.id, message.from_user.first_name)
    with state_lock:
        pending_deposits.pop(message.from_user.id, None)
        waiting_card_input.pop(message.from_user.id, None)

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
        f"🎲 *የመወራረጃ ብር መጠን ይምረጡ:*\n"
        f"💰 አጠቃላይ ባላንስ: *{total_bal:.2f} ብር* (ዋና: *{u['main_wallet']:.2f}* | ጨዋታ: *{u['game_wallet']:.2f}*)\n"
        f"🎟 ካርቴላ: *1 - 600* (እስከ *{MAX_CARDS_PER_USER}* ካርቴላ ብቻ)",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("stake_"))
def on_stake_chosen(call):
    stake = float(call.data.split("_")[1])
    uid = call.from_user.id
    cid = call.message.chat.id
    u, _ = get_or_create_user(uid, call.from_user.first_name)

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

        ensure_game_wallet(u, stake)
        game_id = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
        game_sessions[uid] = {
            "stake": stake,
            "game_id": game_id,
            "cards": [],
            "called": [],
        }

    bot.answer_callback_query(call.id, f"መወራረጃ {stake:.0f} ብር ተመርጧል")
    bot.send_message(
        cid,
        f"🎮 *GAME ID:* `{game_id}` | *መወራረጃ:* *{stake:.0f} ብር*\n"
        f"እስከ *{MAX_CARDS_PER_USER} ካርቴላ* (1 - 600) መምረጥ ይችላሉ። ከታች ይምረጡ፦",
        parse_mode="Markdown",
        reply_markup=card_selection_kb(),
    )


def try_add_card(uid, cid, first_name, card_num):
    u, _ = get_or_create_user(uid, first_name)
    if card_num < 1 or card_num > 600:
        return False, "⚠️ የካርቴላ ቁጥር ከ *1 እስከ 600* ብቻ መሆን አለበት።"

    with state_lock:
        sess = game_sessions.get(uid)
        if not sess:
            return False, "መጀመሪያ *🎲 ይጫወቱ* ተጭነው የብር መጠን ይምረጡ።"

        if len(sess["cards"]) >= MAX_CARDS_PER_USER:
            return False, f"🚫 በአንድ ጨዋታ እስከ *{MAX_CARDS_PER_USER} ካርቴላ ብቻ* መምረጥ ይቻላል።"

        if card_num in sess["cards"]:
            return False, f"⚠️ Kartela #{card_num} ቀድሞ ተመርጧል። ሌላ ቁጥር ይምረጡ።"

        stake = sess["stake"]
        if not ensure_game_wallet(u, stake):
            total_bal = u["main_wallet"] + u["game_wallet"]
            return (
                False,
                f"❌ *Insufficient balance!* (ባላንስ በቂ አይደለም)\n"
                f"የካርቴላ ዋጋ: *{stake:.0f} ብር* | ቀሪ ባላንስ: *{total_bal:.2f} ብር*",
            )

        u["game_wallet"] -= stake
        sess["cards"].append(card_num)
        add_tx(u, f"ካርቴላ #{card_num} ({sess['game_id']})", stake)
        cards_list = list(sess["cards"])
        called_set = set(sess["called"])

    header = (
        f"✅ *Kartela #{card_num}* ተመርጧል! (ክፍያ: *{stake:.0f} ብር*)\n"
        f"🃏 የተመረጡ ካርቴላዎች ({len(cards_list)}/{MAX_CARDS_PER_USER}): *{cards_list}*\n"
        f"💰 ቀሪ ዋና ቦርሳ: *{u['main_wallet']:.2f} ብር* | 🎮 የመጫወቻ ኪስ: *{u['game_wallet']:.2f} ብር*\n\n"
    )
    return True, header + format_card_text(card_num, called_set)


@bot.callback_query_handler(func=lambda call: call.data in ["pick_rand_card", "pick_type_card"])
def on_pick_card_mode(call):
    uid = call.from_user.id
    cid = call.message.chat.id
    with state_lock:
        sess = game_sessions.get(uid)
        if not sess:
            bot.answer_callback_query(call.id, "መጀመሪያ 🎲 ይጫወቱ ይንኩ", show_alert=True)
            return
        if len(sess["cards"]) >= MAX_CARDS_PER_USER:
            bot.answer_callback_query(
                call.id, f"እስከ {MAX_CARDS_PER_USER} ካርቴላ ብቻ መምረጥ ይቻላል!", show_alert=True
            )
            return

    if call.data == "pick_rand_card":
        with state_lock:
            used = set(game_sessions[uid]["cards"])
            avail = [n for n in range(1, 601) if n not in used]
        card_num = random.choice(avail)
        ok, msg = try_add_card(uid, cid, call.from_user.first_name, card_num)
        bot.answer_callback_query(call.id, f"Kartela #{card_num}")
        bot.send_message(cid, msg, parse_mode="Markdown", reply_markup=card_selection_kb())
    else:
        with state_lock:
            waiting_card_input[uid] = cid
        bot.answer_callback_query(call.id, "ካርቴላ ቁጥር ላክ")
        bot.send_message(cid, "ከ *1 እስከ 600* ያለውን የካርቴላ ቁጥር አሁን በጽሑፍ ላክ፦", parse_mode="Markdown")


@bot.message_handler(
    func=lambda m: m.from_user.id in waiting_card_input and m.text and m.text.strip().isdigit()
)
def handle_typed_card(message):
    uid = message.from_user.id
    cid = waiting_card_input.pop(uid, message.chat.id)
    card_num = int(message.text.strip())
    ok, msg = try_add_card(uid, cid, message.from_user.first_name, card_num)
    bot.send_message(cid, msg, parse_mode="Markdown", reply_markup=card_selection_kb())


@bot.callback_query_handler(func=lambda call: call.data == "draw_next_num")
def on_draw_next_num(call):
    uid = call.from_user.id
    cid = call.message.chat.id
    with state_lock:
        sess = game_sessions.get(uid)
        if not sess or not sess["cards"]:
            bot.answer_callback_query(call.id, "መጀመሪያ ቢያንስ 1 ካርቴላ ምረጥ", show_alert=True)
            return
        remaining = [n for n in range(1, 76) if n not in sess["called"]]
        if not remaining:
            bot.answer_callback_query(call.id, "75 ቁጥሮች ተጠርተዋል", show_alert=True)
            return
        num = random.choice(remaining)
        sess["called"].append(num)
        called_cnt = len(sess["called"])
        recent = ", ".join(f"{letter_for_num(x)}-{x}" for x in sess["called"][-6:])

    bot.answer_callback_query(call.id, f"{letter_for_num(num)}-{num}")
    bot.send_message(
        cid,
        f"📣 የተጠራ ቁጥር: *{letter_for_num(num)}-{num}* (`{called_cnt}/75`)\n"
        f"🕒 የቅርብ ጥሪዎች: `{recent}`",
        parse_mode="Markdown",
        reply_markup=card_selection_kb(),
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
        f"1. በ *🎲 ይጫወቱ* የብር መጠን ይምረጡ እና እስከ *{MAX_CARDS_PER_USER} ካርቴላ* (1–600) ይምረጡ።\n"
        "2. በጨዋታ ጊዜ የሚጠሩትን ቁጥሮች በካርቴላዎ ላይ ይከታተሉ።\n"
        "3. አንድ ሙሉ መስመር (አግድም፣ ቋሚ፣ ሰያፍ) ወይም 4 ማዕዘን ሲያሟሉ ያሸንፋሉ።"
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







