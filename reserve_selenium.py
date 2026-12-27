error = 0
daychange = 0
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
from datetime import date, timedelta, datetime
today = date.today()

# 1週間後の日の設定
z_day = str((date.today()+timedelta(days=7)).day).zfill(2)      # 前ゼロを付ける

# 1週間後の月の設定
z_month = str((date.today()+timedelta(days=7)).month).zfill(2)  # 前ゼロを付ける

# 1週間後の年の設定
year = (date.today()+timedelta(days=7)).year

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
        driver.find_element(By.NAME,"syumoku").send_keys(syumoku)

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

    for i in range(3):
        # 次の2週間を押下
        driver.find_element(By.NAME,'afimage').click()
        my_function()

    # 次の2週間のボタンがある場合、押下
    click_button()

from selenium.common.exceptions import NoSuchElementException
def click_button():
    #global msg_to_discord
    for i in range(3):
        try:
            driver.find_element(By.NAME, 'afimage').click()
            my_function()

        except NoSuchElementException:
            #print(f"次の2週間を{i+3}回押下して終了")
            #msg_to_discord += f"次の2週間を{i+3}回押下して終了\n"
            break


kyo_daisu = ['2','3','4','5','6','7','8']
def my_function():
    global msg_to_discord
    global daisu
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
        year = int(today.year) + 1          # 年に１加算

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
                year = int(today.year) + 1          # 年に１加算


        # yyyymmddの型（20251104）の形成
        if len(pp[0][0]) == 2:  #左上が、1月～9月までの時 （2桁）
            yyyymmdd = str(year) + pp[0][0][0:1].zfill(2) + pp[day][0].zfill(2)

        else:   # 10月〜12月までの時
            yyyymmdd = str(year) + pp[0][0][0:2] + pp[day][0].zfill(2)
        
        # 文字列を日時に変換
        yyyymmdd = datetime.strptime(yyyymmdd, '%Y%m%d')    
          

        # 予約状況の判定
        time = 2    # スタート地点を９時に設定
        # 軽運動室の場合
        if kei_judge:
            # 対象日が祝日かどうか判定
            if pp[day][1] in ['土','日'] or jpholiday.is_holiday(yyyymmdd):
                # time に対して四則演算が出来なくなる為、for time in range(7): ではなく while を利用
                while time < 9:
                    # 土日祝 ９時から１９時半の間
                    if pp[day][time] in k_daisu and pp[day][time + 1] in k_daisu :
                        
                        # 予約結果の取得（前半）
                        daisu = int(pp[day][time])
                        yoyaku_1 = reserve(day,time)
                        if not yoyaku_1[1]:
                            continue    # 予約失敗の場合次の空き探索に進む
                        # （後半）
                        daisu = int(pp[day][time+1])
                        yoyaku_2 = reserve(day,time+1)

                        print(pp[0][0],end='')                                  # 月
                        msg_to_discord += pp[0][0]                              # 月
                        print(pp[day][0],end='日(')                             # 日
                        msg_to_discord += pp[day][0] + '日('                    # 日
                        print(pp[day][1],')', sep='')                           # 曜
                        msg_to_discord += pp[day][1] + ')' + "\n"               # 曜
                        print(pp[0][time].rstrip(),end=' ： ')                  # 時間
                        msg_to_discord += pp[0][time].rstrip() + ' ： '         # 時間

                        if k_daisu == ['1']:    # 全面の場合
                            print(4)                                            # 予約台数
                            msg_to_discord += "4\n"                             # 予約台数
                            if yoyaku_1[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                            print(pp[0][time + 1].rstrip(),end=' ： ')          # 時間
                            msg_to_discord += pp[0][time + 1].rstrip() + ' ： ' # 時間
                            print(yoyaku_2[1]*4)                                # 予約台数
                            msg_to_discord += str(yoyaku_2[1]*4) + "\n"         # 予約台数
                            if yoyaku_2[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                        else:
                            print(yoyaku_1[1])                                  # 予約台数
                            msg_to_discord += str(yoyaku_1[1]) + "\n"           # 予約台数
                            if yoyaku_1[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                            print(pp[0][time + 1].rstrip(),end=' ： ')          # 時間
                            msg_to_discord += pp[0][time + 1].rstrip() + ' ： ' # 時間
                            print(yoyaku_2[1])                                  # 予約台数
                            msg_to_discord += str(yoyaku_2[1]) + "\n"           # 予約台数
                            if yoyaku_2[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                        if time < 8 :   # ３連続の時
                            if pp[day][time + 2] in k_daisu :
                                daisu = int(pp[day][time+2])
                                yoyaku_3 = reserve(day,time+2)

                                print(pp[0][time + 2].rstrip(),end=' ： ')                    # 時間
                                msg_to_discord += pp[0][time + 2].rstrip() + ' ： '           # 時間

                                if k_daisu == ['1']:    # 全面の場合
                                    print(yoyaku_3[1]*4)                                      # 予約台数
                                    msg_to_discord += str(yoyaku_3[1]*4) + "\n"               # 予約台数
                                    if yoyaku_3[0] == "different" :
                                        print("この予約は2つ目のIDを使いました")
                                        msg_to_discord +="この予約は2つ目のIDを使いました\n"
                                else:
                                    print(yoyaku_3[1])                                        # 予約台数
                                    msg_to_discord += str(yoyaku_3[1]) + "\n"                 # 予約台数
                                    if yoyaku_3[0] == "different" :
                                        print("この予約は2つ目のIDを使いました")
                                        msg_to_discord +="この予約は2つ目のIDを使いました\n"
               
                    
                                if time < 7 :   # ４連続の時
                                    if pp[day][time + 3] in k_daisu :
                                        daisu = int(pp[day][time+3])
                                        yoyaku_4 = reserve(day,time+3)

                                        print(pp[0][time + 3].rstrip(),end=' ： ')            # 時間  
                                        msg_to_discord += pp[0][time + 3].rstrip() + ' ： '   # 時間  

                                        if k_daisu == ['1']:    # 全面の場合
                                            print(yoyaku_4[1]*4)                              # 予約台数
                                            msg_to_discord += str(yoyaku_4[1]*4) + "\n"       # 予約台数
                                            if yoyaku_4[0] == "different" :
                                                print("この予約は2つ目のIDを使いました")
                                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                                        else:
                                            print(yoyaku_4[1])                                # 予約台数
                                            msg_to_discord += str(yoyaku_4[1]) + "\n"         # 予約台数
                                            if yoyaku_1[0] == "different" :
                                                print("この予約は2つ目のIDを使いました")
                                                msg_to_discord +="この予約は2つ目のIDを使いました\n"
                                        time += 1                                    
                                time += 1                            
                        time += 1                    
                    time += 1
        
            else:   # 平日 １８時から１９時半の間
                time = 8
                if pp[day][time] in k_daisu and pp[day][time + 1] in k_daisu :
                    daisu = int(pp[day][time])
                    yoyaku_1 = reserve(day,time)

                    daisu = int(pp[day][time+1])
                    yoyaku_2 = reserve(day,time+1)

                    print(pp[0][0],end='')                                      # 月
                    msg_to_discord += pp[0][0]                                  # 月
                    print(pp[day][0],end='日(')                                 # 日
                    msg_to_discord += pp[day][0] + '日('                        # 日
                    print(pp[day][1],')', sep='')                               # 曜
                    msg_to_discord += pp[day][1] + ')' + "\n"                   # 曜
                    print(pp[0][time].rstrip(),end=' ： ')                      # 時間
                    msg_to_discord += pp[0][time].rstrip() + ' ： '             # 時間
                    
                    if k_daisu == ['1']:    # 全面の場合
                            print(yoyaku_1[1]*4)                                # 予約台数
                            msg_to_discord += str(yoyaku_1[1]*4) + "\n"         # 予約台数
                            if yoyaku_1[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                            print(pp[0][time + 1].rstrip(),end=' ： ')          # 時間
                            msg_to_discord += pp[0][time + 1].rstrip() + ' ： ' # 時間
                            print(yoyaku_2[1]*4)                                # 予約台数
                            msg_to_discord += str(yoyaku_2[1]*4) + "\n"         # 予約台数
                            if yoyaku_2[0] == "different" :
                                print("この予約は2つ目のIDを使いました")
                                msg_to_discord +="この予約は2つ目のIDを使いました\n"

                    else:
                        print(yoyaku_1[1])                                      # 予約台数
                        msg_to_discord += str(yoyaku_1[1]) + "\n"               # 予約台数
                        if yoyaku_1[0] == "different" :
                            print("この予約は2つ目のIDを使いました")
                            msg_to_discord +="この予約は2つ目のIDを使いました\n"

                        print(pp[0][time + 1].rstrip(),end=' ： ')              # 時間
                        msg_to_discord += pp[0][time + 1].rstrip() + ' ： '     # 時間
                        print(yoyaku_2[1])                                      # 予約台数
                        msg_to_discord += str(yoyaku_2[1]) + "\n"               # 予約台数  
                        if yoyaku_2[0] == "different" :
                            print("この予約は2つ目のIDを使いました")
                            msg_to_discord +="この予約は2つ目のIDを使いました\n"


        # 競技場の場合
        else:
            # 対象日が祝日かどうか判定
            if pp[day][1] in ['土','日'] or jpholiday.is_holiday(yyyymmdd):
                # 土日祝 ９時から１８時の間(３時間単位)
                for i in range(3):
                    if pp[day][time] in kyo_daisu :
                        daisu = int(pp[day][time])
                        yoyaku_1 = reserve(day,time)
                        if not yoyaku_1[1]:
                            continue    # 予約失敗の場合次の空き探索に進む
                        
                        print(pp[0][0],end='')                          # 月
                        print(pp[day][0],end='日(')                     # 日
                        print(pp[day][1],')', sep='')                   # 曜
                        print(pp[0][time].rstrip(),end=' ： ')          # 時間
                        print(yoyaku_1[1])                              # 予約台数
                        msg_to_discord += pp[0][0]                      # 月
                        msg_to_discord += pp[day][0] + '日('            # 日
                        msg_to_discord += pp[day][1] + ')' + "\n"       # 曜
                        msg_to_discord += pp[0][time].rstrip() + ' ： ' # 時間
                        msg_to_discord += str(yoyaku_1[1]) + "\n"       # 予約台数
                        if yoyaku_1[0] == "different" :
                            print("この予約は2つ目のIDを使いました")
                            msg_to_discord +="この予約は2つ目のIDを使いました\n"
                    time += 1

            else:   # 平日 １８時のみ
                time = 5
                if pp[day][time] in kyo_daisu :
                    daisu = int(pp[day][time])
                    yoyaku_1 = reserve(day,time)
                    print(pp[0][0],end='')                              # 月
                    print(pp[day][0],end='日(')                         # 日
                    print(pp[day][1],')', sep='')                       # 曜
                    print(pp[0][time].rstrip(),end=' ： ')              # 時間
                    print(yoyaku_1[1])                                  # 予約台数
                    msg_to_discord += pp[0][0]                          # 月
                    msg_to_discord += pp[day][0] + '日('                # 日
                    msg_to_discord += pp[day][1] + ')' + "\n"           # 曜
                    msg_to_discord += pp[0][time].rstrip() + ' ： '     # 時間
                    msg_to_discord += str(yoyaku_1[1]) + "\n"           # 予約台数
                    if yoyaku_1[0] == "different" :
                        print("この予約は2つ目のIDを使いました")
                        msg_to_discord +="この予約は2つ目のIDを使いました\n"                    


def reserve(day,time):
    # カレンダー番号の計算
    num = str((time-2)*14+day-1)
    # 台数をクリック
    driver.find_element(By.XPATH,'//a[contains(@href,"05003'+num+'")]').click()
    # IDを入力
    driver.find_element(By.NAME,"id").send_keys(os.environ["NAGOYA_ID1"])
    # PASSWORDを入力
    driver.find_element(By.NAME,"pass").send_keys(os.environ["NAGOYA_PASS"])
    # 予約ボタン
    driver.find_element(By.XPATH,'//a[@href="JavaScript:Check();"]').click()
    # 予約確定
    driver.switch_to.alert.accept()

    # <b>タグの取得
    b_tags = reserve_judge()
    if b_tags:  # 予約完了 or 予約重複 の場合
        # <b>タグ内のデータを配列化
        b_list = numpy.array([x.text for x in b_tags])  # x.textで<b>タグのテキスト内容を取得

        if "上記の内容で予約を受付けました。" == b_list[1]:
            if daisu == 1:
                driver.back()
                driver.back()
                return "success",1
            for i in range(daisu-1):
                driver.back()
                driver.find_element(By.NAME,"pass").send_keys(os.environ["NAGOYA_PASS"])
                driver.find_element(By.XPATH,'//a[@href="JavaScript:Check();"]').click()
                driver.switch_to.alert.accept()
                if not reserve_judge():
                    i-=1
                    break   # 予約に失敗した場合繰り返しから抜ける
            driver.back()
            driver.back()
            # 照会結果画面まで戻る
            return "success",i+2

        else:   # 予約重複の場合
            driver.back()
            # ID入力欄をクリアし2つめのIDを入力
            id = driver.find_element(By.NAME,"id")
            id.clear()
            id.send_keys(os.environ["NAGOYA_ID2"])
            driver.find_element(By.NAME,"pass").send_keys(os.environ["NAGOYA_PASS"])
            driver.find_element(By.XPATH,'//a[@href="JavaScript:Check();"]').click()
            driver.switch_to.alert.accept()
            b_tags = reserve_judge()
            if b_tags:
                b_list = numpy.array([x.text for x in b_tags])  # x.textで<b>タグのテキスト内容を取得
                if "上記の内容で予約を受付けました。" == b_list[1]:
                    if daisu == 1:
                        driver.back()
                        driver.back()
                        return "different",1
                    for i in range(daisu-1):
                        driver.back()
                        driver.find_element(By.NAME,"pass").send_keys(os.environ["NAGOYA_PASS"])
                        driver.find_element(By.XPATH,'//a[@href="JavaScript:Check();"]').click()
                        driver.switch_to.alert.accept()
                        if not reserve_judge():
                            i-=1
                            break   # 予約に失敗した場合繰り返しから抜ける
                    driver.back()
                    driver.back()
                    # 照会結果画面まで戻る
                    return "different",i+2
                
                else:   # 2回目の予約重複
                    driver.back()
                    driver.back()
                    return "miss",0
            else:   # 2つめのIDでの予約失敗
                driver.back()
                driver.back()
                return "miss",0
    else:   # 最初の予約失敗
        driver.back()
        driver.back()
        return "miss",0
    
def reserve_judge():
    driver.current_url
    source_code = driver.page_source
    soup = BeautifulSoup(source_code, 'html.parser')
    b_tags = soup.find_all('b')
    return b_tags



def run(name):
    global sports_center
    sports_center = name
    shokai()            # 照会
    function()          # 情報取得

# 実行プログラム
def action():
    global error
    global kei_judge
    global syumoku
    global k_daisu

    kei_judge = 1
    syumoku = "卓球全面"
    k_daisu = ['1']
    run("天白ＳＣ軽運動室")
    run("千種ＳＣ軽運動室")
    run("昭和ＳＣ軽運動室")
    run("中ＳＣ軽運動室")
    run("東ＳＣ軽運動室")

    syumoku = "卓球"
    k_daisu = ['2','3','4']
    run("天白ＳＣ軽運動室")
    run("上社ＲＲ軽運動室（１）")
    kei_judge = 0
    run("瑞穂アリーナ第３競技場")
    kei_judge = 1
    run("昭和ＳＣ軽運動室")
    run("千種ＳＣ軽運動室")
    run("中ＳＣ軽運動室")
    run("東ＳＣ軽運動室")
    kei_judge = 0
    run("天白ＳＣ第２競技場")
    run("昭和ＳＣ第２競技場")
    run("中ＳＣ第２競技場")
    
    # Discord通知
    if msg_to_discord != "\n予約内容\n\n天白ＳＣ軽運動室\n\n千種ＳＣ軽運動室\n\n昭和ＳＣ軽運動室\n\n中ＳＣ軽運動室\n\n東ＳＣ軽運動室\n\n天白ＳＣ軽運動室\n\n上社ＲＲ軽運動室（１）\n\n瑞穂アリーナ第３競技場\n\n昭和ＳＣ軽運動室\n\n千種ＳＣ軽運動室\n\n中ＳＣ軽運動室\n\n東ＳＣ軽運動室\n\n天白ＳＣ第２競技場\n\n昭和ＳＣ第２競技場\n\n中ＳＣ第２競技場\n":
        discord.post(content = msg_to_discord)

    if error:
        print("復旧しました")
        discord.post(content = '復旧しました')
        error = 0



# 定期実行
while True:
    try:    # 関数の中のエラーもキャッチする
        # 現在の時刻を取得
        now = datetime.now()

        # 現在の時刻を 8:00 と 23:55 の間かどうかチェック
        if (8 <= now.hour < 23) or (now.hour == 23 and now.minute <= 55):
            msg_to_discord = "\n予約内容\n"
            action()
            #time.sleep(5)
            daychange = 1

        else:
            # print("sleep")
            time.sleep(5)
            if daychange:
                daychange = 0                
                time.sleep(28800)

                today = date.today()

                # 1週間後の日の設定
                z_day = str((date.today()+timedelta(days=7)).day).zfill(2)      # 前ゼロを付ける
        
                # 1週間後の月の設定
                z_month = str((date.today()+timedelta(days=7)).month).zfill(2)  # 前ゼロを付ける

                # 1週間後の年の設定
                year = (date.today()+timedelta(days=7)).year

    except KeyboardInterrupt:
        sys.exit()
    except Exception:
        if not error:
            print("エラーが発生しました")
            traceback.print_exc()
            error = 1
            try:
                discord.post(content = msg_to_discord)
                discord.post(content = 'エラーが発生しました')
            except Exception:
                print("WiFiに繋がっていません")
        time.sleep(3)