import os
import json
import requests

API_URL = "https://ctsv.hust.edu.vn/bknexus/Event/GetEvents"
USERNAME = os.environ["HUST_USER"]
TOKEN = os.environ["HUST_TOKEN"]
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK"]
STATE_FILE = "seen_ids.json"

headers = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Origin": "https://ctsv.hust.edu.vn",
    "Referer": "https://ctsv.hust.edu.vn/dat-ve"
}

payload = {
    "Token": TOKEN,
    "UserName": USERNAME
}

def send_discord(new_events):
    lines = [f"• **[ID: {ev['Id']}]** {ev['Title']}" for ev in new_events]
    msg = (
        f"🚨 **CTSV HUST vừa lên {len(new_events)} sự kiện mới!**\n"
        + "\n".join(lines)
        + "\n👉 Đặt vé ngay: https://ctsv.hust.edu.vn/dat-ve"
    )
    requests.post(DISCORD_WEBHOOK, json={"content": msg}, timeout=15)

def run():
    resp = requests.post(API_URL, json=payload, headers=headers, timeout=20)
    data = resp.json()

    # Báo về Discord nếu Token hết hạn
    if data.get("RespCode") != 0:
        requests.post(DISCORD_WEBHOOK, json={
            "content": f"⚠️ **Token CTSV HUST đã hết hạn (Mã lỗi: {data.get('RespCode')})!** Hãy mở trình duyệt lấy lại Token mới và cập nhật vào GitHub Secrets."
        }, timeout=15)
        return

    events = data.get("Events", [])
    current_ids = [ev["Id"] for ev in events if "Id" in ev]

    seen_ids = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            seen_ids = json.load(f)

    seen_set = set(seen_ids)
    # Bắt chính xác sự kiện có Id chưa từng xuất hiện (xử lý chuẩn cả khi sự kiện cũ biến mất đồng thời)
    new_events = [ev for ev in events if ev.get("Id") not in seen_set]

    # Cập nhật lại danh sách ID hiện tại vào file
    if set(current_ids) != seen_set:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(current_ids, f, ensure_ascii=False, indent=2)

    # Bắn thông báo nếu có sự kiện mới (bỏ qua lần chạy đầu tiên khởi tạo file)
    if new_events and seen_ids:
        send_discord(new_events)
        print(f"Đã phát hiện {len(new_events)} sự kiện mới và gửi thông báo Discord!")
    else:
        print(f"Không có sự kiện mới. Tổng sự kiện trên hệ thống: {len(current_ids)}")

if __name__ == "__main__":
    run()
