#!/usr/bin/env python3

# ===== Imports =====
from __future__ import annotations

import time
import curses
import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ===== Configuration =====
REPORTS_DIR = Path("reports")
GRAPHS_DIR = Path("graphs")
HISTORY_CSV = Path("history.csv")

TICK_MS = 100

# ===== Constants =====
EVENT_MAP ={ 
    ord("n") : "CHAPTER",
    ord("p") : "PAUSE",
    ord("r") : "RESUME",
    ord("e") : "END",
    ord("q") : "QUIT"
}

# ===== Data Model =====
@dataclass
class ChapterStat:
    index: int
    active_seconds: float = 0.0

@dataclass
class SessionSummary:
    date: str
    start_time: str
    end_time: str
    wall_seconds: float
    active_seconds: float
    break_seconds: float
    chapters: list[ChapterStat]

# ===== Formatting helpers =====
def fmt_clock(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")

def fmt_date(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

def fmt_hms(seconds: float) -> str:
    s = int(round(seconds))
    h = s // 3600
    m = (s %3600) // 60
    sec = s % 60
    if h > 0:
        return f"{h}h {m:02d}m {sec:02d}s"
    return f"{m}m {sec:02d}s"

# ===== Event capture / UI =====
def run_tracker_curses(stdscr) -> list[dict[str, Any]] | None:
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.timeout(TICK_MS)

    events: list[dict[str, Any]] = [{"ts": time.time(), "type": "START", "meta": {}}]
    chapter_index = 1

    running = True
    active_seconds = 0.0
    last_tick = time.time()
    status_line = "Ready"

    while True:
        now = time.time()
        dtick = now - last_tick
        if running:
            active_seconds += dtick
        last_tick = now

        stdscr.erase()
        stdscr.addstr(0, 0, "Study Tracker (n = next, p = pause, r = resume, e = end, q = quit)")
        stdscr.addstr(2, 0, f"State: {'RUNNING' if running else 'PAUSED'}")
        stdscr.addstr(3, 0, f"Active Time: {fmt_hms(active_seconds)}")
        stdscr.addstr(4, 0, f"Chapters recorded: {chapter_index}")
        stdscr.addstr(6, 0, f"Last event: {events[-1]['type'] if events else 'None'}")
        stdscr.addstr(8, 0, f"Status: {status_line}")

        key = stdscr.getch()
        if key == -1:
            continue

        if key not in EVENT_MAP:
            status_line = "What? No, not even an option..."
            continue

        etype = EVENT_MAP[key]

        if etype == "QUIT":
            status_line = "QUIT Without Saving."
            return None
        
        if etype == "PAUSE" and not running:
            status_line = "Already paused. r to RESUME."
            continue
        if etype == "RESUME" and running:
            status_line = "Already running. p to PAUSE."
            continue

        meta: dict[str, Any] = {}
        if etype == "CHAPTER":
            chapter_index += 1
            meta = {"index": chapter_index}

        events.append({"ts": time.time(), "type": etype, "meta": meta})

        if etype == "PAUSE":
            running = False
            status_line = "Paused."
        elif etype == "RESUME":
            running = True
            status_line = "RESUMED."
        elif etype == "CHAPTER":
            status_line = f"Chapter {chapter_index} recorded."
        elif etype == "END":
            status_line = "Ending Session..."
            break

    return events

# ===== Summary computation =====
def compute_summary(events: list[dict[str, Any]]) -> SessionSummary:
    if not events or events[0].get("type") != "START":
        raise ValueError("Events must start with a START event")
    if events[-1].get("type") != "END":
        raise ValueError("Events must end with an END event")
    
    start_ts = float(events[0]["ts"])
    end_ts = float(events[-1]["ts"])
    if end_ts < start_ts:
        raise ValueError("END timestamp must be >= START timestamp")
    
    running = True
    last_ts = start_ts

    active = 0.0
    breaks = 0.0

    chapter_stats: dict[int, ChapterStat] = {}
    current_chapter = 0

    def ensure_chapter(i: int) -> None:
        if i not in chapter_stats:
            chapter_stats[i] = ChapterStat(index = i)

    ensure_chapter(current_chapter)

    for ev in events[1:]:
        t = float(ev["ts"])
        delta = t - last_ts
        if delta < 0:
            raise ValueError("Event timestamp must be non-decreasing")
        
        if running:
            active += delta
            ensure_chapter(current_chapter)
            chapter_stats[current_chapter].active_seconds += delta
        else:
            breaks += delta

        etype = ev.get("type")
        if etype == "PAUSE":
            running = False
        elif etype == "RESUME":
            running = True
        elif etype == "CHAPTER":
            idx = int(ev.get("meta", {}).get("index", current_chapter + 1))
            current_chapter = idx
            ensure_chapter(current_chapter)
        elif etype == "END":
            pass

        last_ts = t

    wall = end_ts - start_ts
    date_str = fmt_date(start_ts)
    chapters_sorted = [chapter_stats[i] for i in sorted(chapter_stats.keys()) if i != 0]

    return SessionSummary(
        date = date_str,
        start_time=fmt_clock(start_ts),
        end_time=fmt_clock(end_ts),
        wall_seconds=wall,
        active_seconds=active,
        break_seconds=breaks,
        chapters=chapters_sorted,
    )

# ===== Persistence (report, history, graph) =====
def write_report(summary: SessionSummary, events: list[dict[str, Any]]) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = summary.start_time.replace(":", "-")
    report_path = REPORTS_DIR / f"{summary.date}_{timestamp}.txt"
    
    lines: list[str] = []
    lines.append(f"Study Session Report -- {summary.date}")
    lines.append(f"Start :  {summary.start_time}")
    lines.append(f"End :    {summary.end_time}")
    lines.append("")
    lines.append(f"Wall time :      {fmt_hms(summary.wall_seconds)}")
    lines.append(f"Active time :    {fmt_hms(summary.active_seconds)}")
    lines.append(f"Break time :     {fmt_hms(summary.break_seconds)}")
    lines.append("")
    lines.append("Chapters: ")
    if not summary.chapters:
        lines.append("  (no chapters recorded)")
    else: 
        for ch in summary.chapters:
            lines.append(f"  - Chapters {ch.index}: {fmt_hms(ch.active_seconds)}")
    lines.append("")
    lines.append("Event Log (clock time): ")
    for ev in events:
        ts = float(ev["ts"])
        t = dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")
        meta = ev.get("meta", {})
        meta_str = ""
        if meta: 
            meta_str = f" {meta}"
        lines.append(f" {t} -- {ev.get('type')}{meta_str}")
    
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path

def append_history(summary: SessionSummary) -> None:
    is_new = not HISTORY_CSV.exists()
    with HISTORY_CSV.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "active_minutes", "break_minutes", "chapters"])
        if is_new:
            writer.writeheader()
        writer.writerow(
            {
                "date": summary.date,
                "active_minutes": round(summary.active_seconds / 60, 1),
                "break_minutes": round(summary.break_seconds / 60, 1),
                "chapters": len(summary.chapters)
            }
        )

