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

def send_discord(new_events, reopened_events):
    sections = []

    if new_events:
        lines = []
        for ev in new_events:
            cap = ev.get("Capacity", 0)
            rem = ev.get("Remaining", 0)
            lines.append(f"• **[ID: {ev['Id']}]** {ev['Title']} *(Còn trống: {rem}/{cap} vé)*")
        sections.append(
            f"🚨 **CTSV HUST vừa lên {len(new_events)} sự kiện mới!**\n" + "\n".join(lines)
        )

    if reopened_events:
        lines = []
        for ev in reopened_events:
            cap = ev.get("Capacity", 0)
            reg = ev.get("Registered", 0)
            rem = ev.get("Remaining", 0)
            lines.append(f"• **[ID: {ev['Id']}]** {ev['Title']} *(Trống lại **{rem}** vé — hiện tại {reg}/{cap})*")
        sections.append(
            f"🔥 **CÓ VÉ TRỐNG LẠI ({len(reopened_events)} sự kiện vừa mở slot)!**\n" + "\n".join(lines)
        )

    msg = "\n\n".join(sections) + "\n👉 Đặt vé ngay: https://ctsv.hust.edu.vn/dat-ve"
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

    # Đọc trạng thái cũ từ seen_ids.json (hỗ trợ tự nâng cấp từ dạng list cũ sang dict mới)
    raw_state = {}
    is_first_run = not os.path.exists(STATE_FILE)
    if not is_first_run:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, list):
                # Chuyển đổi từ list ID cũ: mặc định coi như trước đó đã hết slot (has_slot=False)
                # để nếu hiện tại sự kiện nào còn vé sẽ báo ngay lập tức
                raw_state = {str(eid): {"has_slot": False, "capacity": 0} for eid in loaded}
            elif isinstance(loaded, dict):
                raw_state = loaded

    new_events = []
    reopened_events = []
    current_state = {}

    for ev in events:
        if "Id" not in ev:
            continue

        eid = str(ev["Id"])
        state_str = ev.get("State", "")
        is_open = ev.get("IsOpen", False)
        remaining = ev.get("Remaining", 0)
        capacity = ev.get("Capacity", 0)
        my_ticket = ev.get("MyTicket")

        # Sự kiện đang mở và thực sự còn chỗ đăng ký
        has_slot = (state_str != "ENDED") and bool(is_open) and (remaining > 0)

        current_state[eid] = {
            "has_slot": has_slot,
            "capacity": capacity
        }

        if not is_first_run:
            if eid not in raw_state:
                # 1. Sự kiện hoàn toàn mới (chỉ báo nếu chưa diễn ra)
                if state_str != "ENDED":
                    new_events.append(ev)
            else:
                prev_has_slot = raw_state[eid].get("has_slot", False)
                # 2. Sự kiện cũ trước đó hết chỗ (False), nay có vé trống (True) và bạn chưa đặt vé
                if (not prev_has_slot) and has_slot and (my_ticket is None):
                    reopened_events.append(ev)

    # Lưu lại trạng thái mới nếu có sự thay đổi
    if current_state != raw_state:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(current_state, f, ensure_ascii=False, indent=2)

    if new_events or reopened_events:
        send_discord(new_events, reopened_events)
        print(f"Đã gửi Discord: {len(new_events)} sự kiện mới, {len(reopened_events)} sự kiện mở lại vé!")
    else:
        print(f"Không có biến động mới. Đang theo dõi {len(current_state)} sự kiện.")

if __name__ == "__main__":
    run()
