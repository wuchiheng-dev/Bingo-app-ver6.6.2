import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as bingo


def make_draw(term):
    nums = list(range(1, 21))
    return {
        "term": str(term),
        "date": "2026-11-04",
        "time": "",
        "numbers": nums,
        "draw_order": nums,
        "super_number": 20,
    }


def test_normalize_api_draw():
    item = {
        "drawTerm": 115062385,
        "bigShowOrder": [f"{n:02d}" for n in range(1, 21)],
        "openShowOrder": [f"{n:02d}" for n in range(1, 21)],
        "bullEyeTop": "20",
    }
    draw = bingo._parse_bingo_item(item, "2026-11-04")
    assert draw["term"] == "115062385"
    assert len(draw["numbers"]) == 20
    assert draw["super_number"] == 20


def test_prediction_requires_twenty_draws():
    assert bingo.predict([make_draw(115062385 - i) for i in range(10)]) == []
    result = bingo.predict([make_draw(115062385 - i) for i in range(20)])
    assert len(result) == 20
    assert all(1 <= item["number"] <= 80 for item in result)


def test_api_error_is_json(monkeypatch):
    monkeypatch.setattr(
        bingo,
        "fetch_draws",
        lambda force=False: (_ for _ in ()).throw(bingo.LotteryAPIError("test error")),
    )
    client = bingo.app.test_client()
    response = client.get("/api/data")
    assert response.status_code == 502
    assert response.is_json
    assert response.get_json()["error"] == "test error"


def test_health_endpoint():
    response = bingo.app.test_client().get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["version"] == "6.6.2"


def test_pattern_analysis_has_rows_columns_and_diagonals():
    draws = [make_draw(115062385 - i) for i in range(20)]
    analysis = bingo.analyze_patterns(draws)
    assert len(analysis["rows"]) == 8
    assert len(analysis["columns"]) == 10
    assert len(analysis["diagonals"]) > 0
    assert len(analysis["top_patterns"]) == 8


def test_prediction_includes_pattern_signals():
    draws = [make_draw(115062385 - i) for i in range(20)]
    result = bingo.predict(draws)
    assert len(result) == 20
    assert all("signals" in item for item in result)


def _official_item(term, offset=0):
    nums = [f"{((n + offset - 1) % 80) + 1:02d}" for n in range(1, 21)]
    return {
        "drawTerm": term,
        "bigShowOrder": sorted(nums, key=int),
        "openShowOrder": nums,
        "bullEyeTop": nums[-1],
    }


