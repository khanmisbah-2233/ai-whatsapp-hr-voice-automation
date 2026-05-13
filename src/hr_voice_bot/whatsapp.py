from __future__ import annotations

import base64
import hashlib
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


LOGGER = logging.getLogger(__name__)


@dataclass
class WhatsAppMessage:
    message_id: str
    text: str = ""
    audio_path: Path | None = None
    sender: str = ""
    is_system: bool = False


class WhatsAppWebClient:
    def __init__(self, download_dir: Path, profile_dir: Path) -> None:
        self.download_dir = Path(download_dir)
        self.profile_dir = Path(profile_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.driver: webdriver.Chrome | None = None
        self.seen_message_ids: set[str] = set()
        self.startup_welcome_sent = False
        self._last_sent_text = ""
        self._last_sent_at = 0.0
        self.recent_message_fingerprints: dict[str, float] = {}

    def start(self) -> None:
        options = webdriver.ChromeOptions()
        options.add_argument(f"--user-data-dir={self.profile_dir.resolve()}")
        options.add_argument("--profile-directory=Default")
        options.add_argument("--remote-debugging-port=0")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--start-maximized")
        options.add_argument("--disable-features=DownloadBubble,DownloadBubbleV2")
        options.add_argument("--safebrowsing-disable-download-protection")
        options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        options.add_experimental_option(
            "prefs",
            {
                "download.default_directory": str(self.download_dir.resolve()),
                "download.prompt_for_download": False,
                "download.directory_upgrade": True,
                "safebrowsing.enabled": True,
                "safebrowsing.disable_download_protection": True,
                "profile.default_content_setting_values.automatic_downloads": 1,
                "profile.default_content_settings.popups": 0,
                "download_restrictions": 0,
            },
        )
        self.driver = webdriver.Chrome(options=options)
        try:
            self.driver.execute_cdp_cmd(
                "Browser.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(self.download_dir.resolve()), "eventsEnabled": False},
            )
        except WebDriverException:
            pass
        try:
            self.driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(self.download_dir.resolve())},
            )
        except WebDriverException:
            pass
        try:
            self.driver.execute_cdp_cmd("Network.enable", {})
        except WebDriverException:
            pass
        self.driver.get("https://web.whatsapp.com/")
        LOGGER.info("WhatsApp Web opened. Scan the QR code if this is the first run.")

    @property
    def browser(self) -> webdriver.Chrome:
        if self.driver is None:
            raise RuntimeError("WhatsApp client has not been started.")
        return self.driver

    def open_chat(self, chat_name: str, timeout: int = 60) -> None:
        wait = WebDriverWait(self.browser, timeout)
        self._clear_any_footer_draft()
        if self._chat_is_open(chat_name):
            self.focus_message_box()
            self.clear_message_box()
            return
        try:
            wait.until(lambda _: self._open_visible_chat_until_ready(chat_name))
            self._wait_for_chat_open(chat_name)
            self.focus_message_box()
            self.clear_message_box()
            return
        except TimeoutException:
            pass
        try:
            chat = wait.until(EC.element_to_be_clickable((By.XPATH, self._chat_row_xpath(chat_name))))
            chat.click()
            self._wait_for_chat_open(chat_name)
            self.focus_message_box()
            self.clear_message_box()
            return
        except TimeoutException:
            raise RuntimeError(
                f"Could not open chat '{chat_name}' from the visible chat list. "
                "Please keep the chat visible in the left sidebar, then run the bot again."
            )

    def ensure_chat_open(self, chat_name: str) -> None:
        if self._chat_is_open(chat_name):
            return
        self.open_chat(chat_name, timeout=20)

    def send_text(self, text: str, dedupe_seconds: int = 0) -> None:
        now = time.time()
        if dedupe_seconds and text == self._last_sent_text and now - self._last_sent_at < dedupe_seconds:
            LOGGER.info("Skipped duplicate outgoing WhatsApp message: %s", text)
            return
        last_error: Exception | None = None
        for _ in range(3):
            now = time.time()
            if dedupe_seconds and text == self._last_sent_text and now - self._last_sent_at < dedupe_seconds:
                LOGGER.info("Skipped duplicate outgoing WhatsApp message retry: %s", text)
                return
            try:
                box = self._message_box(timeout=1)
                self.clear_message_box()
                box = self._message_box(timeout=1)
                box.click()
                box.send_keys(text)
                if dedupe_seconds:
                    self._last_sent_text = text
                    self._last_sent_at = time.time()
                box.send_keys(Keys.ENTER)
                return
            except WebDriverException as exc:
                last_error = exc
                time.sleep(0.2)
        raise RuntimeError(f"Could not send WhatsApp message: {last_error}")

    def send_startup_welcome_once(self, text: str) -> None:
        if self.startup_welcome_sent:
            LOGGER.info("Startup welcome already sent, skipping.")
            return
        self.startup_welcome_sent = True
        self._last_sent_text = text
        self._last_sent_at = time.time()
        box = self._message_box(timeout=2)
        self.clear_message_box()
        box = self._message_box(timeout=2)
        box.click()
        box.send_keys(text)
        box.send_keys(Keys.ENTER)

    def mark_existing_messages_seen(self, limit: int = 80) -> None:
        count = 0
        for container in self._incoming_message_containers()[-limit:]:
            try:
                self.seen_message_ids.add(self._message_id(container))
                count += 1
            except StaleElementReferenceException:
                continue
        LOGGER.info("Marked %s existing WhatsApp messages as already seen.", count)

    def poll_messages(self) -> list[WhatsAppMessage]:
        messages: list[WhatsAppMessage] = []
        containers = self._incoming_message_containers()[-5:]
        for container in containers:
            try:
                message = self._message_from_container(container)
            except StaleElementReferenceException:
                continue
            except WebDriverException as exc:
                LOGGER.warning("WhatsApp message read failed: %s", exc)
                continue
            if message:
                messages.append(message)
        return messages

    def _message_from_container(self, container) -> WhatsAppMessage | None:
        if self._is_outgoing_container(container):
            return None
        provisional_id = self._message_id(container)
        if provisional_id in self.seen_message_ids:
            return None
        text = self._extract_text(container)
        if self._is_recent_self_text(text):
            self.seen_message_ids.add(provisional_id)
            LOGGER.info("Skipped recent outgoing/self message detected by text: %s", text[:120])
            return None
        is_system = self._is_system_container(container)
        is_voice = (not is_system) and self._looks_like_voice(container)
        audio_path = None if is_system else self._extract_audio(container)
        if is_voice and audio_path is None:
            self.seen_message_ids.add(provisional_id)
            LOGGER.warning("Voice note was detected, but no audio file was available. Skipping metadata text so wrong data is not saved.")
            return None
        if not text and audio_path is None:
            self.seen_message_ids.add(provisional_id)
            return None
        final_id = self._message_id(container, extra=str(audio_path or text))
        if final_id in self.seen_message_ids:
            return None
        fingerprint = self._message_fingerprint(container, text, bool(audio_path or is_voice))
        if fingerprint and self._recently_seen_fingerprint(fingerprint):
            self.seen_message_ids.add(provisional_id)
            self.seen_message_ids.add(final_id)
            LOGGER.info("Skipped duplicate WhatsApp message fingerprint: %s", fingerprint[:80])
            return None
        self.seen_message_ids.add(provisional_id)
        self.seen_message_ids.add(final_id)
        if fingerprint:
            self.recent_message_fingerprints[fingerprint] = time.time()
        if audio_path:
            LOGGER.info("New voice note ready for processing: %s", audio_path)
        elif text:
            LOGGER.info("New WhatsApp text/system message detected: %s", text[:120])
        return WhatsAppMessage(final_id, text=text, audio_path=audio_path, sender=self._extract_sender(container), is_system=is_system)

    def _recently_seen_fingerprint(self, fingerprint: str, window_seconds: int = 300) -> bool:
        now = time.time()
        expired = [key for key, seen_at in self.recent_message_fingerprints.items() if now - seen_at > window_seconds]
        for key in expired:
            self.recent_message_fingerprints.pop(key, None)
        seen_at = self.recent_message_fingerprints.get(fingerprint)
        return bool(seen_at and now - seen_at <= window_seconds)

    def _message_fingerprint(self, container, text: str, is_voice: bool) -> str:
        try:
            raw = container.get_attribute("data-id") or container.get_attribute("data-pre-plain-text") or ""
            sender = self._extract_sender(container)
            visible_text = " ".join((text or container.text or "").split())
        except WebDriverException:
            raw = ""
            sender = ""
            visible_text = " ".join((text or "").split())
        if raw:
            source = raw
        elif is_voice:
            times = __import__("re").findall(r"\b\d{1,2}:\d{2}\b", visible_text)
            sent_time = times[-1] if times else ""
            duration = times[0] if times else ""
            source = f"voice|{sender}|{sent_time}|{duration}"
        else:
            source = f"text|{sender}|{visible_text}"
        return hashlib.sha1(source.encode("utf-8", "ignore")).hexdigest() if source.strip("|") else ""

    def _incoming_message_containers(self):
        xpath = (
            "//div[contains(@class,'message-in') or contains(@class,'message-system') or "
            "@data-testid='msg-system' or "
            "(@data-pre-plain-text and not(contains(@class,'message-out')) and not(contains(@data-pre-plain-text, '] You:')))]"
        )
        return self.browser.find_elements(By.XPATH, xpath)

    def _extract_text(self, container) -> str:
        try:
            parts = container.find_elements(By.XPATH, ".//span[contains(@class,'selectable-text')]")
            text = " ".join(part.text.strip() for part in parts if part.text.strip())
            if text:
                return text
            return " ".join((container.text or "").split())
        except StaleElementReferenceException:
            raise
        except WebDriverException:
            return ""

    def _is_system_container(self, container) -> bool:
        try:
            class_name = container.get_attribute("class") or ""
            test_id = container.get_attribute("data-testid") or ""
            return "message-system" in class_name or test_id == "msg-system"
        except WebDriverException:
            return False

    def _is_outgoing_container(self, container) -> bool:
        try:
            class_name = container.get_attribute("class") or ""
            raw = container.get_attribute("data-pre-plain-text") or ""
            text = container.text or ""
            return (
                "message-out" in class_name
                or "] You:" in raw
                or text.strip().startswith("You:")
                or bool(container.find_elements(By.XPATH, ".//span[@data-icon='msg-check' or @data-icon='msg-dblcheck' or @data-icon='msg-time']"))
            )
        except WebDriverException:
            return False

    def _is_recent_self_text(self, text: str) -> bool:
        clean_text = " ".join((text or "").split())
        clean_last = " ".join((self._last_sent_text or "").split())
        bot_replies = {
            "Data successfully Google Sheet mein save ho gaya.",
            "Data successfully Google Sheet mein update ho gaya.",
            "Ye record pehle se Google Sheet mein mojood hai.",
        }
        return bool(
            clean_text
            and (
                (clean_last and clean_text == clean_last and time.time() - self._last_sent_at < 120)
                or clean_text in bot_replies
                or clean_text.startswith("Google Sheet mein column add ho gaya")
            )
        )

    def _extract_sender(self, container) -> str:
        raw = container.get_attribute("data-pre-plain-text") or ""
        match = raw.rsplit("]", 1)
        if len(match) == 2:
            return match[1].strip(": ")
        return ""

    def _extract_audio(self, container) -> Path | None:
        if not self._looks_like_voice(container):
            return None
        LOGGER.info("Voice note detected in WhatsApp chat.")
        self._drain_performance_logs()
        self._activate_voice_message(container)
        audio = self._wait_for_audio_element()
        if audio is not None:
            src = self._audio_source(audio)
            if src:
                return self._save_audio_source(src)
        network_audio = self._save_recent_audio_from_network()
        if network_audio:
            LOGGER.info("Captured WhatsApp voice note from Chrome network to %s", network_audio)
            return network_audio
        LOGGER.warning("Voice message played, but WhatsApp did not expose an audio element.")
        return self._download_media_from_message_menu(container)

    def _drain_performance_logs(self) -> None:
        try:
            self.browser.get_log("performance")
        except WebDriverException:
            pass

    def _save_recent_audio_from_network(self) -> Path | None:
        import json

        candidates: list[tuple[str, str, str]] = []
        try:
            logs = self.browser.get_log("performance")
        except WebDriverException:
            return None
        for entry in logs:
            try:
                message = json.loads(entry.get("message", "{}")).get("message", {})
            except json.JSONDecodeError:
                continue
            if message.get("method") != "Network.responseReceived":
                continue
            params = message.get("params", {})
            response = params.get("response", {})
            request_id = params.get("requestId", "")
            mime = str(response.get("mimeType", "")).casefold()
            url = str(response.get("url", "")).casefold()
            if not request_id:
                continue
            looks_audio = (
                mime.startswith("audio/")
                or "ogg" in mime
                or "opus" in mime
                or "ptt" in url
                or "mmg.whatsapp.net" in url
                or "whatsapp" in url and "media" in url
            )
            if looks_audio:
                candidates.append((request_id, mime, url))
        for request_id, mime, url in reversed(candidates):
            try:
                body = self.browser.execute_cdp_cmd("Network.getResponseBody", {"requestId": request_id})
            except WebDriverException:
                continue
            raw = body.get("body", "")
            if not raw:
                continue
            try:
                if body.get("base64Encoded"):
                    data = base64.b64decode(raw)
                else:
                    data = raw.encode("utf-8")
            except Exception:
                continue
            if len(data) < 1000:
                continue
            suffix = ".ogg" if "ogg" in mime or "opus" in mime or "audio" in mime else ".bin"
            path = self.download_dir / f"whatsapp_network_voice_{datetime.now().strftime('%Y%m%d_%H%M%S')}{suffix}"
            path.write_bytes(data)
            LOGGER.info("Saved network media candidate mime=%s url=%s size=%s", mime, url[:120], len(data))
            return path
        return None

    def _looks_like_voice(self, container) -> bool:
        text = (container.text or "").casefold()
        if re_match := __import__("re").search(r"\b\d{1,2}:\d{2}\b", text):
            return True if re_match else False
        try:
            labelled = container.find_elements(By.XPATH, ".//*[@aria-label]")
            return any("voice" in (item.get_attribute("aria-label") or "").casefold() or "audio" in (item.get_attribute("aria-label") or "").casefold() or "play" in (item.get_attribute("aria-label") or "").casefold() for item in labelled)
        except WebDriverException:
            return False

    def _activate_voice_message(self, container) -> None:
        try:
            play = container.find_element(By.XPATH, ".//*[contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'play')]")
            play.click()
        except WebDriverException:
            try:
                container.find_element(By.XPATH, ".//span[@data-icon='audio-play' or @data-icon='ptt-play']").click()
            except WebDriverException:
                pass
        time.sleep(2.2)

    def _wait_for_audio_element(self):
        end = time.time() + 4
        while time.time() < end:
            try:
                audios = self.browser.find_elements(By.TAG_NAME, "audio")
                if audios:
                    return audios[-1]
            except WebDriverException:
                return None
            time.sleep(0.25)
        return None

    def _audio_source(self, audio) -> str:
        try:
            return audio.get_attribute("src") or self.browser.execute_script("return arguments[0].currentSrc || '';", audio) or ""
        except WebDriverException:
            return ""

    def _save_audio_source(self, src: str) -> Path | None:
        if src.startswith("data:"):
            payload = src.split(",", 1)[1]
            path = self.download_dir / f"whatsapp_voice_{datetime.now().strftime('%Y%m%d_%H%M%S')}.ogg"
            path.write_bytes(base64.b64decode(payload))
            return path
        if src.startswith("blob:"):
            script = """
                const url = arguments[0];
                const callback = arguments[arguments.length - 1];
                fetch(url).then(r => r.arrayBuffer()).then(buf => {
                  let binary = '';
                  const bytes = new Uint8Array(buf);
                  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
                  callback(btoa(binary));
                }).catch(() => callback(''));
            """
            payload = self.browser.execute_async_script(script, src)
            if payload:
                path = self.download_dir / f"whatsapp_voice_{datetime.now().strftime('%Y%m%d_%H%M%S')}.ogg"
                path.write_bytes(base64.b64decode(payload))
                return path
        return None

    def _download_media_from_message_menu(self, container) -> Path | None:
        before = self._downloaded_files()
        try:
            if not self._open_message_menu(container):
                LOGGER.info("Could not open WhatsApp message menu for voice note.")
                return None
            LOGGER.info("WhatsApp message menu opened for voice note.")
            menu = WebDriverWait(self.browser, 8).until(
                EC.element_to_be_clickable(
                    (
                        By.XPATH,
                        "//*[normalize-space()='Download' or "
                        "contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'download')]",
                    )
                )
            )
            self.browser.execute_script("arguments[0].click();", menu)
            LOGGER.info("Clicked WhatsApp Download menu item for voice note.")
            path = self._wait_for_new_download(before)
            self.close_open_menus()
            if path:
                LOGGER.info("Downloaded WhatsApp voice note to %s", path)
            else:
                LOGGER.warning("WhatsApp Download clicked, but no new audio file appeared in %s", self.download_dir)
            return path
        except WebDriverException as exc:
            LOGGER.warning("Could not download voice note from WhatsApp message menu: %s", exc)
            self.close_open_menus()
            return None

    def _open_message_menu(self, container) -> bool:
        bubble = self._message_bubble_for_context(container)
        try:
            ActionChains(self.browser).move_to_element(bubble).pause(0.6).perform()
        except WebDriverException:
            pass

        xpaths = [
            ".//span[@data-icon='down-context']/ancestor::*[@role='button'][1]",
            ".//span[@data-icon='chevron-down']/ancestor::*[@role='button'][1]",
            ".//*[@aria-label and (contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'menu') or contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'more'))]",
            ".//*[@role='button' and .//span[@data-icon='down-context']]",
            ".//*[@role='button' and .//span[@data-icon='chevron-down']]",
        ]
        for xpath in xpaths:
            for button in bubble.find_elements(By.XPATH, xpath):
                if self._safe_click(button):
                    return True

        script = """
            const root = arguments[0];
            const icons = [
              ...root.querySelectorAll('[data-icon="down-context"], [data-icon="chevron-down"]'),
              ...root.querySelectorAll('[aria-label*="Menu"], [aria-label*="menu"], [aria-label*="More"], [aria-label*="more"]')
            ];
            for (const icon of icons) {
              const btn = icon.closest('[role="button"]') || icon.closest('button') || icon.parentElement || icon;
              if (!btn) continue;
              btn.scrollIntoView({block: 'center'});
              const rect = btn.getBoundingClientRect();
              const x = rect.left + rect.width / 2;
              const y = rect.top + rect.height / 2;
              btn.dispatchEvent(new MouseEvent('mouseover', {bubbles: true, clientX: x, clientY: y}));
              btn.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, clientX: x, clientY: y}));
              btn.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, clientX: x, clientY: y}));
              btn.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: x, clientY: y}));
              if (typeof btn.click === 'function') btn.click();
              return true;
            }
            return false;
        """
        try:
            if self.browser.execute_script(script, bubble):
                return True
        except WebDriverException:
            pass

        try:
            ActionChains(self.browser).context_click(bubble).perform()
            return True
        except WebDriverException:
            return False

    def _safe_click(self, element) -> bool:
        try:
            self.browser.execute_script("arguments[0].scrollIntoView({block:'center', inline:'nearest'});", element)
            time.sleep(0.15)
            self.browser.execute_script("arguments[0].click();", element)
            return True
        except WebDriverException:
            try:
                ActionChains(self.browser).move_to_element(element).pause(0.1).click(element).perform()
                return True
            except WebDriverException:
                return False

    def close_open_menus(self) -> None:
        try:
            ActionChains(self.browser).send_keys(Keys.ESCAPE).perform()
            time.sleep(0.2)
        except WebDriverException:
            pass
        try:
            self.focus_message_box()
        except Exception:
            pass

    def clear_message_box(self) -> None:
        box = self._message_box(timeout=1)
        box.click()
        try:
            box.send_keys(Keys.CONTROL, "a")
            box.send_keys(Keys.BACKSPACE)
        except WebDriverException:
            pass
        try:
            self.browser.execute_script(
                """
                const box = arguments[0];
                box.focus();
                box.textContent = '';
                box.innerHTML = '';
                box.dispatchEvent(new InputEvent('beforeinput', {bubbles: true, inputType: 'deleteContentBackward'}));
                box.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'deleteContentBackward'}));
                document.execCommand && document.execCommand('delete');
                """,
                box,
            )
        except WebDriverException:
            pass

    def focus_message_box(self) -> None:
        try:
            self._message_box(timeout=2).click()
        except Exception:
            pass

    def _message_box(self, timeout: int = 5):
        try:
            box = self.browser.execute_script(
                """
                const candidates = [
                  ...document.querySelectorAll('footer [contenteditable="true"]'),
                  ...document.querySelectorAll('[aria-label="Type a message"][contenteditable="true"]'),
                  ...document.querySelectorAll('[contenteditable="true"][role="textbox"]')
                ];
                return candidates.find(el => {
                  const rect = el.getBoundingClientRect();
                  return rect.width > 80 && rect.height > 10 && rect.bottom > window.innerHeight * 0.55;
                }) || null;
                """
            )
            if box:
                return box
        except WebDriverException:
            pass
        selectors = [
            "//*[@aria-label='Type a message' and @contenteditable='true']",
            "//footer//div[@contenteditable='true' and @role='textbox']",
            "//footer//*[@contenteditable='true']",
            "//*[@contenteditable='true' and @role='textbox' and (contains(@aria-label,'message') or contains(@aria-placeholder,'message'))]",
        ]
        last_error: Exception | None = None
        for xpath in selectors:
            try:
                return WebDriverWait(self.browser, timeout).until(EC.element_to_be_clickable((By.XPATH, xpath)))
            except TimeoutException as exc:
                last_error = exc
                continue
        raise RuntimeError(f"Could not find WhatsApp message input box: {last_error}")

    def _chat_is_open(self, chat_name: str) -> bool:
        try:
            header_text = self.browser.execute_script(
                "return Array.from(document.querySelectorAll('header')).map(h => h.innerText || '').join('\\n');"
            )
            self.browser.find_element(By.XPATH, "//*[@aria-label='Type a message' and @contenteditable='true'] | //footer//*[@contenteditable='true']")
            return chat_name.casefold() in str(header_text).casefold()
        except (NoSuchElementException, WebDriverException):
            return False

    def _click_visible_chat(self, chat_name: str) -> bool:
        if self._click_visible_chat_with_selenium(chat_name):
            LOGGER.info("Clicked visible chat with Selenium: %s", chat_name)
            return True
        script = """
            const target = arguments[0].toLowerCase();
            const exactNode = Array.from(document.querySelectorAll('span[title], span, div'))
              .find(node => {
                const title = (node.getAttribute('title') || '').trim().toLowerCase();
                const text = (node.textContent || '').trim().toLowerCase();
                return title === target || text === target;
              });
            if (!exactNode) return 'not-found';
            const row =
              exactNode.closest('[role="listitem"]') ||
              exactNode.closest('[data-testid="cell-frame-container"]') ||
              exactNode.closest('[tabindex]') ||
              exactNode.parentElement ||
              exactNode;
            row.scrollIntoView({block: 'center', inline: 'nearest'});
            const rect = row.getBoundingClientRect();
            const x = rect.left + Math.min(Math.max(rect.width * 0.35, 40), rect.width - 10);
            const y = rect.top + rect.height / 2;
            const hit = document.elementFromPoint(x, y) || row;
            for (const el of [hit, exactNode, row]) {
              if (!el) continue;
              try {
                el.dispatchEvent(new MouseEvent('mouseover', {bubbles: true, clientX: x, clientY: y}));
                el.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, clientX: x, clientY: y}));
                el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, clientX: x, clientY: y}));
                el.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: x, clientY: y}));
                if (typeof el.click === 'function') el.click();
              } catch (e) {
                // try next element
              }
            }
            return 'clicked';
        """
        try:
            result = self.browser.execute_script(script, chat_name)
            if result == "clicked":
                LOGGER.info("Clicked visible chat with JavaScript: %s", chat_name)
                return True
            LOGGER.info("Visible chat JavaScript click result for %s: %s", chat_name, result)
            return False
        except WebDriverException:
            return False

    def _open_visible_chat_until_ready(self, chat_name: str) -> bool:
        if self._chat_is_open(chat_name):
            return True
        clicked = self._click_visible_chat(chat_name)
        if clicked:
            time.sleep(1)
        return self._chat_is_open(chat_name)

    def _click_visible_chat_with_selenium(self, chat_name: str) -> bool:
        xpaths = [
            f"//span[@title={self._xpath_literal(chat_name)}]/ancestor::*[@role='listitem'][1]",
            f"//span[@title={self._xpath_literal(chat_name)}]",
            f"//*[normalize-space()={self._xpath_literal(chat_name)}]/ancestor::*[@role='listitem'][1]",
            f"//*[normalize-space()={self._xpath_literal(chat_name)}]",
        ]
        for xpath in xpaths:
            try:
                element = WebDriverWait(self.browser, 3).until(EC.presence_of_element_located((By.XPATH, xpath)))
                self.browser.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", element)
                time.sleep(0.2)
                ActionChains(self.browser).move_to_element(element).pause(0.1).click(element).perform()
                return True
            except WebDriverException:
                continue
        return False

    def _wait_for_chat_open(self, chat_name: str) -> None:
        WebDriverWait(self.browser, 20).until(lambda _: self._chat_is_open(chat_name))

    def _clear_message_box_if_needed(self, unwanted_text: str) -> None:
        try:
            box = self._message_box()
            current = " ".join((box.text or "").split())
            if current.casefold() == unwanted_text.casefold():
                self.clear_message_box()
        except Exception:
            pass

    def _clear_any_footer_draft(self) -> None:
        try:
            boxes = self.browser.find_elements(By.XPATH, "//footer//*[@contenteditable='true']")
            for box in boxes:
                try:
                    box.click()
                    self.clear_message_box()
                    return
                except Exception:
                    continue
        except WebDriverException:
            pass

    def _chat_row_xpath(self, chat_name: str) -> str:
        literal = self._xpath_literal(chat_name)
        return (
            "//div[@role='listitem' and (.//span[@title="
            + literal
            + "] or .//*[normalize-space()="
            + literal
            + "])]"
            + " | "
            + "//span[@title="
            + literal
            + "]/ancestor::div[@role='listitem'][1]"
        )

    def _click_send_button(self) -> bool:
        selectors = [
            "//footer//span[@data-icon='send']/ancestor::*[@role='button'][1]",
            "//footer//*[@aria-label='Send']",
            "//footer//button[@aria-label='Send']",
        ]
        for xpath in selectors:
            try:
                button = WebDriverWait(self.browser, 2).until(EC.element_to_be_clickable((By.XPATH, xpath)))
                button.click()
                return True
            except WebDriverException:
                continue
        return False

    def _message_bubble_for_context(self, container):
        try:
            return container.find_element(By.XPATH, ".//div[@data-testid='msg-container'] | .//*[contains(@class,'_amk4')] | .")
        except WebDriverException:
            return container

    def _downloaded_files(self) -> set[Path]:
        folders = {self.download_dir, Path.home() / "Downloads"}
        files: set[Path] = set()
        for folder in folders:
            if not folder.exists():
                continue
            for path in folder.glob("*"):
                if path.is_file() and not path.name.endswith((".crdownload", ".tmp")):
                    files.add(path)
        return files

    def _wait_for_new_download(self, before: set[Path], timeout: int = 45) -> Path | None:
        end = time.time() + timeout
        while time.time() < end:
            files = self._downloaded_files() - before
            if files:
                newest = max(files, key=lambda path: path.stat().st_mtime)
                if newest.parent != self.download_dir:
                    target = self.download_dir / newest.name
                    try:
                        target.write_bytes(newest.read_bytes())
                        return target
                    except OSError:
                        return newest
                return newest
            time.sleep(0.5)
        return None

    def _message_id(self, container, extra: str = "") -> str:
        raw = (
            container.get_attribute("data-id")
            or container.get_attribute("data-pre-plain-text")
            or self._stable_message_signature(container)
            or container.id
        )
        return hashlib.sha1(f"{raw}|{extra}".encode("utf-8", "ignore")).hexdigest()

    def _stable_message_signature(self, container) -> str:
        script = """
            const el = arguments[0];
            const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
            const raw = el.getAttribute('data-pre-plain-text') || '';
            const labels = Array.from(el.querySelectorAll('[aria-label]'))
              .map(x => (x.getAttribute('aria-label') || '').toLowerCase())
              .filter(x => /voice|audio|play/.test(x))
              .map(x => x.replace(/pause|playing/g, 'play')).join('|');
            const times = text.match(/\\b\\d{1,2}:\\d{2}\\b/g) || [];
            return `${raw}|${times.join('|')}|${labels}|${text}`;
        """
        try:
            return str(self.browser.execute_script(script, container) or "")
        except WebDriverException:
            return ""

    def _wait_for_chat_header(self, chat_name: str) -> None:
        WebDriverWait(self.browser, 20).until(EC.presence_of_element_located((By.XPATH, f"//header//span[@title={self._xpath_literal(chat_name)}]")))

    def _xpath_literal(self, value: str) -> str:
        if "'" not in value:
            return f"'{value}'"
        if '"' not in value:
            return f'"{value}"'
        parts = value.split("'")
        return "concat(" + ', "\'", '.join(f"'{part}'" for part in parts) + ")"


