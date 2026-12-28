from scripts.benchmark_highlights import evaluate_ranges
from app.scoring import score_text


def test_synthetic_highlight_benchmark_reports_precision_and_recall():
    selected = [
        {"start": 10.0, "end": 20.0},
        {"start": 40.0, "end": 50.0},
    ]
    expected = [
        {"start": 11.0, "end": 19.0},
        {"start": 70.0, "end": 80.0},
    ]
    report = evaluate_ranges(selected, expected, iou_threshold=0.5)
    assert report == {
        "matches": 1,
        "selected": 2,
        "expected": 2,
        "precision": 0.5,
        "recall": 0.5,
        "f1": 0.5,
    }


def test_synthetic_conversation_benchmark_ranks_a_complete_payoff():
    moments = [
        {
            "start": 10.0,
            "end": 18.0,
            "text": "The cache kept failing. Because we fixed the stale key, the result became reliable.",
        },
        {
            "start": 30.0,
            "end": 38.0,
            "text": "We talked about some things and then we moved on to the next thing.",
        },
    ]
    for moment in moments:
        moment["score"], moment["reason"] = score_text(
            moment["text"], moment["end"] - moment["start"]
        )
    selected = sorted(moments, key=lambda moment: moment["score"], reverse=True)[:1]
    report = evaluate_ranges(
        selected, [{"start": 10.0, "end": 18.0}], iou_threshold=0.5
    )
    assert report["recall"] == 1
    assert selected[0]["reason"]
