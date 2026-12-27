#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
notice_reserve.py

正常動作している reserve_select.py の空き判定・予約処理を使って、
1周の取得結果で「通知判定」と「指定日付の予約」を同時に行う。

考え方:
  1. reserve_select.py と同じ照会ページを1回だけ取得
  2. そのページで通知用の空き判定を1回だけ行う
  3. その空き判定で見つかった枠が指定日付なら、その場で予約
  4. 予約できた枠は通知から除外

使い方:
  python3 notice_reserve.py

最初の入力:
  - 空Enter        -> 通知のみ
  - 例: 0528 0601 -> 予約 + 通知
"""
from __future__ import annotations

import sys
import time
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional, Set, Tuple

from discordwebhook import Discord

import notice as notice_mod
import reserve_select as reserve_mod

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# 今日から2週間表示を最大7ページ見る
SCAN_PAGE_COUNT_ALL_DAYS = 7

# facility_name, yyyy-mm-dd, normalized slot label
NoticeKey = Tuple[str, str, str]
GroupKey = Tuple[date, str, int, int]
Groups = Dict[str, Dict[GroupKey, List[str]]]


@dataclass(frozen=True)
class Facility:
    name: str
    kind: str


FACILITIES: List[Facility] = [Facility(f.name, f.kind) for f in notice_mod.FACILITIES]


def normalize_text(s: str) -> str:
    return reserve_mod.normalize_text(s)


def make_notice_key(facility_name: str, target_date: date, slot_label: str) -> NoticeKey:
    return (facility_name, target_date.isoformat(), normalize_text(slot_label))


def parse_optional_search_plan(raw: str) -> Optional[reserve_mod.SearchPlan]:
    """空なら通知のみ。mmdd があれば reserve_select.py と同じ SearchPlan を作る。"""
    raw = raw.strip()
    if not raw:
        return None

    today = date.today()
    tokens = [tok for tok in raw.split() if tok]
    parsed = sorted({reserve_mod.infer_date_from_mmdd(tok, today) for tok in tokens})
    if not parsed:
        raise ValueError("日付が1つもありません")

    rebuild = getattr(reserve_mod, "rebuild_search_plan", None)
    if callable(rebuild):
        return rebuild(parsed)

    earliest = parsed[0]
    latest = parsed[-1]
    return reserve_mod.SearchPlan(
        target_dates=tuple(parsed),
        target_date_set=set(parsed),
        earliest=earliest,
        latest=latest,
        page_count=(latest - earliest).days // 14 + 1,
    )


def ask_optional_search_plan() -> Optional[reserve_mod.SearchPlan]:
    while True:
        raw = input(
            "予約したい日付を mmdd 形式でスペース区切りで入力してください\n"
            "何も入力せずEnterなら通知のみで起動します : "
        )
        try:
            plan = parse_optional_search_plan(raw)
            if plan is None:
                print("通知のみモードで起動します。")
                return None
            print("予約対象日:", " ".join(d.strftime("%Y/%m/%d") for d in plan.target_dates))
            print("照会開始日:", plan.earliest.strftime("%Y/%m/%d"))
            print(f"確認する結果ページ数: {plan.page_count}")
            return plan
        except Exception as e:
            print(f"入力エラー: {e}")
            print("例: 0528 0601")


def rebuild_search_plan(target_dates) -> reserve_mod.SearchPlan:
    rebuild = getattr(reserve_mod, "rebuild_search_plan", None)
    if callable(rebuild):
        return rebuild(target_dates)

    parsed = tuple(sorted(set(target_dates)))
    if not parsed:
        return reserve_mod.SearchPlan(
            target_dates=tuple(),
            target_date_set=set(),
            earliest=date.max,
            latest=date.max,
            page_count=0,
        )
    earliest = parsed[0]
    latest = parsed[-1]
    return reserve_mod.SearchPlan(
        target_dates=parsed,
        target_date_set=set(parsed),
        earliest=earliest,
        latest=latest,
        page_count=(latest - earliest).days // 14 + 1,
    )


def drop_dates_within_two_days(plan: reserve_mod.SearchPlan, today: Optional[date] = None):
    drop_func = getattr(reserve_mod, "drop_dates_within_two_days", None)
    if callable(drop_func):
        return drop_func(plan, today)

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
    prune = getattr(reserve_mod, "is_prune_time", None)
    if callable(prune):
        return prune(now)
    daily = getattr(reserve_mod, "is_daily_prune_time", None)
    if callable(daily):
        return daily(now)
    now = now or datetime.now()
    return now.hour < 8 or (now.hour == 23 and now.minute >= 58)


def fetch_pages_for_job(client: reserve_mod.NagoyaReserveClient, job: reserve_mod.Job) -> List[Tuple[str, Dict]]:
    """予約用の照会HTMLを1回取得し、その同じページ群を通知にも使う。"""
    current_html = client.fetch_search_result(job, date.today())
    pages: List[Tuple[str, Dict]] = []

    for page_index in range(SCAN_PAGE_COUNT_ALL_DAYS):
        page = reserve_mod.parse_page(current_html)
        pages.append((current_html, page))

        if page_index == SCAN_PAGE_COUNT_ALL_DAYS - 1:
            break
        next_form = page["next_form"]
        next_action = page["next_action"]
        if not next_form or not next_action:
            break
        next_html = client.fetch_next_result(next_form, next_action)
        if not next_html:
            break
        current_html = next_html

    return pages


def add_grouped_line(
    groups: Groups,
    facility_name: str,
    target_date: date,
    weekday: str,
    month: int,
    day: int,
    line: str,
) -> None:
    facility_group = groups.setdefault(facility_name, {})
    key = (target_date, weekday, month, day)
    lines = facility_group.setdefault(key, [])
    if line not in lines:
        lines.append(line)


def parse_reserved_label(line: str) -> str:
    """reserve_select.py の予約結果行から時間帯ラベルだけ取り出す。"""
    if " ： " in line:
        return line.split(" ： ", 1)[0].strip()
    if ":" in line:
        return line.split(":", 1)[0].strip()
    return line.strip()


def reserve_window_with_keys(
    client: reserve_mod.NagoyaReserveClient,
    result_html: str,
    day_idx: int,
    window: List[reserve_mod.SlotInfo],
    job: reserve_mod.Job,
    current_date: date,
) -> Tuple[List[str], Set[NoticeKey], bool]:
    """reserve_select.py の予約処理を使い、予約できた枠の通知抑制キーも作る。"""
    try:
        _status, reserve_lines, reserved_success = reserve_mod.reserve_three_hour_window(
            client, result_html, day_idx, window, job
        )
    except TypeError:
        _status, reserve_lines, reserved_success = reserve_mod.reserve_three_hour_window(
            client, result_html, day_idx, window
        )

    keys: Set[NoticeKey] = set()
    if reserved_success:
        for line in reserve_lines:
            label = parse_reserved_label(line)
            if label:
                keys.add(make_notice_key(job.facility_name, current_date, label))

    return reserve_lines, keys, reserved_success


def process_page_notice_and_reserve(
    client: reserve_mod.NagoyaReserveClient,
    result_html: str,
    page: Dict,
    job: reserve_mod.Job,
    plan: Optional[reserve_mod.SearchPlan],
    suppressed_keys: Set[NoticeKey],
    notice_groups: Groups,
    reserve_groups: Groups,
) -> Tuple[Set[NoticeKey], bool]:
    """
    1ページ内で空き判定を1回だけ行う。

    - 通知用空き判定: reserve_mod.find_qualifying_windows()
    - その空き枠が指定日付なら同じ window で予約
    - 予約成功した枠は通知に入れない
    """
    header = page["header"]
    body = page["body"]
    page_month = page["base_month"]
    page_year = page["base_year"]

    if len(header) < 2 or len(body) < 2:
        return set(), False

    m = re.search(r"(\d+)月", header[0])
    if m:
        page_month = int(m.group(1))

    day_labels = header[1:]
    weekday_labels = body[0][1:]
    time_rows = body[1:]
    resolved_days = reserve_mod.resolve_day_sequence(day_labels, page_year, page_month)

    newly_reserved: Set[NoticeKey] = set()
    reserved_success = False

    for day_idx, day_txt in enumerate(day_labels):
        if not day_txt or day_idx >= len(weekday_labels) or not weekday_labels[day_idx]:
            continue

        year, month, day = resolved_days[day_idx]
        if day <= 0:
            continue

        target_date = date(year, month, day)
        weekday = weekday_labels[day_idx]
        dt = datetime.strptime(f"{year}{month:02d}{day:02d}", "%Y%m%d")
        holiday = reserve_mod.is_holiday_or_weekend(dt, weekday)

        slot_infos = reserve_mod.build_slot_infos(time_rows, day_idx)
        windows = reserve_mod.find_qualifying_windows(slot_infos, holiday)
        if not windows:
            continue

        for window in windows:
            reserved_keys_for_window: Set[NoticeKey] = set()

            # 通知空き判定に成功した window が指定日付なら、ここで予約する。
            if plan is not None and target_date in plan.target_date_set:
                # 既にこの実行内で予約済みの枠だけの window はスキップ
                known = suppressed_keys | newly_reserved
                if not all(make_notice_key(job.facility_name, target_date, slot.label) in known for slot in window):
                    reserve_lines, keys, ok = reserve_window_with_keys(
                        client, result_html, day_idx, window, job, target_date
                    )
                    newly_reserved.update(keys)
                    reserved_keys_for_window.update(keys)
                    reserved_success = reserved_success or ok

                    for line in reserve_lines:
                        add_grouped_line(
                            reserve_groups,
                            f"{job.facility_name} ({job.sport_name})",
                            target_date,
                            weekday,
                            month,
                            day,
                            line,
                        )

            # 通知文作成。予約できた枠と既存 suppress 枠は通知から除外する。
            for slot in window:
                key = make_notice_key(job.facility_name, target_date, slot.label)
                if key in suppressed_keys or key in newly_reserved or key in reserved_keys_for_window:
                    continue
                if slot.available_count < reserve_mod.MIN_AVAILABLE_COUNT:
                    continue
                add_grouped_line(
                    notice_groups,
                    job.facility_name,
                    target_date,
                    weekday,
                    month,
                    day,
                    f"{slot.label} ： {slot.available_count}",
                )

    return newly_reserved, reserved_success


def format_groups(title: str, groups: Groups) -> str:
    parts: List[str] = ["\u200B", title]
    for facility_name, date_groups in groups.items():
        if not date_groups:
            continue
        parts.append(facility_name)
        for key in sorted(date_groups.keys(), key=lambda x: x[0]):
            _target_date, weekday, month, day = key
            lines = date_groups[key]
            if not lines:
                continue
            parts.append(f"{month}月{day}日({weekday})")
            parts.extend(lines)
    return "\n".join(parts)


def build_empty_notice_message() -> str:
    return "\u200B\n平日夜間及び土日祝日で、３時間連続で２台以上空いている時間帯を表示"


def build_empty_reserve_message() -> str:
    return "\u200B\n予約内容"


def run_once_combined(
    plan: Optional[reserve_mod.SearchPlan],
    suppressed_keys: Set[NoticeKey],
) -> Tuple[str, str, Set[NoticeKey], bool, bool]:
    """1周で取得した同じHTMLから通知判定と予約を同時処理する。"""
    client = reserve_mod.NagoyaReserveClient(timeout=20)

    notice_groups: Groups = {}
    reserve_groups: Groups = {}
    newly_reserved_all: Set[NoticeKey] = set()
    reserved_success = False
    success = True

    for job in reserve_mod.JOBS:
        try:
            logger.info("combined scan start: %s / %s", job.facility_name, job.sport_name)
            pages = fetch_pages_for_job(client, job)
            for result_html, page in pages:
                newly_reserved, ok = process_page_notice_and_reserve(
                    client,
                    result_html,
                    page,
                    job,
                    plan,
                    suppressed_keys | newly_reserved_all,
                    notice_groups,
                    reserve_groups,
                )
                newly_reserved_all.update(newly_reserved)
                reserved_success = reserved_success or ok
        except Exception as e:
            logger.exception("combined scan failed: %s / %s", job.facility_name, job.sport_name)
            success = False
            today = date.today()
            add_grouped_line(
                notice_groups,
                job.facility_name,
                today,
                "",
                today.month,
                today.day,
                f"取得失敗: {e}",
            )

    notice_msg = format_groups("平日夜間及び土日祝日で、３時間連続で２台以上空いている時間帯を表示", notice_groups)
    reserve_msg = format_groups("予約内容", reserve_groups)
    return notice_msg, reserve_msg, newly_reserved_all, reserved_success, success


def main() -> None:
    plan = ask_optional_search_plan()
    discord = Discord(url=notice_mod.DISCORD_URL)

    suppressed_keys: Set[NoticeKey] = set()
    last_notice_message = ""
    error_state = False
    daychange = False
    last_prune_date: Optional[date] = None

    while True:
        try:
            now = datetime.now()

            # 23:58以降〜8:00前に、毎日1回だけ予約用の照会リストを整理する。
            if plan is not None and is_prune_time(now) and last_prune_date != now.date():
                plan, dropped = drop_dates_within_two_days(plan, now.date())
                last_prune_date = now.date()
                if dropped:
                    print("照会リストから削除: " + " ".join(d.strftime("%Y/%m/%d") for d in dropped), flush=True)
                if plan.target_dates:
                    print("残りの予約対象日: " + " ".join(d.strftime("%Y/%m/%d") for d in plan.target_dates), flush=True)
                else:
                    print("予約対象日がなくなりました。予約はスキップして通知のみ継続します。", flush=True)
                    discord.post(content="予約対象日がなくなりました。予約はスキップして通知のみ継続します。")

            if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 55):
                notice_msg, reserve_msg, newly_reserved, reserved_success, success = run_once_combined(plan, suppressed_keys)

                if newly_reserved:
                    suppressed_keys.update(newly_reserved)

                if error_state:
                    discord.post(content="復旧しました")
                    error_state = False

                if reserve_msg != build_empty_reserve_message():
                    print(reserve_msg, flush=True)
                    if reserved_success:
                        discord.post(content=reserve_msg)

                if notice_msg != build_empty_notice_message() and notice_msg != last_notice_message:
                    print(notice_msg, flush=True)
                    if success:
                        discord.post(content=notice_msg)
                    last_notice_message = notice_msg

                daychange = True
                #time.sleep(1)
            else:
                time.sleep(5)
                if daychange:
                    daychange = False
                    try:
                        bot = notice_mod.create_bot()
                        bot.run(notice_mod.TOKEN)
                    except Exception:
                        logger.exception("discord cleanup bot failed")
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
            time.sleep(5)


if __name__ == "__main__":
    main()