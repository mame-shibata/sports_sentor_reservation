#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# application/x-www-form-urlencoded を CP932 で送信
from __future__ import annotations
import os
#import json
import sys
import logging
import re
import socket
import time
from dataclasses import dataclass
from datetime import date, datetime
#from pathlib import Path
from typing import Dict, List, Optional, Tuple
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
#DEBUG_DIR = Path("debug_16reserve_requests")
#DEBUG_DIR.mkdir(exist_ok=True)
DISCORD_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
USER_ID_1 = os.environ.get("NAGOYA_ID1", "")
USER_ID_2 = os.environ.get("NAGOYA_ID2", "")
PASSWORD = os.environ.get("NAGOYA_PASS", "")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# 2ヶ月後の1日
_today = date.today()
TARGET_MONTH = f"{_today.month - 10:02d}" if _today.month >= 11 else f"{_today.month + 2:02d}"
TARGET_DAY = "01"

@dataclass(frozen=True)
class Job:
    facility_name: str
    facility_kind: str  # 'kei' or 'kyo'
    sport_name: str
    ok_values: Tuple[str, ...]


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

def normalize_text(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", s or "")

def text_of(el) -> str:
    return el.get_text(strip=True).replace("\u3000", "") if el else ""

def save_debug(name: str, content: str) -> None:
    #safe = re.sub(r"[^A-Za-z0-9_\-一-龠ぁ-んァ-ヶ（）]+", "_", name)
    #(DEBUG_DIR / f"{safe}.html").write_text(content, encoding="utf-8")
    return None

def save_debug_json(name: str, obj) -> None:
    #safe = re.sub(r"[^A-Za-z0-9_\-一-龠ぁ-んァ-ヶ（）]+", "_", name)
    #(DEBUG_DIR / f"{safe}.json").write_text(
    #    json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
    #)
    return None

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

    def fetch_search_result(self, job: Job, month: str, day: str) -> str:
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

        payload = dict(init["entry_hidden"])
        payload.update({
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
        })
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
                html = self.submit_embedded_form(result_html, form_name_candidate, apply_checkreset=True)
                return html
            raise RuntimeError(f"予約リンクが見つかりません: num={num}")

        if target.lower().startswith("javascript:"):
            m_form = re.search(r"document\.([A-Za-z0-9_]+)\.submit\(\)", target)
            if m_form:
                form_name = m_form.group(1)
                html = self.submit_embedded_form(result_html, form_name, apply_checkreset=("CheckReset()" in target))
                return html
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


# -------------------------
# 初期画面・結果ページ解析
# -------------------------
def parse_select_options(form: BeautifulSoup, name: str) -> List[Dict[str, str]]:
    select = form.find("select", attrs={"name": name})
    if not select:
        return []
    items: List[Dict[str, str]] = []
    for opt in select.find_all("option"):
        items.append({
            "value": opt.get("value", ""),
            "text": opt.get_text(strip=False).rstrip("\n\r"),
            "selected": opt.has_attr("selected"),
        })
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
    desired_count: int,
) -> Tuple[str, int, List[str]]:
    notes: List[str] = []
    slot_num = slot_idx * 14 + day_idx
    booking_html = client.open_booking_page_by_num(result_html, slot_num)
    if is_connection_err_html(booking_html):
        notes.append("予約画面への遷移で接続切れ")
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
            return "miss", 0, notes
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

