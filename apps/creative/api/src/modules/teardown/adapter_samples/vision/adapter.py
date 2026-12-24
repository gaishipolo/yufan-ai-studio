"""vision 示例适配器：读只读证据目录，按 input.json 的镜头与帧数输出结构化示例。"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    evidence = Path(sys.argv[1])
    output = Path(sys.argv[2])
    base = json.loads((evidence / "base.json").read_text(encoding="utf-8"))
    payload = json.loads((evidence / "input.json").read_text(encoding="utf-8"))
    try:
        frames = max(1, int(payload.get("frames_per_shot") or base.get("frames_per_shot") or 6))
    except (TypeError, ValueError):
        frames = 6
    shots = payload.get("shots") or base.get("shots") or []
    if not isinstance(shots, list):
        shots = []
    results = []
    for pos, shot in enumerate(shots):
        item = shot if isinstance(shot, dict) else {}
        index = item.get("index", pos + 1)
        results.append(
            {
                "index": int(index) if str(index).isdigit() else pos + 1,
                "elements": {
                    "主体": "待确认",
                    "场景": "待确认",
                    "动作": "待确认",
                    "人物细分": "待确认",
                },
                "fields": {"frame_count": frames},
                "note": f"vision 示例适配器：使用 {frames} 帧",
            }
        )
    if not results:
        results = [
            {
                "index": 1,
                "elements": {"主体": "待确认"},
                "fields": {"frame_count": frames},
                "note": f"vision 示例适配器：使用 {frames} 帧",
            }
        ]
    output.write_text(
        json.dumps(
            {"summary": f"vision 示例：{len(results)} 镜 × {frames} 帧", "shots": results},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
