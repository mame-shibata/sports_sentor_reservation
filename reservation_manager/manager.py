#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local/Tailscale web manager for the six Nagoya reservation scripts."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import traceback
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

PROJECT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
ENV_FILE = PROJECT_DIR / ".env"

def load_env_file() -> None:
    """Load simple KEY=VALUE entries; existing process variables take precedence."""
    if not ENV_FILE.is_file():
        return
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

load_env_file()
DOWNLOADS = PROJECT_DIR
LOG_DIR = APP_DIR / "logs"
DATE_FILE = DOWNLOADS / "reservation_dates.json"
SCHEDULER_STATE_FILE = APP_DIR / "scheduler_state.json"
SCHEDULER_ERROR_LOG = LOG_DIR / "scheduler.log"
PYTHON = Path(os.environ.get("RESERVATION_PYTHON", str(DOWNLOADS / ".venv" / "bin" / "python")))
HOST = os.environ.get("RESERVATION_HOST", "0.0.0.0")
PORT = int(os.environ.get("RESERVATION_PORT", "8765"))
JST = ZoneInfo("Asia/Tokyo")

PROGRAMS: dict[str, dict[str, Any]] = {
    "reserve_select.py": {
        "kind": "指定日自動予約・定期実行",
        "description": "カレンダーで指定した日付のみを対象に空き状況を監視し、条件に合う枠を自動予約します。平日は18時以降、土日祝日は終日を対象とし、3時間以上連続で2台以上空いている枠を判定します。",
        "detail": "起動時に保存済みの日付を読み込みます。日付はダウンロードフォルダの reservation_dates.json に保存され、次回起動時の初期選択にも使われます。",
        "dates": True,
    },
    "16reserve.py": {
        "kind": "自動予約・定期実行",
        "description": "毎月16日以降に、2か月後の1日を基準として対象施設の空きを確認し、条件に合う枠を自動予約します。8:00〜23:55の間に繰り返し動作し、予約結果をDiscordへ通知します。",
        "detail": "Requestsで予約システムへ直接通信する定期実行プログラムです。",
        "dates": False,
    },
    "notice_reserve.py": {
        "kind": "空き状況通知＋指定日自動予約",
        "description": "空き状況の照会結果を通知判定と予約判定で共用する統合版です。選択した日付に該当する空き枠があれば自動予約し、予約した枠は空き通知から除外します。",
        "detail": "カレンダーで日付を選びます。日付を空にして起動すると通知専用、日付を選んで起動すると予約＋通知になります。",
        "dates": True,
    },
    "notice.py": {
        "kind": "空き状況通知・定期実行",
        "description": "複数施設の卓球空き状況を監視し、平日18時以降または土日祝日に、3時間連続で2台以上空いている時間帯をDiscordへ通知します。予約は行いません。",
        "detail": "空き状況の変化を比較して通知し、夜間にDiscordの古いメッセージを整理するBot機能も含みます。",
        "dates": False,
    },
    "one-time_reserve.py": {
        "kind": "自動予約・1回実行",
        "description": "今日から7日後を検索開始日にして複数施設の空き状況を調べ、条件に合う枠を自動予約します。処理とDiscord通知が終わると終了します。",
        "detail": "Requests方式です。継続監視ではなく、1回の一括処理向けです。",
        "dates": False,
    },
    "reserve.py": {
        "kind": "自動予約・定期実行",
        "description": "今日から7日後を検索開始日にして空き状況を調べ、条件に合う枠があれば自動予約します。8:00〜23:55の間、繰り返し処理します。",
        "detail": "Requests方式です。予約成功時にDiscordへ結果を通知します。",
        "dates": False,
    },
}

managed: dict[str, subprocess.Popen] = {}
state_lock = threading.RLock()

