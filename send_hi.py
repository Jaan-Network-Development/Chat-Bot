"""
GUI automation: send a random conversation starter (from messages.txt) to
users in "Active members" who have not been messaged before.

How it works (keyboard + mouse only, no screenshots):
  1. Copy the page text (Ctrl+A, Ctrl+C) and read ALL usernames in the list,
     including the ones further down that are not visible.
  2. Pick the first user who is NOT in sent_users.json.
  3. Paste their name in the "Search to make friends" box so they appear at
     the top (no scrolling needed), and click them.
  4. Copy the page text again and check the open chat is really that user.
     Only then paste a random message from messages.txt and send it.
  5. Save the username in sent_users.json, go back, clear the search, repeat.

Limits: at most DAILY_LIMIT new users per day (counted in send_log.json).

Usage:
    python send_hi.py        # message 5 new users
    python send_hi.py 3      # message 3 new users

Before running: the chat site is the current tab in Chrome, showing the
Active members list scrolled to the top.
Safety: move the mouse to any screen corner to abort (pyautogui FAILSAFE).
"""
import datetime
import json
import random
import re
import sys
import time
from pathlib import Path

import pyautogui
import pygetwindow as gw
import pyperclip

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

HERE = Path(__file__).parent
POSITIONS = HERE / "positions.json"
SENT_FILE = HERE / "sent_users.json"
LOG_FILE = HERE / "send_log.json"
MESSAGES_FILE = HERE / "messages.txt"

WINDOW_TITLE = "Talk with Strangers - Google Chrome"
DEFAULT_TARGET = 300     # new users to message per run
DAILY_LIMIT = 1000        # new users per day, across all runs
VISIBLE_ROWS = 5       # rows that are fully visible without scrolling
WAIT_TIMEOUT = 6       # max seconds to wait for the page to update
RESCAN_WAIT = 20       # seconds to wait for new users when all are done
MAX_RUNTIME = 10 * 60  # give up after 10 minutes

# "muhsal 41" -> name "muhsal"; a row showing only an age ("24") -> name ""
ROW_RE = re.compile(r"^(?:(.*\S)\s+)?(\d{1,3})$")


# ---------- files ----------
def read_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    return default


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def today():
    return datetime.date.today().isoformat()


def load_messages():
    lines = MESSAGES_FILE.read_text(encoding="utf-8-sig").splitlines()
    msgs = [ln.strip() for ln in lines if ln.strip()]
    if not msgs:
        sys.exit(f"{MESSAGES_FILE.name} is empty.")
    return msgs


# ---------- browser ----------
def focus_chrome():
    wins = gw.getWindowsWithTitle(WINDOW_TITLE)
    if not wins:
        sys.exit(f'"{WINDOW_TITLE}" is not the current Chrome tab. '
                 "Open the chat site's Active members list and run again.")
    win = wins[0]
    if win.isMinimized:
        win.restore()
    try:
        win.activate()
    except gw.PyGetWindowException:
        # Windows sometimes refuses focus changes; minimize+restore forces it
        win.minimize()
        time.sleep(0.3)
        win.restore()
    time.sleep(0.5)


def paste(text):
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")


def copy_page_text(pos):
    """Select all text on the page and return it from the clipboard."""
    pyautogui.click(*pos["neutral"])        # page heading: safe to click
    pyperclip.copy("")
    pyautogui.hotkey("ctrl", "a")
    pyautogui.hotkey("ctrl", "c")
    for _ in range(10):                     # wait for the clipboard to fill
        time.sleep(0.05)
        text = pyperclip.paste()
        if text:
            break
    pyautogui.click(*pos["neutral"])        # clear the selection
    return text


def wait_for(pos, check):
    """Copy the page text until check(text) returns a truthy value."""
    end = time.time() + WAIT_TIMEOUT
    while True:
        result = check(copy_page_text(pos))
        if result or time.time() > end:
            return result
        time.sleep(0.25)


