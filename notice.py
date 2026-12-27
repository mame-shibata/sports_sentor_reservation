from __future__ import annotations
import os
## DiscordBot用プログラム##################################################################
import asyncio
import discord
from discord.ext import commands
from datetime import date, datetime, timedelta, timezone

TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "")
CHANNEL_ID = int(os.environ.get("DISCORD_CHANNEL_ID", "0"))
DELETE_AFTER_DAYS = 14
DELETE_DELAY = 1.0

def create_bot():
    intents = discord.Intents.default()
    bot = commands.Bot(command_prefix="!", intents=intents)

    async def run_cleanup():
        channel = bot.get_channel(CHANNEL_ID)
        if channel is None:
            channel = await bot.fetch_channel(CHANNEL_ID)

        if not isinstance(channel, discord.TextChannel):
            print("指定IDはテキストチャンネルではありません")
            return

        limit_date = datetime.now(timezone.utc) - timedelta(days=DELETE_AFTER_DAYS)
        deleted_count = 0

        print("削除処理開始")

        async for message in channel.history(limit=None, oldest_first=True):
            if message.created_at < limit_date:
                try:
                    await message.delete()
                    deleted_count += 1
                    print(f"削除中... {deleted_count}件")
                    await asyncio.sleep(DELETE_DELAY)
                except discord.Forbidden:
                    print("Botに削除権限がありません")
                    break
                except discord.HTTPException as e:
                    print(f"削除失敗: {e}")
        
        print(f"{deleted_count}件削除")
        if deleted_count:
            await channel.send(f"{deleted_count} 件の2週間以上前のメッセージを削除しました")

    @bot.event
    async def on_ready():
        print(f"ログイン完了: {bot.user}")
        await run_cleanup()
        await bot.close()
    return bot

###########################################################################################

import sys
import logging
import re
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import jpholiday
import requests
from bs4 import BeautifulSoup
from discordwebhook import Discord

# =========================
# 設定
# =========================
_REAL_GETADDRINFO = socket.getaddrinfo

def getaddrinfo_ipv4_only_for_nagoya(host, port, family=0, type=0, proto=0, flags=0):
    infos = _REAL_GETADDRINFO(host, port, family, type, proto, flags)
    if host in ("www.net.city.nagoya.jp", "net.city.nagoya.jp"):
        v4_infos = [info for info in infos if info[0] == socket.AF_INET]
        if v4_infos:
            return v4_infos
    return infos

socket.getaddrinfo = getaddrinfo_ipv4_only_for_nagoya

BASE = "https://www.net.city.nagoya.jp/cgi-bin/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Referer": BASE + "sp05001",
}
DISCORD_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
SPORT_NAME = "卓球"
DISPLAY_METHOD_VALUE = "1"  # 指定日から2週間
DEBUG_DIR = Path("debug_notice_requests")
DEBUG_DIR.mkdir(exist_ok=True)

