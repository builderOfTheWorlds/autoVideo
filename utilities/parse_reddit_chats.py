import csv
from collections import defaultdict
from pathlib import Path

INPUT_CSV = Path("docs/redditChats/messages_archive.csv")
OUTPUT_DIR = Path("docs/redditChats/threads")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    threads = defaultdict(list)

    with open(INPUT_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            threads[row["thread_id"]].append(row)

    for thread_id, messages in threads.items():
        messages.sort(key=lambda r: r["date"])
        lines = [f"{m['from']}: {m['body']}" for m in messages]
        out_path = OUTPUT_DIR / f"{thread_id}.txt"
        out_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"Wrote {len(threads)} thread files to {OUTPUT_DIR}/")


if __name__ == "__main__":
    main()
