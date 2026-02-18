import requests
import time
import logging
import random
import re
import os
import subprocess
import signal
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
import threading
from datetime import datetime

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

# Конфигурация
TELEGRAM_TOKEN = "7650260648:AAEfRx8wpjlDowY-yFRxnYKO85u19ZK2t8E"
TELEGRAM_CHAT_ID = 1330605190
TARGET_URL = "https://upgrader.com"
CHECK_INTERVAL = 30


class RainMonitor:
    def __init__(self):
        self.driver = None
        self.notification_sent = False
        self.running = True
        self.last_timer = None
        self.last_amount = None
        self.check_count = 0
        self.rain_start_time = None
        logger.info("✅ Монитор инициализирован")

    def kill_chrome_processes(self):
        """Принудительно убивает все процессы Chrome, созданные ботом"""
        try:
            if os.name == 'nt':  # Windows
                # Убиваем конкретные процессы, которые мог создать бот
                result = subprocess.run(['tasklist'], capture_output=True, text=True)
                if 'chrome.exe' in result.stdout:
                    subprocess.run(['taskkill', '/F', '/IM', 'chrome.exe'],
                                   capture_output=True, text=True)
                    logger.info("🧹 Процессы Chrome завершены")
                if 'chromedriver.exe' in result.stdout:
                    subprocess.run(['taskkill', '/F', '/IM', 'chromedriver.exe'],
                                   capture_output=True, text=True)
                    logger.info("🧹 Процессы ChromeDriver завершены")
            else:  # Linux/Mac
                subprocess.run(['pkill', '-f', 'chrome'],
                               capture_output=True, text=True)
                subprocess.run(['pkill', '-f', 'chromedriver'],
                               capture_output=True, text=True)
        except Exception as e:
            logger.debug(f"Ошибка при убийстве процессов: {e}")

    def setup_driver(self):
        """Настройка драйвера"""
        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_argument('--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')

        # ВАЖНО: Автоматическое удаление профиля после закрытия
        options.add_argument("--incognito")  # Режим инкогнито - не сохраняет данные
        options.add_argument("--disable-application-cache")  # Не кэширует

        try:
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=options)
            logger.info("✅ Драйвер запущен")
            return driver
        except Exception as e:
            logger.error(f"❌ Ошибка драйвера: {e}")
            return None

    def safe_driver_quit(self):
        """Максимально надежное закрытие драйвера и всех связанных процессов"""
        if self.driver:
            try:
                # Пробуем закрыть все вкладки
                if hasattr(self.driver, 'window_handles') and len(self.driver.window_handles) > 0:
                    for handle in self.driver.window_handles[:]:  # Копируем список
                        try:
                            self.driver.switch_to.window(handle)
                            self.driver.close()
                        except:
                            pass
            except Exception as e:
                logger.debug(f"Ошибка при закрытии вкладок: {e}")

            # Небольшая пауза, чтобы процессы успели завершиться
            time.sleep(1)

            try:
                # Пробуем нормально закрыть драйвер
                self.driver.quit()
                logger.info("✅ Драйвер штатно закрыт")
            except Exception as e:
                logger.debug(f"Ошибка при штатном закрытии: {e}")
                try:
                    # Если не получилось - пробуем принудительно
                    self.driver.service.stop()
                    logger.info("✅ Драйвер принудительно остановлен")
                except:
                    pass

            self.driver = None

            # Убиваем оставшиеся процессы Chrome
            self.kill_chrome_processes()

    def restart_driver(self):
        """Перезапуск драйвера с полной очисткой"""
        logger.info("🔄 Перезапуск драйвера...")
        self.safe_driver_quit()
        time.sleep(2)  # Даем время системе на очистку
        self.driver = self.setup_driver()

    def extract_amount(self, text):
        """Извлекает сумму из текста (например, $12.34)"""
        match = re.search(r'\$(\d+(?:\.\d{2})?)', text)
        if match:
            return f"${match.group(1)}"
        return None

    def check_rain(self):
        """Проверка статуса rain с поиском суммы"""
        try:
            if not self.driver:
                self.driver = self.setup_driver()
                if not self.driver:
                    return None

            self.driver.get(TARGET_URL)
            time.sleep(5)

            # Ищем таймер
            timer_elements = self.driver.find_elements(By.CSS_SELECTOR, "div.timer, .timer, [class*='timer']")
            timer_text = None
            for elem in timer_elements:
                text = elem.text.strip()
                if text and len(text) < 10 and ':' in text:
                    timer_text = text
                    logger.info(f"✅ Таймер найден: {timer_text}")
                    break

            # Ищем сумму
            amount = None
            amount_elements = self.driver.find_elements(By.XPATH, "//*[contains(text(), '$')]")
            for elem in amount_elements:
                text = elem.text.strip()
                extracted = self.extract_amount(text)
                if extracted:
                    amount = extracted
                    logger.info(f"💰 Сумма найдена: {amount}")
                    break

            if timer_text:
                return {
                    "active": True,
                    "timer": timer_text,
                    "amount": amount or "неизвестно"
                }

            logger.info("⏸ Таймер не найден")
            return {"active": False, "amount": None}

        except Exception as e:
            logger.error(f"❌ Ошибка проверки: {e}")
            return None

    def send_telegram(self, message, notification_type="обычное"):
        """Отправка в Telegram"""
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            data = {
                "chat_id": TELEGRAM_CHAT_ID,
                "text": message,
                "parse_mode": "HTML",
                "disable_web_page_preview": False
            }
            response = requests.post(url, data=data, timeout=10)
            if response.status_code == 200:
                logger.info(f"✅ Уведомление '{notification_type}' отправлено")
                return True
            else:
                logger.error(f"❌ Ошибка отправки: {response.status_code}")
                return False
        except Exception as e:
            logger.error(f"❌ Ошибка отправки: {e}")
            return False

    def monitor_loop(self):
        """Основной цикл мониторинга"""
        logger.info("🚀 ЗАПУСК ЦИКЛА МОНИТОРИНГА")
        logger.info(f"📱 Chat ID: {TELEGRAM_CHAT_ID}")
        logger.info(f"⏱ Интервал: {CHECK_INTERVAL} сек")

        # Отправляем тестовое сообщение при запуске
        self.send_telegram("🟢 Бот запущен с автоматической очисткой памяти!", "запуск")

        # Счетчик для периодической полной очистки
        cleanup_counter = 0

        while self.running:
            try:
                self.check_count += 1
                cleanup_counter += 1
                current_time = datetime.now().strftime("%H:%M:%S")

                logger.info(f"🔍 Проверка #{self.check_count} в {current_time}")

                status = self.check_rain()

                if status and status.get("active"):
                    timer = status['timer']
                    amount = status.get('amount', 'неизвестно')

                    logger.info(f"🔥 RAIN АКТИВЕН! Таймер: {timer}, Сумма: {amount}")

                    if not self.notification_sent:
                        if amount != 'неизвестно':
                            message = (
                                f"🌧🌧🌧 <b>RAIN НАЧАЛСЯ!</b> 🌧🌧🌧\n\n"
                                f"⏱ Таймер: {timer}\n"
                                f"💰 Сумма: <b>{amount}</b>\n"
                                f"🕐 Время: {current_time}\n"
                                f"🔗 <a href='{TARGET_URL}'>Забрать выигрыш</a>"
                            )
                        else:
                            message = (
                                f"🌧🌧🌧 <b>RAIN НАЧАЛСЯ!</b> 🌧🌧🌧\n\n"
                                f"⏱ Таймер: {timer}\n"
                                f"🕐 Время: {current_time}\n"
                                f"🔗 <a href='{TARGET_URL}'>Забрать выигрыш</a>"
                            )

                        if self.send_telegram(message, "НАЧАЛО RAIN"):
                            self.notification_sent = True
                            self.rain_start_time = current_time
                            self.last_amount = amount
                            self.send_telegram(f"🔔 {amount} 🔔", "звук")
                            logger.info("🎉 Уведомления о начале отправлены!")
                    else:
                        if amount != self.last_amount and amount != 'неизвестно':
                            self.last_amount = amount
                            self.send_telegram(
                                f"💰 <b>Сумма обновлена!</b>\n"
                                f"Новый выигрыш: {amount}\n"
                                f"⏱ Таймер: {timer}",
                                "обновление суммы"
                            )
                        logger.info(f"⏱ Rain продолжается: {timer}, сумма: {amount}")

                else:
                    if self.notification_sent:
                        logger.info("📊 RAIN ЗАВЕРШИЛСЯ")
                        finish_message = f"📊 <b>Rain завершен</b>\n\n"
                        if self.last_amount and self.last_amount != 'неизвестно':
                            finish_message += f"💰 Итоговый выигрыш: {self.last_amount}\n"
                        finish_message += f"⏱ Длился с {self.rain_start_time}\n"
                        finish_message += f"🕐 Конец: {current_time}"

                        self.send_telegram(finish_message, "ЗАВЕРШЕНИЕ")
                        self.notification_sent = False
                        self.rain_start_time = None
                        self.last_amount = None
                    else:
                        logger.info("⏸ Rain не активен")

                # Каждые 5 проверок делаем мягкую очистку
                if cleanup_counter >= 5:
                    logger.info("🧹 Плановая мягкая очистка...")
                    self.restart_driver()
                    cleanup_counter = 0

                logger.info(f"⏳ Ожидание {CHECK_INTERVAL} сек...")
                time.sleep(CHECK_INTERVAL)

            except Exception as e:
                logger.error(f"❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")
                self.restart_driver()
                time.sleep(60)

    def stop(self):
        """Полная остановка монитора с очисткой"""
        logger.info("🛑 Остановка монитора...")
        self.running = False
        self.safe_driver_quit()
        logger.info("✅ Монитор остановлен")


