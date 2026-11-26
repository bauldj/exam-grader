# -*- coding: utf-8 -*-
"""
评测集回归：六项指标 + 与基线对比。

指标：
  1) 转写忠实度  transcript_fidelity：字符级序列相似度均值（difflib）
  2) 判分一致率  score_accuracy：逐题得分与金标准一致的比例
  3) 漏看率      miss_rate：金标准有作答但机器判空白的比例
  4) 总分一致率  total_accuracy：整卷总分一致的比例
  5) 人机一致性  kappa：Cohen's kappa（对/错二分类，扣除偶然一致）
  6) 公平性缺口  fairness_gap：neat 与 messy 两层的判分一致率之差

用法：
  python run_eval.py --set eval/ --mode baseline --report eval/reports/
  python run_eval.py --set eval/ --mode compare --pred pred.json --report eval/reports/

compare 模式下，任何指标相对基线下降即退出码 1（便于 CI 拦截）。
"""
import argparse
import difflib
import json
import os
import sys
from datetime import datetime

METRICS = ("transcript_fidelity", "score_accuracy", "miss_rate",
           "total_accuracy", "kappa", "fairness_gap")
LOWER_IS_BETTER = {"miss_rate", "fairness_gap"}


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _qmap(cases):
    out = {}
    for c in cases:
        cid = c.get("case_id", "?")
        for q in c.get("questions", []):
            key = f"{cid}#{q.get('no')}" + (f"({q.get('sub')})" if q.get("sub") is not None else "")
            out[key] = q
    return out


def cohen_kappa(pairs):
    """pairs: [(gold_binary, pred_binary), ...]，返回 kappa"""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(1 for g, p in pairs if g == p) / n
    g1 = sum(1 for g, _ in pairs if g == 1) / n
    p1 = sum(1 for _, p in pairs if p == 1) / n
    pe = g1 * p1 + (1 - g1) * (1 - p1)
    if abs(pe - 1.0) < 1e-12:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1 - pe), 4)


def compute_metrics(gold_cases, pred_cases):
    gold, pred = _qmap(gold_cases), _qmap(pred_cases)
    keys = sorted(set(gold) & set(pred))
    if not keys:
        raise SystemExit("金标准与预测无任何匹配题目，请检查 case_id/no/sub 是否一致")
    fid, correct, gold_nonblank, missed, pairs = [], 0, 0, 0, []
    by_quality = {}
    for k in keys:
        g, p = gold[k], pred[k]
        gt = str(g.get("transcript") or "")
        pt = str(p.get("transcript") or "")
        fid.append(difflib.SequenceMatcher(None, gt, pt).ratio() if (gt or pt) else 1.0)
        gs, ps = g.get("score"), p.get("score")
        ok = (gs == ps)
        correct += int(ok)
        pairs.append((1 if (gs or 0) > 0 else 0, 1 if (ps or 0) > 0 else 0))
        if not g.get("blank", False):
            gold_nonblank += 1
            if p.get("blank", False):
                missed += 1
        q = str(g.get("writing_quality", "normal")).lower()
        by_quality.setdefault(q, [0, 0])
        by_quality[q][0] += int(ok)
        by_quality[q][1] += 1
    neat = by_quality.get("neat", [0, 1])
    messy = by_quality.get("messy", [0, 1])
    neat_acc = neat[0] / max(1, neat[1])
    messy_acc = messy[0] / max(1, messy[1])

    def total_of(cases):
        return {c.get("case_id"): sum(q.get("score", 0) or 0 for q in c.get("questions", []))
                for c in cases}
    gtot, ptot = total_of(gold_cases), total_of(pred_cases)
    tot_keys = set(gtot) & set(ptot)
    total_ok = sum(1 for k in tot_keys if gtot[k] == ptot[k])

    return {
        "transcript_fidelity": round(sum(fid) / len(fid), 4),
        "score_accuracy": round(correct / len(keys), 4),
        "miss_rate": round(missed / max(1, gold_nonblank), 4),
        "total_accuracy": round(total_ok / max(1, len(tot_keys)), 4),
        "kappa": cohen_kappa(pairs),
        "fairness_gap": round(abs(neat_acc - messy_acc), 4),
        "_detail": {
            "matched_questions": len(keys),
            "gold_nonblank": gold_nonblank,
            "missed": missed,
            "by_quality": {k: {"acc": round(v[0] / max(1, v[1]), 4), "n": v[1]}
                           for k, v in by_quality.items()},
            "miss_rate_gate": "跨栏题漏看必须为 0（路线 C 验收硬门槛）",
        },
    }


def baseline(obj, report_dir):
    cases = obj.get("cases", [])
    stats = {
        "cases": len(cases),
        "questions": sum(len(c.get("questions", [])) for c in cases),
        "writing_quality": {},
        "cross_column": 0,
        "multiple_answers": 0,
    }
    for c in cases:
        for q in c.get("questions", []):
            qn = str(q.get("writing_quality", "normal")).lower()
            stats["writing_quality"][qn] = stats["writing_quality"].get(qn, 0) + 1
            notes = str(q.get("notes", ""))
            stats["cross_column"] += ("cross_column" in notes)
            stats["multiple_answers"] += ("multiple_answers" in notes)
    if stats["cases"] < 20:
        print(f"警告：当前仅 {stats['cases']} 份标注，少于建议的 20 份；基线仅供参考")
    path = os.path.join(report_dir, "baseline.json")
    out = {"created": datetime.now().isoformat(timespec="seconds"),
           "mode": "baseline", "stats": stats, "metrics": None}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"OK {path} cases={stats['cases']} questions={stats['questions']} "
          f"cross_column={stats['cross_column']}")
    return out


def compare(gold_obj, pred_obj, report_dir, baseline_path):
    metrics = compute_metrics(gold_obj.get("cases", []), pred_obj.get("cases", []))
    path = os.path.join(report_dir, f"compare_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    out = {"created": datetime.now().isoformat(timespec="seconds"),
           "mode": "compare", "metrics": metrics}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"OK {path}")
    for m in METRICS:
        print(f"  {m}: {metrics[m]}")
    if metrics["miss_rate"] > 0:
        print("硬门槛失败：漏看率必须 0")
        return 1
    if baseline_path and os.path.exists(baseline_path):
        base = _load(baseline_path).get("metrics")
        if base:
            drops = []
            for m in METRICS:
                if base.get(m) is None:
                    continue
                worse = (metrics[m] > base[m]) if m in LOWER_IS_BETTER else (metrics[m] < base[m])
                if worse:
                    drops.append(f"{m}: {base[m]} -> {metrics[m]}")
            if drops:
                print("相对基线下降：" + "; ".join(drops))
                return 1
    return 0


def main():
    ap = argparse.ArgumentParser(description="评测集回归")
    ap.add_argument("--set", required=True, help="eval/ 目录")
    ap.add_argument("--mode", choices=["baseline", "compare"], default="baseline")
    ap.add_argument("--pred", help="compare 模式：预测结果 JSON")
    ap.add_argument("--report", help="报告目录，默认 <set>/reports")
    ap.add_argument("--baseline", help="compare 模式的基线报告")
    args = ap.parse_args()
    report_dir = args.report or os.path.join(args.set, "reports")
    os.makedirs(report_dir, exist_ok=True)
    obj = _load(os.path.join(args.set, "annotations.json"))
    if args.mode == "baseline":
        baseline(obj, report_dir)
        return 0
    if not args.pred:
        raise SystemExit("compare 模式需要 --pred")
    return compare(obj, _load(args.pred), report_dir, args.baseline)


if __name__ == "__main__":
    sys.exit(main())
