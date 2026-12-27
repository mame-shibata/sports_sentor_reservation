
# 実行時間２分半

error = 0
daychange = 0
last_time = ""
import os
from pathlib import Path
import sys
import traceback
import subprocess
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.select import Select
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from bs4 import BeautifulSoup
from discordwebhook import Discord
import numpy
import jpholiday
import time
from datetime import date, datetime
today = date.today()

# 日付の設定
z_day = str(today.day).zfill(2)      # 前ゼロを付ける

# 月の設定
z_month = str(today.month).zfill(2)  # 前ゼロを付ける

# 年の設定
year = today.year

# Discor通知の設定
discord = Discord(url=os.environ["DISCORD_WEBHOOK_URL"])
# 操作するブラウザ
options = Options()
# Chromium(121.0.6158.0) を指定
chrome_binary = os.environ.get("CHROME_BINARY")
if chrome_binary:
    options.binary_location = chrome_binary
options.page_load_strategy = "eager"                    # HTMLの取得だけを待つ
options.add_argument("--headless=new")                  # バッググラウンド実行
options.add_argument("--disable-gpu")                   # よわよわGPUの無効化
options.add_argument("--disable-background-networking") # バッググラウンド通信の停止
options.add_argument("--no-first-run")                  # 初回起動ログを無効化
options.add_argument("--disable-extensions")            # 拡張機能無効化
chromedriver_path = os.environ.get("CHROMEDRIVER_PATH")
service = Service(executable_path=chromedriver_path) if chromedriver_path else Service()

# プロファイルの保存ディレクトリを指定
options.add_argument("--user-data-dir=" + (os.environ.get("CHROME_PROFILE_DIR") or str(Path.home() / ("." + Path(__file__).stem + "-profile"))))  
options.add_argument("--profile-directory=Default")  # "Default" または使用したいプロファイル名

driver = webdriver.Chrome(service=service, options=options)


from selenium.common.exceptions import TimeoutException
def shokai():
    global driver
    try:
        driver.set_page_load_timeout(5)  # 5秒以内にページを読み込む

        # ページを開く（名古屋市レクリエーションシステムのページ）
        driver.get('https://www.net.city.nagoya.jp/cgi-bin/sp05001')
        
        # 種目を指定
        driver.find_element(By.NAME,"syumoku").send_keys("卓球")

        # 施設を指定
        driver.find_element(By.NAME,"sisetu").send_keys(sports_center)

        # 見つけた要素を扱えるようにSelectを行う(要素を選択する)
        Select(driver.find_element(By.NAME,"month")).select_by_value(z_month)   # 月を指定
        Select(driver.find_element(By.NAME,"day")).select_by_value(z_day)       # 日を指定

        # 照会を押下
        driver.find_element(By.NAME,'B1').click()
    
    except TimeoutException:
        driver.quit()
        print("ページの読み込みに5秒以上かかりました")
        driver = webdriver.Chrome(service=service, options=options)
        shokai()
    
    
def function():
    global msg_to_discord
    print(sports_center)
    msg_to_discord += "\n" + sports_center + "\n"

    my_function()

    for i in range(2):
        # 次の2週間を押下
        driver.find_element(By.NAME,'afimage').click()
        my_function()

    # 次の2週間のボタンがある場合、押下
    click_button()

from selenium.common.exceptions import NoSuchElementException
def click_button():
    #global msg_to_discord
    for i in range(4):
        try:
            driver.find_element(By.NAME, 'afimage').click()
            my_function()

        except NoSuchElementException:
            #print(f"次の2週間を{i+4}回押下して終了")
            #msg_to_discord += f"次の2週間を{i+4}回押下して終了\n"
            break



