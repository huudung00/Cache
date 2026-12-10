import os
import json
import random
import requests

GET_EVENTS_URL = "https://ctsv.hust.edu.vn/bknexus/Event/GetEvents"
REGISTER_URL = "https://ctsv.hust.edu.vn/bknexus/Event/Register"

USERNAME = os.environ["HUST_USER"]
TOKEN = os.environ["HUST_TOKEN"]
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK"]
STATE_FILE = "seen_ids.json"

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Origin": "https://ctsv.hust.edu.vn",
    "Referer": "https://ctsv.hust.edu.vn/dat-ve"
}

def send_discord_message(content):
    try:
        requests.post(DISCORD_WEBHOOK, json={"content": content}, timeout=15)
    except Exception as e:
        print(f"Lỗi gửi Discord: {e}")

def register_event(event_id):
    reg_payload = {
        "EventId": int(event_id),
        "Phone": None,
        "Note": None,
        "Token": TOKEN,
        "UserName": USERNAME
    }
    try:
        resp = requests.post(REGISTER_URL, json=reg_payload, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return {"RespCode": -1, "Message": f"Web lỗi HTTP {resp.status_code}"}
        return resp.json()
    except requests.exceptions.RequestException as e:
        return {"RespCode": -1, "Message": f"Lỗi kết nối mạng: {e}"}
    except ValueError:
        return {"RespCode": -1, "Message": "Server trả về dữ liệu không phải JSON (có thể đang bảo trì)"}

def run():
    try:
        resp = requests.post(
            GET_EVENTS_URL,
            json={"Token": TOKEN, "UserName": USERNAME},
            headers=HEADERS,
            timeout=20
        )
    except requests.exceptions.RequestException as e:
        print(f"⚠️ Không thể kết nối tới cổng CTSV (mạng lỗi hoặc timeout): {e}")
        return

    # Kiểm tra trường hợp Web Not Found (404), bảo trì (502/503) hoặc lỗi server (500)
    if resp.status_code != 200:
        print(f"⚠️ Cổng CTSV đang gặp sự cố hoặc bảo trì (HTTP {resp.status_code}). Bỏ qua lượt quét này.")
        return

    try:
        data = resp.json()
    except ValueError:
        print("⚠️ Phản hồi từ server CTSV không phải định dạng JSON (có thể trang đang bảo trì/chuyển hướng).")
        return

    # Kiểm tra Token hết hạn
    if data.get("RespCode") != 0:
        send_discord_message(
            f"⚠️ **Token CTSV HUST đã hết hạn (Mã lỗi: {data.get('RespCode')})!** Hãy lấy lại Token mới và cập nhật vào GitHub Secrets."
        )
        return

    events = data.get("Events", [])

    # Đọc dữ liệu trạng thái cũ
    is_first_run = not os.path.exists(STATE_FILE)
    prev_events = {}

    if not is_first_run:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                prev_events = loaded.get("events", loaded)
            elif isinstance(loaded, list):
                prev_events = {str(eid): {"has_slot": False, "had_ticket": False} for eid in loaded}

    current_events_state = {}
    new_events = []
    reopened_events = []
    eligible_to_book = []

    for ev in events:
        if "Id" not in ev:
            continue

        eid = str(ev["Id"])
        state_str = ev.get("State", "")
        is_open = bool(ev.get("IsOpen", False))
        remaining = ev.get("Remaining", 0)
        my_ticket = ev.get("MyTicket")
        blocked_by = ev.get("BlockedBy")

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
            elif (not prev_has_slot) and has_slot and (not had_ticket_now) and (blocked_by is None):
                reopened_events.append(ev)

        # Lọc các sự kiện đủ điều kiện để bot tự động đặt vé:
        # 1. Chưa diễn ra, đang mở và còn vé (has_slot)
        # 2. Hiện tại chưa có vé (my_ticket is None) -> kể cả vé vừa hủy nếu vẫn còn slot sẽ đặt lại
        # 3. Không bị chặn bởi vé khác cùng nhóm (blocked_by is None -> skip "Đã có vé khác")
        if has_slot and (not had_ticket_now) and (blocked_by is None):
            eligible_to_book.append(ev)

    # Gom nhóm các sự kiện đủ điều kiện theo GroupId:
    # - Sự kiện cùng GroupId (chỉ được chọn 1 trong các buổi) -> pick ngẫu nhiên 1 buổi
    # - Sự kiện đơn lẻ (GroupId is None) -> đăng ký trực tiếp
    grouped_candidates = {}
    standalone_candidates = []

    for ev in eligible_to_book:
        gid = ev.get("GroupId")
        if gid is None:
            standalone_candidates.append(ev)
        else:
            grouped_candidates.setdefault(gid, []).append(ev)

    chosen_to_book = list(standalone_candidates)
    for gid, group_evs in grouped_candidates.items():
        chosen_to_book.append(random.choice(group_evs))

    # Thực hiện gọi API đăng ký vé (chỉ chạy từ lần thứ 2 trở đi)
    booked_success = []
    booked_failed = []

    if not is_first_run:
        for ev in chosen_to_book:
            eid = str(ev["Id"])
            res = register_event(eid)
            if res.get("RespCode") == 0:
                ticket_info = res.get("Ticket") or {}
                ticket_code = ticket_info.get("TicketCode", "N/A")
                seat_no = ticket_info.get("SeatNo", "N/A")
                booked_success.append((ev, ticket_code, seat_no))
                current_events_state[eid]["had_ticket"] = True
            else:
                booked_failed.append((ev, res.get("Message") or res.get("RespText") or "Lỗi không xác định"))

    # Lưu trạng thái mới vào seen_ids.json
    if current_events_state != prev_events:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(current_events_state, f, ensure_ascii=False, indent=2)

    # Tổng hợp thông báo gửi về Discord
    sections = []

    if booked_success:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']}\n  ↳ Mã vé: **`{code}`** | Ghế: **{seat}** | Địa điểm: {ev.get('Location', 'N/A')}"
            for ev, code, seat in booked_success
        ]
        sections.append(f"✅ **ĐÃ TỰ ĐỘNG ĐẶT VÉ THÀNH CÔNG ({len(booked_success)} vé)!**\n" + "\n".join(lines))

    if booked_failed:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} — *Lý do: {err}*"
            for ev, err in booked_failed
        ]
        sections.append(f"❌ **Thử đặt vé tự động thất bại:**\n" + "\n".join(lines))

    if new_events:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} *(Còn trống: {ev.get('Remaining', 0)}/{ev.get('Capacity', 0)})*"
            for ev in new_events
        ]
        sections.append(f"🚨 **CTSV HUST vừa lên {len(new_events)} sự kiện mới!**\n" + "\n".join(lines))

    if reopened_events:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} *(Trống lại **{ev.get('Remaining', 0)}** vé)*"
            for ev in reopened_events
        ]
        sections.append(f"🔥 **CÓ VÉ TRỐNG LẠI ({len(reopened_events)} sự kiện):**\n" + "\n".join(lines))

    if sections:
        msg = "\n\n".join(sections) + "\n👉 Kiểm tra vé tại: https://ctsv.hust.edu.vn/dat-ve"
        send_discord_message(msg)
        print(f"Hoàn tất! Đặt thành công {len(booked_success)} vé, sự kiện mới: {len(new_events)}, mở lại slot: {len(reopened_events)}.")
    else:
        print(f"Không có sự kiện mới hoặc vé trống hợp lệ. Đang theo dõi {len(current_events_state)} sự kiện.")

if __name__ == "__main__":
    run()
