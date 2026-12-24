"""structure 示例适配器：读只读证据目录，按 input.json 的 anchors 统计结构段落。"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    evidence = Path(sys.argv[1])
    output = Path(sys.argv[2])
    base = json.loads((evidence / "base.json").read_text(encoding="utf-8"))
    payload = json.loads((evidence / "input.json").read_text(encoding="utf-8"))
    duration = float(base.get("duration_sec") or payload.get("duration_sec") or 0.0)
    raw_anchors = payload.get("anchors") or base.get("anchors") or []
    anchors = sorted(
        {
            float(a)
            for a in raw_anchors
            if isinstance(a, (int, float)) and not isinstance(a, bool) and 0 < float(a) < duration
        }
    )
    points = [0.0] + anchors + ([duration] if duration > 0 else [])
    segments: list[dict[str, object]] = []
    for pos in range(len(points) - 1):
        start, end = points[pos], points[pos + 1]
        if end <= start:
            continue
        segments.append(
            {
                "index": len(segments) + 1,
                "start_sec": round(start, 2),
                "end_sec": round(end, 2),
                "label": f"段落{len(segments) + 1}",
                "anchor_sec": round(start, 2),
            }
        )
    data = {
        "summary": f"按 {len(anchors)} 个锚点切分 {len(segments)} 段",
        "anchors": anchors,
        "segments": segments,
    }
    output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
