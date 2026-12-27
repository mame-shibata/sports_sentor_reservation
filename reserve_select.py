#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# application/x-www-form-urlencoded を CP932 で送信

from __future__ import annotations
import os

import sys
import logging
import re
import socket
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlencode, urljoin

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
USER_ID_1 = os.environ.get("NAGOYA_ID1", "")
USER_ID_2 = os.environ.get("NAGOYA_ID2", "")
PASSWORD = os.environ.get("NAGOYA_PASS", "")
WEEKDAY_NIGHT_START_HOUR = 18  # 平日は18時以降のみ対象
MIN_AVAILABLE_COUNT = 2        # 2台以上空いていること
REQUIRED_CONSECUTIVE_HOURS = 3 # 3時間連続

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    facility_name: str
    facility_kind: str  # 'kei' or 'kyo'
    sport_name: str
    ok_values: Tuple[str, ...]


@dataclass(frozen=True)
class SearchPlan:
    target_dates: Tuple[date, ...]
    target_date_set: Set[date]
    earliest: date
    latest: date
    page_count: int  # 14日表示の結果ページを何ページ見るか


@dataclass(frozen=True)
class SlotInfo:
    row_index: int         # body[1:] 基準の0始まり行番号
    label: str             # 時間帯ラベル
    available_count: int   # 空き台数
    start_minute: Optional[int]
    end_minute: Optional[int]


JOBS: List[Job] = [
    Job("天白ＳＣ軽運動室", "kei", "卓球全面", ("1",)),
    Job("千種ＳＣ軽運動室", "kei", "卓球全面", ("1",)),
    Job("昭和ＳＣ軽運動室", "kei", "卓球全面", ("1",)),
    Job("中ＳＣ軽運動室", "kei", "卓球全面", ("1",)),
    Job("東ＳＣ軽運動室", "kei", "卓球全面", ("1",)),
    Job("天白ＳＣ軽運動室", "kei", "卓球", ("2", "3", "4")),
    Job("上社ＲＲ軽運動室（１）", "kei", "卓球", ("2", "3", "4")),
    Job("瑞穂アリーナ第３競技場", "kyo", "卓球", ("2", "3", "4", "5", "6", "7", "8")),
    Job("昭和ＳＣ軽運動室", "kei", "卓球", ("2", "3", "4")),
    Job("千種ＳＣ軽運動室", "kei", "卓球", ("2", "3", "4")),
    Job("中ＳＣ軽運動室", "kei", "卓球", ("2", "3", "4")),
    Job("東ＳＣ軽運動室", "kei", "卓球", ("2", "3", "4")),
    Job("天白ＳＣ第２競技場", "kyo", "卓球", ("2", "3", "4", "5", "6", "7", "8")),
    Job("昭和ＳＣ第２競技場", "kyo", "卓球", ("2", "3", "4", "5", "6", "7", "8")),
    Job("中ＳＣ第２競技場", "kyo", "卓球", ("2", "3", "4", "5", "6", "7", "8")),
]


