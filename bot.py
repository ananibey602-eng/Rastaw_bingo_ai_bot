import os
import telebot
BOT_TOKEN = os.environ.get("BOT_TOKEN","YOUR_BOT_TOKEN_HERE")
bot = telebot.TeleBot(BOT_TOKEN)
@bot.message_handler(commands=["start"])
def start(message):
    bot.reply_to(message, "ሰላም! የቢንጎ ቦት ዝግጁ ነው።")
bot.infinity_polling()

