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

bot = telebot.TeleBot(TOKEN)
STAKE_AMOUNT = 10.0
AUTO_INTERVAL = 3

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Melataw Bingo Bot running")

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
waiting_card_input = {}
state_lock = threading.Lock()

def get_balance(user_id):
    with state_lock:
        if user_id not in users_balance:
            users_balance[user_id] = 0.0
        return users_balance[user_id]

def add_balance(user_id, delta):
    with state_lock:
        users_balance[user_id] = users_balance.get(user_id, 0.0) + delta
        return users_balance[user_id]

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
    grid = []
    for r in range(5):
        row = [cols[c][r] for c in ["B", "I", "N", "G", "O"]]
        grid.append(row)
    return grid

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

def check_bingo(card_num, called_set):
    grid = get_card_grid(card_num)
    marked = [[(grid[r][c] == 0 or grid[r][c] in called_set) for c in range(5)] for r in range(5)]
    for r in range(5):
        if all(marked[r]):
            return True, f"Row {r + 1}"
    for c in range(5):
        if all(marked[r][c] for r in range(5)):
            return True, f"Column {c + 1}"
    if all(marked[i][i] for i in range(5)):
        return True, "Main Diagonal"
    if all(marked[i][4 - i] for i in range(5)):
        return True, "Anti Diagonal"
    corners = [marked[0][0], marked[0][4], marked[4][0], marked[4][4]]
    if all(corners):
        return True, "4 Corners"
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

def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎮 ራስ-ሰር ጨዋታ ጀምር", "🎴 ካርድ ምረጥ (1-600)")
    kb.row("🏆 BINGO!", "🃏 ካርዴን አሳይ")
    kb.row("💰 ባላንስ", "➕ ዲፖዚት")
    kb.row("⏸ አቁም / ▶ ቀጥል", "📢 አሁን ጥራ")
    return kb

def assign_card(chat_id, user_id, card_num):
    if card_num < 1 or card_num > 600:
        return False, "የካርቴላ ቁጥር ከ 1 እስከ 600 ብቻ መሆን አለበት።"
    bal = get_balance(user_id)
    if bal < STAKE_AMOUNT:
        return False, f"የመግቢያ ክፍያ *{STAKE_AMOUNT:.0f} ETB* ያስፈልጋል። መጀመሪያ *➕ ዲፖዚት* ይጫኑ።"
    with state_lock:
        chat_cards = selected_cards.setdefault(chat_id, {})
        taken_by = [u for u, c in chat_cards.items() if c == card_num and u != user_id]
        if taken_by:
            return False, f"Kartela #{card_num} በሌላ ተጫዋች ተይዟል። ሌላ ቁጥር ይምረጡ።"
        prev_card = chat_cards.get(user_id)
    if prev_card is None:
        add_balance(user_id, -STAKE_AMOUNT)
    with state_lock:
        selected_cards.setdefault(chat_id, {})[user_id] = card_num
    return True, f"✅ *Kartela #{card_num}* ተመርጧል! (ክፍያ፦ {STAKE_AMOUNT:.0f} ETB)"

def draw_one_number(chat_id):
    with state_lock:
        game = active_games.get(chat_id)
        if not game or not game.get("active"):
            return None
        if not game["numbers"]:
            game["active"] = False
            game["paused"] = False
            return "FINISHED"
        if game.get("paused"):
            return "PAUSED"
        num = game["numbers"].pop()
        game["called"].append(num)
        called_count = len(game["called"])
        recent = ", ".join(f"{letter_for_num(x)}-{x}" for x in game["called"][-8:])
    msg = (
        f"📣 የተጠራ ቁጥር፦ *{letter_for_num(num)}-{num}*\n"
        f"🕒 የቅርብ ጊዜ፦ `{recent}`\n"
        f"📊 ተጠርተዋል፦ *{called_count}/75*"
    )
    return msg

def auto_caller_loop(chat_id):
    while True:
        time.sleep(AUTO_INTERVAL)
        with state_lock:
            game = active_games.get(chat_id)
            if not game or not game.get("active"):
                break
            if game.get("paused"):
                continue
        text = draw_one_number(chat_id)
        if text is None:
            break
        if text == "PAUSED":
            continue
        if text == "FINISHED":
            bot.send_message(chat_id, "🏁 ሁሉም 75 ቁጥሮች ተጠርተዋል! ጨዋታው ተጠናቋል።", reply_markup=main_menu())
            break
        try:
            bot.send_message(chat_id, text, parse_mode="Markdown")
        except Exception:
            break