def process_result_page(client: NagoyaReserveClient, result_html: str, page: Dict, job: Job) -> Tuple[List[str], bool]:
    header = page["header"]
    body = page["body"]
    page_month = page["base_month"]
    page_year = page["base_year"]

    m = re.search(r"(\d+)月", header[0])
    if m:
        page_month = int(m.group(1))

    day_labels = header[1:]
    weekday_labels = body[0][1:]
    time_rows = body[1:]
    slot_names = [row[0] for row in time_rows]
    slot_values = [row[1:] for row in time_rows]
    messages: List[str] = []
    reserved_success = False
    ok_values = set(job.ok_values)
    resolved_days = resolve_day_sequence(day_labels, page_year, page_month)

    for day_idx, day_txt in enumerate(day_labels):
        if not day_txt or day_idx >= len(weekday_labels) or not weekday_labels[day_idx]:
            continue

        year, month, day = resolved_days[day_idx]
        dt = datetime.strptime(f"{year}{month:02d}{day:02d}", "%Y%m%d")
        holiday = is_holiday_or_weekend(dt, weekday_labels[day_idx])
        values = [slot_values[r][day_idx] for r in range(len(slot_values))]

        if job.facility_kind == "kei":
            if holiday:
                pos = 0
                while pos + 1 < len(values):
                    if values[pos] in ok_values and values[pos + 1] in ok_values:
                        desired1 = 4 if ok_values == {"1"} else int(values[pos])
                        desired2 = 4 if ok_values == {"1"} else int(values[pos + 1])
                        _, count1, notes1 = reserve_slot(client, result_html, day_idx, pos, desired1)
                        _, count2, notes2 = reserve_slot(client, result_html, day_idx, pos + 1, desired2)
                        if count1 > 0 and count2 > 0:
                            lines = [f"{month}月{day}日({weekday_labels[day_idx]})"]
                            lines.append(f"{slot_names[pos].rstrip()} ： {count1 if ok_values != {'1'} else count1 * 4}")
                            lines.extend(notes1)
                            lines.append(f"{slot_names[pos+1].rstrip()} ： {count2 if ok_values != {'1'} else count2 * 4}")
                            lines.extend(notes2)
                            if pos + 2 < len(values) and values[pos + 2] in ok_values:
                                desired3 = 4 if ok_values == {"1"} else int(values[pos + 2])
                                _, count3, notes3 = reserve_slot(client, result_html, day_idx, pos + 2, desired3)
                                if count3 > 0:
                                    lines.append(f"{slot_names[pos+2].rstrip()} ： {count3 if ok_values != {'1'} else count3 * 4}")
                                    lines.extend(notes3)
                            if pos + 3 < len(values) and values[pos + 3] in ok_values:
                                desired4 = 4 if ok_values == {"1"} else int(values[pos + 3])
                                _, count4, notes4 = reserve_slot(client, result_html, day_idx, pos + 3, desired4)
                                if count4 > 0:
                                    lines.append(f"{slot_names[pos+3].rstrip()} ： {count4 if ok_values != {'1'} else count4 * 4}")
                                    lines.extend(notes4)
                            reserved_success = True
                        messages.append("\n".join(lines))
                        pos += 4
                        continue
                    pos += 1
            else:
                if len(values) >= 8 and values[6] in ok_values and values[7] in ok_values:
                    desired1 = 4 if ok_values == {"1"} else int(values[6])
                    desired2 = 4 if ok_values == {"1"} else int(values[7])
                    _, count1, notes1 = reserve_slot(client, result_html, day_idx, 6, desired1)
                    _, count2, notes2 = reserve_slot(client, result_html, day_idx, 7, desired2)
                    if count1 > 0 and count2 > 0:
                        lines = [f"{month}月{day}日({weekday_labels[day_idx]})"]
                        lines.append(f"{slot_names[6].rstrip()} ： {count1 if ok_values != {'1'} else count1 * 4}")
                        lines.extend(notes1)
                        lines.append(f"{slot_names[7].rstrip()} ： {count2 if ok_values != {'1'} else count2 * 4}")
                        lines.extend(notes2)
                        reserved_success = True
                        messages.append("\n".join(lines))
        else:
            if holiday:
                for pos in range(min(3, len(values))):
                    if values[pos] in ok_values:
                        desired = int(values[pos])
                        _, count, notes = reserve_slot(client, result_html, day_idx, pos, desired)
                        if count > 0:
                            lines = [f"{month}月{day}日({weekday_labels[day_idx]})"]
                            lines.append(f"{slot_names[pos].rstrip()} ： {count}")
                            lines.extend(notes)
                            reserved_success = True
                        messages.append("\n".join(lines))
            else:
                if values and values[-1] in ok_values:
                    desired = int(values[-1])
                    _, count, notes = reserve_slot(client, result_html, day_idx, len(values) - 1, desired)
                    if count > 0:
                        lines = [f"{month}月{day}日({weekday_labels[day_idx]})"]
                        lines.append(f"{slot_names[-1].rstrip()} ： {count}")
                        lines.extend(notes)
                        reserved_success = True
                        messages.append("\n".join(lines))

    return messages, reserved_success