k_daisu = ['2','3','4']
kyo_daisu = ['2','3','4','5','6','7','8']
def my_function():
    global msg_to_discord
    global year

    # 現在のURLを取得
    driver.current_url

    # ページソースを取得
    source_code = driver.page_source

    # BeautifulSoupでHTMLを解析
    soup = BeautifulSoup(source_code, 'html.parser')
        
    # <td>タグを取得
    td_tags = soup.find_all('td')

    # <td>タグ内のデータを配列化
    td_list = numpy.array([x.text for x in td_tags])  # x.textで<td>タグのテキスト内容を取得

    # 必要な部分をスライス
    if kei_judge:
        partcut = td_list[4:154]    # 軽運動室の場合
        #print(partcut)
    else:
        partcut = td_list[4:94]     # 競技場の場合

    # 配列を１５列に整形して転置
    pp = partcut.reshape(-1, 15).T
    #print(pp)

    # ２週間後、１月１日から始まる時
    if pp[0][0] == "1月" and pp[1][0] == "1":
        year = today.year + 1          # 年に１加算

    # １４日分の日付データを判定
    for day in range(1,15):

        # ２週間表示の間で月が変更になった場合の対処
        if '/' in pp[day][0]:               # もし日付の欄に/があったら
            pp[day][0] = pp[day][0][-1]     # 日にちだけ取り出す

            # 月に１加算
            if len(pp[0][0]) == 2:  #左上が、1月～9月まで（2桁）の時 
                # 上１桁の数値に１加算
                pp[0][0] = str(int(pp[0][0][0:1]) + 1) + pp[0][0][1:]   # 1月→2月
            
            elif int(pp[0][0][0:2]) < 12:         # 10月〜11月までの時
                # 上２桁の数値に１加算
                pp[0][0] = str(int(pp[0][0][0:2]) + 1) + pp[0][0][2:]   # 10月→11月
                
            else:   # 12月の場合は1月に変換
                pp[0][0] = str(1) + pp[0][0][2:]
                year = today.year + 1          # 年に１加算


        # yyyymmddの型（20251104）の形成
        if len(pp[0][0]) == 2:  #左上が、1月～9月までの時 （2桁）
            yyyymmdd = str(year) + pp[0][0][0:1].zfill(2) + pp[day][0].zfill(2)

        else:   # 10月〜12月までの時
            yyyymmdd = str(year) + pp[0][0][0:2] + pp[day][0].zfill(2)
        
        # 文字列を日時に変換
        yyyymmdd = datetime.strptime(yyyymmdd, '%Y%m%d')    
          

        # 空き状況の判定
        time = 2    # スタート地点を９時に設定
        # 軽運動室の場合
        if kei_judge:
            # 対象日が祝日かどうか判定
            if pp[day][1] in ['土','日'] or jpholiday.is_holiday(yyyymmdd):
                # time に対して四則演算が出来なくなる為、for time in range(7): ではなく while を利用
                while time < 9:
                    # 土日祝 ９時から１９時半の間
                    if pp[day][time] in k_daisu and pp[day][time + 1] in k_daisu :
                        print(pp[0][0],end='')                              # 月
                        print(pp[day][0],end='日(')                         # 日
                        print(pp[day][1],')', sep='')                       # 曜
                        print(pp[0][time].rstrip(),end=' ： ')              # 時間
                        print(pp[day][time])                                # 空き台数
                        print(pp[0][time + 1].rstrip(),end=' ： ')          # 時間
                        print(pp[day][time + 1])                            # 空き台数

                        msg_to_discord += pp[0][0]                          # 月
                        msg_to_discord += pp[day][0] + '日('                # 日
                        msg_to_discord += pp[day][1] + ')' + "\n"           # 曜
                        msg_to_discord += pp[0][time].rstrip() + ' ： '     # 時間
                        msg_to_discord += pp[day][time] + "\n"              # 空き台数
                        msg_to_discord += pp[0][time + 1].rstrip() + ' ： ' # 時間
                        msg_to_discord += pp[day][time + 1] + "\n"          # 空き台数

                        if time < 8 :   # ３連続の時
                            if pp[day][time + 2] in k_daisu :
                                print(pp[0][time + 2].rstrip(),end=' ： ')                    # 時間
                                print(pp[day][time + 2])                                      # 空き台数
                                msg_to_discord += pp[0][time + 2].rstrip() + ' ： '           # 時間
                                msg_to_discord += pp[day][time + 2] + "\n"                    # 空き台数
                    
                                if time < 7 :   # ４連続の時
                                    if pp[day][time + 3] in k_daisu :
                                        print(pp[0][time + 3].rstrip(),end=' ： ')            # 時間                                
                                        print(pp[day][time + 3])                              # 空き台数
                                        msg_to_discord += pp[0][time + 3].rstrip() + ' ： '   # 時間
                                        msg_to_discord += pp[day][time + 3] + "\n"            # 空き台数
                                        time += 1                                    
                                time += 1                            
                        time += 1                    
                    time += 1
        
            else:   # 平日 １８時から１９時半の間
                time = 8
                if pp[day][time] in k_daisu and pp[day][time + 1] in k_daisu :
                    print(pp[0][0],end='')                              # 月
                    print(pp[day][0],end='日(')                         # 日
                    print(pp[day][1],')', sep='')                       # 曜
                    print(pp[0][time].rstrip(),end=' ： ')              # 時間
                    print(pp[day][time])                                # 空き台数
                    print(pp[0][time + 1].rstrip(),end=' ： ')          # 時間
                    print(pp[day][time + 1])                            # 空き台数

                    msg_to_discord += pp[0][0]                          # 月
                    msg_to_discord += pp[day][0] + '日('                # 日
                    msg_to_discord += pp[day][1] + ')' + "\n"           # 曜
                    msg_to_discord += pp[0][time].rstrip() + ' ： '     # 時間
                    msg_to_discord += pp[day][time] + "\n"              # 空き台数
                    msg_to_discord += pp[0][time + 1].rstrip() + ' ： ' # 時間
                    msg_to_discord += pp[day][time + 1] + "\n"          # 空き台数                    


        # 競技場の場合
        else:
            # 対象日が祝日かどうか判定
            if pp[day][1] in ['土','日'] or jpholiday.is_holiday(yyyymmdd):
                # 土日祝 ９時から１８時の間(３時間単位)
                for i in range(3):
                    if pp[day][time] in kyo_daisu :
                        print(pp[0][0],end='')                          # 月
                        print(pp[day][0],end='日(')                     # 日
                        print(pp[day][1],')', sep='')                   # 曜
                        print(pp[0][time].rstrip(),end=' ： ')          # 時間
                        print(pp[day][time])                            # 空き台数

                        msg_to_discord += pp[0][0]                      # 月
                        msg_to_discord += pp[day][0] + '日('            # 日
                        msg_to_discord += pp[day][1] + ')' + "\n"       # 曜
                        msg_to_discord += pp[0][time].rstrip() + ' ： ' # 時間
                        msg_to_discord += pp[day][time] + "\n"          # 空き台数
                    time += 1

            else:   # 平日 １８時のみ
                time = 5
                if pp[day][time] in kyo_daisu :
                    print(pp[0][0],end='')                              # 月
                    print(pp[day][0],end='日(')                         # 日
                    print(pp[day][1],')', sep='')                       # 曜
                    print(pp[0][time].rstrip(),end=' ： ')              # 時間
                    print(pp[day][time])                                # 空き台数

                    msg_to_discord += pp[0][0]                          # 月
                    msg_to_discord += pp[day][0] + '日('                # 日
                    msg_to_discord += pp[day][1] + ')' + "\n"           # 曜
                    msg_to_discord += pp[0][time].rstrip() + ' ： '     # 時間
                    msg_to_discord += pp[day][time] + "\n"              # 空き台数