HTML = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light"><title>予約プログラム管理</title>
<style>
:root{font-family:system-ui,-apple-system,"Noto Sans JP",sans-serif;color-scheme:dark;background:#10151d;color:#e8edf5}
*{box-sizing:border-box}body{margin:0;background:#10151d;color:#e8edf5}button,input{font:inherit}
header{padding:22px clamp(16px,4vw,42px);background:#182231;border-bottom:1px solid #2b394b;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
h1{font-size:21px;margin:0}h2{font-size:17px;margin:0 0 12px}h3{margin:0;font-size:16px}
main{max-width:1180px;margin:0 auto;padding:24px clamp(14px,3vw,30px) 56px}
.muted{color:#9eabbc;font-size:13px}.section{margin:22px 0}.panel{border:1px solid #2b394b;border-radius:14px;background:#17212e;padding:17px}
.statusbar{display:flex;gap:10px;flex-wrap:wrap}.chip{border:1px solid #3a4a5e;border-radius:999px;padding:5px 10px;color:#cbd5e1;font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}
.card{border:1px solid #2c3a4d;border-radius:14px;background:#17212e;padding:17px;display:flex;flex-direction:column;gap:12px;min-width:0}
.cardtop{display:flex;justify-content:space-between;gap:8px;align-items:flex-start}
.desc{font-size:14px;line-height:1.7;color:#d2dae5}.detail{font-size:13px;line-height:1.65;color:#9eabbc;border-top:1px solid #2b394b;padding-top:10px}
.state{font-size:12px;border-radius:999px;padding:5px 9px;background:#263445;color:#b8c7d9;white-space:nowrap}.state.run{background:#164a39;color:#a8f0cf}.state.stop{background:#293343;color:#b9c2cf}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:auto}
button{border:1px solid #40516a;border-radius:9px;padding:9px 13px;color:#e9f0fa;background:#27364a;cursor:pointer}
button:hover{filter:brightness(1.15)}button.primary{background:#2463a7;border-color:#367fca}button.danger{background:#6b3038;border-color:#99444e}button:disabled{opacity:.45;cursor:not-allowed}
.runningrow{padding:10px 0;border-top:1px solid #2b394b;display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}
#login{max-width:410px;margin:9vh auto;padding:26px}#login input{width:100%;margin:12px 0 14px;padding:12px;border-radius:9px;border:1px solid #42536a;background:#0f1722;color:#fff}
#app{display:block}.small{font-size:12px}.notice{font-size:13px;color:#e8c98c;line-height:1.65}
.modalback{position:fixed;inset:0;background:#000a;display:none;align-items:center;justify-content:center;padding:12px;z-index:5}
.modal{width:min(650px,100%);max-height:94vh;overflow:auto;background:#17212e;border:1px solid #40516a;border-radius:16px;padding:18px}
.modalhead{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px}
.calhead{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:12px 0}
.weekdays,.days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:5px}
.weekdays div{text-align:center;color:#9eabbc;font-size:12px;padding:5px}
.day{padding:9px 2px;min-height:40px;border-radius:8px;background:#202d3d;border:1px solid #314155}
.day.selected{background:#2166a6;border-color:#71b8ff;color:#fff}.day:disabled{opacity:.3;cursor:not-allowed}
.blank{min-height:40px}.selectedlist{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0}.datepill{font-size:12px;background:#24384d;border-radius:7px;padding:5px 8px}
.modalactions{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:16px}
#toast{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);padding:10px 15px;border-radius:10px;background:#283b50;border:1px solid #59708c;display:none;z-index:10}
@media(max-width:520px){header{align-items:flex-start}.panel{padding:14px}.day{min-height:36px;padding:7px 1px}}
</style></head><body>
<header><div><h1>予約プログラム管理</h1><div class="muted">Nagoya facility reservation scripts · Local / Tailscale</div></div></header>
<section id="login" style="display:none"></section>
<main id="app">
<div class="section panel"><h2>接続先</h2><div class="statusbar"><span class="chip">接続先: ブラウザのアドレス欄を参照</span><span class="chip">更新間隔: 5秒</span></div></div>
<div class="section panel"><h2>現在実行中のプログラム</h2><div id="running"><span class="muted">状態を取得しています…</span></div></div>
<div class="section"><h2>プログラム一覧</h2><div class="cards" id="cards"></div></div>
<div class="section panel"><h2>日付設定</h2><div class="muted">reserve_select.py と notice_reserve.py で共有します。reservation_dates.json に保存します。</div><div id="savedDates" class="selectedlist"></div><div class="statusbar"><span id="savedAt" class="chip">読み込み中</span><button onclick="openCalendar(null)">カレンダーを開く</button></div></div>
<div class="section panel"><h2>ログ</h2><div class="muted">各プログラムのエラー出力のみ reservation_manager/logs に保存します。</div><div id="logs" class="small muted" style="margin-top:8px">ログは各プログラムカードの「エラー」で確認できます。</div></div>
</main>
<div class="modalback" id="modalback"><div class="modal"><div class="modalhead"><div><h2 id="modalTitle">予約日を選択</h2><div id="modalDesc" class="muted"></div></div><button onclick="closeCalendar()">閉じる</button></div>
<div class="calhead"><button id="prevMonth" onclick="shiftMonth(-1)">前月</button><h3 id="monthTitle"></h3><button onclick="shiftMonth(1)">翌月</button></div>
<div class="weekdays"><div>日</div><div>月</div><div>火</div><div>水</div><div>木</div><div>金</div><div>土</div></div><div id="days" class="days"></div>
<div class="selectedlist" id="modalSelected"></div><div id="saveStatus" class="muted"></div>
<div class="modalactions"><button onclick="clearDates()">選択をすべて解除</button><div style="display:flex;gap:8px;flex-wrap:wrap"><button onclick="closeCalendar()">キャンセル</button><button id="notifyOnly" onclick="startActive(true)" style="display:none">通知専用で起動</button><button class="primary" id="startChosen" onclick="confirmCalendar()">確定して保存</button></div></div>
</div></div><div id="toast"></div>
<script>
var programs = [
{name:"reserve_select.py",kind:"指定日自動予約・定期実行",desc:"カレンダーで指定した日付のみを監視し、平日18時以降・土日祝日に3時間以上連続で2台以上空く枠があれば自動予約します。",detail:"日付は保存され、次回起動時に初期選択されます。対象日が近づくとリストから除外します。"},
{name:"16reserve.py",kind:"自動予約・定期実行",desc:"2か月後の1日を基準に複数施設を検索し、毎月16日以降、8:00〜23:55の間に空き枠を自動予約します。",detail:"Requests方式。毎月16日に管理サイトから自動起動します。"},
{name:"notice_reserve.py",kind:"通知＋指定日自動予約",desc:"同じ空き状況データを通知と予約に使う統合版です。選択した日付で条件に合う空きがあれば自動予約し、予約枠は通知から除外します。",detail:"カレンダーで日付を複数選択。未選択で通知専用、選択ありで予約＋通知。"},
{name:"notice.py",kind:"空き状況通知・定期実行",desc:"平日18時以降・土日祝日の空きを監視し、3時間連続で2台以上空いている枠をDiscordへ通知します。予約はしません。",detail:"Requests方式。通知内容の変化を比較し、Discordの古いメッセージを整理するBot機能も含みます。"},
{name:"one-time_reserve.py",kind:"自動予約・1回実行",desc:"今日から7日後を検索開始日にして複数施設の空きを確認し、条件に合う枠を自動予約して終了します。",detail:"Requests方式。起動時に1回の一括処理を行います。"},
{name:"reserve.py",kind:"自動予約・定期実行",desc:"今日から7日後を基準に空き状況を調べ、条件に合う枠があれば予約します。8:00〜23:55の間、繰り返します。",detail:"Requests方式。予約成功時にDiscordへ通知します。"}
];
var dates=[], draftDates=[], activeName=null, calMonth=new Date(new Date().getFullYear(),new Date().getMonth(),1), statuses={};
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
function toast(s){var e=document.getElementById("toast");e.textContent=s;e.style.display="block";setTimeout(function(){e.style.display="none"},2500)}
async function api(path,body){var opt={method:body===undefined?"GET":"POST",headers:{}};if(body!==undefined){opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(body)}var r=await fetch(path,opt);var d={};try{d=await r.json()}catch(e){}if(!r.ok||d.ok===false)throw Error(d.error||("HTTP "+r.status));return d}
function showApp(){document.getElementById("app").style.display="block"}
function dateIso(y,m,d){return y+"-"+String(m).padStart(2,"0")+"-"+String(d).padStart(2,"0")}
function pretty(iso){var a=iso.split("-").map(Number);return a[0]+"/"+a[1]+"/"+a[2]}
async function saveDates(values){var d=await api("/api/dates",{dates:values});dates=d.dates;document.getElementById("saveStatus").textContent="保存済み（reservation_dates.json を上書き）";renderSaved();return d}
function renderSaved(){var e=document.getElementById("savedDates");e.innerHTML=dates.length?dates.map(x=>'<span class="datepill">'+esc(pretty(x))+'</span>').join(""):'<span class="muted">日付は未選択</span>'}
function renderCards(){var target=document.getElementById("cards");target.innerHTML=programs.map(p=>{var s=statuses[p.name]||[],running=s.length>0,dateSensitive=p.name==="reserve_select.py"||p.name==="notice_reserve.py";var launch=dateSensitive?'<button class="primary" data-action="calendar" data-name="'+p.name+'">カレンダー</button>':'<button class="primary" data-action="start" data-name="'+p.name+'">起動</button>';var stop=running?'<button class="danger" data-action="stop" data-name="'+p.name+'">停止</button>':'';return '<article class="card"><div class="cardtop"><div><h3>'+esc(p.name)+'</h3></div><span class="state '+(running?'run':'stop')+'">'+(running?'実行中 ('+s.length+')':'停止中')+'</span></div><div class="chip">'+esc(p.kind)+'</div><div class="desc">'+esc(p.desc)+'</div><div class="detail">'+esc(p.detail)+'</div><div class="actions">'+launch+stop+'<button data-action="log" data-name="'+p.name+'">エラーログ</button></div></article>'}).join("");target.querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click",()=>{var a=b.dataset.action,n=b.dataset.name;if(a==="calendar")openCalendar(n);if(a==="start")startProgram(n);if(a==="stop")stopProgram(n);if(a==="log")showLog(n)}))}
function renderRunning(){var e=document.getElementById("running"),all=[];programs.forEach(p=>(statuses[p.name]||[]).forEach(x=>all.push({name:p.name,pid:x.pid,managed:x.managed})));if(!all.length){e.innerHTML='<span class="muted">対象プログラムは現在実行されていません。</span>';return}e.innerHTML=all.map(x=>'<div class="runningrow"><div><strong>'+esc(x.name)+'</strong><div class="muted">PID '+x.pid+' · '+(x.managed?'この管理画面から起動':'外部から起動')+'</div></div><button class="danger" data-action="stop" data-name="'+x.name+'">停止</button></div>').join("");e.querySelectorAll("[data-action=stop]").forEach(b=>b.addEventListener("click",()=>stopProgram(b.dataset.name)))}
async function refresh(){try{var d=await api("/api/status");statuses=d.programs||{};dates=d.dates||dates;document.getElementById("savedAt").textContent=d.updated_at?"保存日時 "+d.updated_at:"日付ファイル未作成";renderCards();renderRunning();renderSaved()}catch(e){}}
function openCalendar(name){activeName=name;draftDates=dates.slice();var minMonth=new Date(new Date().getFullYear(),new Date().getMonth(),1);calMonth=new Date(minMonth.getTime());var todayIso=dateIso(new Date().getFullYear(),new Date().getMonth()+1,new Date().getDate());var nextDate=draftDates.filter(function(x){return x>=todayIso}).sort()[0];if(nextDate){var a=nextDate.split("-").map(Number);var savedMonth=new Date(a[0],a[1]-1,1);if(savedMonth>=minMonth)calMonth=savedMonth}document.getElementById("modalTitle").textContent=name?name+" の起動前日付選択":"予約日付の設定";document.getElementById("modalDesc").textContent=name==="reserve_select.py"?"対象日を選択してください。1日以上必要です。":name==="notice_reserve.py"?"日付を選ぶと予約＋通知、選択なしなら通知専用で起動します。":"選択内容は2つの指定日対応プログラムで共有します。";document.getElementById("notifyOnly").style.display=name==="notice_reserve.py"?"inline-block":"none";document.getElementById("startChosen").textContent=name?"起動":"日付を確定して保存";document.getElementById("startChosen").style.display="inline-block";document.getElementById("saveStatus").textContent="";document.getElementById("modalback").style.display="flex";renderCalendar()}
function closeCalendar(){document.getElementById("modalback").style.display="none";activeName=null}
function shiftMonth(n){var minMonth=new Date(new Date().getFullYear(),new Date().getMonth(),1);calMonth.setMonth(calMonth.getMonth()+n);if(calMonth<minMonth)calMonth=minMonth;renderCalendar()}
function renderCalendar(){var minMonth=new Date(new Date().getFullYear(),new Date().getMonth(),1);if(calMonth<minMonth)calMonth=minMonth;document.getElementById("prevMonth").disabled=calMonth<=minMonth;var y=calMonth.getFullYear(),m=calMonth.getMonth(),today=new Date();today.setHours(0,0,0,0);document.getElementById("monthTitle").textContent=y+"年 "+(m+1)+"月";var first=new Date(y,m,1).getDay(),last=new Date(y,m+1,0).getDate(),html="";for(var i=0;i<first;i++){html+='<div class="blank"></div>'}for(var d=1;d<=last;d++){var iso=dateIso(y,m+1,d),dt=new Date(y,m,d),old=dt<today,sel=draftDates.indexOf(iso)>=0;html+='<button class="day '+(sel?"selected":"")+'" data-date="'+iso+'" '+(old?"disabled":"")+'>'+d+'</button>'}document.getElementById("days").innerHTML=html;document.querySelectorAll("#days [data-date]").forEach(b=>b.addEventListener("click",()=>toggleDate(b.dataset.date)));document.getElementById("modalSelected").innerHTML=draftDates.length?draftDates.map(x=>'<span class="datepill">'+esc(pretty(x))+'</span>').join(""):'<span class="muted">未選択</span>';updateNoticeReserveButtons()}
function updateNoticeReserveButtons(){var start=document.getElementById("startChosen"),notify=document.getElementById("notifyOnly");if(activeName!=="notice_reserve.py"){start.disabled=false;start.classList.add("primary");notify.disabled=false;notify.classList.add("primary");return}var hasDates=draftDates.length>0;start.disabled=!hasDates;notify.disabled=hasDates;start.classList.toggle("primary",hasDates);notify.classList.toggle("primary",!hasDates)}
async function toggleDate(iso){if(draftDates.includes(iso))draftDates=draftDates.filter(x=>x!==iso);else draftDates=draftDates.concat([iso]).sort();renderCalendar()}
async function clearDates(){draftDates=[];renderCalendar()}
async function startActive(notifyOnly){if(!activeName)return;try{var n=activeName;if(!notifyOnly){if(n==="reserve_select.py"&&!draftDates.length){toast("reserve_select は日付を1日以上選択してください");return}await saveDates(draftDates)}await api("/api/start",{name:n,notify_only:!!notifyOnly});closeCalendar();toast(n+" を起動しました");await refresh()}catch(e){toast(e.message)}}
async function confirmCalendar(){try{if(activeName){await startActive(false);return}await saveDates(draftDates);closeCalendar();toast("日付を保存しました")}catch(e){toast(e.message)}}
async function startProgram(name){if(!confirm(name+" を起動します。予約処理が実行される可能性があります。よろしいですか？"))return;try{await api("/api/start",{name:name});toast(name+" を起動しました");await refresh()}catch(e){toast(e.message)}}
async function stopProgram(name){if(!confirm(name+" を停止しますか？"))return;try{var d=await api("/api/stop",{name:name});toast(d.stopped+" プロセスに停止信号を送信しました");await refresh()}catch(e){toast(e.message)}}
async function showLog(name){try{var r=await fetch("/api/log?name="+encodeURIComponent(name));if(!r.ok)throw Error("ログを取得できません");var d=await r.json(),text=d.lines||"ログはまだありません",w=window.open("","_blank");if(!w){toast("ポップアップを許可してください");return}w.document.write("<pre style='white-space:pre-wrap;overflow-wrap:anywhere;font:13px monospace;padding:16px;background:#10151d;color:#e8edf5'>"+esc(text)+"</pre>");w.document.title=name+" log"}catch(e){toast(e.message)}}
(async function init(){showApp();await refresh()})();setInterval(function(){refresh()},5000);
</script></body></html>"""


def ensure_storage() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if not DATE_FILE.exists():
        write_dates([])


def write_dates(values: list[str]) -> dict[str, Any]:
    clean = sorted(set(values))
    payload = {
        "dates": clean,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    tmp = DATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(DATE_FILE)
    return payload


def read_dates() -> dict[str, Any]:
    try:
        return json.loads(DATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return write_dates([])


def find_script_processes(name: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    proc_root = Path("/proc")
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            raw = (entry / "cmdline").read_bytes()
            args = [x.decode("utf-8", "replace") for x in raw.split(b"\0") if x]
            if not any(Path(arg).name == name for arg in args):
                continue
            managed_flag = False
            with state_lock:
                p = managed.get(name)
                if p is not None and p.pid == pid and p.poll() is None:
                    managed_flag = True
            found.append({"pid": pid, "managed": managed_flag, "command": " ".join(args[:3])})
        except (OSError, PermissionError, ProcessLookupError):
            continue
    return sorted(found, key=lambda x: x["pid"])


def get_status() -> dict[str, Any]:
    programs: dict[str, list[dict[str, Any]]] = {name: [] for name in PROGRAMS}
    managed_pids: dict[str, set[int]] = {}
    with state_lock:
        for name, proc in managed.items():
            if proc.poll() is None:
                managed_pids.setdefault(name, set()).add(proc.pid)
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            args = [x.decode("utf-8", "replace") for x in (entry / "cmdline").read_bytes().split(bytes([0])) if x]
            for name in PROGRAMS:
                if any(Path(arg).name == name for arg in args):
                    programs[name].append({"pid": pid, "managed": pid in managed_pids.get(name, set())})
        except (OSError, PermissionError, ProcessLookupError):
            continue
    for items in programs.values():
        items.sort(key=lambda x: x["pid"])
    saved = read_dates()
    return {"programs": programs, "dates": saved.get("dates", []), "updated_at": saved.get("updated_at")}


scheduler_lock = threading.Lock()


def load_scheduler_state() -> dict[str, Any]:
    try:
        data = json.loads(SCHEDULER_STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_scheduler_state(data: dict[str, Any]) -> None:
    tmp = SCHEDULER_STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SCHEDULER_STATE_FILE)


def append_scheduler_error(message: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(JST).isoformat(timespec="seconds")
    with SCHEDULER_ERROR_LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] {message}\n")


def launch_program_process(name: str, notify_only: bool = False) -> int:
    if name not in PROGRAMS:
        raise ValueError(f"対象プログラムが不正です: {name}")
    existing = find_script_processes(name)
    if existing:
        raise RuntimeError(f"{name} は既に実行中です (PID {existing[0]['pid']})")

    script_path = DOWNLOADS / name
    if not script_path.is_file() or not PYTHON.is_file():
        raise FileNotFoundError("スクリプトまたは仮想環境Pythonが見つかりません")

    stdin_payload: bytes | None = None
    if PROGRAMS[name]["dates"]:
        saved = read_dates()
        chosen = saved.get("dates", [])
        if name == "notice_reserve.py" and notify_only:
            chosen = []
        if name == "reserve_select.py" and not chosen:
            raise ValueError("reserve_select は保存済みの日付を1日以上必要とします")
        tokens = [datetime.strptime(x, "%Y-%m-%d").strftime("%m%d") for x in chosen]
        stdin_payload = (" ".join(tokens) + "\n").encode("utf-8")

    log_path = LOG_DIR / (name + ".log")
    with log_path.open("wb") as error_log:
        process = subprocess.Popen(
            [str(PYTHON), "-u", str(script_path)],
            cwd=str(DOWNLOADS),
            stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=error_log,
            start_new_session=True,
            close_fds=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )

    with state_lock:
        managed[name] = process

    if stdin_payload is not None and process.stdin is not None:
        try:
            process.stdin.write(stdin_payload)
            process.stdin.flush()
        finally:
            process.stdin.close()
    return process.pid


def signal_process_stop(info: dict[str, Any]) -> None:
    pid = int(info["pid"])
    try:
        if info.get("managed"):
            os.killpg(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def stop_program_set(names: list[str], timeout_seconds: float = 15.0) -> dict[str, list[dict[str, Any]]]:
    targets: dict[int, dict[str, Any]] = {}
    for name in names:
        for info in find_script_processes(name):
            targets[int(info["pid"])] = info
    for info in targets.values():
        signal_process_stop(info)

    deadline = time.monotonic() + timeout_seconds
    while True:
        remaining = {name: find_script_processes(name) for name in names}
        remaining = {name: items for name, items in remaining.items() if items}
        if not remaining or time.monotonic() >= deadline:
            return remaining
        time.sleep(0.25)


def monthly_scheduler() -> None:
    while True:
        try:
            now = datetime.now(JST)
            month_key = now.strftime("%Y-%m")
            with scheduler_lock:
                state = load_scheduler_state()

                if now.day == 16 and state.get("last_16") != month_key:
                    # Persist first so a manager restart cannot repeat the switch.
                    state["last_16"] = month_key
                    save_scheduler_state(state)

                    remaining = stop_program_set(list(PROGRAMS.keys()))
                    if remaining:
                        raise RuntimeError(
                            "16日切替: 停止を確認できないプログラムが残っています: "
                            + ", ".join(remaining.keys())
                        )
                    launch_program_process("16reserve.py")

                elif now.day == 17 and state.get("last_17") != month_key:
                    running_16 = find_script_processes("16reserve.py")
                    state["last_17"] = month_key
                    save_scheduler_state(state)
                    if running_16:
                        remaining = stop_program_set(["16reserve.py"])
                        if remaining:
                            raise RuntimeError("17日切替: 16reserve.py を停止できませんでした")
                        if not find_script_processes("reserve_select.py"):
                            launch_program_process("reserve_select.py")
        except Exception:
            try:
                append_scheduler_error(traceback.format_exc())
            except Exception:
                pass
        time.sleep(5)


class Handler(BaseHTTPRequestHandler):
    server_version = "ReservationManager/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:
        # Request logs are kept quiet; script logs live under APP_DIR/logs.
        return

    def send_json(self, code: int, data: dict[str, Any], extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def read_body(self) -> dict[str, Any]:
        size = int(self.headers.get("Content-Length", "0"))
        if size < 0 or size > 100_000:
            raise ValueError("リクエストサイズが不正です")
        raw = self.rfile.read(size)
        value = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(value, dict):
            raise ValueError("JSON object が必要です")
        return value

    def origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return False
        host = self.headers.get("Host", "")
        return origin in (f"http://{host}", f"https://{host}")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            raw = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/status":
            self.send_json(200, get_status())
            return
        if path == "/api/log":
            name = urlparse(self.path).query
            # Accept only a fixed program basename, not an arbitrary path.
            from urllib.parse import parse_qs
            q = parse_qs(name)
            file_name = q.get("name", [""])[0]
            if file_name not in PROGRAMS:
                self.send_json(400, {"ok": False, "error": "対象プログラムが不正です"})
                return
            log_path = LOG_DIR / (file_name + ".log")
            try:
                lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-150:]
                content = "\n".join(lines)
            except OSError:
                content = "ログはまだありません。"
            self.send_json(200, {"lines": content})
            return
        self.send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            data = self.read_body()
        except Exception as e:
            self.send_json(400, {"ok": False, "error": str(e)})
            return

        if not self.origin_ok():
            self.send_json(403, {"ok": False, "error": "Origin check failed"})
            return

        if path == "/api/dates":
            values = data.get("dates", [])
            if not isinstance(values, list) or len(values) > 180:
                self.send_json(400, {"ok": False, "error": "日付リストが不正です"})
                return
            clean: list[str] = []
            today = date.today()
            for item in values:
                if not isinstance(item, str):
                    self.send_json(400, {"ok": False, "error": "日付形式が不正です"})
                    return
                try:
                    d = date.fromisoformat(item)
                except ValueError:
                    self.send_json(400, {"ok": False, "error": f"不正な日付: {item}"})
                    return
                if d < today or d.year > today.year + 1:
                    self.send_json(400, {"ok": False, "error": "過去日または1年以上先の日付は選択できません"})
                    return
                clean.append(d.isoformat())
            saved = write_dates(clean)
            self.send_json(200, {"ok": True, **saved})
            return

        if path == "/api/start":
            name = str(data.get("name", ""))
            if name not in PROGRAMS:
                self.send_json(400, {"ok": False, "error": "対象プログラムが不正です"})
                return
            try:
                pid = launch_program_process(name, notify_only=bool(data.get("notify_only")))
                self.send_json(200, {"ok": True, "pid": pid})
            except ValueError as e:
                self.send_json(400, {"ok": False, "error": str(e)})
            except RuntimeError as e:
                self.send_json(409, {"ok": False, "error": str(e)})
            except Exception as e:
                self.send_json(500, {"ok": False, "error": f"起動に失敗しました: {e}"})
            return

        if path == "/api/stop":
            name = str(data.get("name", ""))
            if name not in PROGRAMS:
                self.send_json(400, {"ok": False, "error": "対象プログラムが不正です"})
                return
            procs = find_script_processes(name)
            stopped = 0
            for info in procs:
                pid = info["pid"]
                try:
                    if info["managed"]:
                        try:
                            os.killpg(pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                    else:
                        os.kill(pid, signal.SIGTERM)
                    stopped += 1
                except ProcessLookupError:
                    pass
                except PermissionError:
                    self.send_json(403, {"ok": False, "error": f"PID {pid} を停止する権限がありません"})
                    return
            self.send_json(200, {"ok": True, "stopped": stopped})
            return

        self.send_json(404, {"ok": False, "error": "Not found"})


def main() -> None:
    ensure_storage()
    scheduler = threading.Thread(target=monthly_scheduler, name="monthly-scheduler", daemon=True)
    scheduler.start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"Reservation manager listening on http://0.0.0.0:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