def run_polling_loop(
    client: WhatsAppWebClient,
    chat_name: str,
    poll_seconds: int,
    handler: Callable[[WhatsAppMessage], str | None],
    welcome_message: str | None = None,
) -> None:
    client.start()
    client.open_chat(chat_name)
    LOGGER.info("Bot is running in chat: %s", chat_name)
    try:
        client.clear_message_box()
    except Exception:
        pass
    client.mark_existing_messages_seen()
    if welcome_message:
        try:
            client.ensure_chat_open(chat_name)
            client.send_startup_welcome_once(welcome_message)
            LOGGER.info("Sent startup welcome message: %s", welcome_message)
            client.mark_existing_messages_seen()
        except Exception as exc:
            LOGGER.error("Startup welcome message could not be sent: %s", exc)
            LOGGER.error("Startup welcome message could not be sent.")

    while True:
        try:
            client.ensure_chat_open(chat_name)
            for message in client.poll_messages():
                response = handler(message)
                if response:
                    client.send_text(response)
        except WebDriverException as exc:
            LOGGER.warning("WhatsApp polling issue: %s", exc)
            try:
                client.ensure_chat_open(chat_name)
            except WebDriverException:
                pass
        except Exception as exc:
            LOGGER.exception("WhatsApp polling failed, keeping bot alive: %s", exc)
            try:
                client.ensure_chat_open(chat_name)
            except Exception:
                pass
        time.sleep(max(1, poll_seconds))
