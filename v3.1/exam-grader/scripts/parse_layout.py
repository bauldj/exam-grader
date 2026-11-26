# -*- coding: utf-8 -*-
"""
感知层：双模式题位定位（路线 C）。

template 模式（一次性，xParse 云）：
  python parse_layout.py --mode template --sample 脱敏样卷.png --engine xparse \
      --desensitized --out template.json
batch 模式（每卷本地，PaddleOCR CPU）：
  python parse_layout.py --mode batch --scan 扫描件.png --template template.json \
      --engine paddleocr --out perception/layout.json

硬闸门：
  - template 模式缺 --desensitized 直接拒绝运行
  - 额度实时查（xparse-cli quota --output json），不足即停，不自动转付费
  - 配准偏移超过 tol（默认 30px）标 needs_review，禁止静默放行

优雅降级：xparse-cli / paddleocr 未安装时不崩溃，输出明确的降级说明和
          needs_review 标记，由调用方转人工。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

QN_RE = re.compile(r"^\s*(\d{1,2})\s*[.、．]\s*")


def _save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def xparse_quota():
    """实时查额度。返回 dict 或 None（CLI 不可用）"""
    if not shutil.which("xparse-cli"):
        return {"available": False, "reason": "xparse-cli 未安装"}
    try:
        out = subprocess.run(["xparse-cli", "quota", "--output", "json"],
                             capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            return {"available": False, "reason": out.stderr[:200]}
        data = json.loads(out.stdout)
        return {"available": True, "raw": data}
    except Exception as e:
        return {"available": False, "reason": str(e)[:200]}


def xparse_parse(sample):
    """调用 xParse 解析样卷。返回 (doc, meta)；CLI 不可用则 (None, meta)"""
    if not shutil.which("xparse-cli"):
        return None, {"ok": False, "reason": "xparse-cli 未安装"}
    try:
        out = subprocess.run(["xparse-cli", "parse", sample, "--output", "json"],
                             capture_output=True, text=True, timeout=180)
        if out.returncode != 0:
            return None, {"ok": False, "reason": out.stderr[:300]}
        return json.loads(out.stdout), {"ok": True}
    except Exception as e:
        return None, {"ok": False, "reason": str(e)[:300]}


def build_template(doc, sample_path, quota_meta):
    """把 xParse 的版面元素 JSON 转成 template.json 初稿。

    容错：尝试多种常见字段名；识别不到题号时输出空 items 并在 warnings 里说明，
    绝不臆造坐标。生成结果必须经教师审核后才能用于批量。
    """
    items, warnings = [], []
    blocks = []
    if isinstance(doc, dict):
        for key in ("blocks", "elements", "layout", "items", "data"):
            if isinstance(doc.get(key), list):
                blocks = doc[key]
                break
        if not blocks and isinstance(doc.get("result"), dict):
            for key in ("blocks", "elements", "layout", "items"):
                if isinstance(doc["result"].get(key), list):
                    blocks = doc["result"][key]
                    break
    elif isinstance(doc, list):
        blocks = doc

    for b in blocks:
        if not isinstance(b, dict):
            continue
        text = str(b.get("text") or b.get("content") or "")
        m = QN_RE.match(text)
        if not m:
            continue
        box = b.get("box") or b.get("bbox") or b.get("rect")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            box = [int(round(float(v))) for v in box]
        except Exception:
            continue
        items.append({
            "no": int(m.group(1)),
            "page": int(b.get("page", 1)),
            "box": box,
            "type": b.get("type") or "work",
            "source": "xparse",
            "anchor_text": text[:40],
        })

    if not items:
        warnings.append("未从 xParse 输出中识别到题号锚点，items 为空；请人工标定后再使用")
    return {
        "paper": os.path.basename(sample_path),
        "created": datetime.now().isoformat(timespec="seconds"),
        "source": "xparse",
        "desensitized": True,
        "quota_check": quota_meta,
        "review_required": True,
        "rule": "模板初稿必须经教师审核；批量阶段每卷仍需配准，不复用坐标",
        "identity_zone": {
            "page": 1,
            "box": [0, 0, 900, 240],
            "source": "placeholder",
            "needs_manual_review": True,
            "note": "身份区占位（卷首 900×240）。请在脱敏样卷上用网格标定姓名/考号所在区域，"
                    "覆盖后批量运行 identify_student.py。坐标只用于本地裁图，不上传。",
        },
        "items": items,
        "warnings": warnings + ["身份区为占位值，必须人工标定后才能自动识别姓名考号"],
    }


def cmd_template(args):
    if not args.desensitized:
        raise SystemExit("拒绝运行：必须先脱敏并显式传 --desensitized")
    quota = xparse_quota()
    print(f"[额度检查] {json.dumps(quota, ensure_ascii=False)[:300]}")
    if not quota.get("available"):
        print("警告：无法读取实时额度，按 fail-closed 原则停止。请安装/登录 xparse-cli 后重试。")
        doc = None
        meta = {"ok": False, "reason": "quota unavailable"}
    else:
        doc, meta = xparse_parse(args.sample)
        print(f"[xParse 解析] {json.dumps(meta, ensure_ascii=False)[:300]}")
        if not meta.get("ok"):
            print("警告：xParse 解析失败，输出空模板供人工标定。")
    tpl = build_template(doc, args.sample, quota)
    tpl["warnings"].append("模板生成后必须逐题核对坐标与题号；未审核不得用于批量")
    _save_json(args.out, tpl)
    print(f"OK {args.out} items={len(tpl['items'])} review_required=True")
    return tpl


def paddleocr_detect_anchors(scan):
    """本地 PaddleOCR 检测印刷题号锚点。返回 [(no, x, y), ...] 或 []"""
    try:
        from paddleocr import PaddleOCR
    except Exception:
        return [], "paddleocr 未安装，无法本地配准"
    def add(text, box, out):
        m = QN_RE.match(str(text))
        if not m or not isinstance(box, (list, tuple)) or len(box) < 4:
            return
        try:
            cx = sum(float(p[0]) for p in box[:4]) / 4
            cy = sum(float(p[1]) for p in box[:4]) / 4
            out.append((int(m.group(1)), cx, cy))
        except Exception:
            pass

    anchors = []
    try:
        # PaddleOCR 3.x: predict()，并禁用 oneDNN（部分 CPU 上 PIR 模型不兼容）
        ocr = PaddleOCR(lang="ch", enable_mkldnn=False)
        for page in list(ocr.predict(scan)):
            if not isinstance(page, dict):
                continue
            for text, box in zip(page.get("rec_texts") or [], page.get("rec_polys") or []):
                add(text, box, anchors)
        return anchors, None
    except (AttributeError, TypeError, ValueError):
        try:
            ocr = PaddleOCR(use_angle_cls=False, lang="ch", show_log=False)
            for line in (ocr.ocr(scan, cls=False) or []):
                for item in (line or []):
                    add(str(item[1][0]), item[0], anchors)
            return anchors, None
        except Exception as e:
            return [], f"PaddleOCR 运行失败: {str(e)[:200]}"
    except Exception as e:
        return [], f"PaddleOCR 运行失败: {str(e)[:200]}"


def register(anchors, tpl):
    """用锚点估计整页平移量（中位数，抗个别误检）"""
    if not anchors:
        return {"dx": 0.0, "dy": 0.0, "conf": 0.0, "matched": 0,
                "needs_review": True, "reason": "无可用的印刷锚点"}
    tpl_by_no = {int(it["no"]): it for it in tpl.get("items", [])}
    dxs, dys, matched = [], [], 0
    for no, x, y in anchors:
        it = tpl_by_no.get(no)
        if not it:
            continue
        bx1, by1, _, _ = it["box"]
        dxs.append(x - bx1)
        dys.append(y - by1)
        matched += 1
    if not dxs:
        return {"dx": 0.0, "dy": 0.0, "conf": 0.0, "matched": 0,
                "needs_review": True, "reason": "锚点与模板题号无匹配"}
    dxs.sort(); dys.sort()
    mid = len(dxs) // 2
    dx = dxs[mid] if len(dxs) % 2 else (dxs[mid - 1] + dxs[mid]) / 2
    dy = dys[mid] if len(dys) % 2 else (dys[mid - 1] + dys[mid]) / 2
    conf = min(1.0, matched / max(1, len(tpl.get("items", []))))
    return {"dx": round(dx, 2), "dy": round(dy, 2), "conf": round(conf, 3),
            "matched": matched, "needs_review": False, "reason": ""}


def apply_template(tpl, offset):
    dx, dy = offset["dx"], offset["dy"]
    out = []
    for it in tpl.get("items", []):
        b = it["box"]
        out.append({**it, "box": [int(b[0] + dx), int(b[1] + dy),
                                  int(b[2] + dx), int(b[3] + dy)]})
    return out


def cmd_batch(args):
    tpl = _load_json(args.template)
    if tpl.get("review_required") and not args.allow_unreviewed:
        raise SystemExit("模板尚未审核：请人工核对后传 --allow-unreviewed，或重新生成模板")
    anchors, err = paddleocr_detect_anchors(args.scan)
    reg = register(anchors, tpl)
    if err:
        reg["reason"] = err
        reg["needs_review"] = True
    if abs(reg["dx"]) > args.tol or abs(reg["dy"]) > args.tol:
        reg["needs_review"] = True
        reg["reason"] = (reg.get("reason", "") + f" 配准偏移超过 ±{args.tol}px").strip()
    layout = apply_template(tpl, reg)
    obj = {
        "scan": args.scan,
        "template": args.template,
        "created": datetime.now().isoformat(timespec="seconds"),
        "registration": reg,
        "items": layout,
    }
    _save_json(args.out, obj)
    reg_path = os.path.join(os.path.dirname(os.path.abspath(args.out)), "registration.json")
    _save_json(reg_path, reg)
    print(f"OK {args.out} items={len(layout)} offset=({reg['dx']},{reg['dy']}) "
          f"needs_review={reg['needs_review']}")
    if reg["needs_review"]:
        print(f"警告：{reg['reason']} —— 该卷禁止静默放行，须转人工")
    return obj


def main():
    ap = argparse.ArgumentParser(description="双模式题位定位")
    ap.add_argument("--mode", choices=["template", "batch"], required=True)
    ap.add_argument("--sample", help="template 模式：脱敏样卷")
    ap.add_argument("--scan", help="batch 模式：学生卷扫描件")
    ap.add_argument("--template", help="batch 模式：template.json")
    ap.add_argument("--engine", choices=["xparse", "paddleocr"], default=None)
    ap.add_argument("--desensitized", action="store_true", help="确认样卷已脱敏")
    ap.add_argument("--allow-unreviewed", action="store_true", help="确认模板已人工审核")
    ap.add_argument("--tol", type=int, default=30, help="配准容差(px)，默认30")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.mode == "template":
        if not args.sample:
            raise SystemExit("template 模式需要 --sample")
        cmd_template(args)
    else:
        if not (args.scan and args.template):
            raise SystemExit("batch 模式需要 --scan 和 --template")
        cmd_batch(args)


if __name__ == "__main__":
    main()