def run_job(client: NagoyaReserveClient, job: Job) -> Tuple[List[str], bool]:
    logger.info("job start: %s / %s", job.facility_name, job.sport_name)
    html = client.fetch_search_result(job, TARGET_MONTH, TARGET_DAY)
    pages: List[Tuple[str, Dict]] = []
    for _ in range(3):
        page = parse_page(html)
        pages.append((html, page))
        next_form = page["next_form"]
        next_action = page["next_action"]
        if not next_form or not next_action:
            break
        next_html = client.fetch_next_result(next_form, next_action)
        if not next_html:
            break
        html = next_html

    messages = [f"{job.facility_name} ({job.sport_name})"]
    reserved_success = False
    for page_html, page in pages:
        page_messages, page_reserved_success = process_result_page(client, page_html, page, job)
        messages.extend(page_messages)
        reserved_success = reserved_success or page_reserved_success
    return messages, reserved_success

def run_once() -> Tuple[str, bool]:
    client = NagoyaReserveClient(timeout=20)
    parts = ["\u200B\n予約内容"]
    reserved_success = False
    for job in JOBS:
        try:
            job_parts, job_reserved_success = run_job(client, job)
            parts.extend(job_parts)
            reserved_success = reserved_success or job_reserved_success
        except Exception as e:
            logger.exception("job failed: %s / %s", job.facility_name, job.sport_name)
            parts.append(f"{job.facility_name} ({job.sport_name})\n取得失敗: {e}")
    return "\n".join(x for x in parts if x is not None), reserved_success



def main() -> None:
    discord = Discord(url=DISCORD_URL)
    empty_msg = "\u200B\n予約内容\n天白ＳＣ軽運動室 (卓球全面)\n千種ＳＣ軽運動室 (卓球全面)\n昭和ＳＣ軽運動室 (卓球全面)\n中ＳＣ軽運動室 (卓球全面)\n東ＳＣ軽運動室 (卓球全面)\n天白ＳＣ軽運動室 (卓球)\n上社ＲＲ軽運動室（１） (卓球)\n瑞穂アリーナ第３競技場 (卓球)\n昭和ＳＣ軽運動室 (卓球)\n千種ＳＣ軽運動室 (卓球)\n中ＳＣ軽運動室 (卓球)\n東ＳＣ軽運動室 (卓球)\n天白ＳＣ第２競技場 (卓球)\n昭和ＳＣ第２競技場 (卓球)\n中ＳＣ第２競技場 (卓球)"
    daychange = False
    while True:
        try:
            if date.today().day < 16:
                time.sleep(300)
                continue
            now = datetime.now()
            if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 55):
                message, reserved_success = run_once()
                if message != empty_msg:
                    print(message, flush=True)
                    if reserved_success:
                        discord.post(content=message)
                    
                daychange = True
                #time.sleep(1)
            else:
                time.sleep(1)
                if daychange:
                    daychange = False
                    time.sleep(28800)

        except KeyboardInterrupt:
            sys.exit()
        except Exception:
            logger.exception("main loop error")
            try:
                discord.post(content="エラーが発生しました")
            except Exception:
                logger.exception("failed to notify error to discord")
            #time.sleep(3)


if __name__ == "__main__":
    main()