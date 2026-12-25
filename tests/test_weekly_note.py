"""🗓️ scripts/weekly_note.py: last week's merged pull requests across the fleet, as plain Markdown (docs/weekly-view.md)."""
from __future__ import annotations

import importlib.util
import re
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("weekly_note", ROOT / "scripts/weekly_note.py")
note = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(note)


def test_the_week_is_the_last_complete_one_in_japan_time():
    assert note.last_week(datetime(2026, 11, 27, 7, 40, tzinfo=note.JST)) == date(2026, 11, 16)
    assert note.last_week(datetime(2026, 11, 29, 15, 7, tzinfo=timezone.utc)) == date(2026, 11, 23)     # the Monday 00:07 JST run: the week turned
    assert note.last_week(datetime(2026, 11, 29, 14, 59, tzinfo=timezone.utc)) == date(2026, 11, 16)    # Sunday 23:59 JST: not yet


def test_the_merged_pulls_come_from_the_rest_search_a_hundred_a_page():
    seen = []

    def get(path):
        seen.append(path)
        page = int(re.search(r"&page=(\d+)$", path)[1])
        items = [{"number": n, "title": f"t{n}", "html_url": f"https://github.com/o/r/pull/{n}", "labels": [{"name": "bug"}] * (n % 2),
                  "repository_url": "https://api.github.com/repos/o/r", "pull_request": {"merged_at": "2026-11-16T02:00:00Z"}}
                 for n in range(1, 101 if page == 1 else 4)]
        return {"items": items, "total_count": 103}

    pulls, total = note.fetch_merged("o", date(2026, 11, 16), get=get)
    assert len(pulls) == total == 103 and len(seen) == 2 and pulls[0]["repository"] == "r" and pulls[1]["labels"] == []
    assert "graphql" not in seen[0] and seen[0] == ("search/issues?q=org%3Ao%20is%3Apr%20is%3Amerged%20merged%3A2026-11-16T00%3A00%3A00"
                                                    "%2B09%3A00..2026-11-22T23%3A59%3A59%2B09%3A00&per_page=100&page=1")


def test_the_note_is_tables_of_numbers_then_the_newest_links():
    week = [{"number": 7, "title": "late  on | Sunday [x](javascript:alert(1))", "url": "https://github.com/o/r/pull/7",
             "merged": "2026-11-22T14:59:59Z", "repository": "r", "labels": ["bug", "a|b"]},
            {"number": 5, "title": "early on Monday", "url": "https://github.com/o/s/pull/5", "merged": "2026-11-15T15:00:00Z",
             "repository": "s", "labels": []},
            {"number": 6, "title": "midweek", "url": "https://github.com/o/r/pull/6", "merged": "2026-11-18T03:00:00Z",
             "repository": "r", "labels": ["bug"]}]
    text = note.weekly_note(week, date(2026, 11, 16), "o", limit=2, total=4)
    assert text.startswith("# 🗓️ 2026-11-16（月）〜 11-22（日）\n\nこの週に o のリポジトリでマージした PR は 4 本です。表は GitHub の検索が返した 3 本ぶんです。\n")
    assert "| 11-16（月） | 1 |\n| 11-17（火） | 0 |\n| 11-18（水） | 1 |" in text and "| 11-22（日） | 1 |\n" in text      # days are Japan's
    assert "| リポジトリ | PR |\n|---|---:|\n| r | 2 |\n| s | 1 |\n" in text
    assert "| bug | 2 |\n| a\\|b | 1 |\n| （なし） | 1 |\n" in text
    assert ("- r [#7 late on | Sunday \\[x\\](javascript:alert(1))](https://github.com/o/r/pull/7)\n- r [#6 midweek](https://github.com/o/r/pull/6)\n\n"
            "ほか 2 本は [GitHub の一覧](https://github.com/pulls?q=org%3Ao%20is%3Apr%20is%3Amerged%20merged%3A") in text
    empty = note.weekly_note([], date(2026, 11, 16), "o")
    assert "PR は 0 本です。\n" in empty and "## 🏷️" not in empty and empty.count("| 0 |") == 7


def test_the_committed_note_is_the_generators_and_the_workflow_writes_it_every_monday():
    committed = (ROOT / "docs/weekly-view.md").read_text(encoding="utf-8")
    monday = date.fromisoformat(re.match(r"# 🗓️ (\d{4}-\d\d-\d\d)（月）", committed)[1])
    assert monday.weekday() == 0 and committed.startswith(note.weekly_note([], monday).split("\n")[0] + "\n")
    assert committed.endswith(note.weekly_note([], monday).rstrip("\n").split("\n")[-1] + "\n")
    workflow = (ROOT / ".github/workflows/weekly-note.yml").read_text(encoding="utf-8")
    assert "- cron: '7 15 * * 0'" in workflow                                                      # Monday 00:07 JST
    assert "run: python3 -S scripts/weekly_note.py --output docs/weekly-view.md" in workflow
    assert 'run: bash scripts/publish_changes.sh "🗓️ Refresh the weekly note" docs/weekly-view.md' in workflow