KEI_OK = {"2", "3", "4"}
KYO_OK = {"2", "3", "4", "5", "6", "7", "8"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Facility:
    name: str
    kind: str  # 'kei' or 'kyo'


FACILITIES: List[Facility] = [
    Facility("天白ＳＣ軽運動室", "kei"),
    Facility("昭和ＳＣ軽運動室", "kei"),
    Facility("千種ＳＣ軽運動室", "kei"),
    Facility("上社ＲＲ軽運動室（１）", "kei"),
    Facility("中ＳＣ軽運動室", "kei"),
    Facility("東ＳＣ軽運動室", "kei"),
    Facility("天白ＳＣ第２競技場", "kyo"),
    Facility("昭和ＳＣ第２競技場", "kyo"),
    Facility("中ＳＣ第２競技場", "kyo"),
    Facility("瑞穂アリーナ第３競技場", "kyo"),
]


def normalize_text(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", s or "")


def text_of(el) -> str:
    return el.get_text(strip=True).replace("\u3000", "") if el else ""


def save_debug(name: str, content: str) -> None:
    safe = re.sub(r"[^A-Za-z0-9_\-一-龠ぁ-んァ-ヶ（）]+", "_", name)
    (DEBUG_DIR / f"{safe}.html").write_text(content, encoding="utf-8")


def resolve_day_sequence(day_labels: List[str], start_year: int, start_month: int) -> List[Tuple[int, int, int]]:
    resolved: List[Tuple[int, int, int]] = []
    current_year = start_year
    current_month = start_month
    for day_txt in day_labels:
        txt = day_txt.strip()
        if not txt:
            resolved.append((current_year, current_month, 0))
            continue
        if "/" in txt:
            mm, dd = txt.split("/", 1)
            month = int(mm)
            day = int(dd)
            if month < current_month:
                current_year += 1
            current_month = month
            resolved.append((current_year, current_month, day))
        else:
            resolved.append((current_year, current_month, int(txt)))
    return resolved


class NagoyaSportsClient:
    def __init__(self, timeout: int = 10):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.timeout = timeout
        # 1巡回中は sp05001 の解析結果を使い回す
        self._initial_page_cache: Optional[Dict] = None

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = path if path.startswith("http") else BASE + path.lstrip("/")
        resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
        resp.raise_for_status()
        resp.encoding = "cp932"
        return resp

    def load_initial_page(self, force_refresh: bool = False) -> Dict:
        if self._initial_page_cache is not None and not force_refresh:
            return self._initial_page_cache

        resp = self._request("GET", "sp05001")
        html = resp.text
        if "name=\"entry\"" not in html and 'name="entry"' not in html:
            save_debug("initial_unexpected", html)
            raise RuntimeError("sp05001 の初期画面解析に失敗しました")

        parsed = parse_initial_page(html)
        self._initial_page_cache = parsed
        return parsed

    def fetch_initial_result(self, facility: Facility, month: str, day: str) -> str:
        init = self.load_initial_page()

        facility_info = init["facility_map"].get(normalize_text(facility.name))
        if not facility_info:
            init = self.load_initial_page(force_refresh=True)
            facility_info = init["facility_map"].get(normalize_text(facility.name))
        if not facility_info:
            raise RuntimeError(f"初期画面の施設一覧に {facility.name} が見つかりません")

        sport_info = init["sport_map"].get(normalize_text(SPORT_NAME))
        if not sport_info:
            init = self.load_initial_page(force_refresh=True)
            sport_info = init["sport_map"].get(normalize_text(SPORT_NAME))
        if not sport_info:
            raise RuntimeError(f"初期画面の種目一覧に {SPORT_NAME} が見つかりません")

        time_info = init["time_map"].get(DISPLAY_METHOD_VALUE)
        if not time_info:
            init = self.load_initial_page(force_refresh=True)
            time_info = init["time_map"].get(DISPLAY_METHOD_VALUE)
        if not time_info:
            raise RuntimeError("初期画面の表示方法(指定日から2週間)が見つかりません")

        entry_hidden = dict(init["entry_hidden"])
        entry_hidden.update(
            {
                "sisetu": facility_info["value"],
                "syumoku": sport_info["value"],
                "page": " ",
                "month": month,
                "day": day,
                "time": DISPLAY_METHOD_VALUE,
                "sisetunm": facility_info["text"],
                "syumokunm": sport_info["text"],
                "timenm": time_info["timenm"],
                "rimon": month,
                "riday": day,
                "sub0": entry_hidden.get("sub0", "0"),
            }
        )

        resp = self._request("POST", init["entry_action"], data=entry_hidden)
        html = resp.text
        if "AKITABLE" not in html and "空き照会結果" not in html:
            save_debug(f"initial_fail_{facility.name}", html)
            raise RuntimeError(f"初回照会結果を取得できませんでした: {facility.name}")
        return html

    def fetch_next_result(self, next_form: Dict[str, str], action: str) -> Optional[str]:
        if not next_form or not action:
            return None
        resp = self._request("POST", action, data=next_form)
        return resp.text


def parse_select_options(form: BeautifulSoup, name: str) -> List[Dict[str, str]]:
    select = form.find("select", attrs={"name": name})
    if not select:
        return []
    items: List[Dict[str, str]] = []
    for opt in select.find_all("option"):
        items.append(
            {
                "value": opt.get("value", ""),
                "text": opt.get_text(strip=False).rstrip("\n\r"),
                "selected": opt.has_attr("selected"),
            }
        )
    return items


def parse_initial_page(html: str) -> Dict:
    soup = BeautifulSoup(html, "html.parser")
    user_form = soup.find("form", attrs={"name": "user"})
    entry_form = soup.find("form", attrs={"name": "entry"})
    if not user_form or not entry_form:
        raise RuntimeError("初期画面の user / entry form が見つかりません")

    facility_map: Dict[str, Dict[str, str]] = {}
    for item in parse_select_options(user_form, "sisetu"):
        value = item["value"]
        text = item["text"]
        key = normalize_text(text)
        if value and value != "0000" and key:
            facility_map[key] = {"value": value, "text": text}

    sport_map: Dict[str, Dict[str, str]] = {}
    for item in parse_select_options(user_form, "syumoku"):
        value = item["value"]
        text = item["text"]
        key = normalize_text(text)
        if value and value != "000" and key:
            sport_map[key] = {"value": value, "text": text}

    time_map: Dict[str, Dict[str, str]] = {}
    for item in parse_select_options(user_form, "time"):
        value = item["value"]
        text = item["text"]
        timenm = text[3:9] if len(text) >= 9 else text.strip()
        time_map[value] = {"text": text, "timenm": timenm}

    entry_hidden: Dict[str, str] = {}
    for inp in entry_form.find_all("input"):
        name = inp.get("name")
        if name and inp.get("type") != "button":
            entry_hidden[name] = inp.get("value", "")

    action = entry_form.get("action", "sp05002")
    return {
        "facility_map": facility_map,
        "sport_map": sport_map,
        "time_map": time_map,
        "entry_hidden": entry_hidden,
        "entry_action": action,
    }


def extract_title(soup: BeautifulSoup) -> str:
    b = soup.find("b")
    return text_of(b)


def extract_next_form(soup: BeautifulSoup) -> Tuple[Dict[str, str], str]:
    form = soup.find("form", attrs={"name": "afpage"})
    if not form:
        return {}, ""
    payload: Dict[str, str] = {}
    for inp in form.find_all("input"):
        name = inp.get("name")
        if name and inp.get("type") != "image":
            payload[name] = inp.get("value", "")
    action = form.get("action", "sp05002")
    return payload, action


def parse_page_base_year_month(soup: BeautifulSoup, title: str) -> Tuple[int, int]:
    rimd = soup.find("input", attrs={"name": "rimd"})
    if rimd and rimd.get("value", "").isdigit() and len(rimd["value"]) == 8:
        val = rimd["value"]
        return int(val[:4]), int(val[4:6])

    m = re.search(r"(\d+)月(\d+)日", title)
    today = date.today()
    if m:
        month = int(m.group(1))
        year = today.year + (1 if today.month == 12 and month == 1 else 0)
        return year, month
    return today.year, today.month


def parse_table_matrix(soup: BeautifulSoup) -> Tuple[List[str], List[List[str]]]:
    table = soup.find("table", class_="AKITABLE")
    if not table:
        raise ValueError("AKITABLE が見つかりません")

    rows: List[List[str]] = []
    for tr in table.find_all("tr", recursive=False):
        cells = tr.find_all(["td", "th"], recursive=False)
        if not cells:
            continue
        rows.append([text_of(td) for td in cells])

    if len(rows) < 3:
        raise ValueError("表の行数が不足しています")
    return rows[0], rows[1:]


def parse_page(html: str) -> Dict:
    soup = BeautifulSoup(html, "html.parser")
    title = extract_title(soup)
    next_form, next_action = extract_next_form(soup)
    header, body = parse_table_matrix(soup)
    base_year, base_month = parse_page_base_year_month(soup, title)
    return {
        "title": title,
        "header": header,
        "body": body,
        "next_form": next_form,
        "next_action": next_action,
        "base_year": base_year,
        "base_month": base_month,
    }


def is_holiday_or_weekend(dt: datetime, weekday_ja: str) -> bool:
    return weekday_ja in {"土", "日"} or jpholiday.is_holiday(dt)


def detect_matches(page: Dict, facility: Facility) -> List[str]:
    header = page["header"]
    body = page["body"]
    month_label = header[0]
    page_month = page["base_month"]
    page_year = page["base_year"]

    m = re.search(r"(\d+)月", month_label)
    if m:
        page_month = int(m.group(1))

    day_labels = header[1:]
    weekday_labels = body[0][1:]
    resolved_days = resolve_day_sequence(day_labels, page_year, page_month)
    time_rows = body[1:]
    slot_names = [row[0] for row in time_rows]
    slot_values = [row[1:] for row in time_rows]
    messages: List[str] = []

    if facility.kind == "kei":
        for idx, day_txt in enumerate(day_labels):
            if not day_txt or idx >= len(weekday_labels) or not weekday_labels[idx]:
                continue
            year, month, day = resolved_days[idx]
            dt = datetime.strptime(f"{year}{month:02d}{day:02d}", "%Y%m%d")
            holiday = is_holiday_or_weekend(dt, weekday_labels[idx])
            values = [slot_values[r][idx] for r in range(len(slot_values))]

            if holiday:
                pos = 0
                while pos <= 6 and pos + 1 < len(values):
                    if values[pos] in KEI_OK and values[pos + 1] in KEI_OK:
                        lines = [f"{month}月{day}日({weekday_labels[idx]})"]
                        lines.append(f"{slot_names[pos]} ： {values[pos]}")
                        lines.append(f"{slot_names[pos+1]} ： {values[pos+1]}")
                        if pos + 2 < len(values) and values[pos + 2] in KEI_OK:
                            lines.append(f"{slot_names[pos+2]} ： {values[pos+2]}")
                            if pos + 3 < len(values) and values[pos + 3] in KEI_OK:
                                lines.append(f"{slot_names[pos+3]} ： {values[pos+3]}")
                        messages.append("\n".join(lines))
                        pos += 2
                    pos += 1
            else:
                if len(values) >= 8 and values[6] in KEI_OK and values[7] in KEI_OK:
                    lines = [f"{month}月{day}日({weekday_labels[idx]})"]
                    lines.append(f"{slot_names[6]} ： {values[6]}")
                    lines.append(f"{slot_names[7]} ： {values[7]}")
                    messages.append("\n".join(lines))
    else:
        for idx, day_txt in enumerate(day_labels):
            if not day_txt or idx >= len(weekday_labels) or not weekday_labels[idx]:
                continue
            year, month, day = resolved_days[idx]
            dt = datetime.strptime(f"{year}{month:02d}{day:02d}", "%Y%m%d")
            holiday = is_holiday_or_weekend(dt, weekday_labels[idx])
            values = [slot_values[r][idx] for r in range(len(slot_values))]
            if holiday:
                for pos in range(min(3, len(values))):
                    if values[pos] in KYO_OK:
                        lines = [f"{month}月{day}日({weekday_labels[idx]})"]
                        lines.append(f"{slot_names[pos]} ： {values[pos]}")
                        messages.append("\n".join(lines))
            else:
                if values and values[-1] in KYO_OK:
                    lines = [f"{month}月{day}日({weekday_labels[idx]})"]
                    lines.append(f"{slot_names[-1]} ： {values[-1]}")
                    messages.append("\n".join(lines))
    return messages


def scan_facility(client: NagoyaSportsClient, facility: Facility, today: date) -> List[str]:
    month = str(today.month).zfill(2)
    day = str(today.day).zfill(2)
    html = client.fetch_initial_result(facility, month, day)

    pages = []
    for page_index in range(7):  # 初回 + 次の2週間×最大6回
        page = parse_page(html)
        pages.append(page)
        next_form = page["next_form"]
        next_action = page["next_action"]
        if not next_form or not next_action:
            break
        try:
            html = client.fetch_next_result(next_form, next_action)
            if not html:
                break
        except Exception as e:
            logger.warning("next page fetch failed: %s page=%s err=%s", facility.name, page_index, e)
            break

    result: List[str] = [f"{facility.name}"]
    for page in pages:
        result.extend(detect_matches(page, facility))
    return result


def run_once() -> str:
    client = NagoyaSportsClient(timeout=10)
    today = date.today()
    parts = ["\u200B\n平日夜間及び土日祝日で、３時間連続で２台以上空いている時間帯を表示"]
    success = True
    for facility in FACILITIES:
        try:
            logger.info("scan start: %s", facility.name)
            parts.extend(scan_facility(client, facility, today))
        except Exception as e:
            logger.exception("scan failed: %s", facility.name)
            parts.append(f"\n{facility.name}\n取得失敗: {e}\n")
            success = False
    return "\n".join(x for x in parts if x is not None), success

def main() -> None:
    discord = Discord(url=DISCORD_URL)
    last_message = ""
    error_state = False
    daychange = False

    while True:
        try:
            now = datetime.now()
            if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 57):
                message, success = run_once()
                if error_state:
                    discord.post(content="復旧しました")
                    error_state = False
                if message != last_message:
                    print(message, flush=True)
                    if success:
                        discord.post(content=message)
                        last_message = message  
                daychange = True
                #time.sleep(1)
            else:
                time.sleep(5)
                if daychange:
                    daychange = False
                    bot = create_bot()
                    bot.run(TOKEN)
                    time.sleep(28800)
        except KeyboardInterrupt:
            sys.exit()
        except Exception:
            logger.exception("main loop error")
            if not error_state:
                try:
                    discord.post(content="エラーが発生しました")
                except Exception:
                    logger.exception("failed to notify error to discord")
                error_state = True
            time.sleep(3)


if __name__ == "__main__":
    main()