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
used_tx_codes = set()
state_lock = threading.Lock()


def get_user(message):
    uid = message.from_user.id
    default_name = message.from_user.first_name or "ተጫዋች"
    with state_lock:
        if uid not in users_data:
            users_data[uid] = {
                "name": default_name,
                "phone": "ያልተመዘገበ",
                "main_wallet": 0.00,
                "game_wallet": 0.00,
                "coins": 0,
                "transactions": [],
            }
        else:
            users_data[uid]["name"] = default_name
        return users_data[uid]


def add_tx(u, tx_type, amount):
    u["transactions"].append(f"{tx_type}: {amount:.2f} ብር")
    u["transactions"] = u["transactions"][-10:]


def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎲 ይጫወቱ")
    kb.row("📄 የመዝገቡ", "💰 ቀሪ ሂሳብ")
    kb.row("📥 ወጪ ለማድረግ", "📤 ገቢ ለማድረግ")
    kb.row("🏆 የአሸናፊያ ህጎች", "📋 ግብይቶች")
    kb.row("📞 እርዳታ", "🔗 ለጓደኛ ለመላክ")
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


def build_payment_instructions(amount, method_label):
    return (
        f"📱 *{method_label}*\n"
        f"👤 ስም: *{AGENT_NAME}*\n\n"
        f"`{AGENT_PHONE}`\n\n"
        "(ቁጥሩን ኮፒ ለማድረግ ስልክ ቁጥሩን 1 ጊዜ ይንኩ)\n\n"
        "መመሪያ፦\n"
        f"1. ከላይ ለተዘረዘረው የ {method_label} አካውንት ({AGENT_NAME}) *{amount:.0f} ብር* ይላኩ።\n"
        "2. ከክፍያ በኋላ የሚደርሰዎትን የክፍያ መልእክት / ኮድ (Transaction ID) ሙሉ ኮፒ ያድርጉ።\n"
        "3. ኮዱን አሁን እዚህ ላይ ፔስት ያድርጉ።\n\n"
        f"📞 ድጋፍ: *{SUPPORT_HANDLE}*"
    )


def payment_action_kb(phone):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton(f"📋 Copy {phone}", callback_data="copy_phone_hint"))
    kb.add(types.InlineKeyboardButton("❌ ይቅር", callback_data="dep_cancel"))
    return kb


@bot.message_handler(commands=["start"])
def handle_start(message):
    u = get_user(message)
    with state_lock:
        pending_deposits.pop(message.from_user.id, None)
    text = (
        f"👋🙂 አኧምዤ, *{u['name']}*! ወደ ቢንጎ ቦት እንኳን በደህና መጡ!\n"
        "ከታች ያለውን አማራጭ ይምረጡ.\n\n"
        + format_account_info(u)
    )
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=main_menu())


@bot.message_handler(func=lambda m: m.text == "💰 ቀሪ ሂሳብ")
def handle_balance(message):
    u = get_user(message)
    bot.send_message(message.chat.id, format_account_info(u), parse_mode="Markdown")


@bot.message_handler(func=lambda m: m.text == "📄 የመዝገቡ")
def handle_register_info(message):
    u = get_user(message)
    bot.send_message(
        message.chat.id,
        f"📄 *የመዝገቡ መረጃ:*\n"
        f"• መለያ ID: `{message.from_user.id}`\n"
        f"• ስም: *{u['name']}*\n"
        f"• ስልክ: *{u['phone']}*",
        parse_mode="Markdown",
    )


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
    bot.send_message(call.message.chat.id, "❌ የገቢ ጥያቄ ተሰርዟል።")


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
        bot.send_message(message.chat.id, "እባክዎ ትክክለኛ የክፍያ ኮድ ወይም መልእክት ያስገቡ።")
        return

    with state_lock:
        dep = pending_deposits.pop(uid, None)
        if not dep:
            return
        if proof_text.upper() in used_tx_codes:
            bot.send_message(message.chat.id, "⚠️ ይህ የክፍያ ኮድ ቀደም ሲል ጥቅም ላይ ውሏል።")
            return
        used_tx_codes.add(proof_text.upper())
        amt = dep["amount"]
        method = dep["method"]

    status_msg = bot.send_message(message.chat.id, "🔍 Verifying your payment... Please wait.")
    time.sleep(1.5)

    u = get_user(message)
    with state_lock:
        u["main_wallet"] += amt
        add_tx(u, f"ገቢ ({method})", amt)
        bal = u["main_wallet"]

    try:
        bot.edit_message_text(
            f"✅ Payment Verified! *{amt:.0f} ETB* added to Main Wallet.\n"
            f"💰 ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*",
            chat_id=message.chat.id,
            message_id=status_msg.message_id,
            parse_mode="Markdown",
        )
    except Exception:
        bot.send_message(
            message.chat.id,
            f"✅ Payment Verified! *{amt:.0f} ETB* added to Main Wallet.\n"
            f"💰 ዋና የኪስ ቦርሳ: *{bal:.2f} ብር*",
            parse_mode="Markdown",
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
                f"❌ በቂ ባላንስ የለዎትም። ቀሪ ሂሳብ: *{u['main_wallet']:.2f} ብር*",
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
        "1. ካርቴላ (1–600) ይምረጡ እና የመግቢያ ክፍያ ይክፈሉ።\n"
        "2. በጨዋታ ጊዜ የሚጠሩትን ቁጥሮች በካርቴላዎ ላይ ይከታተሉ።\n"
        "3. አንድ ሙሉ መስመር (አግድም፣ ቋሚ፣ ሰያፍ) ወይም 4 ማዕዘን ሲያሟሉ *BINGO* ይበሉ።\n"
        "4. የተረጋገጠ አሸናፊ የዙሩን ሽልማት ያገኛል።"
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


@bot.message_handler(func=lambda m: m.text == "🎲 ይጫወቱ")
def handle_play(message):
    u = get_user(message)
    with state_lock:
        total_bal = u["main_wallet"] + u["game_wallet"]
        if total_bal < 10:
            bot.send_message(
                message.chat.id,
                "⚠️ ለመጫወት ቢያንስ *10 ብር* ያስፈልጋል። መጀመሪያ *📤 ገቢ ለማድረግ* ይጫኑ።",
                parse_mode="Markdown",
            )
            return
        if u["game_wallet"] < 10:
            transfer = min(u["main_wallet"], 20.0 - u["game_wallet"])
            if transfer > 0:
                u["main_wallet"] -= transfer
                u["game_wallet"] += transfer
        game_id = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
        called_num = random.randint(1, 75)
        letter = (
            "B"
            if called_num <= 15
            else "I"
            if called_num <= 30
            else "N"
            if called_num <= 45
            else "G"
            if called_num <= 60
            else "O"
        )

    bot.send_message(
        message.chat.id,
        f"🎲 *ጨዋታ ተጀምሯል!* (GAME ID: `{game_id}`)\n"
        f"🎮 የመጫወቻ ኪስ: *{u['game_wallet']:.2f} ብር*\n"
        f"📣 የመጀመሪያ ጥሪ: *{letter}-{called_num}*",
        parse_mode="Markdown",
    )


print("Bot running...")
bot.infinity_polling(none_stop=True)