def action():   # 実行プログラム
    global error
    global last_time
    global kei_judge
    global sports_center
    kei_judge = 1
    
    sports_center = "天白ＳＣ軽運動室"
    shokai()            # 照会
    function()          # 情報取得

    sports_center = "昭和ＳＣ軽運動室"
    shokai()
    function()

    sports_center = "千種ＳＣ軽運動室"
    shokai()
    function()

    sports_center = "上社ＲＲ軽運動室（１）"
    shokai()
    function()

    sports_center = "中ＳＣ軽運動室"
    shokai()
    function()

    sports_center = "東ＳＣ軽運動室"
    shokai()
    function()

    kei_judge = 0
    sports_center = "天白ＳＣ第２競技場"
    shokai()
    function()

    sports_center = "昭和ＳＣ第２競技場"
    shokai()
    function()

    sports_center = "中ＳＣ第２競技場"
    shokai()
    function()

    #sports_center = "瑞穂アリーナ第３競技場"
    #shokai()
    #function()

    
    if error:
        print("復旧しました")
        discord.post(content = '復旧しました')
        error = 0
        
    # Discord通知
    if msg_to_discord != last_time :
        try:
            discord.post(content = msg_to_discord)
        except Exception as e:
            print("error")
            with open("errorlog.txt","a",encoding="utf-8") as f:
                f.write(f"{e}\n")
            discord.post(content = str(e))

    last_time = msg_to_discord



# 定期実行
while True:
    try:    # 関数の中のエラーもキャッチする
        # 現在の時刻を取得
        now = datetime.now()

        # 現在の時刻を 8:00 と 23:55 の間かどうかチェック
        if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 55):
            msg_to_discord = "\n平日夜間及び土日祝日で、３時間連続で２台以上空いている時間帯を表示\n"
            action()
            daychange = 1

        else:
            # print("sleep")
            time.sleep(5)
            if daychange:
                daychange = 0                
                time.sleep(28800)

                today = date.today()

                # 日付の設定
                z_day = str(today.day).zfill(2)          # 前ゼロを付ける
        
                # 月の設定
                z_month = str(today.month).zfill(2)      # 前ゼロを付ける

                # 年の設定
                year = today.year

    except KeyboardInterrupt:
        sys.exit()
    except Exception:
        if not error:
            print("エラーが発生しました")
            traceback.print_exc()
            error = 1
            try:
                discord.post(content = 'エラーが発生しました')
            except Exception:
                #with open("errorlog.txt","a",encoding="utf-8") as f:
                #    f.write(f"{e}\n")
                print("WiFiに繋がっていません")
        time.sleep(3)