# Создаем и запускаем монитор
monitor = RainMonitor()
monitor_thread = threading.Thread(target=monitor.monitor_loop, daemon=True)
monitor_thread.start()


# Telegram команды (без изменений)
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton("🔍 Проверить сейчас", callback_data="check")]]
    await update.message.reply_text(
        "👋 <b>Бот мониторинга Rain</b>\n\n"
        "✅ Отслеживаю таймер и сумму выигрыша\n"
        "🔄 Проверка каждые 30 секунд\n"
        "🧹 Автоматическая очистка памяти",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def check_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🔍 Проверяю сайт...")
    status = monitor.check_rain()

    if status and status.get("active"):
        timer = status['timer']
        amount = status.get('amount', 'неизвестно')

        if amount != 'неизвестно':
            await update.message.reply_text(
                f"✅ <b>Rain активен!</b>\n"
                f"⏱ Таймер: {timer}\n"
                f"💰 Сумма: {amount}",
                parse_mode="HTML"
            )
        else:
            await update.message.reply_text(
                f"✅ <b>Rain активен!</b>\n⏱ Таймер: {timer}",
                parse_mode="HTML"
            )
    else:
        await update.message.reply_text("❌ Rain не активен")


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "check":
        await query.edit_message_text("🔍 Проверяю...")
        status = monitor.check_rain()

        if status and status.get("active"):
            timer = status['timer']
            amount = status.get('amount', 'неизвестно')

            if amount != 'неизвестно':
                await query.edit_message_text(
                    f"✅ <b>Rain активен!</b>\n"
                    f"⏱ Таймер: {timer}\n"
                    f"💰 Сумма: {amount}",
                    parse_mode="HTML"
                )
            else:
                await query.edit_message_text(
                    f"✅ <b>Rain активен!</b>\n⏱ Таймер: {timer}",
                    parse_mode="HTML"
                )
        else:
            await query.edit_message_text("❌ Rain не активен")


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("🚀 ЗАПУСК БОТА МОНИТОРИНГА RAIN (С АВТООЧИСТКОЙ)")
    print("=" * 60)
    print(f"📱 Chat ID: {TELEGRAM_CHAT_ID}")
    print(f"🤖 Bot Token: {TELEGRAM_TOKEN[:10]}...")
    print(f"🌐 Сайт: {TARGET_URL}")
    print(f"⏱ Интервал: {CHECK_INTERVAL} сек")
    print("🧹 Автоочистка: Каждые 5 проверок")
    print("=" * 60 + "\n")

    # Проверка Telegram
    print("📨 Проверка Telegram...")
    try:
        test_url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getMe"
        response = requests.get(test_url)
        if response.status_code == 200:
            bot_info = response.json()
            print(f"✅ Бот @{bot_info['result']['username']} подключен!")
        else:
            print(f"❌ Ошибка подключения: {response.status_code}")
    except Exception as e:
        print(f"❌ Ошибка: {e}")

    print("\n🤖 Запуск Telegram бота...")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("check", check_command))
    app.add_handler(CallbackQueryHandler(button_callback))

    print("✅ Бот готов к работе!")

    try:
        app.run_polling()
    except KeyboardInterrupt:
        print("\n🛑 Остановка бота...")
        monitor.stop()
        print("✅ Бот остановлен")
