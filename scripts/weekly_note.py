#!/usr/bin/env python3
"""🗓️ The weekly note (docs/weekly-view.md): the pull requests merged across myon-bioinformatics in the last complete week
(Monday to Sunday, Japan time), as plain Markdown that reads the same on GitHub and in any rich-Markdown renderer.

Python 3.12+, standard library only. ``weekly_note`` turns the pulls into Markdown (tables of numbers a renderer may draw as bars,
then the newest with their links); ``python3 -S scripts/weekly_note.py --output docs/weekly-view.md`` fetches them with GitHub's
REST search (``GITHUB_TOKEN`` when set) and writes the file. Moved here from the portfolio's ``repos_catalog.py --weekly``.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta, timezone

JST = timezone(timedelta(hours=9))
WEEKDAYS = "月火水木金土日"
OWNER = "myon-bioinformatics"


def last_week(now: datetime | None = None) -> date:
    """The Monday of the last complete week (Monday to Sunday, Japan time): the note changes once a week."""
    today = (now or datetime.now(JST)).astimezone(JST).date()
    return today - timedelta(days=today.weekday() + 7)


def merged_query(owner: str, monday: date) -> str:
    start = datetime.combine(monday, time.min, JST)
    return f"org:{owner} is:pr is:merged merged:{start.isoformat()}..{(start + timedelta(days=7, seconds=-1)).isoformat()}"


def _get(path: str) -> dict:
    headers = {"accept": "application/vnd.github+json", "user-agent": "myon-weekly-note"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/{path}", headers=headers), timeout=30) as response:
        return json.load(response)


def fetch_merged(owner: str, monday: date, get=_get) -> tuple[list[dict], int]:
    """The pull requests of ``owner``'s repositories merged in the week that starts on ``monday`` (100 a page, 10 pages at most:
    GitHub's search hands out 1,000 at most), with how many there were in all."""
    query, pulls, total = urllib.parse.quote(merged_query(owner, monday), safe=""), [], 0
    for page in range(1, 11):
        answer = get(f"search/issues?q={query}&per_page=100&page={page}")
        items, total = answer["items"], max(total, answer.get("total_count", 0))
        pulls += [{"number": item["number"], "title": item["title"], "url": item["html_url"], "merged": item["pull_request"]["merged_at"],
                   "repository": item["repository_url"].rsplit("/", 1)[-1], "labels": [label["name"] for label in item["labels"]]}
                  for item in items]
        if len(items) < 100:
            break
    return pulls, max(total, len(pulls))


def _table(head: str, counts: dict) -> list[str]:
    cell = lambda text: " ".join(str(text).split()).replace("|", "\\|")
    return [f"| {head} | PR |", "|---|---:|",
            *(f"| {cell(name)} | {count} |" for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])))]


def weekly_note(pulls: list[dict], monday: date, owner: str = OWNER, limit: int = 20, total: int | None = None) -> str:
    """🗓️ The week as Markdown: how many were merged each day, in each repository and under each label, then the newest
    ``limit`` with their links (titles escaped so a title cannot write a link). ``total`` is the search's own count, when it
    found more than it handed out."""
    total = max(total or 0, len(pulls))
    day = lambda at: f"{monday + timedelta(days=at):%m-%d}（{WEEKDAYS[at]}）"
    merged = lambda pull: datetime.fromisoformat(pull["merged"].replace("Z", "+00:00")).astimezone(JST)
    per_day = [sum((merged(pull).date() - monday).days == at for pull in pulls) for at in range(7)]
    repositories, labels = {}, {}
    for pull in pulls:
        repositories[pull["repository"]] = repositories.get(pull["repository"], 0) + 1
        for name in pull["labels"] or ["（なし）"]:
            labels[name] = labels.get(name, 0) + 1
    link_text = lambda text: re.sub(r"([\\\[\]])", r"\\\1", " ".join(str(text).split()))
    lines = [f"# 🗓️ {monday:%Y-%m-%d}（月）〜 {monday + timedelta(days=6):%m-%d}（日）", "",
             f"この週に {owner} のリポジトリでマージした PR は {total} 本です。"
             + (f"表は GitHub の検索が返した {len(pulls)} 本ぶんです。" if total > len(pulls) else ""), "", "## 📊 日ごと", "",
             "| 日付（JST） | PR |", "|---|---:|", *(f"| {day(at)} | {count} |" for at, count in enumerate(per_day))]
    if pulls:
        newest = sorted(pulls, key=merged, reverse=True)
        lines += ["", "## 📦 リポジトリごと", "", *_table("リポジトリ", repositories),
                  "", "## 🏷️ ラベルごと", "", *_table("ラベル", labels), "", "## 🧾 マージした PR", "",
                  *(f"- {pull['repository']} [#{pull['number']} {link_text(pull['title'])}]({pull['url']})" for pull in newest[:limit])]
        if total > limit:
            search = "https://github.com/pulls?q=" + urllib.parse.quote(merged_query(owner, monday), safe="")
            lines += ["", f"ほか {total - limit} 本は [GitHub の一覧]({search}) にあります。"]
    lines += ["", "🤖 このノートは `scripts/weekly_note.py` が、毎週月曜に前の週の分を作り直します。"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default=OWNER)
    parser.add_argument("--output", default="docs/weekly-view.md")
    args = parser.parse_args(argv)
    monday = last_week()
    pulls, total = fetch_merged(args.owner, monday)
    note = weekly_note(pulls, monday, args.owner, total=total)
    with open(args.output, "w", encoding="utf-8") as output:
        output.write(note)
    print(f"🗓️ {args.output}: week of {monday}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
