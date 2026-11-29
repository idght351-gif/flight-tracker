"""휴대폰 앱의 "이 날짜 다시 조회" 요청 대기 프로그램 (집 PC 용).

1분마다 GitHub 의 award-tracker/requests.json 만 확인해요 (에어프랑스에는 접속하지 않아요).
기다리는 요청이 있으면 마지막 요청 뒤 2분 동안 더 모은 다음, Claude Code 를 한 번 실행해
PLAYBOOK 7장대로 그 날짜들만 조회하고 앱에 올려요. 요청이 없으면 아무것도 하지 않아요.

실행: award-tracker/pc/request-watcher.cmd 더블클릭 (작은 상태 창이 떠요. 창을 닫으면 멈춰요)
PC 를 켤 때 자동으로 띄우려면 request-watcher.cmd 바로가기를 시작프로그램 폴더(Win+R → shell:startup)에 넣어요.
기록: award-tracker/pc/watcher.log
"""
import json
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path

PC = Path(__file__).resolve().parent
TRACKER = PC.parent
REPO = TRACKER.parent
LOG = PC / "watcher.log"
CHECK_EVERY = 60        # 초: requests.json 확인 간격
GATHER = 120            # 초: 마지막 요청 뒤 이만큼 더 모았다가 시작
RUN_TIMEOUT = 2 * 3600  # 초: Claude 한 번 실행 최대 시간
KST = timezone(timedelta(hours=9))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

PROMPT = """award-search 스킬을 지금 써요. 휴대폰 앱의 "이 날짜 다시 조회" 요청을 자동으로 처리하는 실행이에요. 지켜보는 사람이 없어요.
award-tracker/playbook/PLAYBOOK.md 를 처음부터 끝까지 읽고 7장(날짜 하나 다시 조회)대로 아래 명령을 차례로 해요.
git pull 과 요청 목록 처리는 대기 프로그램이 이미 했어요 (1장 1번은 건너뛰어요).

{commands}

- 위 명령마다 refresh → 검색 → 캘린더 save → 상세 save 를 하고, 다음 명령으로 넘어가요 (방향이 바뀌면 3-5 Back → ⇄ → 날짜 비우기 → 다시 검색).
- 사람이 없으니 묻지 않아요. 0장 "멈추는 때" 에 걸리면 사람이 없을 때의 finish 를 하고 publish 후 끝내요.
- 연결된 크롬이 여럿이라 고를 수 없으면 finish error --message "브라우저 선택 필요".
- save 용 JSON 은 award-tracker/pc/tmp/result.json 에 써서 `python award-tracker/tools/award.py save award-tracker/pc/tmp/result.json` 로 넣어요 (파이프 · 따옴표 echo 쓰지 않음).
- 모두 끝나면 만든 탭을 닫고 finish ok → publish 를 꼭 해요. 마지막에 날짜별 결과를 한 줄씩 적어요.
"""

ALLOWED = [
    "Read", "Write(award-tracker/pc/tmp/**)", "Skill",
    "Bash(python award-tracker/tools/award.py:*)", "Bash(py award-tracker/tools/award.py:*)",
    "mcp__claude-in-chrome",
]


def log(msg: str) -> None:
    line = f"{datetime.now(KST):%Y-%m-%d %H:%M:%S} {msg}"
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    ui_status(msg)


def run(cmd, timeout=300):
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=NO_WINDOW)


def remote_requests() -> list[dict]:
    """GitHub 의 최신 requests.json (내려받기만, 작업 폴더는 건드리지 않음)."""
    if run(["git", "fetch", "-q", "origin", "main"], 120).returncode != 0:
        raise RuntimeError("git fetch 실패 (인터넷 연결 확인)")
    s = run(["git", "show", "origin/main:award-tracker/requests.json"])
    if s.returncode != 0:
        return []
    return (json.loads(s.stdout or "{}") or {}).get("requests") or []


def award(*args, timeout=600):
    return run([sys.executable.replace("pythonw", "python"), "award-tracker/tools/award.py", *args], timeout)


def handle() -> None:
    c = award("requests", "claim")
    if c.returncode != 0:
        log("요청 가져오기 실패: " + (c.stderr or c.stdout).strip()[-300:])
        return
    commands = [ln for ln in c.stdout.splitlines() if ln.startswith("python award-tracker/tools/award.py refresh")]
    if not commands:
        log("처리할 요청이 없어요.")
        return
    log(f"조회 시작: 명령 {len(commands)}개")
    (PC / "tmp").mkdir(exist_ok=True)
    prompt = PROMPT.format(commands="\n".join(commands))
    ok, note = True, None
    try:
        r = run(["claude", "-p", prompt, "--chrome", "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED],
                RUN_TIMEOUT)
        log("Claude 결과: " + (r.stdout or r.stderr).strip()[-800:])
        if r.returncode != 0:
            ok, note = False, "Claude 실행 오류"
    except subprocess.TimeoutExpired:
        ok, note = False, "시간 초과"
    alerts = json.loads((TRACKER / "site/data/alerts.json").read_text(encoding="utf-8") or "{}")
    status = alerts.get("status")
    if status == "running":   # Claude 가 finish 를 못 하고 끝남 → 대신 마무리해서 앱 · 메일에 알림
        award("finish", "error", "--message", f"자동 조회가 끝까지 가지 못했어요 ({note or '원인 모름'})")
        award("publish")
        ok = False
    elif status != "ok":
        ok, note = False, note or alerts.get("message") or status
    d = award("requests", "close", *([] if ok else ["--failed"]), *(["--message", note] if note else []))
    log(("조회 끝" if ok else "조회 실패") + f" · {d.stdout.strip()}")


def loop() -> None:
    log("대기 시작 (1분마다 요청 확인)")
    while True:
        try:
            reqs = remote_requests()
            waiting = [x for x in reqs if x.get("status") in ("pending", "running")]
            if waiting:
                last = max(datetime.fromisoformat(x["requested_at"]) for x in waiting)
                left = GATHER - (datetime.now(KST) - last).total_seconds()
                if left > 0:
                    ui_status(f"요청 {len(waiting)}건 · {int(left)}초 뒤 시작")
                    time.sleep(min(left, CHECK_EVERY))
                    continue
                handle()
            else:
                ui_status(f"대기 중 · {datetime.now(KST):%H:%M} 확인, 요청 없음")
        except Exception as e:  # noqa: BLE001 — 대기 프로그램은 멈추지 않고 다음 확인 때 다시 해요
            log(f"오류: {e}")
        time.sleep(CHECK_EVERY)


# ------------------------------------------------------------ 작은 상태 창
_label = None


def ui_status(msg: str) -> None:
    if _label is not None:
        _label.after(0, lambda: _label.config(text=msg))


def main() -> None:
    global _label
    try:   # 한 번만 실행 (이미 떠 있으면 조용히 끝남)
        lock = socket.socket()
        lock.bind(("127.0.0.1", 48651))
    except OSError:
        return
    root = tk.Tk()
    root.title("마일 좌석 요청 대기")
    root.geometry("360x80")
    root.resizable(False, False)
    tk.Label(root, text="휴대폰 앱의 '이 날짜 다시 조회' 를 기다려요. 창을 닫으면 멈춰요.", wraplength=340).pack(pady=(8, 2))
    _label = tk.Label(root, text="시작 중…", fg="#1a4fa0", wraplength=340)
    _label.pack()
    root.iconify()
    threading.Thread(target=loop, daemon=True).start()
    root.mainloop()
    lock.close()


if __name__ == "__main__":
    main()
