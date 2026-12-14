"""把设定文档切成带出处的块，写入 index/chunks.json。

两级切分：先按 Markdown 章节，再按词条行切到条目级。
这样问「初汐礼是什么意思」时能命中初汐礼那一条本身，而不是整章。
只索引「世界是什么」的事实章节，跳过行文笔法这类「该怎么写」的规范，
后者是交给 AI 的执行规则，不是创作者要查的世界事实。
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
INDEX_DIR = ROOT / "index"

SKIP_KEYWORDS = ("版本记录", "行文笔法", "文白之度", "文风规范")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
ENTRY_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*|\d+\.\s+\*\*)")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def should_skip(section):
    return any(keyword in section for keyword in SKIP_KEYWORDS)


def entry_label(line):
    match = BOLD_RE.search(line)
    if match:
        return match.group(1).strip().rstrip("：:。 ")[:24]
    return None


def split_entries(lines):
    """lines 是 (行号, 文本) 列表，按词条起始行切成条目，表格和长段保持整块。"""
    groups = []
    current = []
    for lineno, text in lines:
        if ENTRY_RE.match(text) and current:
            groups.append(current)
            current = [(lineno, text)]
        else:
            current.append((lineno, text))
    if current:
        groups.append(current)

    entries = []
    for group in groups:
        body = "\n".join(text for _, text in group).strip()
        if not body:
            continue
        entries.append({
            "start": group[0][0],
            "end": group[-1][0],
            "label": entry_label(group[0][1]),
            "text": body,
        })
    return entries


def parse_file(path):
    blocks = []
    stack = []
    section_lines = []

    def flush_section():
        if not section_lines or not stack:
            return
        section = " > ".join(title for level, title in stack if level >= 2) or "正文"
        if should_skip(section):
            return
        for entry in split_entries(section_lines):
            label = entry["label"]
            full_section = f"{section} > {label}" if label else section
            blocks.append({
                "id": f"{path.name}:{entry['start']}",
                "file": path.name,
                "section": full_section,
                "start": entry["start"],
                "end": entry["end"],
                "text": entry["text"],
            })

    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        match = HEADING_RE.match(raw)
        if match:
            flush_section()
            section_lines = []
            level = len(match.group(1))
            title = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
        else:
            section_lines.append((lineno, raw.rstrip()))

    flush_section()
    return blocks


def main():
    all_blocks = []
    for path in sorted(DATA_DIR.glob("*.md")):
        blocks = parse_file(path)
        all_blocks.extend(blocks)
        print(f"{path.name}: {len(blocks)} 块")

    INDEX_DIR.mkdir(exist_ok=True)
    out = INDEX_DIR / "chunks.json"
    out.write_text(json.dumps(all_blocks, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n共 {len(all_blocks)} 块 → {out}")


if __name__ == "__main__":
    main()
