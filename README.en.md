# 病案质控

病案编码专岗工具(对标 record-coding-evidence). This repository is an independent task tool for the "医疗/健康" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 识别主诊断与编码证据不一致处并提出可核对修订候选

Formal artifact: 编码差异修订单

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m bingli intake --input examples/bingli-case.json --out draft.json
uvicorn bingli.iface.web:app --reload
```

## Author

Xiaomi · GitHub @wushiyi105-jpg · 17612850106
