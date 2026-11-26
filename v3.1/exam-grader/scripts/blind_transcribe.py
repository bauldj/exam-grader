# -*- coding: utf-8 -*-
"""
盲转写：只吃手写裁图，不吃题目、不吃答案。

为什么：arXiv:2604.22774 证实 15 个视觉模型中 42%–66% 的手写数学转写
至少改掉一处学生原文（过度校正），且模型越强越严重。把预期答案提前
告诉转写模型会放大这个效应。因此本接口的签名里**没有**题目/答案参数。

用法：
  python blind_transcribe.py --crop 裁图.png --out transcript.json --engine ocr
  python blind_transcribe.py --crop 裁图.png --out transcript.json --engine vlm --vlm-text "识别结果"

说明：
  - engine=ocr：调用本地 PaddleOCR（未安装则输出 unknown，转人工）
  - engine=vlm：本脚本不直接调用视觉模型，由智能体看图后通过 --vlm-text/--vlm-latex
                传入结果；这样保证"读图"这个动作发生在没有题目答案的上下文中
  - 两路可都跑；不一致时由 adjudicate.py 作为外部风险信号
"""
import argparse
import json
import os
from datetime import datetime


def transcribe(crop_path, engine, vlm_text=None, vlm_latex=None):
    """盲转写唯一入口。注意：签名中没有 stem / answer / rubric 参数。"""
    base = {
        "crop_path": crop_path,
        "engine": engine,
        "blind": True,
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    if engine == "vlm":
        if not vlm_text and not vlm_latex:
            return {**base, "text": "", "latex": "", "conf": None,
                    "status": "unknown", "reason": "未提供 VLM 转写结果"}
        return {**base, "text": vlm_text or "", "latex": vlm_latex or "",
                "conf": None, "status": "ok", "reason": ""}
    if engine == "ocr":
        try:
            from paddleocr import PaddleOCR
            texts, confs = [], []
            try:
                # PaddleOCR 3.x：predict() + enable_mkldnn=False
                # （oneDNN 执行器在部分 CPU 上对 PIR 模型报
                #  ConvertPirAttribute2RuntimeAttribute not support，禁用后正常）
                ocr = PaddleOCR(lang="ch", enable_mkldnn=False)
                result = list(ocr.predict(crop_path))
                for page in result:
                    if isinstance(page, dict):
                        texts.extend(str(x) for x in (page.get("rec_texts") or []))
                        confs.extend(float(x) for x in (page.get("rec_scores") or []))
            except (ImportError, AttributeError, TypeError, ValueError):
                # PaddleOCR 2.x 兼容路径
                ocr = PaddleOCR(use_angle_cls=False, lang="ch", show_log=False)
                result = ocr.ocr(crop_path, cls=False)
                for line in (result or []):
                    for item in (line or []):
                        try:
                            texts.append(str(item[1][0]))
                            confs.append(float(item[1][1]))
                        except Exception:
                            continue
            conf = round(sum(confs) / len(confs), 3) if confs else None
            return {**base, "text": "".join(texts), "latex": None, "conf": conf,
                    "status": "ok" if texts else "unknown", "reason": ""}
        except Exception as e:
            return {**base, "text": "", "latex": None, "conf": None,
                    "status": "unknown", "reason": f"PaddleOCR 不可用: {str(e)[:200]}"}
    return {**base, "text": "", "latex": None, "conf": None,
            "status": "unknown", "reason": f"未知引擎 {engine}"}


def compare_engines(ocr_result, vlm_result):
    """两路转写是否一致；不一致是外部风险信号，不在此处裁决"""
    a = (ocr_result or {}).get("text", "").strip()
    b = (vlm_result or {}).get("text", "").strip()
    if not a or not b:
        return {"agree": None, "reason": "至少一路无结果"}
    return {"agree": a == b, "ocr": a, "vlm": b}


def main():
    ap = argparse.ArgumentParser(description="盲转写（接口不含题目与答案）")
    ap.add_argument("--crop", required=True, help="手写裁图路径")
    ap.add_argument("--out", required=True, help="输出 transcript JSON")
    ap.add_argument("--engine", choices=["ocr", "vlm"], default="ocr")
    ap.add_argument("--vlm-text", help="engine=vlm 时，智能体看图后给出的转写")
    ap.add_argument("--vlm-latex", help="engine=vlm 时，公式的 LaTeX 转写")
    ap.add_argument("--compare-with", help="另一路转写 JSON，用于一致性检查")
    args = ap.parse_args()
    r = transcribe(args.crop, args.engine, args.vlm_text, args.vlm_latex)
    if args.compare_with:
        with open(args.compare_with, encoding="utf-8") as f:
            other = json.load(f)
        r["cross_check"] = compare_engines(r, other)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    print(f"OK {args.out} status={r['status']} engine={args.engine}")
    if r.get("reason"):
        print(f"原因: {r['reason']}")


if __name__ == "__main__":
    main()
