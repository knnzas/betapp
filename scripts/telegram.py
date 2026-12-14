"""Telegram-бот без своего сервера: отвечает на команды раз в запуск и шлёт уведомления."""
import html
from urllib.parse import urlencode

from common import HttpError, http_json, http_post_json, log

API = "https://api.telegram.org/bot{token}/{method}"


class Bot:
    def __init__(self, token, chat_id, app_url):
        self.token = token
        self.chat_id = str(chat_id) if chat_id else None
        self.app_url = app_url
        self.sent = 0
        self.diag = {"token": bool(token)}

    def call(self, method, payload):
        return http_post_json(API.format(token=self.token, method=method), payload)

    def send(self, text, chat_id=None, button=True, silent=False):
        chat = chat_id or self.chat_id
        if not (self.token and chat):
            return False
        payload = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True, "disable_notification": silent}
        if button and self.app_url:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": "📊 Открыть приложение", "web_app": {"url": self.app_url}}]]}
        try:
            self.call("sendMessage", payload)
            self.sent += 1
            return True
        except HttpError as e:
            log("telegram send error", e.status)
            return False

    def setup_menu(self, state):
        if not (self.token and self.chat_id and self.app_url):
            return
        if state.get("menu_url") == self.app_url and state.get("menu_v") == 3:
            return
        try:
            self.call("setChatMenuButton", {"chat_id": self.chat_id, "menu_button": {
                "type": "web_app", "text": "Ставки", "web_app": {"url": self.app_url}}})
            self.call("setMyCommands", {"commands": [
                {"command": "today", "description": "Подборка на сегодня (ответ в течение 15 мин)"},
                {"command": "value", "description": "Есть ли сейчас выгодные ставки"},
                {"command": "quiet", "description": "Не писать по ходу матчей купона"},
                {"command": "loud", "description": "Снова писать по ходу матчей купона"},
                {"command": "start", "description": "Открыть приложение"}]})
            state["menu_url"], state["menu_v"] = self.app_url, 3
        except HttpError as e:
            log("telegram menu error", e.status)

    def asked(self, state):
        """Есть ли непрочитанная команда владельца. Сообщения не помечает прочитанными: это сделает полный запуск."""
        if not (self.token and self.chat_id):
            return False
        qs = urlencode({"offset": state.get("offset", 0), "timeout": 0, "allowed_updates": '["message"]'})
        try:
            data, _ = http_json(API.format(token=self.token, method="getUpdates") + "?" + qs)
        except Exception as e:
            log("telegram getUpdates error", type(e).__name__)
            return False
        msgs = [u.get("message") or {} for u in data.get("result", [])]
        return any(str((m.get("chat") or {}).get("id", "")) == self.chat_id and (m.get("text") or "").strip().startswith("/") for m in msgs)

    def process_updates(self, state):
        """Читает новые сообщения боту. Возвращает набор команд владельца."""
        if not self.token:
            return set()
        updates = []
        self.diag = {"token": True, "updates_seen": 0, "error": None}
        for _ in range(5):  # до 500 сообщений за запуск
            qs = urlencode({"offset": state.get("offset", 0), "timeout": 0, "allowed_updates": '["message"]'})
            try:
                data, _ = http_json(API.format(token=self.token, method="getUpdates") + "?" + qs)
            except HttpError as e:
                self.diag["error"] = f"HTTP {e.status}"
                if e.status == 409 and not state.get("webhook_cleared"):  # у бота висит webhook — снимаем
                    try:
                        self.call("deleteWebhook", {"drop_pending_updates": False})
                        state["webhook_cleared"] = True
                        self.diag["error"] = "webhook снят"
                        continue
                    except HttpError:
                        pass
                log("telegram getUpdates error", e.status)
                break
            except Exception as e:
                self.diag["error"] = type(e).__name__
                log("telegram getUpdates error", type(e).__name__)
                break
            batch = data.get("result", [])
            if not batch:
                break
            updates += batch
            self.diag["updates_seen"] += len(batch)
            state["offset"] = batch[-1]["update_id"] + 1
        cmds = set()
        strangers = 0
        for upd in updates:
            msg = upd.get("message") or {}
            chat = str((msg.get("chat") or {}).get("id", ""))
            text = (msg.get("text") or "").strip().split("@")[0]
            if not chat or not text.startswith("/"):
                continue
            if not self.chat_id:
                if strangers >= 3:
                    continue
                strangers += 1
                self.send("Привет! Чтобы я присылал уведомления только тебе, добавь в GitHub → Settings → "
                          f"Secrets → Actions секрет <b>TELEGRAM_CHAT_ID</b> со значением <code>{chat}</code>.",
                          chat_id=chat, button=False)
                continue
            if chat != self.chat_id:  # посторонних молча игнорируем
                continue
            if text.startswith("/start"):
                self.send("Готово! Я присылаю: утреннюю подборку в 10:00, выгодные цены, купон вечера и новости по ходу его матчей. "
                          "Не нужны новости по ходу матчей? Отправь /quiet. Приложение открывается кнопкой ниже или «Ставки» в меню. "
                          "Я отвечаю не сразу, а при обновлении данных — раз в 15 минут.")
            elif text.startswith("/today"):
                cmds.add("today")
            elif text.startswith("/value"):
                cmds.add("value")
            elif text.startswith("/quiet") or text.startswith("/loud"):
                state["quiet"] = text.startswith("/quiet")
                self.send("Хорошо, по ходу матчей купона не пишу. Вернуть: /loud" if state["quiet"] else
                          "Буду писать, когда в матчах купона что-то меняется. Отключить: /quiet", button=False)
        return cmds


def esc(s):
    return html.escape(str(s), quote=False)
