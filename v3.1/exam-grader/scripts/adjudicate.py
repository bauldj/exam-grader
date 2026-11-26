# -*- coding: utf-8 -*-
"""
裁决层：双评合并 + 外部风险信号 + 转人工清单。

关键约束（AIED 2026 评述）：模型自报置信度系统性乐观，不作为风险信号。
只用外部可校准信号：双评分差、双引擎转写不一致、OCR 置信度低、
符号解析 unknown、配准超差、书写质量分层。

用法：
  python adjudicate.py --judge-a A.json --judge-b B.json \
      --transcript T.json --registration R.json --out judge/adjudication.json

输入 JSON 均为 {no: {...}} 映射或 {"items": [...]} 列表，字段缺失按 0 处理。
"""
import argparse
import json
import os
from datetime import datetime


HARD_SIGNALS = ("parse_unknown", "registration_bad", "engine_disagreement")


def _load(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    if isinstance(obj, dict) and "items" in obj and isinstance(obj["items"], list):
        return {str(x.get("no")): x for x in obj["items"]}
    return {str(k): v for k, v in obj.items()} if isinstance(obj, dict) else {}


def risk_score(a, b, t, reg, weights=None):
    w = weights or {}
    signals = {
        "score_disagreement": 1 if abs(float(a.get("score", 0) or 0) -
                                       float(b.get("score", 0) or 0)) > 1 else 0,
        "engine_disagreement": 1 if t.get("cross_check", {}).get("agree") is False else 0,
        "ocr_conf_low": 1 if (t.get("conf") is not None and t["conf"] < 0.8) else 0,
        "parse_unknown": 1 if a.get("verdict") == "unknown" or b.get("verdict") == "unknown" else 0,
        "registration_bad": 1 if reg.get("needs_review") else 0,
        "writing_messy": 1 if str(reg.get("writing_quality", "")).lower() in ("messy", "crossed") else 0,
    }
    total = sum(signals[k] * w.get(k, 1) for k in signals)
    hard = [k for k in HARD_SIGNALS if signals[k]]
    return signals, total, hard


def adjudicate(judge_a, judge_b, transcripts, registration, weights=None, threshold=1):
    decisions, review = [], []
    reg = registration.get("_global", {}) if "_global" in registration else registration
    nos = set(judge_a) | set(judge_b) | set(transcripts)
    for no in sorted(nos, key=lambda x: (not str(x).isdigit(), int(x) if str(x).isdigit() else x)):
        a, b = judge_a.get(no, {}), judge_b.get(no, {})
        t = transcripts.get(no, {})
        signals, score, hard = risk_score(a, b, t, reg, weights)
        sa, sb = a.get("score"), b.get("score")
        consistent = sa is not None and sb is not None and float(sa) == float(sb)
        if consistent and score == 0:
            decisions.append({"no": no, "score": sa, "verdict": a.get("verdict", "ok"),
                              "risk": score, "signals": signals, "source": "both_agree"})
        else:
            review.append({
                "no": no,
                "judge_a": a, "judge_b": b,
                "transcript": t,
                "risk": score, "signals": signals, "hard_signals": hard,
                "reason": ";".join(k for k, v in signals.items() if v) or "双评分差或结论不一致",
                "suggested_action": "教师终裁（附高倍裁图证据）",
            })
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "threshold": threshold,
        "weights": weights or {},
        "decisions": decisions,
        "review_queue": review,
        "summary": {
            "total": len(nos), "auto_decided": len(decisions),
            "need_review": len(review),
            "review_rate": round(len(review) / max(1, len(nos)), 3),
        },
    }


def main():
    ap = argparse.ArgumentParser(description="双评仲裁与转人工")
    ap.add_argument("--judge-a", required=True)
    ap.add_argument("--judge-b", required=True)
    ap.add_argument("--transcript", help="盲转写 JSON（可含 cross_check）")
    ap.add_argument("--registration", help="配准 JSON")
    ap.add_argument("--weights", help="风险权重 JSON（可选，须在评测集上拟合）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    weights = _load(args.weights) if args.weights else {}
    obj = adjudicate(_load(args.judge_a), _load(args.judge_b),
                     _load(args.transcript), _load(args.registration), weights)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    s = obj["summary"]
    print(f"OK {args.out} 总{s['total']} 自动{s['auto_decided']} 待人工{s['need_review']} "
          f"({s['review_rate']:.1%})")
    if not weights:
        print("提示：权重尚未在评测集上拟合，当前为保守策略（任一硬信号即转人工）")


if __name__ == "__main__":
    main()