def lines_of(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def read_member_list(text):
    """Usernames in the Active members list, top to bottom ('' = no name)."""
    lines = lines_of(text)
    if "Active members" not in lines:
        return None                         # not on the list view
    try:
        start = lines.index("Male", lines.index("Active members")) + 1
    except ValueError:
        return None
    names = []
    for ln in lines[start:]:
        m = ROW_RE.match(ln)
        if not m:
            break                           # end of the list
        names.append(m.group(1) or "")
    return names


def read_chat_name(text):
    """Username shown at the top of an open chat ('' if no chat is open)."""
    lines = lines_of(text)
    if "Active members" in lines or "Talk with Strangers" not in lines:
        return ""
    i = lines.index("Talk with Strangers")
    return lines[i + 1] if i + 1 < len(lines) else ""


def set_search(pos, text):
    """Put text in the 'Search to make friends' box ('' clears it)."""
    pyautogui.click(*pos["search_box"])
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    if text:
        paste(text)


def go_back(pos):
    pyautogui.click(*pos["back_button"])
    wait_for(pos, read_member_list)         # until the list shows again


# ---------- main ----------
def message_one_new_user(pos, sent, tried, messages):
    """Returns the name messaged, '' if nobody new is in the list,
    None if the chosen user could not be messaged this time."""
    names = read_member_list(copy_page_text(pos))
    if names is None:
        sys.exit("The Active members list is not showing. Nothing sent.")

    # First user in the WHOLE list (not only the visible rows) who is new
    name = next((n for n in names if n and n not in sent and n not in tried), None)
    if name is None:
        return ""
    tried.add(name)

    # Search for them so they show at the top; no scrolling needed
    set_search(pos, name)
    time.sleep(0.3)                         # let the filter apply

    def filtered(text):
        r = read_member_list(text)
        searching = "Search to make friends" not in lines_of(text)
        return r if r is not None and searching and name in r[:VISIBLE_ROWS] else None
    results = wait_for(pos, filtered) or []
    if name not in results[:VISIBLE_ROWS]:
        print(f"  {name}: not found by search (left?), skipping")
        set_search(pos, "")
        return None
    row = results.index(name)

    # Open the chat and make sure it is really this user
    x, y0 = pos["first_user"]
    pyautogui.click(x, y0 + row * pos["row_height"])
    opened = wait_for(pos, read_chat_name)
    if opened != name:
        print(f"  {name}: opened {opened or 'nothing'} instead, not sending")
        if opened:
            go_back(pos)
        set_search(pos, "")
        return None

    message = random.choice(messages)
    pyautogui.click(*pos["message_box"])
    paste(message)
    pyautogui.press("enter")
    time.sleep(0.5)
    sent.append(name)
    write_json(SENT_FILE, sorted(sent))     # save at once: no duplicates later
    print(f'  {name}: sent "{message}"')
    go_back(pos)
    set_search(pos, "")
    return name


def main():
    target = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TARGET
    pos = read_json(POSITIONS, None)
    sent = read_json(SENT_FILE, [])
    log = read_json(LOG_FILE, {})
    messages = load_messages()

    left_today = DAILY_LIMIT - log.get(today(), 0)
    if left_today <= 0:
        sys.exit(f"Daily limit of {DAILY_LIMIT} reached. Try again tomorrow.")
    if target > left_today:
        print(f"Only {left_today} left of today's limit of {DAILY_LIMIT}.")
        target = left_today

    focus_chrome()
    messaged, tried = [], set()
    start = time.time()
    while len(messaged) < target:
        if time.time() - start > MAX_RUNTIME:
            print("Time limit reached.")
            break
        result = message_one_new_user(pos, sent, tried, messages)
        if result:
            messaged.append(result)
            log[today()] = log.get(today(), 0) + 1
            write_json(LOG_FILE, log)
        elif result == "":
            print(f"  no new users in the list, waiting {RESCAN_WAIT}s...")
            time.sleep(RESCAN_WAIT)
            tried.clear()
            focus_chrome()

    took = time.time() - start
    print(f"\nDone in {took:.0f}s. Messaged {len(messaged)} new user(s): "
          f"{', '.join(messaged) or '-'}")
    print(f"Today: {log.get(today(), 0)}/{DAILY_LIMIT}. "
          f"Total ever messaged: {len(sent)}.")


if __name__ == "__main__":
    main()