def test_analyze_browser_payload():
    latest_term = 115070548
    latest_item = _official_item(latest_term)
    latest = {
        "rtCode": 0,
        "rtMsg": None,
        "content": {
            "lotteryBingoLatestPost": {
                "drawTerm": latest_term,
                "dDate": "2026-12-14T15:55:00",
                "bigShowOrder": latest_item["bigShowOrder"],
                "openShowOrder": latest_item["openShowOrder"],
                "prizeNum": {"bullEye": latest_item["bullEyeTop"]},
            }
        },
    }
    history_items = [
        _official_item(latest_term - i, offset=i) for i in range(1, 25)
    ]
    history = [{
        "date": "2026-12-14",
        "payload": {
            "rtCode": 0,
            "content": {"bingoQueryResult": history_items},
        },
    }]
    client = bingo.app.test_client()
    response = client.post(
        "/api/analyze", json={"latest": latest, "history": history}
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["sample_size"] == 20
    assert len(data["draws"]) == 20
    assert len(data["display_draws"]) == 20
    assert data["display_sample_size"] == 20
    assert all("super_number" in d for d in data["display_draws"])
    assert data["draws"][0]["term"] == str(latest_term)
    assert len(data["prediction"]) == 20
    assert data["statistical_ready"] is True
    assert len(data["statistical"]["numbers"]) == 20
    assert data["statistical"]["target_term"] == str(latest_term + 1)
    assert data["hot_ready"] is True
    assert len(data["hot_numbers"]) == 10
    hot_counts = [item["count"] for item in data["hot_numbers"]]
    assert hot_counts == sorted(hot_counts, reverse=True)
    assert data["inspiration_ready"] is True
    assert len(data["inspiration"]["counts"]) == 80
    assert sum(i["count"] for i in data["inspiration"]["counts"]) == 400
    assert len(data["inspiration"]["hot4"]) == 4
    assert len(data["inspiration"]["cold4"]) == 4


def test_analyze_rejects_bad_payload():
    client = bingo.app.test_client()
    response = client.post("/api/analyze", json={"latest": {"rtCode": 1}})
    assert response.status_code == 502
    assert response.get_json()["ok"] is False


def test_statistical_recommendation_locked_per_term():
    draws = [make_draw(115070600 - i) for i in range(20)]
    first = bingo.statistical_recommendation(draws)
    second = bingo.statistical_recommendation(draws)
    assert len(first["numbers"]) == 20
    assert [x["number"] for x in first["numbers"]] == [
        x["number"] for x in second["numbers"]
    ]
    assert first["target_term"] == "115070601"
    # A new latest draw produces the next locked set.
    newer = [make_draw(115070601 - i) for i in range(20)]
    third = bingo.statistical_recommendation(newer)
    assert third["target_term"] == "115070602"


def test_hit_probability_is_hypergeometric():
    total = sum(bingo.hit_probability(20, x) for x in range(21))
    assert abs(total - 1.0) < 1e-9
    # Choosing 20 numbers: expected hits = 5.
    mean = sum(x * bingo.hit_probability(20, x) for x in range(21))
    assert abs(mean - 5.0) < 1e-9


def test_cross_year_term_and_time():
    # Terms restart each Jan 1: 2026-12-31 23:55 is 115074095 and the
    # next draw (2027-01-01 07:05) is 116000001, not 115074096.
    assert bingo._next_term(115074095, "2026-12-31", "23:55") == 116000001
    assert bingo._next_term(115070600, "2026-12-15", "10:55") == 115070601
    assert bingo._draw_time_from_term(115074095) == "23:55"
    assert bingo._draw_time_from_term(116000001) == "07:05"
    assert bingo._draw_time_from_term(115070691) == "10:55"


def test_cross_year_history_draws_keep_times():
    # Jan 1 morning: latest draw is the new year's first, history comes
    # from Dec 31 of the previous year; all 20 draws and their clock
    # times must survive, and Block 3 targets the second draw of Jan 1.
    latest_item = _official_item(116000001)
    latest = {
        "lotteryBingoLatestPost": {
            "drawTerm": 116000001,
            "dDate": "2027-01-01T07:05:00",
            "bigShowOrder": latest_item["bigShowOrder"],
            "openShowOrder": latest_item["openShowOrder"],
            "prizeNum": {"bullEye": latest_item["bullEyeTop"]},
        }
    }
    history = [
        ("2027-01-01", {"bingoQueryResult": [_official_item(116000001)]}),
        (
            "2026-12-31",
            {
                "bingoQueryResult": [
                    _official_item(115074095 - i, offset=i) for i in range(25)
                ]
            },
        ),
    ]
    draws = bingo.draws_from_contents(latest, history)
    assert len(draws) == 20
    assert draws[0]["term"] == "116000001" and draws[0]["time"] == "07:05"
    assert draws[1]["term"] == "115074095" and draws[1]["time"] == "23:55"
    assert draws[2]["time"] == "23:50"
    result = bingo.statistical_recommendation(draws)
    assert result["target_term"] == "116000002"
    assert len(result["numbers"]) == 20


def test_hot_numbers_ranked_by_recent10_frequency():
    # Number 7 appears in all 10 recent draws, 8 in 9, the rest rotate.
    draws = []
    for i in range(20):
        nums = [7, 8] if i < 9 else [7]
        filler = [21 + ((i * 18 + j) % 60) for j in range(18)]
        nums += [n for n in filler if n not in nums][: 20 - len(nums)]
        draws.append({
            "term": str(115070600 - i),
            "date": "2026-12-17",
            "time": "",
            "numbers": sorted(nums),
            "draw_order": nums,
            "super_number": nums[-1],
        })
    hot = bingo.hot_numbers(draws)
    assert len(hot) == 10
    assert hot[0]["number"] == 7 and hot[0]["count"] == 10
    assert hot[1]["number"] == 8 and hot[1]["count"] == 9
    counts = [item["count"] for item in hot]
    assert counts == sorted(counts, reverse=True)
    assert [item["rank"] for item in hot] == list(range(1, 11))


def test_homepage_has_five_blocks():
    html = bingo.app.test_client().get("/").get_data(as_text=True)
    for marker in ["①", "②", "③", "④", "⑤ 靈感圖形塊", "ver6.6.2"]:
        assert marker in html
    # Per-draw boards merged into Block 1 (latest 20, super-number gold
    # ring); Block 5 must not repeat a second per-draw board section.
    assert "① 近 20 期逐期圖形" in html
    assert "超級獎號（金框）" in html
    assert "boards20" not in html
    assert html.count('id="boards"') == 1
    # ver6.6.1/6.6.2 fast-update guards: fetch timeout, next-check status,
    # visibility recheck, slim analyze payload.
    for marker in ["fetchWithTimeout", 'id="nextCheck"',
                   "visibilitychange", "slimHistory", "age < 180 ? 2000",
                   "postBackendJson", "escapeHtml", "pendingLatestTerm",
                   "neededDays", "validGroups"]:
        assert marker in html


def test_inspiration_block_counts_hot_cold():
    draws = []
    for i in range(20):
        nums = [7, 8] if i < 9 else [7]
        filler = [21 + ((i * 18 + j) % 60) for j in range(18)]
        nums += [n for n in filler if n not in nums][: 20 - len(nums)]
        draws.append({
            "term": str(115070600 - i), "date": "2026-12-17", "time": "",
            "numbers": sorted(nums), "draw_order": nums,
            "super_number": nums[-1],
        })
    block = bingo.inspiration_block(draws)
    counts = {i["number"]: i["count"] for i in block["counts"]}
    assert counts[7] == 20 and counts[8] == 9
    assert block["hot4"][0] == 7
    assert all(counts[n] <= counts[block["cold4"][-1]] for n in block["cold4"])
    assert bingo.inspiration_block(draws[:10]) == {}


def _settle_payloads():
    # Baseline draw at 10:00, then 12 later draws every 5 minutes;
    # each later draw contains 1,2,3 plus rotating fillers.
    def item(term, nums):
        return {
            "drawTerm": term,
            "bigShowOrder": [f"{n:02d}" for n in sorted(nums)],
            "openShowOrder": [f"{n:02d}" for n in nums],
            "bullEyeTop": f"{nums[-1]:02d}",
        }
    items = []
    for i in range(13):  # terms 100..112, times 10:00..11:00
        nums = [1, 2, 3] + [21 + ((i * 17 + j) % 60) for j in range(17)]
        items.append(item(115072101 + i, nums))
    latest = {
        "rtCode": 0,
        "content": {"lotteryBingoLatestPost": {
            "drawTerm": 115072113, "dDate": "2026-12-22T11:00:00",
            "bigShowOrder": items[-1]["bigShowOrder"],
            "openShowOrder": items[-1]["openShowOrder"],
            "prizeNum": {"bullEye": items[-1]["bullEyeTop"]},
        }},
    }
    history = [{"date": "2026-12-22", "payload": {
        "rtCode": 0, "content": {"bingoQueryResult": items}}}]
    return latest, history


def test_inspiration_settle_endpoint():
    latest, history = _settle_payloads()
    client = bingo.app.test_client()
    response = client.post("/api/inspiration/settle", json={
        "latest": latest, "history": history,
        "baseline_datetime": "2026-12-22 10:00",
        "groups": {
            "inspiration": [1, 2, 3, 4],   # hits 3 every draw -> 100/draw
            "hot": [1, 2, 79, 80],
            "cold": [75, 76, 77, 78],
            "random": [5, 6, 7, 8],
        },
    })
    assert response.status_code == 200
    data = response.get_json()
    assert data["complete"] is True
    assert data["scored_count"] == 10
    assert data["scored_draws"][0]["term"] == "115072102"
    insp = data["totals"]["inspiration"]
    assert insp["hits"] == 30 and insp["hit2plus"] == 10
    assert insp["recovery"] == 1000 and insp["cost"] == 250
    assert insp["profit"] == 750


def test_inspiration_settle_incomplete_and_bad_groups():
    latest, history = _settle_payloads()
    client = bingo.app.test_client()
    response = client.post("/api/inspiration/settle", json={
        "latest": latest, "history": history,
        "baseline_datetime": "2026-12-22 10:40",  # only 4 draws after
        "groups": {"inspiration": [1, 2, 3, 4]},
    })
    data = response.get_json()
    assert data["complete"] is False and data["scored_count"] == 4
    bad = client.post("/api/inspiration/settle", json={
        "latest": latest, "history": history,
        "baseline_datetime": "2026-12-22 10:00",
        "groups": {"inspiration": [1, 1, 2, 3]},
    })
    assert bad.status_code == 502


def test_recommendation_cache_not_poisoned_by_forged_draws():
    # Same latest term but different numbers must not reuse the lock
    # computed from other (e.g. forged) draws.
    draws_a = [make_draw(115070600 - i) for i in range(20)]
    draws_b = []
    for i in range(20):
        nums = list(range(61, 81))
        draws_b.append({**make_draw(115070600 - i), "numbers": nums,
                        "draw_order": nums, "super_number": 80})
    first = bingo.statistical_recommendation(draws_a)
    second = bingo.statistical_recommendation(draws_b)
    assert first["target_term"] == second["target_term"]
    assert [x["number"] for x in first["numbers"]] != [
        x["number"] for x in second["numbers"]]


def test_analyze_rejects_non_consecutive_terms():
    latest_item = _official_item(115070548)
    latest = {"lotteryBingoLatestPost": {
        "drawTerm": 115070548, "dDate": "2026-12-14T15:55:00",
        "bigShowOrder": latest_item["bigShowOrder"],
        "openShowOrder": latest_item["openShowOrder"],
        "prizeNum": {"bullEye": latest_item["bullEyeTop"]}}}
    # Skip one term in the middle: statistics must refuse, not skew.
    terms = [115070548 - i for i in range(1, 10)] + [
        115070548 - i for i in range(11, 25)]
    history = [("2026-12-14", {"bingoQueryResult": [
        _official_item(t, offset=i) for i, t in enumerate(terms)]})]
    try:
        bingo.draws_from_contents(latest, history)
        raise AssertionError("expected LotteryAPIError")
    except bingo.LotteryAPIError as exc:
        assert "不連續" in str(exc)


def test_settle_rejects_unknown_group_and_bad_term():
    latest, history = _settle_payloads()
    client = bingo.app.test_client()
    bad_group = client.post("/api/inspiration/settle", json={
        "latest": latest, "history": history,
        "baseline_datetime": "2026-12-22 10:00",
        "groups": {"evil": [1, 2, 3, 4]}})
    assert bad_group.status_code == 400
    bad_item = _official_item("not-a-term")
    try:
        bingo._parse_bingo_item(bad_item, "2026-12-22")
        raise AssertionError("expected LotteryAPIError")
    except bingo.LotteryAPIError:
        pass
