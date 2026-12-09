"""Seed an isolated Windows runner with three known observations for the desktop UI test."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from shorts_research import profile, subject_terms

state_file = Path(sys.argv[1]) / "state.json"
state = json.loads(state_file.read_text(encoding="utf-8"))
now = datetime.now(timezone.utc).isoformat()
games = []
for i in range(3):
    title = f"별사탕 게임 퀴즈 {i}번, 왜 달라졌을까?"
    games.append({"videoId": f"s{i:010d}", "title": title, "channel": f"게임 표본 {i}", "category": "game",
                  "channelId": "UC" + str(i) * 22, "duration": 15 + i, "views": 86000 - i * 1000,
                  "score": 300 - i, "publishedAt": now, "terms": subject_terms(title), "palette": "cool"})
groups = {}
for name, sources in (("game", games), ("meme", []), ("trend", [])):
    groups[name] = {"checkedAt": now, "items": sources, "profile": profile(sources, now)}
state["shortsResearch"] = {"channelId": "UC" + "s" * 22, "groups": groups}
state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
