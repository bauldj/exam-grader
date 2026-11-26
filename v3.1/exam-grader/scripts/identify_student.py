# -*- coding: utf-8 -*-
"""
身份绑定：从卷面自动识别姓名/考号，与名册匹配，生成 identity_map.json。

为什么需要：批量阅卷时扫描件多是机器文件名（IMG_0001.jpg），
人工逐份改成"考号_姓名_页码"工作量太大。本脚本让扫描件保持原文件名，
自动识别身份后建立映射，产物按考号自动命名。

设计纪律：
  - 考号优先于姓名（数字 OCR 比手写汉字可靠）
  - 不猜测：低置信 / 重名 / 无法匹配一律标 needs_review，交教师确认
  - 只读扫描件，不改名、不修改原图
  - 身份区坐标来自 template.json 的 identity_zone（每套卷型标定一次）

用法：
  # 建模板时先标定身份区（人工确认一次），写入 template.json 的 identity_zone
  # 批量识别：
  python identify_student.py --scans-dir scans/ --template template/template.json \
      --roster roster.csv --out identity_map.json

  # 单卷识别：
  python identify_student.py --scan scans/IMG_0001.jpg --template template/template.json \
      --roster roster.csv --out identity_map.json
"""
import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime

ID_RE = re.compile(r"(?:考号|学号|编号|座位号)\s*[:：]?\s*([0-9]{3,15})")
NAME_RE = re.compile(r"(?:姓名|名字)\s*[:：]?\s*([\u4e00-\u9fff]{2,4})")
BARE_DIGITS = re.compile(r"(?<!\d)([0-9]{4,15})(?!\d)")


def load_roster(path):
    """roster.csv 列：姓名,班级,学号,文件夹（学号即考号）"""
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            rows.append({
                "name": (r.get("姓名") or "").strip(),
                "class": (r.get("班级") or "").strip(),
                "no": (r.get("学号") or r.get("考号") or "").strip(),
                "folder": (r.get("文件夹") or "").strip(),
            })
    return rows


def ocr_zone(crop_path):
    """用 PaddleOCR 读身份区，返回 (text, conf)。兼容 3.x / 2.x。"""
    try:
        from paddleocr import PaddleOCR
    except Exception as e:
        return "", None, f"PaddleOCR 不可用: {str(e)[:150]}"
    try:
        texts, confs = [], []
        try:
            ocr = PaddleOCR(lang="ch", enable_mkldnn=False)
            for page in list(ocr.predict(crop_path)):
                if isinstance(page, dict):
                    texts.extend(str(x) for x in (page.get("rec_texts") or []))
                    confs.extend(float(x) for x in (page.get("rec_scores") or []))
        except (AttributeError, TypeError, ValueError):
            ocr = PaddleOCR(use_angle_cls=False, lang="ch", show_log=False)
            for line in (ocr.ocr(crop_path, cls=False) or []):
                for item in (line or []):
                    texts.append(str(item[1][0]))
                    confs.append(float(item[1][1]))
        text = " ".join(texts)
        conf = round(sum(confs) / len(confs), 3) if confs else None
        return text, conf, ""
    except Exception as e:
        return "", None, f"OCR 失败: {str(e)[:150]}"


def parse_identity(text, roster=None):
    """从 OCR 文本里抽考号与姓名。返回 (no, name, method)。

    容错：手写卷上"姓名/考号"标签常被 OCR 误读（如"生名""号号"），
    因此标签正则失败时，用名册里的姓名在文本中反向查找——
    这不是猜测，而是拿已知名册做确认。
    """
    m = ID_RE.search(text)
    no = m.group(1) if m else None
    n = NAME_RE.search(text)
    name = n.group(1) if n else None
    label_ok = bool(m or n)
    if not name and roster:
        for r in roster:
            nm = r.get("name", "")
            if nm and len(nm) >= 2 and nm in text:
                name = nm
                break
    if not no:
        d = BARE_DIGITS.search(text)
        if d:
            no = d.group(1)
    method = "label" if label_ok else ("roster_confirmed" if (name and no and roster) else
                                       ("bare_digits" if no else "none"))
    return no, name, method


