
import os
import json
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

# =====================================
# 1. 基本設定
# =====================================

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

LATITUDE = 25.011
LONGITUDE = 121.461

RAIN_THRESHOLD = 60

TIMEZONE = ZoneInfo("Asia/Taipei")

# 行政院人事行政總處停班停課 CAP 資料
CAP_URL = (
    "https://alerts.ncdr.nat.gov.tw/"
    "RssAtomFeed.ashx?AlertType=33"
)

STATE_FILE = Path("sent_ids.json")


# =====================================
# 2. 網路資料讀取
# =====================================

def get_url(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


# =====================================
# 3. Telegram 發送訊息
# =====================================

def send_telegram(message):

    if not BOT_TOKEN or not CHAT_ID:
        raise ValueError(
            "請確認 GitHub Secrets 中的 Telegram Token 和 Chat ID"
        )

    url = (
        f"https://api.telegram.org/bot"
        f"{BOT_TOKEN}/sendMessage"
    )

    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message
    }).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        method="POST"
    )

    result = json.loads(get_url_request(request))

    if not result.get("ok"):
        raise RuntimeError("Telegram 訊息傳送失敗")

    print("Telegram 訊息傳送成功！")


def get_url_request(request):
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


# =====================================
# 4. 板橋每日降雨機率
# =====================================

def check_weather():

    print("開始查詢新北市板橋區天氣...")

    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "daily": "precipitation_probability_max",
        "forecast_days": 1,
        "timezone": "Asia/Taipei"
    }

    url = (
        "https://api.open-meteo.com/v1/forecast?"
        + urllib.parse.urlencode(params)
    )

    weather = json.loads(get_url(url).decode("utf-8"))

    date = weather["daily"]["time"][0]

    probability = weather["daily"][
        "precipitation_probability_max"
    ][0]

    print("日期：", date)
    print("最高降雨機率：", probability)

    if probability is None:
        print("目前沒有可用的降雨機率資料。")
        return

    if probability > RAIN_THRESHOLD:

        message = (
            "☔ 板橋區每日降雨提醒\n\n"
            f"日期：{date}\n"
            f"最高降雨機率：{probability}%\n\n"
            "降雨機率超過60%，出門記得帶雨傘！"
        )

        send_telegram(message)

    else:
        print("降雨機率未超過60%，不發送通知。")


# =====================================
# 5. XML 標籤處理
# =====================================

def local_name(tag):
    return tag.split("}")[-1]


def find_text(element, name):

    for node in element.iter():

        if local_name(node.tag) == name:
            if node.text:
                return node.text.strip()

    return ""


# =====================================
# 6. 已通知公告紀錄
# =====================================

def load_sent_ids():

    if not STATE_FILE.exists():
        return []

    try:
        return json.loads(
            STATE_FILE.read_text(encoding="utf-8")
        )

    except (json.JSONDecodeError, OSError):
        return []


def save_sent_ids(ids):

    STATE_FILE.write_text(
        json.dumps(ids, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


# =====================================
# 7. 取得停班停課 CAP 公告
# =====================================

def check_suspension():

    print("開始查詢全台停班停課公告...")

    feed_data = get_url(CAP_URL)

    feed_root = ET.fromstring(feed_data)

    sent_ids = load_sent_ids()

    processed_ids = set(sent_ids)

    new_ids = []

    entries = [
        node for node in feed_root.iter()
        if local_name(node.tag) == "entry"
    ]

    # 逐筆讀取 Atom 公告連結
    for entry in entries:

        links = [
            node for node in entry
            if local_name(node.tag) == "link"
        ]

        cap_urls = []

        for link in links:

            href = link.attrib.get("href")

            if href:
                cap_urls.append(
                    urllib.parse.urljoin(CAP_URL, href)
                )

        if not cap_urls:
            continue

        for cap_url in cap_urls:

            cap_root = ET.fromstring(get_url(cap_url))

            if local_name(cap_root.tag) != "alert":
                continue

            identifier = find_text(
                cap_root, "identifier"
            )

            if not identifier:
                continue

            if identifier in processed_ids:
                continue

            status = find_text(cap_root, "status")

            if status.lower() != "actual":
                continue

            infos = [
                node for node in cap_root
                if local_name(node.tag) == "info"
            ]

            for info in infos:

                event = find_text(info, "event")

                if event != "停班停課":
                    continue

                headline = find_text(
                    info, "headline"
                )

                description = find_text(
                    info, "description"
                )

                effective = find_text(
                    info, "effective"
                )

                expires = find_text(
                    info, "expires"
                )

                areas = []

                for node in info.iter():

                    if (
                        local_name(node.tag) == "areaDesc"
                        and node.text
                    ):
                        areas.append(node.text.strip())

                area_text = "、".join(
                    dict.fromkeys(areas)
                )

                if not area_text:
                    area_text = "請查看官方公告"

                message = (
                    "📢 台灣停班停課通知\n\n"
                    f"公告：{headline or event}\n"
                    f"地區：{area_text}\n"
                    f"內容：{description or '請查看官方公告'}\n"
                    f"生效時間：{effective or '依官方公告'}\n"
                    f"結束時間：{expires or '依官方公告'}\n\n"
                    "資料來源：行政院人事行政總處"
                )

                send_telegram(message)

            # 處理完成後才記錄公告編號
            new_ids.append(identifier)
            processed_ids.add(identifier)

    if new_ids:

        save_sent_ids(
            (sent_ids + new_ids)[-500:]
        )

        print("新公告通知完成！")

    else:

        print("目前沒有新的停班停課公告。")


# =====================================
# 8. 主程式
# =====================================

def main():

    print("================================")
    print("Telegram 每日自動通知系統")
    print("執行時間：", datetime.now(TIMEZONE))
    print("================================")

    check_weather()

    check_suspension()

    print("所有通知工作執行完畢！")


if __name__ == "__main__":
    main()