# =========================
# 汎用ユーティリティ
# =========================
def normalize_text(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", s or "")


def text_of(el) -> str:
    return el.get_text(strip=True).replace("\u3000", "") if el else ""


def is_connection_err_html(html: str) -> bool:
    return (
        isinstance(html, str)
        and (
            "ConnectionErr.html" in html
            or "有効な接続が切れました" in html
            or 'parent.document.location="/sporec/ConnectionErr.html"' in html
        )
    )


def soup_from_html(markup: str | bytes) -> BeautifulSoup:
    if isinstance(markup, (bytes, bytearray)):
        return BeautifulSoup(markup, "html.parser", from_encoding="cp932")
    return BeautifulSoup(markup, "html.parser")


def form_urlencode_cp932(payload: Dict[str, str]) -> bytes:
    qs = urlencode(list(payload.items()), doseq=True, encoding="cp932", errors="strict")
    return qs.encode("ascii")


def build_get_url_cp932(action: str, payload: Dict[str, str]) -> str:
    qs = urlencode(list(payload.items()), doseq=True, encoding="cp932", errors="strict")
    sep = '&' if '?' in action else '?'
    return f"{action}{sep}{qs}"


def extract_checkreset_body(html: str) -> str:
    m = re.search(r"function\s+CheckReset\s*\(\)\s*\{(.*?)\}", html, re.S)
    return m.group(1).strip() if m else ""


def parse_checkreset_assignments(html: str) -> Dict[str, Dict[str, str]]:
    body = extract_checkreset_body(html)
    assigns: Dict[str, Dict[str, str]] = {}
    if not body:
        return assigns

    patterns = [
        re.compile(r'document\.([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)\.value\s*=\s*"([^"]*)"\s*;'),
        re.compile(r"document\.([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)\.value\s*=\s*'([^']*)'\s*;"),
        re.compile(r'document\.([A-Za-z0-9_]+)\.elements\["([^"]+)"\]\.value\s*=\s*"([^"]*)"\s*;'),
        re.compile(r"document\.([A-Za-z0-9_]+)\.elements\['([^']+)'\]\.value\s*=\s*'([^']*)'\s*;"),
    ]

    for pat in patterns:
        for m in pat.finditer(body):
            form_name, field_name, value = m.group(1), m.group(2), m.group(3)
            assigns.setdefault(form_name, {})[field_name] = value

    return assigns


def collect_form_payload(form) -> Dict[str, str]:
    payload: Dict[str, str] = {}
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name:
            continue
        t = (inp.get("type") or "").lower()
        if t in {"submit", "image", "button"}:
            continue
        payload[name] = inp.get("value", "")
    return payload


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


def infer_date_from_mmdd(token: str, today: date) -> date:
    m = re.fullmatch(r"(\d{2})(\d{2})", token)
    if not m:
        raise ValueError(f"mmdd形式ではありません: {token}")

    month = int(m.group(1))
    day = int(m.group(2))
    candidates: List[date] = []
    for year in (today.year, today.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError as e:
            raise ValueError(f"不正な日付です: {token}") from e

    future_or_today = [d for d in candidates if d >= today]
    if future_or_today:
        return min(future_or_today)
    return candidates[0]

def group_target_dates_by_14_days(target_dates: Tuple[date, ...]) -> List[Tuple[date, Tuple[date, ...]]]:
    """指定日付を14日範囲でグループ化する。

    例:
      0613 0701 0708 0720 0722 0725
      -> 0613, 0701, 0720 の3回だけ照会する。

    戻り値:
      [(照会開始日, その14日範囲に含まれる指定日付たち), ...]
    """
    sorted_dates = sorted(set(target_dates))
    groups: List[Tuple[date, Tuple[date, ...]]] = []
    i = 0
    while i < len(sorted_dates):
        start = sorted_dates[i]
        end = start + timedelta(days=13)
        bucket: List[date] = []
        while i < len(sorted_dates) and sorted_dates[i] <= end:
            bucket.append(sorted_dates[i])
            i += 1
        groups.append((start, tuple(bucket)))
    return groups


def ask_search_plan() -> SearchPlan:
    today = date.today()
    while True:
        raw = input("予約したい日付を mmdd 形式でスペース区切りで入力してください : ").strip()
        if not raw:
            print("入力が空です。もう一度入力してください。")
            continue
        try:
            tokens = [tok for tok in raw.split() if tok]
            parsed = sorted({infer_date_from_mmdd(tok, today) for tok in tokens})
            if not parsed:
                raise ValueError("日付が1つもありません")

            grouped = group_target_dates_by_14_days(tuple(parsed))
            earliest = parsed[0]
            latest = parsed[-1]
            page_count = len(grouped)

            plan = SearchPlan(
                target_dates=tuple(parsed),
                target_date_set=set(parsed),
                earliest=earliest,
                latest=latest,
                page_count=page_count,
            )

            print("予約対象日:", " ".join(d.strftime("%Y/%m/%d") for d in parsed))
            print("照会開始日:", " ".join(start.strftime("%Y/%m/%d") for start, _ in grouped))
            print(f"確認する取得回数: {page_count}")
            print(
                f"条件: 平日{WEEKDAY_NIGHT_START_HOUR}時以降 / 土日祝は終日、"
                f"{REQUIRED_CONSECUTIVE_HOURS}時間連続で{MIN_AVAILABLE_COUNT}台以上"
            )
            return plan
        except Exception as e:
            print(f"入力エラー: {e}")
            print("例: 0613 0701 0708 0720 0722 0725")

def rebuild_search_plan(target_dates) -> SearchPlan:
    parsed = tuple(sorted(set(target_dates)))
    if not parsed:
        return SearchPlan(target_dates=tuple(), target_date_set=set(), earliest=date.max, latest=date.max, page_count=0)
    earliest = parsed[0]
    latest = parsed[-1]
    grouped = group_target_dates_by_14_days(parsed)
    return SearchPlan(
        target_dates=parsed,
        target_date_set=set(parsed),
        earliest=earliest,
        latest=latest,
        page_count=len(grouped),
    )


def drop_dates_within_two_days(plan: SearchPlan, today: Optional[date] = None) -> Tuple[SearchPlan, List[date]]:
    today = today or date.today()
    limit = today.toordinal() + 2
    keep: List[date] = []
    dropped: List[date] = []
    for d in sorted(plan.target_dates):
        if d.toordinal() <= limit:
            dropped.append(d)
        else:
            keep.append(d)
    return rebuild_search_plan(keep), dropped


def is_prune_time(now: Optional[datetime] = None) -> bool:
    now = now or datetime.now()
    return now.hour < 8 or (now.hour == 23 and now.minute >= 58)


def desired_count_for_slot(job: Job, available_count: int) -> int:
    if set(job.ok_values) == {"1"}:
        return 1
    return max(1, int(available_count or 1))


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
    soup = soup_from_html(html)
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
        if name and (inp.get("type") or "").lower() != "button":
            entry_hidden[name] = inp.get("value", "")

    return {
        "facility_map": facility_map,
        "sport_map": sport_map,
        "time_map": time_map,
        "entry_hidden": entry_hidden,
        "entry_action": entry_form.get("action", "sp05002"),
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
        if name and (inp.get("type") or "").lower() != "image":
            payload[name] = inp.get("value", "")
    return payload, form.get("action", "sp05002")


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
        if cells:
            rows.append([text_of(td) for td in cells])
    if len(rows) < 3:
        raise ValueError("表の行数が不足しています")
    return rows[0], rows[1:]


def parse_page(html: str) -> Dict:
    soup = soup_from_html(html)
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


def parse_slot_count(cell_text: str) -> Optional[int]:
    s = normalize_text(cell_text)
    if not s or s in {"-", "×", "休", "満"}:
        return None
    m = re.search(r"(\d+)", s)
    if not m:
        return None
    return int(m.group(1))


def parse_time_range_minutes(label: str) -> Tuple[Optional[int], Optional[int]]:
    """全角を含む時間帯ラベルから開始・終了分を取り出す。"""
    if not label:
        return None, None
    trans = str.maketrans({
        "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
        "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
        "：": ":", "－": "-", "ー": "-", "〜": "-", "～": "-",
    })
    s = label.translate(trans)
    times = re.findall(r"(\d{1,2})\s*[:時]\s*(\d{2})", s)
    if len(times) >= 2:
        start_h, start_m = map(int, times[0])
        end_h, end_m = map(int, times[1])
        return start_h * 60 + start_m, end_h * 60 + end_m
    return None, None


def build_slot_infos(time_rows: List[List[str]], day_idx: int) -> List[SlotInfo]:
    slots: List[SlotInfo] = []
    for row_index, row in enumerate(time_rows):
        label = row[0] if row else f"枠{row_index + 1}"
        cell_text = row[day_idx + 1] if day_idx + 1 < len(row) else ""
        count = parse_slot_count(cell_text)
        start_minute, end_minute = parse_time_range_minutes(label)
        slots.append(
            SlotInfo(
                row_index=row_index,
                label=label,
                available_count=count or 0,
                start_minute=start_minute,
                end_minute=end_minute,
            )
        )
    return slots


def is_target_daytime(is_holiday: bool, start_minute: Optional[int]) -> bool:
    if is_holiday:
        return True
    if start_minute is None:
        return False
    return start_minute >= WEEKDAY_NIGHT_START_HOUR * 60


def are_three_consecutive_hours(slots: List[SlotInfo]) -> bool:
    if len(slots) != REQUIRED_CONSECUTIVE_HOURS:
        return False
    if any(slot.available_count < MIN_AVAILABLE_COUNT for slot in slots):
        return False

    # 時刻が読める場合は厳密判定
    if all(slot.start_minute is not None and slot.end_minute is not None for slot in slots):
        for i in range(len(slots)):
            if slots[i].end_minute - slots[i].start_minute != 60:
                return False
        for i in range(len(slots) - 1):
            if slots[i].end_minute != slots[i + 1].start_minute:
                return False
        return True

    # 時刻が読めない場合は行連続のみで近似
    return True


def find_qualifying_windows(slots: List[SlotInfo], is_holiday: bool) -> List[List[SlotInfo]]:
    """3時間以上連続して2台以上空いている枠を返す。

    軽運動室の90分×2、競技場の180分×1も拾えるよう、
    「3枠」ではなく「合計180分以上」で判定する。
    """
    windows: List[List[SlotInfo]] = []
    i = 0
    while i < len(slots):
        first = slots[i]
        if first.available_count < MIN_AVAILABLE_COUNT:
            i += 1
            continue
        if not is_target_daytime(is_holiday, first.start_minute):
            i += 1
            continue
        if first.start_minute is None or first.end_minute is None:
            i += 1
            continue

        window = [first]
        total_minutes = first.end_minute - first.start_minute
        j = i + 1
        while total_minutes < REQUIRED_CONSECUTIVE_HOURS * 60 and j < len(slots):
            prev = window[-1]
            cur = slots[j]
            if cur.available_count < MIN_AVAILABLE_COUNT:
                break
            if cur.start_minute is None or cur.end_minute is None:
                break
            if prev.end_minute != cur.start_minute:
                break
            window.append(cur)
            total_minutes = window[-1].end_minute - window[0].start_minute
            j += 1

        if total_minutes >= REQUIRED_CONSECUTIVE_HOURS * 60:
            windows.append(window)
            i += len(window)
        else:
            i += 1
    return windows


class NagoyaReserveClient:
    def __init__(self, timeout: int = 20):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.timeout = timeout
        self._initial_page_cache: Optional[Dict] = None

    def _request(self, method: str, path_or_url: str, **kwargs) -> requests.Response:
        url = path_or_url if path_or_url.startswith("http") else urljoin(BASE, path_or_url)
        resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
        resp.raise_for_status()
        resp.encoding = "cp932"
        return resp

    def _request_post_form_cp932(self, action: str, payload: Dict[str, str]) -> str:
        data = form_urlencode_cp932(payload)
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        resp = self._request("POST", action, data=data, headers=headers)
        return resp.content.decode("cp932", errors="replace")

    def _request_get_form_cp932(self, action: str, payload: Dict[str, str]) -> str:
        url = build_get_url_cp932(action, payload)
        resp = self._request("GET", url)
        return resp.content.decode("cp932", errors="replace")

    def load_initial_page(self, force_refresh: bool = False) -> Dict:
        if self._initial_page_cache is not None and not force_refresh:
            return self._initial_page_cache
        resp = self._request("GET", "sp05001")
        html = resp.content.decode("cp932", errors="replace")
        parsed = parse_initial_page(html)
        self._initial_page_cache = parsed
        return parsed

    def fetch_search_result(self, job: Job, start_dt: date) -> str:
        init = self.load_initial_page()

        facility = init["facility_map"].get(normalize_text(job.facility_name))
        if not facility:
            init = self.load_initial_page(force_refresh=True)
            facility = init["facility_map"].get(normalize_text(job.facility_name))
        if not facility:
            raise RuntimeError(f"施設が見つかりません: {job.facility_name}")

        sport = init["sport_map"].get(normalize_text(job.sport_name))
        if not sport:
            raise RuntimeError(f"種目が見つかりません: {job.sport_name}")

        time_info = init["time_map"].get("1")
        if not time_info:
            raise RuntimeError("表示方法 '指定日から2週間' が見つかりません")

        month = f"{start_dt.month:02d}"
        day = f"{start_dt.day:02d}"

        payload = dict(init["entry_hidden"])
        payload.update(
            {
                "sisetu": facility["value"],
                "syumoku": sport["value"],
                "page": " ",
                "month": month,
                "day": day,
                "time": "1",
                "sisetunm": facility["text"],
                "syumokunm": sport["text"],
                "timenm": time_info["timenm"],
                "rimon": month,
                "riday": day,
                "sub0": payload.get("sub0", "0"),
            }
        )
        html = self._request_post_form_cp932(init["entry_action"], payload)
        if "AKITABLE" not in html and "空き照会結果" not in html:
            raise RuntimeError(f"照会結果を取得できませんでした: {job.facility_name} / {job.sport_name}")
        return html

    def fetch_next_result(self, form_data: Dict[str, str], action: str) -> Optional[str]:
        if not form_data or not action:
            return None
        return self._request_post_form_cp932(action, form_data)

    def submit_embedded_form(self, source_html: str, form_name: str, apply_checkreset: bool = False) -> str:
        soup = soup_from_html(source_html)
        form = soup.find("form", attrs={"name": form_name})
        if not form:
            raise RuntimeError(f"埋め込みフォームが見つかりません: {form_name}")

        action = form.get("action", "")
        method = (form.get("method") or "post").lower()
        payload = collect_form_payload(form)

        if apply_checkreset:
            assigns = parse_checkreset_assignments(source_html)
            for field, value in assigns.get(form_name, {}).items():
                payload[field] = value

        if method == "get":
            return self._request_get_form_cp932(action, payload)
        return self._request_post_form_cp932(action, payload)

    def open_booking_page_by_num(self, result_html: str, num: int) -> str:
        soup = soup_from_html(result_html)
        target = None
        target_key = f"05003{num}"
        form_name_candidate = f"SP05003{num}"

        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            if target_key in href or form_name_candidate in href:
                target = href
                break

        if not target:
            form = soup.find("form", attrs={"name": form_name_candidate})
            if form:
                return self.submit_embedded_form(result_html, form_name_candidate, apply_checkreset=True)
            raise RuntimeError(f"予約リンクが見つかりません: num={num}")

        if target.lower().startswith("javascript:"):
            m_form = re.search(r"document\.([A-Za-z0-9_]+)\.submit\(\)", target)
            if m_form:
                form_name = m_form.group(1)
                return self.submit_embedded_form(result_html, form_name, apply_checkreset=("CheckReset()" in target))
            m_url = re.search(r"(sp05003[^\"'()\s;]+)", target)
            if m_url:
                resp = self._request("GET", m_url.group(1))
                return resp.content.decode("cp932", errors="replace")
            raise RuntimeError(f"予約リンクの解析に失敗しました: {target}")

        resp = self._request("GET", target)
        return resp.content.decode("cp932", errors="replace")

    def submit_booking(self, booking_html: str, user_id: str, password: str) -> Tuple[str, str]:
        soup = soup_from_html(booking_html)
        form = soup.find("form", attrs={"name": "user"})
        if not form:
            if is_connection_err_html(booking_html):
                return "connection_lost", booking_html
            raise RuntimeError("予約確認フォーム(user)が見つかりません")

        action = form.get("action", "sp05004")
        payload = collect_form_payload(form)
        payload["id"] = user_id
        payload["pass"] = password

        try:
            resp_html = self._request_post_form_cp932(action, payload)
        except requests.exceptions.ConnectionError as e:
            logger.warning("submit_booking connection error: %s", e)
            return "connection_lost", str(e)

        if is_connection_err_html(resp_html):
            return "connection_lost", resp_html
        if "上記の内容で予約を受付けました。" in resp_html:
            return "success", resp_html
        if "同一利用日、同一供用区分の予約がすでにあるため予約できません。" in resp_html:
            return "duplicate", resp_html
        if "予約できませんでした。" in resp_html:
            return "failed", resp_html
        return "failed", resp_html


def attempt_one_submit_same_booking(
    client: NagoyaReserveClient,
    booking_html: str,
    user_id: str,
    password: str,
    slot_num: int,
    attempt_no: int,
) -> Tuple[str, str]:
    status, resp = client.submit_booking(booking_html, user_id, password)
    if status == "connection_lost":
        logger.warning("connection_lost on slot=%s user=%s try=%s", slot_num, user_id, attempt_no)
    return status, resp


def reserve_slot(
    client: NagoyaReserveClient,
    result_html: str,
    day_idx: int,
    slot_idx: int,
    desired_count: int = 1,
) -> Tuple[str, int, List[str]]:
    notes: List[str] = []
    slot_num = slot_idx * 14 + day_idx
    booking_html = client.open_booking_page_by_num(result_html, slot_num)
    if is_connection_err_html(booking_html):
        notes.append("予約画面への遷移で接続切れ")
        return "miss", 0, notes

    if not USER_ID_1:
        notes.append("1つ目のユーザーIDが未設定です")
        return "miss", 0, notes
    if not PASSWORD:
        notes.append("PASSWORD が未設定です")
        return "miss", 0, notes

    status1, _ = attempt_one_submit_same_booking(client, booking_html, USER_ID_1, PASSWORD, slot_num, 1)
    if status1 == "success":
        count = 1
        while count < desired_count:
            next_status, _ = attempt_one_submit_same_booking(client, booking_html, USER_ID_1, PASSWORD, slot_num, count + 1)
            if next_status != "success":
                break
            count += 1
        return "success", count, notes

    if status1 == "duplicate":
        if not USER_ID_2:
            notes.append("2つ目のIDが未設定のためスキップ")
            return "miss", 0, notes
        if USER_ID_2 == USER_ID_1:
            notes.append("2つ目のIDが1つ目と同じためスキップ")
            return "miss", 0, notes
        status2, _ = attempt_one_submit_same_booking(client, booking_html, USER_ID_2, PASSWORD, slot_num, 2)
        if status2 == "success":
            notes.append("この予約は2つ目のIDを使いました")
            count = 1
            while count < desired_count:
                next_status, _ = attempt_one_submit_same_booking(client, booking_html, USER_ID_2, PASSWORD, slot_num, count + 2)
                if next_status != "success":
                    break
                count += 1
            return "different", count, notes
        if status2 == "duplicate":
            notes.append("2つ目のIDでも予約重複")
            return "duplicate", 0, notes
        if status2 == "connection_lost":
            notes.append("2つ目のIDで接続切れ")
            return "miss", 0, notes
        notes.append("2つ目のIDで予約失敗")
        return "miss", 0, notes

    if status1 == "connection_lost":
        notes.append("1つ目のIDで接続切れ")
        return "miss", 0, notes

    notes.append("1つ目のIDで予約失敗")
    return "miss", 0, notes


def reserve_three_hour_window(
    client: NagoyaReserveClient,
    result_html: str,
    day_idx: int,
    window: List[SlotInfo],
    job: Job,
) -> Tuple[str, List[str], bool]:
    """予約を実行し、表示用には「時間帯 ： 予約数」だけ返す。"""
    lines: List[str] = []
    ok = True
    reserved_success = False

    for slot in window:
        desired_count = desired_count_for_slot(job, slot.available_count)
        status, booked_count, notes = reserve_slot(client, result_html, day_idx, slot.row_index, desired_count)

        if status in {"success", "different"} and booked_count > 0:
            reserved_success = True
            lines.append(f"{slot.label} ： {booked_count}")
        elif status == "duplicate":
            # 既に予約済みは失敗扱いにはしないが、通知文には出さない
            pass
        else:
            ok = False
            if notes:
                lines.extend(notes)

    return ("success" if ok else "partial"), lines, reserved_success


def process_result_page(
    client: NagoyaReserveClient,
    result_html: str,
    page: Dict,
    job: Job,
    plan: SearchPlan,
) -> Tuple[List[str], bool]:
    header = page["header"]
    body = page["body"]
    page_month = page["base_month"]
    page_year = page["base_year"]

    if len(header) < 2 or len(body) < 2:
        return [], False

    m = re.search(r"(\d+)月", header[0])
    if m:
        page_month = int(m.group(1))

    day_labels = header[1:]
    weekday_labels = body[0][1:]
    time_rows = body[1:]
    messages: List[str] = []
    reserved_success = False
    resolved_days = resolve_day_sequence(day_labels, page_year, page_month)

    for day_idx, day_txt in enumerate(day_labels):
        if not day_txt or day_idx >= len(weekday_labels) or not weekday_labels[day_idx]:
            continue

        year, month, day = resolved_days[day_idx]
        if day <= 0:
            continue
        current_date = date(year, month, day)
        if current_date not in plan.target_date_set:
            continue

        weekday_ja = weekday_labels[day_idx]
        dt = datetime.strptime(f"{year}{month:02d}{day:02d}", "%Y%m%d")
        holiday = is_holiday_or_weekend(dt, weekday_ja)
        slot_infos = build_slot_infos(time_rows, day_idx)
        windows = find_qualifying_windows(slot_infos, holiday)

        # no qualifying window はログ・print しない
        if not windows:
            continue

        for window in windows:
            _status, reserve_lines, window_reserved_success = reserve_three_hour_window(
                client, result_html, day_idx, window, job
            )
            reserved_success = reserved_success or window_reserved_success
            if reserve_lines:
                messages.append("\n".join([f"{month}月{day}日({weekday_ja})"] + reserve_lines))

    return messages, reserved_success


def run_job(client: NagoyaReserveClient, job: Job, plan: SearchPlan) -> Tuple[List[str], bool]:
    logger.info("job start: %s / %s", job.facility_name, job.sport_name)

    pages: List[Tuple[str, Dict]] = []
    for start_date, dates_in_group in group_target_dates_by_14_days(plan.target_dates):
        logger.info(
            "fetch grouped page: %s / %s start=%s targets=%s",
            job.facility_name,
            job.sport_name,
            start_date.isoformat(),
            ",".join(d.isoformat() for d in dates_in_group),
        )
        html = client.fetch_search_result(job, start_date)
        page = parse_page(html)
        pages.append((html, page))

    parts: List[str] = [f"{job.facility_name} ({job.sport_name})"]
    reserved_success = False
    for result_html, page in pages:
        page_messages, page_reserved_success = process_result_page(client, result_html, page, job, plan)
        if page_messages:
            parts.extend(page_messages)
        reserved_success = reserved_success or page_reserved_success
    return parts, reserved_success


def build_empty_message() -> str:
    lines = ["\u200B", "予約内容"]
    for job in JOBS:
        lines.append(f"{job.facility_name} ({job.sport_name})")
    return "\n".join(lines)


def run_once(plan: SearchPlan) -> Tuple[str, bool]:
    client = NagoyaReserveClient(timeout=20)
    parts = [
        "\u200B",
        "予約内容",
    ]
    reserved_success = False
    for job in JOBS:
        try:
            job_parts, job_reserved_success = run_job(client, job, plan)
            parts.extend(job_parts)
            reserved_success = reserved_success or job_reserved_success
        except Exception as e:
            logger.exception("job failed: %s / %s", job.facility_name, job.sport_name)
            parts.append(f"{job.facility_name} ({job.sport_name})")
            parts.append(f"  取得失敗: {e}")
    return "\n".join(x for x in parts if x is not None), reserved_success


def main() -> None:
    plan = ask_search_plan()
    discord = Discord(url=DISCORD_URL)
    empty_msg = build_empty_message()
    daychange = False
    last_prune_date: Optional[date] = None

    while True:
        try:
            now = datetime.now()

            # 23:58以降〜8:00前に、毎日1回だけ照会リストを整理する。
            if is_prune_time(now) and last_prune_date != now.date():
                plan, dropped = drop_dates_within_two_days(plan, now.date())
                last_prune_date = now.date()
                if dropped:
                    print("照会リストから削除: " + " ".join(d.strftime("%Y/%m/%d") for d in dropped), flush=True)
                if plan.target_dates:
                    grouped = group_target_dates_by_14_days(plan.target_dates)
                    print("残りの予約対象日: " + " ".join(d.strftime("%Y/%m/%d") for d in plan.target_dates), flush=True)
                    print("残りの照会開始日: " + " ".join(start.strftime("%Y/%m/%d") for start, _ in grouped), flush=True)
                else:
                    print("予約対象日がなくなりました。終了します。", flush=True)
                    discord.post(content="予約対象日がなくなりました。終了します。")
                    sys.exit()

            # 通常実行時間帯。ここでは8時間sleepしない。
            if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 55):
                if not plan.target_dates:
                    sys.exit()

                msg, reserved_success = run_once(plan)
                if msg != empty_msg:
                    print(msg, flush=True)
                    if reserved_success:
                        discord.post(content=msg)
                daychange = True
                #time.sleep(1)

            else:
                time.sleep(5)
                if daychange:
                    daychange = False
                    time.sleep(28800)
        except KeyboardInterrupt:
            sys.exit()
        except Exception: