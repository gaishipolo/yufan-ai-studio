"""按 `.env.production.example` 的键集，从现有 `.env` 生成一份新配置。

用途：运行时配置迁到数据库后，清理 `.env` 里已经失效的重复键（供应商密钥、
LLM、白名单、LibTV 账号、计费比例），只保留 bootstrap 与调优项。

行为：
- **模板是键集与顺序的唯一来源**。模板里未注释的 `KEY=...` 才进入新文件；
  注释掉的键不会出现（它们是已迁移项或首次部署的临时说明）。
- 值优先取现有 `.env`，缺失时用模板里的具体默认值；模板值是 `<...>` 占位
  则输出空值并列入“需要补值”。
- 现有 `.env` 里有、但模板没启用的键会被丢弃，并在摘要里列出（只列键名）。
- 不覆盖原文件：默认写到 `.env.generated-<时间>`，核对后再自行替换。

用法：
    python api/scripts/regen_env_from_template.py \
        --env D:\\path\\api\\.env \
        --template D:\\path\\api\\.env.production.example \
        --set TASK_ASSET_ALLOWED_HOSTS=cos-platform-outputs.agnes-ai.cn,libtv-res.liblib.art

脚本不打印任何配置值；可以加 `--dry-run` 只看摘要。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

KEY_RE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
PLACEHOLDER_RE = re.compile(r"^<.*>$")


def parse_env(text: str) -> tuple[dict[str, str], list[str]]:
    values: dict[str, str] = {}
    duplicates: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            continue
        if key in values:
            duplicates.append(key)
        values[key] = value.rstrip()
    return values, duplicates


def is_placeholder(value: str) -> bool:
    text = value.strip()
    return bool(PLACEHOLDER_RE.fullmatch(text))


def resolve(
    key: str,
    template_value: str,
    existing: dict[str, str],
    overrides: dict[str, str],
) -> tuple[str, bool]:
    if key in overrides:
        return overrides[key], True
    if key in existing:
        return existing[key], True
    if template_value and not is_placeholder(template_value):
        return template_value, True
    return "", False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按生产模板键集重生成 .env")
    parser.add_argument("--env", default="api/.env", help="现有 .env 路径")
    parser.add_argument(
        "--template",
        default="api/.env.production.example",
        help="生产模板路径（键集与顺序的唯一来源）",
    )
    parser.add_argument("--out", default="", help="输出路径；默认 api/.env.generated-<时间>")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="覆盖/补一个键（可重复）。只用于缺值项，例如新白名单",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印摘要，不写文件")
    args = parser.parse_args(argv)

    env_path = Path(args.env)
    template_path = Path(args.template)
    if not env_path.is_file():
        print(f"现有 .env 不存在：{env_path}", file=sys.stderr)
        return 2
    if not template_path.is_file():
        print(f"模板不存在：{template_path}", file=sys.stderr)
        return 2

    existing, duplicates = parse_env(env_path.read_text(encoding="utf-8-sig"))
    overrides: dict[str, str] = {}
    for item in args.set:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            print(f"--set 格式不对：{item!r}", file=sys.stderr)
            return 2
        overrides[key] = value

    out_lines: list[str] = []
    template_keys: list[str] = []
    missing: list[str] = []
    kept = 0

    for raw in template_path.read_text(encoding="utf-8-sig").splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        match = KEY_RE.match(line)
        if match is None:
            out_lines.append(raw)
            continue
        key, template_value = match.group(1), match.group(2)
        template_keys.append(key)
        value, ok = resolve(key, template_value, existing, overrides)
        if not ok:
            missing.append(key)
        kept += 1
        out_lines.append(f"{key}={value}\n")

    template_set = set(template_keys)
    dropped = sorted(key for key in existing if key not in template_set)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = (
        Path(args.out)
        if args.out
        else env_path.with_name(f"{env_path.name}.generated-{stamp}")
    )

    header = (
        f"# Generated from {template_path.name} at {datetime.now().isoformat(timespec='seconds')}\n"
        "# Only keys enabled in the template are kept; values copied from the existing .env.\n"
    )
    content = header + "".join(out_lines)

    if not args.dry_run:
        out_path.write_text(content, encoding="utf-8")

    print(f"template active keys: {len(template_keys)}")
    print(f"kept keys: {kept}")
    if duplicates:
        print(f"duplicate keys in existing env (last wins): {', '.join(sorted(set(duplicates)))}")
    if missing:
        print("missing values (fill or pass --set): " + ", ".join(missing))
    if dropped:
        print("dropped from existing env (not enabled in template):")
        for key in dropped:
            print(f"  - {key}")
    if args.dry_run:
        print("dry-run: no file written")
    else:
        print(f"written: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())