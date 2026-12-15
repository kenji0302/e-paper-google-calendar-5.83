import urequests, ntptime, time, machine, sys
from cal import jst_ymd, wifi_connect, wifi_disconnect, refresh_access_token, jpredtext, jpblacktext, jst_today_ymdhms_for_api, jst_ymdhms_str, jst_str_to_ymdw
from Pico_ePaper_7_5_B import EPD_7in5_B
from mfont import mfont
from secret import WIFI_SSID, WIFI_PASSWORD,GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_CALENDAR_ID, get_google_refresh_token
from machine import Pin

# 通常の更新間隔（1時間）
SLEEP_MSEC = 3600000
# エラー時の再試行間隔（10分）
RETRY_SLEEP_MSEC = 600000
# ネットワーク接続の試行回数
NETWORK_RETRY = 3

# 注意: Pico W では GPIO23 は Wi-Fi チップの電源ピン(WL_ON)なので触らないこと


def main():

    # 処理が始まるとbusyになってしまうので、開発用のコンソール接続の余裕といて5秒待つ
    time.sleep(5)

    led = machine.Pin('LED', Pin.OUT)
    led.value(1)

    mf = mfont()
    mf.setFontSize(24)

    blink(led, 1)

    # Wifi接続 + NTPで時間セット
    wlan = None
    for i in range(NETWORK_RETRY):
        try:
            wlan = wifi_connect(WIFI_SSID, WIFI_PASSWORD)
            ntptime.timeout = 3
            ntptime.settime()
            break
        except Exception as e:
            print("ネットワーク例外 : ", e)
            if i == NETWORK_RETRY - 1:
                # すぐリセットしても同じ失敗を繰り返しやすいので、時間をおいて再試行する
                epd = epd_init()
                jpredtext("ネットワークに問題が発生しました。", 5, 10, mf, epd)
                jpredtext("10分後に再試行します。", 5, 45, mf, epd)
                epd.display()
                go_to_sleep(wlan, RETRY_SLEEP_MSEC)
            # 次の試行に備えて一度切断してから待つ
            wifi_disconnect(wlan)
            wlan = None
            time.sleep(5)

    blink(led, 2)

    # 画面初期化
    epd = epd_init()
    # データ更新日表示
    updated_text = "Updated at : " + jst_ymdhms_str()
    epd.imageblack.text(updated_text, epd.width - len(updated_text) * 8, 470, 0x00)

    sleep_msec = SLEEP_MSEC

    # カレンダー取得
    try:
        access_token = refresh_access_token(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, get_google_refresh_token())
    except Exception as e:
        print("トークン取得例外 : ", e)
        jpredtext("トークンの取得に失敗しました。", 30, 10, mf, epd)
        jpredtext("10分後に再試行します。", 30, 45, mf, epd)
        epd.display()
        go_to_sleep(wlan, RETRY_SLEEP_MSEC)

    blink(led, 3)

    if access_token is None:
        jpredtext("カレンダーにアクセス出来ません。", 30, 10, mf, epd)
        jpredtext("トークンを更新してください。", 30, 35, mf, epd)
    else:
        try:
            events = fetch_events(access_token)
        except Exception as e:
            print("カレンダー取得例外 : ", e)
            events = None

        if events is None:
            jpredtext("カレンダーの取得に失敗しました。", 30, 10, mf, epd)
            jpredtext("10分後に再試行します。", 30, 45, mf, epd)
            sleep_msec = RETRY_SLEEP_MSEC
        else:
            draw_events(events, mf, epd)

    epd.display()
    go_to_sleep(wlan, sleep_msec)


def fetch_events(access_token):
    """Google Calendar から予定を取得する。

    Returns:
        list | None: 予定のリスト。取得失敗時は None。
    """
    ymdhms = jst_today_ymdhms_for_api()

    url = "https://www.googleapis.com/calendar/v3/calendars/" + GOOGLE_CALENDAR_ID + "/events?maxResults=13&timeMin=" + ymdhms + "&orderBy=startTime&singleEvents=True&timeZone=JST&fields=items(start,summary)"

    headers = {
        "Authorization": "Bearer " + access_token
    }

    response = urequests.get(url, headers=headers)
    try:
        if response.status_code == 200:
            return response.json().get('items', [])
        print("Failed to retrieve events:", response.status_code, response.text)
        return None
    finally:
        response.close()


def draw_events(events, mf, epd):
    """予定を画面バッファに描画する。今日の予定は赤で表示。"""
    ymd = jst_ymd()
    y = 10

    for event in events:
        if 'date' in event['start']:
            event_ymd = event['start']['date'][0:4] + event['start']['date'][5:7] + event['start']['date'][8:10]
            event_str = jst_str_to_ymdw(event['start']['date']) + ' ' + event.get('summary', '')
        elif 'dateTime' in event['start']:
            event_ymd = event['start']['dateTime'][0:4] + event['start']['dateTime'][5:7] + event['start']['dateTime'][8:10]
            event_str = jst_str_to_ymdw(event['start']['dateTime'][0:10]) + event['start']['dateTime'][11:16] + ' ' + event.get('summary', '')
        else:
            continue
        print(event_str)

        if event_ymd == ymd:
            jpredtext(event_str, 30, y, mf, epd)
        else:
            jpblacktext(event_str, 30, y, mf, epd)
        y = y + 37


def blink(led, times):
    """進捗確認用にLEDを点滅させる"""
    for _ in range(times):
        led.value(0)
        time.sleep(0.2)
        led.value(1)
        time.sleep(0.2)


def go_to_sleep(wlan, sleep_msec):
    """Wi-Fiを止めてから deepsleep する（復帰時はリセットされ main から再実行）"""
    wifi_disconnect(wlan)
    print("deepsleep", sleep_msec)
    machine.deepsleep(sleep_msec)


def epd_init():
    """ePaperディスプレイを初期化して描画に備える。

    Returns:
        EPD_7in5_B: 全面を白でクリアしたディスプレイインスタンス。
    """
    epd = EPD_7in5_B()
    epd.Clear()
    epd.imageblack.fill(0xff)
    epd.imagered.fill(0x00)
    return epd


if __name__=='__main__':
    main()