def plot_history() -> Path | None:
    if not HISTORY_CSV.exists():
        return None
    
    dates: list[dt.date] = []
    active_minutes: list[float] = []

    with HISTORY_CSV.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                dates.append(dt.datetime.strptime(row["date"], "%Y-%m-%d").date())
                active_minutes.append(float(row["active_minutes"]))
            except Exception: 
                continue

    if not dates:
        return None
    
    paired = sorted(zip(dates, active_minutes), key = lambda x: x[0])
    dates, active_minutes = zip(*paired)

    GRAPHS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = GRAPHS_DIR / "progress.png"

    try:
        import matplotlib.pyplot as plt
        plt.figure()
        plt.plot(dates, active_minutes, marker="o")
        plt.title("Study Time (Active minutes) by Day")
        plt.xlabel("Date")
        plt.ylabel("Active Minutes")
        plt.xticks(rotation = 45, ha = "right")
        plt.tight_layout()
        plt.savefig(out_path)
        plt.close()

    except Exception:
        return None
    
    return out_path
    

# ===== Main entry point =====
def main() -> None:
    events = curses.wrapper(run_tracker_curses)
    if events is None:
        print("Session QUIT without saving.")
        return
    
    print("DEBUG last event:", events[-1]["type"])
    
    if not events or events[-1].get("type") != "END":
        print("Session ended unexpectedly (no END event). Not saving.")
        print("Last event was:", events[-1]["type"] if events else "None")
        return

    summary = compute_summary(events)
    report_path = write_report(summary, events)
    append_history(summary)
    graph_path = plot_history()

    print("\nSaved:")
    print(f"    report: {report_path}")
    if graph_path:
        print(f"    Graph: {graph_path}")
    else:
        print(" Graph:  (not generated -- check matplotlib install / history.csv)")

    print("\nToday: ")
    print(f"    Active:     {fmt_hms(summary.active_seconds)}")
    print(f"    Breaks:     {fmt_hms(summary.break_seconds)}")
    print(f"    Chapters:   {len(summary.chapters)}")

if __name__ == "__main__":
    main()