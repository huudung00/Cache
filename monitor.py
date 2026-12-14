import os
import json
import requests

GET_EVENTS_URL = "https://ctsv.hust.edu.vn/bknexus/Event/GetEvents"

USERNAME = os.environ["HUST_USER"].strip()
TOKEN = os.environ["HUST_TOKEN"].strip()
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK"].strip()

STATE_FILE = "seen_ids.json"

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Origin": "https://ctsv.hust.edu.vn",
    "Referer": "https://ctsv.hust.edu.vn/dat-ve"
}

def send_discord(content):
    try:
        requests.post(DISCORD_WEBHOOK, json={"content": content}, timeout=15)
    except Exception as e:
        print(f"Lỗi gửi Discord: {e}")

def run():
    is_first_run = not os.path.exists(STATE_FILE)
    prev_events = {}

    if not is_first_run:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                prev_events = loaded.get("events", loaded)
            elif isinstance(loaded, list):
                prev_events = {str(eid): {"has_slot": False, "had_ticket": False} for eid in loaded}

    try:
        resp = requests.post(
            GET_EVENTS_URL,
            json={"Token": TOKEN, "UserName": USERNAME},
            headers=HEADERS,
            timeout=20
        )
    except requests.exceptions.RequestException as e:
        print(f"⚠️ Không thể kết nối tới cổng CTSV: {e}")
        return

    if resp.status_code != 200:
        print(f"⚠️ Cổng CTSV đang bảo trì hoặc lỗi (HTTP {resp.status_code}).")
        return

    try:
        data = resp.json()
    except ValueError:
        print("⚠️ Phản hồi từ server CTSV không phải JSON.")
        return

    if data.get("RespCode") != 0:
        send_discord(
            f"⚠️ **Token CTSV HUST đã hết hạn (Mã lỗi: {data.get('RespCode')})!** Hãy lấy lại Token mới và cập nhật vào `HUST_TOKEN` trong GitHub Secrets."
        )
        return

    events = data.get("Events", [])
    current_events_state = {}
    new_events = []
    reopened_events = []

    for ev in events:
        if "Id" not in ev:
            continue

        eid = str(ev["Id"])
        state_str = ev.get("State", "")
        is_open = bool(ev.get("IsOpen", False))
        remaining = ev.get("Remaining", 0)
        my_ticket = ev.get("MyTicket")

        has_slot = (state_str != "ENDED") and is_open and (remaining > 0)
        had_ticket_now = my_ticket is not None

        prev_info = prev_events.get(eid, {})
        prev_has_slot = prev_info.get("has_slot", False)

        current_events_state[eid] = {
            "has_slot": has_slot,
            "had_ticket": had_ticket_now
        }

        if not is_first_run and state_str != "ENDED":
            if eid not in prev_events:
                new_events.append(ev)
            elif (not prev_has_slot) and has_slot and (not had_ticket_now):
                reopened_events.append(ev)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"events": current_events_state}, f, ensure_ascii=False, indent=2)

    discord_sections = []

    if new_events:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} *(Còn trống: {ev.get('Remaining', 0)}/{ev.get('Capacity', 0)})*"
            for ev in new_events
        ]
        discord_sections.append(f"🚨 **CTSV HUST vừa lên {len(new_events)} sự kiện mới!**\n" + "\n".join(lines))

    if reopened_events:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} *(Trống lại **{ev.get('Remaining', 0)}** vé)*"
            for ev in reopened_events
        ]
        discord_sections.append(f"🔥 **CÓ VÉ TRỐNG LẠI ({len(reopened_events)} sự kiện):**\n" + "\n".join(lines))

    if discord_sections:
        send_discord("\n\n".join(discord_sections) + "\n👉 Đăng ký tại: https://ctsv.hust.edu.vn/dat-ve")

    print(f"Hoàn tất! Mới: {len(new_events)}, Mở lại vé: {len(reopened_events)}.")

if __name__ == "__main__":
    run()
