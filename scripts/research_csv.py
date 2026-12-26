"""Run the research report on a folder of daily CSVs.  python scripts/research_csv.py <folder> <out.html> [since]"""
import sys, time
sys.path.insert(0, ".")
sys.path.insert(0, "scripts")
from csv_frames import load_dir
from ema_backtester import research

folder, out = sys.argv[1], sys.argv[2]
since = sys.argv[3] if len(sys.argv) > 3 else "2016-01-01"
t0 = time.time()
frames = load_dir(folder, since=since)
print(f"{len(frames)} stocks loaded from {folder} (since {since})", flush=True)
R = research.run_research(frames)
research.write_report(R, out, out.replace(".html", ".json"))
print(f"done in {time.time() - t0:.0f}s -> {out}")
