"""Read the existing taxonomy catalog, restricted to matching indexed snapshots."""
import bisect
import json

from tools.database_paths import sqlite_uri

from .index import load_chart


def browse(db, path, params):
    if not path.exists():
        raise ValueError("패턴 분류 카탈로그가 없습니다. python -m pattern_taxonomy.build를 먼저 실행해주세요.")
    db.execute("ATTACH DATABASE ? AS taxonomy", (sqlite_uri(path),))
    taxonomy = json.loads(db.execute("SELECT value FROM taxonomy.meta WHERE key='taxonomy'").fetchone()[0])
    # Timing-offset measurements remain archived evidence, not a browse category.
    categories = [c for c in taxonomy["categories"] if c["id"] != "boundary_offset"]
    category = params.get("category", "")
    if category and category not in {c["id"] for c in categories}:
        raise ValueError("알 수 없는 패턴 분류입니다.")
    limit = int(params.get("limit", 20))
    offset = int(params.get("offset", 0))
    if not 1 <= limit <= 50 or offset < 0:
        raise ValueError("잘못된 페이지 범위입니다.")
    where, args = ["p.chart_key=c.chart_key", "t.chart_key=c.chart_key", "t.sha256=c.sha256",
                   "p.category != 'boundary_offset'"], []
    for field in ("category", "subtype"):
        if params.get(field):
            where.append("p." + field + "=?")
            args.append(params[field])
    # Natural-language shortcuts select the established classifications, not new detectors.
    term = params.get("q", "").strip()
    if len(term) > 200:
        raise ValueError("검색어는 200자 이내로 입력해주세요.")
    if "FX" in term.upper() and any(s in term for s in ("섞", "복합", "포함")):
        where.append("p.primary_label LIKE '%FX%'")
        for word in ("FX가", "FX를", "FX", "fx가", "fx를", "fx", "섞인", "복합", "포함"):
            term = term.replace(word, " ")
    for word in term.split():
        where.append("(p.subtype LIKE ? ESCAPE '\\' OR p.primary_label LIKE ? ESCAPE '\\' OR t.song LIKE ? ESCAPE '\\')")
        like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        args.extend([like] * 3)
    fx = params.get("fx", "")
    if fx not in ("", "inputs", "held", "none"):
        raise ValueError("알 수 없는 FX 조건입니다.")
    if fx == "inputs":
        where.append("json_extract(p.evidence,'$.fx_integration.input_count')>0")
    elif fx == "held":
        where.append("json_array_length(json_extract(p.evidence,'$.fx_integration.held_spans'))>0")
    elif fx == "none":
        where.append("json_extract(p.evidence,'$.fx_integration.input_count')=0 AND json_array_length(json_extract(p.evidence,'$.fx_integration.held_spans'))=0")
    base = " FROM taxonomy.patterns p JOIN taxonomy.charts t JOIN main.charts c WHERE " + " AND ".join(where)
    total = db.execute("SELECT count(*)" + base, args).fetchone()[0]
    rows = db.execute("SELECT p.evidence" + base + " ORDER BY p.chart_key,p.start_q,p.id LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    results, loaded = [], {}
    for row in rows:
        r = json.loads(row[0])
        key = r["chart_key"]
        if key not in loaded:
            loaded[key] = load_chart(db, key)
        chart = loaded[key]
        last = r["last_event"]["quarter_beat"]
        i = bisect.bisect_right(chart.onset_qs, last)
        end = chart.onset_qs[i] if i < len(chart.onset_qs) else chart.end
        r["search_end"] = chart.locate(end)
        r["search_range_note"] = "마지막 관측 사건 포함, 다음 새 입력 직전까지 선택; 음악적 구절 경계 확정 아님"
        item = {k: r[k] for k in ("id", "category", "subtype", "primary", "chart_key", "song", "difficulty", "start", "last_event", "search_end", "search_range_note", "sequence", "sixteenth_equivalent_bpm", "fx_integration", "chart_sha256", "source_url", "classification_status", "review_status")}
        item.update(focus_speed_basis=r.get("focus_speed_basis", "새 입력"), rhythm_label=r.get("rhythm_label"))
        results.append(item)
    return {"categories": categories, "total": total, "offset": offset, "limit": limit, "results": results,
            "provenance": "pattern_taxonomy/catalog.sqlite; SHA-matched to current search index"}
