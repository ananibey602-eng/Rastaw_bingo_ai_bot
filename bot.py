import os
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import telebot
from telebot import types

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not TOKEN:
    raise ValueError("BOT_TOKEN environment variable is missing!")

bot = telebot.TeleBot(TOKEN)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Rastaw Bingo Bot running")

    def log_message(self, format, *args):
        return


def start_web_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


threading.Thread(target=start_web_server, daemon=True).start()

users_balance = {}
selected_cards = {}
active_games = {}


def get_balance(user_id):
    if user_id not in users_balance:
        users_balance[user_id] = 0.0
    return users_balance[user_id]


def generate_card(card_num):
    rng = random.Random(card_num)
    cols = {
        "B": rng.sample(range(1, 16), 5),
        "I": rng.sample(range(16, 31), 5),
        "N": rng.sample(range(31, 46), 5),
        "G": rng.sample(range(46, 61), 5),
        "O": rng.sample(range(61, 76), 5),
    }
    cols["N"][2] = "FREE"
    lines = [f"🎴 *Card #{card_num}*", "B   I   N   G   O", "-" * 19]
    for row in range(5):
        cells = [f"{str(cols[col][row]):>3}" for col in ["B", "I", "N", "G", "O"]]
        lines.append(" ".join(cells))
    return "\n".join(lines)


def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎮 ጨዋታ ጀምር", "🎴 ካርድ ምረጥ")
    kb.row("💰 ባላንስ", "➕ ዲፖዚት")
    kb.row("📢 ቁጥር ጥራ (Bingo)")
    return kb


@bot.message_handler(commands=["start"])
def handle_start(message):
    uid = message.from_user.id
    bal = get_balance(uid)
    bot.send_message(
        message.chat.id,
        f"ሰላም *{message.from_user.first_name}*! የቢንጎ ቦት ዝግጁ ነው።\n"
        f"💰 ባላንስ፦ *{bal:.2f} ETB*",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )


@bot.message_handler(func=lambda m: m.text == "💰 ባላንስ")
def handle_balance(message):
    bal = get_balance(message.from_user.id)
    bot.send_message(
        message.chat.id,
        f"💰 የአሁን ባላንስህ፦ *{bal:.2f} ETB*",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "➕ ዲፖዚት")
def handle_deposit(message):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("10 ETB", callback_data="dep_10"),
        types.InlineKeyboardButton("20 ETB", callback_data="dep_20"),
        types.InlineKeyboardButton("50 ETB", callback_data="dep_50"),
    )
    bot.send_message(message.chat.id, "የዲፖዚት መጠን ምረጥ፦", reply_markup=kb)


@bot.callback_query_handler(func=lambda call: call.data.startswith("dep_"))
def on_deposit_click(call):
    amount = float(call.data.split("_")[1])
    uid = call.from_user.id
    users_balance[uid] = get_balance(uid) + amount
    bot.answer_callback_query(call.id, f"+{amount:.0f} ETB ተጨምሯል")
    bot.send_message(
        call.message.chat.id,
        f"✅ *{amount:.0f} ETB* ገብቷል። አዲስ ባላንስ፦ *{users_balance[uid]:.2f} ETB*",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "🎴 ካርድ ምረጥ")
def handle_choose_card(message):
    kb = types.InlineKeyboardMarkup(row_width=5)
    buttons = [
        types.InlineKeyboardButton(str(i), callback_data=f"card_{i}")
        for i in range(1, 11)
    ]
    kb.add(*buttons)
    bot.send_message(message.chat.id, "ካርድ ቁጥር ምረጥ (1 - 10)፦", reply_markup=kb)


@bot.callback_query_handler(func=lambda call: call.data.startswith("card_"))
def on_card_click(call):
    card_num = int(call.data.split("_")[1])
    cid = call.message.chat.id
    uid = call.from_user.id
    selected_cards.setdefault(cid, {})[uid] = card_num
    bot.answer_callback_query(call.id, f"Card #{card_num} ተመርጧል")
    bot.send_message(cid, generate_card(card_num), parse_mode="Markdown")


@bot.message_handler(func=lambda m: m.text == "🎮 ጨዋታ ጀምር")
def handle_start_game(message):
    cid = message.chat.id
    pool = list(range(1, 76))
    random.shuffle(pool)
    active_games[cid] = {"numbers": pool, "called": [], "started": True}
    bot.send_message(
        cid,
        "🎲 *ጨዋታ ተጀምሯል!* ቁጥር ለመጥራት *📢 ቁጥር ጥራ (Bingo)* ተጫን።",
        parse_mode="Markdown",
    )


@bot.message_handler(func=lambda m: m.text == "📢 ቁጥር ጥራ (Bingo)")
def handle_call_number(message):
    cid = message.chat.id
    game = active_games.get(cid)
    if not game or not game.get("started"):
        bot.send_message(
            cid,
            "መጀመሪያ *🎮 ጨዋታ ጀምር* ተጫን።",
            parse_mode="Markdown",
        )
        return
    if not game["numbers"]:
        bot.send_message(cid, "🏁 ሁሉም 75 ቁጥሮች ተጠርተዋል።")
        return

    num = game["numbers"].pop()
    game["called"].append(num)
    if num <= 15:
        letter = "B"
    elif num <= 30:
        letter = "I"
    elif num <= 45:
        letter = "N"
    elif num <= 60:
        letter = "G"
    else:
        letter = "O"

    bot.send_message(
        cid,
        f"📣 የተጠራ ቁጥር፦ *{letter}-{num}* (ጠቅላላ፦ {len(game['called'])}/75)",
        parse_mode="Markdown",
    )


print("Bot started...")
bot.infinity_polling(none_stop=True)