@bot.message_handler(commands=["start"])
def handle_start(message):
    uid = message.from_user.id
    bal = get_balance(uid)
    bot.send_message(
        message.chat.id,
        f"ሰላም *{message.from_user.first_name}*! ወደ *Melataw Bingo* እንኳን ደህና መጡ።\n"
        f"💰 ባላንስ፦ *{bal:.2f} ETB* | 🎟 ካርቴላ፦ *1 - 600*",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )

@bot.message_handler(func=lambda m: m.text == "💰 ባላንስ")
def handle_balance(message):
    bal = get_balance(message.from_user.id)
    bot.send_message(message.chat.id, f"💰 የአሁን ባላንስህ፦ *{bal:.2f} ETB*", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "➕ ዲፖዚት")
def handle_deposit(message):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("20 ETB", callback_data="dep_20"),
        types.InlineKeyboardButton("50 ETB", callback_data="dep_50"),
        types.InlineKeyboardButton("100 ETB", callback_data="dep_100"),
    )
    bot.send_message(message.chat.id, "የዲፖዚት መጠን ምረጥ፦", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith("dep_"))
def on_deposit_click(call):
    amount = float(call.data.split("_")[1])
    new_bal = add_balance(call.from_user.id, amount)
    bot.answer_callback_query(call.id, f"+{amount:.0f} ETB ተጨምሯል")
    bot.send_message(
        call.message.chat.id,
        f"✅ *{amount:.0f} ETB* ገብቷል። አዲስ ባላንስ፦ *{new_bal:.2f} ETB*",
        parse_mode="Markdown",
    )

@bot.message_handler(func=lambda m: m.text == "🎴 ካርድ ምረጥ (1-600)")
def handle_choose_card(message):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("🎲 ራስ-ሰር ካርድ (1-600)", callback_data="rand_card"),
        types.InlineKeyboardButton("🔢 ቁጥር አስገባ", callback_data="type_card"),
    )
    bot.send_message(
        message.chat.id,
        "የካርቴላ ቁጥር (1 - 600) እንዴት ይመረጥ?",
        reply_markup=kb,
    )

@bot.callback_query_handler(func=lambda call: call.data in ["rand_card", "type_card"])
def on_card_mode(call):
    cid = call.message.chat.id
    uid = call.from_user.id
    if call.data == "rand_card":
        with state_lock:
            used = set(selected_cards.get(cid, {}).values())
            available = [n for n in range(1, 601) if n not in used]
        if not available:
            bot.answer_callback_query(call.id, "ካርድ አልቋል")
            return
        card_num = random.choice(available)
        ok, info = assign_card(cid, uid, card_num)
        bot.answer_callback_query(call.id, f"Kartela #{card_num}")
        if not ok:
            bot.send_message(cid, info, parse_mode="Markdown")
            return
        called_set = set(active_games.get(cid, {}).get("called", []))
        bot.send_message(cid, f"{info}\n\n{format_card_text(card_num, called_set)}", parse_mode="Markdown")
    else:
        with state_lock:
            waiting_card_input[uid] = cid
        bot.answer_callback_query(call.id, "ቁጥር ላክ")
        bot.send_message(cid, "ከ *1 እስከ 600* ያለውን የካርቴላ ቁጥር አሁን በጽሑፍ ላክ፦", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.from_user.id in waiting_card_input and m.text and m.text.strip().isdigit())
def handle_typed_card_number(message):
    uid = message.from_user.id
    cid = waiting_card_input.pop(uid, message.chat.id)
    card_num = int(message.text.strip())
    ok, info = assign_card(cid, uid, card_num)
    if not ok:
        bot.send_message(cid, info, parse_mode="Markdown")
        return
    called_set = set(active_games.get(cid, {}).get("called", []))
    bot.send_message(cid, f"{info}\n\n{format_card_text(card_num, called_set)}", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "🃏 ካርዴን አሳይ")
