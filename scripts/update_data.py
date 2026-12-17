#!/usr/bin/env python3
"""Fetch FC Barcelona fixtures/results and standings from ESPN and write data.json.

Stdlib only. ESPN has no official public API; these are the public JSON
endpoints that power espn.com, so they may change or break without notice.

Safety contract:
- On any fetch/parse/validation failure, the existing data.json is left
  completely untouched and the script exits non-zero.
- data.json is only rewritten when the substantive content changed
  (the "asOf" timestamp is ignored when comparing), so an hourly
  schedule does not produce commit spam.
- Writes are atomic (temp file + os.replace).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BARCELONA_ID = "83"
LEAGUES = [
    # (espn slug, competition key, Persian competition name)
    ("esp.1", "laliga", "لالیگا"),
    ("uefa.champions", "ucl", "لیگ قهرمانان اروپا"),
]
BASE = "https://site.api.espn.com"
MAX_FIXTURES = 12
MAX_RESULTS = 12

# Persian display names for teams Barcelona commonly meets.
# Unknown teams fall back to their English ESPN name.
TEAM_FA = {
    "Barcelona": "بارسلونا",
    # LaLiga
    "Real Madrid": "رئال مادرید",
    "Atlético Madrid": "اتلتیکو مادرید",
    "Atletico Madrid": "اتلتیکو مادرید",
    "Real Betis": "رئال بتیس",
    "Sevilla": "سویا",
    "Real Sociedad": "رئال سوسیداد",
    "Athletic Club": "اتلتیک بیلبائو",
    "Villarreal": "ویارئال",
    "Alavés": "آلاوس",
    "Racing Santander": "راسینگ سانتاندر",
    "Deportivo": "دپورتیوو لاکرونیا",
    "Deportivo La Coruña": "دپورتیوو لاکرونیا",
    "Osasuna": "اوساسونا",
    "Espanyol": "اسپانیول",
    "Rayo Vallecano": "رایو وایکانو",
    "Valencia": "والنسیا",
    "Celta Vigo": "سلتاویگو",
    "Levante": "لوانته",
    "Getafe": "ختافه",
    "Elche": "الچه",
    "Málaga": "مالاگا",
    "Girona": "خیرونا",
    "Mallorca": "مایورکا",
    "Las Palmas": "لاس پالماس",
    "Leganés": "لگانس",
    "Real Valladolid": "رئال وایادولید",
    "Granada": "گرانادا",
    "Cádiz": "کادیس",
    "Almería": "آلمریا",
    "Oviedo": "اوویدو",
    "Real Oviedo": "اوویدو",
    # Champions League / Europe
    "Paris Saint-Germain": "پاری‌سن‌ژرمن",
    "Como": "کومو",
    "Borussia Dortmund": "دورتموند",
    "Liverpool": "لیورپول",
    "Sporting CP": "اسپورتینگ لیسبون",
    "Arsenal": "آرسنال",
    "Aston Villa": "استون ویلا",
    "Manchester City": "منچسترسیتی",
    "Manchester United": "منچستریونایتد",
    "Galatasaray": "گالاتاسرای",
    "Internazionale": "اینتر",
    "Inter Milan": "اینتر",
    "FC Porto": "پورتو",
    "Club Brugge": "کلوب بروژ",
    "Fenerbahce": "فنرباغچه",
    "Fenerbahçe": "فنرباغچه",
    "Bayern Munich": "بایرن مونیخ",
    "Shakhtar Donetsk": "شاختار دونتسک",
    "LASK Linz": "لاسک",
    "VfB Stuttgart": "اشتوتگارت",
    "Viking FK": "وایکینگ",
    "Napoli": "ناپولی",
    "RB Leipzig": "لایپزیگ",
    "Lille": "لیل",
    "Bodo/Glimt": "بودو گلیمت",
    "AS Roma": "رم",
    "Lens": "لانس",
    "PSV Eindhoven": "آیندهوون",
    "Slavia Prague": "اسلاویا پراگ",
    "AEK Athens": "آاک آتن",
    "Feyenoord Rotterdam": "فاینورد",
    "Sabah FK": "صباح",
    "Slovan Bratislava": "اسلوان براتیسلاوا",
    "Chelsea": "چلسی",
    "Tottenham Hotspur": "تاتنهام",
    "Newcastle United": "نیوکاسل",
    "Celtic": "سلتیک",
    "Rangers": "رنجرز",
    "Ajax": "آژاکس",
    "Benfica": "بنفیکا",
    "Marseille": "مارسی",
    "Monaco": "موناکو",
    "Atalanta": "آتالانتا",
    "Juventus": "یوونتوس",
    "AC Milan": "میلان",
    "Lazio": "لاتزیو",
    "Eintracht Frankfurt": "آینتراخت فرانکفورت",
    "Bayer Leverkusen": "بایر لورکوزن",
    "Olympiacos": "المپیاکوس",
    "Dinamo Zagreb": "دینامو زاگرب",
    "Red Star Belgrade": "ستاره سرخ بلگراد",
    "Copenhagen": "کپنهاگ",
    "Sparta Prague": "اسپارتا پراگ",
    "Young Boys": "یانگ بویز",
    "Salzburg": "سالزبورگ",
    "Sturm Graz": "اشتورم گراتس",
    "Brest": "برست",
    "Girona FC": "خیرونا",
    "Bologna": "بولونیا",
    "Qarabag": "قره‌باغ",
    "Kairat Almaty": "قیرات آلماتی",
    "Pafos FC": "پافوس",
    "Union Saint-Gilloise": "یونیون سن‌ژیلواز",
}


def fetch_json(url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "barcelona-tracker/1.0 (personal static site)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def team_fa(name_en):
    return TEAM_FA.get(name_en, name_en)


def score_of(competitor):
    score = competitor.get("score")
    if isinstance(score, dict):
        value = score.get("value")
        return int(value) if value is not None else None
    if isinstance(score, (int, float)):
        return int(score)
    return None


def parse_event(event, comp_key, comp_fa):
    comp = event["competitions"][0]
    competitors = comp["competitors"]
    home = next(c for c in competitors if c.get("homeAway") == "home")
    away = next(c for c in competitors if c.get("homeAway") == "away")
    home_en = home["team"]["displayName"]
    away_en = away["team"]["displayName"]
    status_type = comp.get("status", {}).get("type", {})
    completed = bool(status_type.get("completed"))
    live = status_type.get("state") == "in"
    venue = (comp.get("venue") or {}).get("fullName") or ""
    return {
        "id": f"{comp_key}-{event['id']}",
        "competition": comp_fa,
        "competitionKey": comp_key,
        "kickoffUtc": event["date"],
        "homeTeam": team_fa(home_en),
        "homeTeamEn": home_en,
        "awayTeam": team_fa(away_en),
        "awayTeamEn": away_en,
        "homeScore": score_of(home) if (completed or live) else None,
        "awayScore": score_of(away) if (completed or live) else None,
        "barcaHome": home["team"].get("id") == BARCELONA_ID,
        "venue": venue,
        "live": live,
        "_completed": completed,
    }


def parse_standings(payload):
    children = payload.get("children") or []
    if not children:
        raise ValueError("standings payload has no children")
    entries = children[0]["standings"]["entries"]
    if not entries:
        raise ValueError("standings payload has no entries")
    table = []
    for entry in entries:
        stats = {s["name"]: s.get("value") for s in entry.get("stats", [])}

        def stat(name):
            value = stats.get(name)
            return int(value) if value is not None else 0

        name_en = entry["team"]["displayName"]
        table.append(
            {
                "rank": stat("rank"),
                "team": team_fa(name_en),
                "teamEn": name_en,
                "played": stat("gamesPlayed"),
                "won": stat("wins"),
                "drawn": stat("ties"),
                "lost": stat("losses"),
                "goalsFor": stat("pointsFor"),
                "goalsAgainst": stat("pointsAgainst"),
                "goalDifference": stat("pointDifferential"),
                "points": stat("points"),
                "isBarcelona": entry["team"].get("id") == BARCELONA_ID,
            }
        )
    table.sort(key=lambda row: row["rank"])
    if not any(row["isBarcelona"] for row in table):
        raise ValueError("Barcelona missing from standings")
    return table


def build_data():
    fixtures = []
    results = []
    tables = {}
    for slug, comp_key, comp_fa in LEAGUES:
        played = fetch_json(
            f"{BASE}/apis/site/v2/sports/soccer/{slug}/teams/{BARCELONA_ID}/schedule"
        )
        upcoming = fetch_json(
            f"{BASE}/apis/site/v2/sports/soccer/{slug}/teams/{BARCELONA_ID}/schedule?fixture=true"
        )
        standings = fetch_json(f"{BASE}/apis/v2/sports/soccer/{slug}/standings")
        for event in played.get("events", []):
            parsed = parse_event(event, comp_key, comp_fa)
            if parsed["_completed"]:
                results.append(parsed)
        for event in upcoming.get("events", []):
            parsed = parse_event(event, comp_key, comp_fa)
            if not parsed["_completed"]:
                fixtures.append(parsed)
        tables[comp_key] = parse_standings(standings)

    # De-duplicate by id (a live match could appear in both feeds).
    fixtures = list({m["id"]: m for m in fixtures}.values())
    results = list({m["id"]: m for m in results}.values())
    fixtures.sort(key=lambda m: m["kickoffUtc"])
    results.sort(key=lambda m: m["kickoffUtc"], reverse=True)
    fixtures = fixtures[:MAX_FIXTURES]
    results = results[:MAX_RESULTS]
    for match in fixtures + results:
        match.pop("_completed", None)

    if not results and not fixtures:
        raise ValueError("no matches returned from ESPN")

    return {
        "asOf": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nextMatch": fixtures[0] if fixtures else None,
        "fixtures": fixtures,
        "results": results,
        "laligaTable": tables["laliga"],
        "uclTable": tables["ucl"],
    }


def substantive(data):
    """Data without the timestamp, for change comparison."""
    return {k: v for k, v in data.items() if k != "asOf"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent.parent / "data.json"),
        help="path to data.json (default: repo root)",
    )
    args = parser.parse_args()
    output = Path(args.output)

    try:
        data = build_data()
    except (urllib.error.URLError, ValueError, KeyError, IndexError, StopIteration) as exc:
        print(f"ERROR: update failed, {output} left untouched: {exc}", file=sys.stderr)
        return 1

    if output.exists():
        try:
            existing = json.loads(output.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            existing = None
        if existing is not None and substantive(existing) == substantive(data):
            print("No substantive change; data.json not rewritten.")
            return 0

    tmp = output.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp, output)
    print(
        f"Wrote {output}: {len(data['fixtures'])} fixtures, "
        f"{len(data['results'])} results, "
        f"LaLiga table {len(data['laligaTable'])} rows, "
        f"UCL table {len(data['uclTable'])} rows, asOf {data['asOf']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
