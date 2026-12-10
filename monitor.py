import os
import json
import random
import requests

GET_EVENTS_URL = "https://ctsv.hust.edu.vn/bknexus/Event/GetEvents"
REGISTER_URL = "https://ctsv.hust.edu.vn/bknexus/Event/Register"

USERNAME = os.environ["HUST_USER"]
TOKEN = os.environ["HUST_TOKEN"]
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK"]
TG_TOKEN = os.environ["TELEGRAM_TOKEN"]
TG_CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"]).strip()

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

def send_telegram(text, buttons=None):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML"
    }
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    try:
        requests.post(url, json=payload, timeout=15)
    except Exception as e:
        print(f"Lỗi gửi Telegram: {e}")

def process_telegram_clicks(last_update_id, resnag_cancelled, ignored_set):
    """Đọc các nút bạn vừa bấm trên Telegram kể từ lần quét trước"""
    url = f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates"
    params = {"offset": last_update_id + 1, "timeout": 5}
    try:
        resp = requests.get(url, params=params, timeout=15)
        if resp.status_code != 200:
            return last_update_id, resnag_cancelled, ignored_set
        data = resp.json()
    except Exception as e:
        print(f"Lỗi đọc lệnh Telegram: {e}")
        return last_update_id, resnag_cancelled, ignored_set

    if not data.get("ok"):
        return last_update_id, resnag_cancelled, ignored_set

    mode_changed_to = None

    for upd in data.get("result", []):
        upd_id = upd.get("update_id", last_update_id)
        if upd_id > last_update_id:
            last_update_id = upd_id

        cb = upd.get("callback_query")
        if not cb:
            continue

        from_id = str(cb.get("from", {}).get("id", ""))
        if from_id != TG_CHAT_ID:
            continue

        action = cb.get("data", "")
        cb_id = cb.get("id")

        # Tắt vòng xoay loading trên nút bấm Telegram
        try:
            requests.post(
                f"https://api.telegram.org/bot{TG_TOKEN}/answerCallbackQuery",
                json={"callback_query_id": cb_id, "text": "Đã ghi nhận lựa chọn!"},
                timeout=10
            )
        except Exception:
            pass

        if action == "resnag_yes":
            resnag_cancelled = True
            ignored_set = set()  # Xóa danh sách bỏ qua để săn lại toàn bộ vé trống
            mode_changed_to = True
        elif action == "resnag_no":
            resnag_cancelled = False
            mode_changed_to = False

    # Phản hồi xác nhận lại ngay trên Telegram theo đúng nút bạn vừa bấm
    if mode_changed_to is True:
        send_telegram(
            "✅ <b>ĐÃ BẬT CHẾ ĐỘ: Tiếp tục săn lại vé đã hủy.</b>\n"
            "Danh sách sự kiện bỏ qua đã được làm mới. Nếu có vé trống (kể cả vé bạn từng hủy), bot sẽ tự động đặt lại và báo qua Discord.",
            buttons=[[{"text": "🛑 Chuyển sang Bỏ qua vé đã hủy", "callback_data": "resnag_no"}]]
        )
    elif mode_changed_to is False:
        send_telegram(
            "🛑 <b>ĐÃ BẬT CHẾ ĐỘ: Bỏ qua vé đã hủy.</b>\n"
            "Các sự kiện bạn hủy vé sẽ không bị đặt lại nữa; bot chỉ săn các sự kiện mới.",
            buttons=[[{"text": "🔄 Xác nhận tiếp tục săn vé đã hủy", "callback_data": "resnag_yes"}]]
        )

    return last_update_id, resnag_cancelled, ignored_set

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
    # 1. Đọc trạng thái cũ từ seen_ids.json
    is_first_run = not os.path.exists(STATE_FILE)
    prev_events = {}
    ignored_cancelled = []
    resnag_cancelled = True
    tg_last_update_id = 0

    if not is_first_run:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                if "events" in loaded:
                    prev_events = loaded.get("events", {})
                    ignored_cancelled = loaded.get("ignored_cancelled", [])
                    resnag_cancelled = loaded.get("resnag_cancelled", True)
                    tg_last_update_id = loaded.get("tg_last_update_id", 0)
                else:
                    prev_events = loaded
            elif isinstance(loaded, list):
                prev_events = {str(eid): {"has_slot": False, "had_ticket": False} for eid in loaded}

    ignored_set = set(str(x) for x in ignored_cancelled)

    # 2. Kiểm tra xem bạn có vừa bấm nút xác nhận nào trên Telegram không
    tg_last_update_id, resnag_cancelled, ignored_set = process_telegram_clicks(
        tg_last_update_id, resnag_cancelled, ignored_set
    )

    # 3. Gọi API lấy danh sách sự kiện CTSV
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
        print(f"⚠️ Cổng CTSV đang bảo trì hoặc lỗi (HTTP {resp.status_code}). Bỏ qua lượt quét này.")
        return

    try:
        data = resp.json()
    except ValueError:
        print("⚠️ Phản hồi từ server CTSV không phải JSON.")
        return

    if data.get("RespCode") != 0:
        send_discord(
            f"⚠️ **Token CTSV HUST đã hết hạn (Mã lỗi: {data.get('RespCode')})!** Hãy lấy lại Token mới và cập nhật vào GitHub Secrets."
        )
        return

    events = data.get("Events", [])
    current_events_state = {}
    new_events = []
    reopened_events = []
    newly_ignored_titles = []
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
        prev_had_ticket = prev_info.get("had_ticket", False)

        # Phát hiện bạn vừa hủy vé trên web
        if prev_had_ticket and not had_ticket_now:
            if not resnag_cancelled:
                ignored_set.add(eid)
                newly_ignored_titles.append(f"[ID: {eid}] {ev['Title']}")

        # Nếu bạn tự đặt lại vé trên web thì gỡ khỏi danh sách bỏ qua
        if had_ticket_now and eid in ignored_set:
            ignored_set.remove(eid)

        current_events_state[eid] = {
            "has_slot": has_slot,
            "had_ticket": had_ticket_now
        }

        if not is_first_run and state_str != "ENDED":
            if eid not in prev_events:
                new_events.append(ev)
            elif (not prev_has_slot) and has_slot and (not had_ticket_now) and (blocked_by is None) and (eid not in ignored_set):
                reopened_events.append(ev)

        if has_slot and (not had_ticket_now) and (blocked_by is None) and (eid not in ignored_set):
            eligible_to_book.append(ev)

    # 4. Gom nhóm sự kiện theo GroupId (cùng nhóm -> bốc ngẫu nhiên 1 buổi)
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

    # 5. Thực hiện đặt vé tự động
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

    # 6. Lưu trạng thái mới vào seen_ids.json
    new_state_obj = {
        "events": current_events_state,
        "ignored_cancelled": sorted(list(ignored_set)),
        "resnag_cancelled": resnag_cancelled,
        "tg_last_update_id": tg_last_update_id
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(new_state_obj, f, ensure_ascii=False, indent=2)

    # 7. Gửi thông báo về DISCORD (Đặt vé thành công, sự kiện mới, vé trống lại)
    discord_sections = []

    if booked_success:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']}\n  ↳ Mã vé: **`{code}`** | Ghế: **{seat}** | Địa điểm: {ev.get('Location', 'N/A')}"
            for ev, code, seat in booked_success
        ]
        discord_sections.append(f"✅ **ĐÃ TỰ ĐỘNG ĐẶT VÉ THÀNH CÔNG ({len(booked_success)} vé)!**\n" + "\n".join(lines))

    if booked_failed:
        lines = [
            f"• **[ID: {ev['Id']}]** {ev['Title']} — *Lý do: {err}*"
            for ev, err in booked_failed
        ]
        discord_sections.append(f"❌ **Thử đặt vé tự động thất bại:**\n" + "\n".join(lines))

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
        msg = "\n\n".join(discord_sections) + "\n👉 Kiểm tra vé tại: https://ctsv.hust.edu.vn/dat-ve"
        send_discord(msg)

    # 8. Gửi bảng nút bấm điều khiển qua TELEGRAM
    if booked_success:
        titles = "\n".join(f"• {ev['Title']} (Mã: <code>{code}</code>)" for ev, code, _ in booked_success)
        status_txt = "Đang BẬT (Tiếp tục săn lại)" if resnag_cancelled else "Đang TẮT (Bỏ qua nếu hủy)"
        send_telegram(
            f"🎟 <b>Đã giữ vé thành công!</b>\n{titles}\n\n"
            f"❓ <b>Nếu vé bị hủy, bạn có muốn tiếp tục săn vé sau đó không?</b>\n"
            f"<i>(Trạng thái hiện tại: {status_txt})</i>",
            buttons=[
                [
                    {"text": "✅ Có, tiếp tục săn", "callback_data": "resnag_yes"},
                    {"text": "🛑 Không, bỏ qua", "callback_data": "resnag_no"}
                ]
            ]
        )

    if newly_ignored_titles:
        ignored_list_txt = "\n".join(f"• {t}" for t in newly_ignored_titles)
        send_telegram(
            f"🛑 <b>Đã ghi nhận bạn hủy vé và BỎ QUA săn lại:</b>\n{ignored_list_txt}\n\n"
            f"Khi nào cần săn lại vé của sự kiện này, hãy bấm nút xác nhận bên dưới:",
            buttons=[
                [{"text": "🔄 Xác nhận tiếp tục săn vé đã hủy", "callback_data": "resnag_yes"}]
            ]
        )

    print(f"Hoàn tất! Đặt: {len(booked_success)}, Mới: {len(new_events)}, Mở lại: {len(reopened_events)}, Chế độ săn lại: {resnag_cancelled}.")

if __name__ == "__main__":
    run()