def match(no, name, roster):
    """与名册匹配。返回 (match_row, confidence, reason)"""
    by_no = [r for r in roster if r["no"] and no and r["no"] == no]
    if len(by_no) == 1:
        return by_no[0], 0.99, "考号精确匹配"
    if len(by_no) > 1:
        return None, 0.0, "考号在名册中重复"
    if no and any(r["no"] == no for r in roster):
        return None, 0.0, "考号未唯一命中"

    by_name = [r for r in roster if r["name"] and name and r["name"] == name]
    if len(by_name) == 1:
        return by_name[0], 0.85, "姓名匹配（未读到考号）"
    if len(by_name) > 1:
        return None, 0.0, "姓名重名，必须用考号区分"
    if name and any(name in r["name"] or r["name"] in name for r in roster):
        return None, 0.0, "姓名近似匹配，不敢采信"
    return None, 0.0, "无匹配"


def crop_identity(scan, zone):
    """按 template.json 的 identity_zone 裁出身份区，返回临时图片路径"""
    from PIL import Image
    im = Image.open(scan)
    page = int(zone.get("page", 1))
    if page > 1:
        # 多页长图场景：page_breaks 由 task.json 提供，这里只支持单页裁切提示
        pass
    x1, y1, x2, y2 = [int(v) for v in zone["box"]]
    crop = im.crop((max(0, x1), max(0, y1), x2, y2))
    tmp = os.path.join(os.environ.get("TEMP", "."), f"identity_{os.getpid()}.png")
    crop.save(tmp)
    return tmp


def identify_one(scan, zone, roster):
    base = {"scan": scan, "scan_basename": os.path.basename(scan)}
    if not zone:
        return {**base, "needs_review": True, "reason": "template.json 未配置 identity_zone"}
    if not os.path.exists(scan):
        return {**base, "needs_review": True, "reason": "扫描件不存在"}
    try:
        crop = crop_identity(scan, zone)
    except Exception as e:
        return {**base, "needs_review": True, "reason": f"裁切身份区失败: {str(e)[:120]}"}
    text, conf, err = ocr_zone(crop)
    if err:
        return {**base, "needs_review": True, "reason": err, "ocr_text": text}
    no, name, method = parse_identity(text, roster)
    row, score, why = match(no, name, roster)
    result = {
        **base,
        "raw_no": no, "raw_name": name, "ocr_text": text[:200],
        "ocr_conf": conf, "method": method,
        "no": row["no"] if row else None,
        "name": row["name"] if row else None,
        "class": row["class"] if row else None,
        "confidence": score,
        "needs_review": row is None or score < 0.8,
        "reason": "" if row else why,
    }
    if row and method == "bare_digits":
        # 考号精确命中名册 → 即使标签 OCR 读错也可采信；
        # 但如果同时没读到任何姓名（含反向匹配），仍标待确认。
        if not name:
            result["needs_review"] = True
            result["reason"] = "仅凭裸数字匹配到考号，未读到姓名，请教师确认"
        else:
            result["reason"] = "标签 OCR 误读，已用名册姓名与考号交叉确认"
    return result


def main():
    ap = argparse.ArgumentParser(description="卷面身份识别与名册匹配")
    ap.add_argument("--scan", help="单张扫描件")
    ap.add_argument("--scans-dir", help="扫描件目录（批量）")
    ap.add_argument("--template", required=True, help="template.json（含 identity_zone）")
    ap.add_argument("--roster", required=True, help="roster.csv")
    ap.add_argument("--out", required=True, help="输出 identity_map.json")
    args = ap.parse_args()
    with open(args.template, encoding="utf-8") as f:
        tpl = json.load(f)
    zone = tpl.get("identity_zone")
    roster = load_roster(args.roster)
    scans = []
    if args.scan:
        scans = [args.scan]
    elif args.scans_dir:
        exts = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
        scans = sorted(os.path.join(args.scans_dir, f) for f in os.listdir(args.scans_dir)
                       if f.lower().endswith(exts))
    if not scans:
        raise SystemExit("未提供扫描件：用 --scan 或 --scans-dir")
    results = [identify_one(s, zone, roster) for s in scans]
    obj = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "roster": args.roster,
        "template": args.template,
        "rule": "扫描件保持原文件名；产物按 no 自动命名。needs_review=true 的须教师确认。",
        "mappings": results,
        "summary": {
            "total": len(results),
            "auto_bound": sum(1 for r in results if not r["needs_review"]),
            "need_review": sum(1 for r in results if r["needs_review"]),
        },
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    s = obj["summary"]
    print(f"OK {args.out} 总{s['total']} 自动绑定{s['auto_bound']} 待确认{s['need_review']}")
    for r in results:
        if r["needs_review"]:
            print(f"  待确认: {r['scan_basename']} — {r['reason']}")


if __name__ == "__main__":
    main()