def handle_show_my_card(message):
    cid = message.chat.id
    uid = message.from_user.id
    with state_lock:
        card_num = selected_cards.get(cid, {}).get(uid)
        called_set = set(active_games.get(cid, {}).get("called", []))
    if not card_num:
        bot.send_message(cid, "ገና ካርድ አልመረጥክም። *🎴 ካርድ ምረጥ (1-600)* ተጫን።", parse_mode="Markdown")
        return
    bot.send_message(cid, format_card_text(card_num, called_set), parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "🎮 ራስ-ሰር ጨዋታ ጀምር")
def handle_start_game(message):
    cid = message.chat.id
    with state_lock:
        players_count = len(selected_cards.get(cid, {}))
        pool = list(range(1, 76))
        random.shuffle(pool)
        active_games[cid] = {
            "numbers": pool,
            "called": [],
            "active": True,
            "paused": False,
        }
    prize = max(players_count * STAKE_AMOUNT * 0.85, 0.0)
    bot.send_message(
        cid,
        f"🎲 *Melataw Bingo ራስ-ሰር ጨዋታ ተጀምሯል!*\n"
        f"👥 ተጫዋቾች፦ *{players_count}* | 🏆 ግምታዊ ሽልማት፦ *{prize:.2f} ETB*\n"
        f"⏱ ቁጥሮች በየ *{AUTO_INTERVAL} ሰከንድ* በራስ-ሰር ይጠራሉ።",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )
    threading.Thread(target=auto_caller_loop, args=(cid,), daemon=True).start()

@bot.message_handler(func=lambda m: m.text == "⏸ አቁም / ▶ ቀጥል")
def handle_toggle_pause(message):
    cid = message.chat.id
    with state_lock:
        game = active_games.get(cid)
        if not game or not game.get("active"):
            bot.send_message(cid, "የሚንቀሳቀስ ጨዋታ የለም።")
            return
        game["paused"] = not game.get("paused", False)
        paused = game["paused"]
    state_txt = "⏸ ጨዋታው ቆሟል" if paused else "▶ ጨዋታው ቀጥሏል"
    bot.send_message(cid, state_txt)

@bot.message_handler(func=lambda m: m.text == "📢 አሁን ጥራ")
def handle_manual_call(message):
    cid = message.chat.id
    text = draw_one_number(cid)
    if text is None:
        bot.send_message(cid, "መጀመሪያ *🎮 ራስ-ሰር ጨዋታ ጀምር* ተጫን።", parse_mode="Markdown")
        return
    if text == "PAUSED":
        bot.send_message(cid, "ጨዋታው ቆሟል፤ ለመቀጠል *⏸ አቁም / ▶ ቀጥል* ተጫን።", parse_mode="Markdown")
        return
    if text == "FINISHED":
        bot.send_message(cid, "🏁 ሁሉም 75 ቁጥሮች ተጠርተዋል።")
        return
    bot.send_message(cid, text, parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "🏆 BINGO!")
def handle_claim_bingo(message):
    cid = message.chat.id
    uid = message.from_user.id
    with state_lock:
        card_num = selected_cards.get(cid, {}).get(uid)
        game = active_games.get(cid)
        called_set = set(game.get("called", [])) if game else set()
        players_count = len(selected_cards.get(cid, {}))
    if not card_num:
        bot.send_message(cid, "ካርድ አልመረጥክም።")
        return
    won, pattern = check_bingo(card_num, called_set)
    if not won:
        bot.send_message(
            cid,
            f"❌ *BINGO አልተሟላም* (Kartela #{card_num})። ቁጥሮች እስኪሟሉ ጠብቅ።",
            parse_mode="Markdown",
        )
        return
    payout = max(players_count * STAKE_AMOUNT * 0.85, STAKE_AMOUNT)
    new_bal = add_balance(uid, payout)
    with state_lock:
        if cid in active_games:
            active_games[cid]["active"] = False
            active_games[cid]["paused"] = False
        selected_cards[cid] = {}
    bot.send_message(
        cid,
        f"🎉 *BINGO! አሸናፊ ተገኝቷል!*\n"
        f"👤 አሸናፊ፦ *{message.from_user.first_name}*\n"
        f"🎴 ካርቴላ፦ *#{card_num}* ({pattern})\n"
        f"🏆 ሽልማት፦ *+{payout:.2f} ETB* | 💰 አዲስ ባላንስ፦ *{new_bal:.2f} ETB*",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )

print("Melataw Bingo Bot started...")
bot.infinity_polling(none_stop=True)



