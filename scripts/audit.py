"""产出审计：把一段文案拿去对设定，把可疑的地方挑出来。

只报问题，不替你改。每条注明出处和理由，改不改由你定。
这一套是写给 AI 的执行规则，和查询事实的设定库是两回事。
"""
import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_rules import (
    COLON_NOTE,
    FIELD_PREFIXES,
    GAZE_NOTE,
    GENDER_RULES,
    PRONOUN_NOTE,
    WASTED_WORDS,
)
from build_index import parse_file

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
KIND_ORDER = {"废词": 0, "性别标记": 1, "指代": 2, "行文": 3}


def line_of(text, position):
    return text.count("\n", 0, position) + 1


def snippet(text, position, length):
    start = max(0, position - 12)
    end = min(len(text), position + length + 12)
    return text[start:end].replace("\n", " ")


def make_issue(line, text, kind, word, use, note, src):
    return {
        "line": line,
        "text": text,
        "kind": kind,
        "word": word,
        "use": use,
        "note": note,
        "source": src,
    }


def scan_words(content, rules, kind):
    issues = []
    for rule in rules:
        word = rule["word"]
        position = 0
        while True:
            found = content.find(word, position)
            if found < 0:
                break
            issues.append(make_issue(
                line_of(content, found),
                snippet(content, found, len(word)),
                kind,
                word,
                rule["use"],
                rule["note"],
                rule["src"],
            ))
            position = found + len(word)
    return issues


def scan_colons(content):
    issues = []
    paragraph = []
    start_line = 1

    def check(lines, begin):
        body = [line for line in lines if line.strip()]
        if not body:
            return
        if any(line.strip().startswith(FIELD_PREFIXES) for line in body):
            return
        joined = "\n".join(lines)
        count = joined.count("：") + joined.count(":")
        if count > 1:
            issues.append(make_issue(
                begin,
                joined.strip()[:60].replace("\n", " "),
                "行文",
                f"一段用了{count}处冒号",
                "用句号断开，或改成破折号承转",
                COLON_NOTE["note"],
                COLON_NOTE["src"],
            ))

    for number, line in enumerate(content.split("\n"), 1):
        if line.strip() == "":
            check(paragraph, start_line)
            paragraph = []
            start_line = number + 1
        else:
            if not paragraph:
                start_line = number
            paragraph.append(line)
    check(paragraph, start_line)
    return issues


def scan_pronouns(content):
    issues = []
    reported_lines = set()
    position = 0
    while True:
        found = content.find("她", position)
        if found < 0:
            break
        line = line_of(content, found)
        if line not in reported_lines:
            issues.append(make_issue(
                line,
                snippet(content, found, 1),
                "指代",
                "她",
                "核对是否首现全称、是否同场有两人以上",
                PRONOUN_NOTE["note"],
                PRONOUN_NOTE["src"],
            ))
            reported_lines.add(line)
        position = found + 1
    return issues


def collect_terms(content):
    """列出文案里提到的已定设定条目，供人工核对，不判断对错。"""
    known = {}
    for path in sorted(DATA_DIR.glob("*.md")):
        for block in parse_file(path):
            section = block["section"]
            label = section.split(" > ")[-1].strip()
            if not label or len(label) < 2:
                continue
            clean = label.split("（")[0].strip()
            if len(clean) < 2:
                continue
            known.setdefault(clean, block)

    found = []
    for term, block in known.items():
        position = content.find(term)
        if position >= 0:
            found.append({
                "term": term,
                "source": f"{block['file']} · {block['section']} · 第{block['start']}行",
                "text": block["text"][:180],
            })
    found.sort(key=lambda item: item["term"])
    return found


def audit(content):
    issues = []
    issues += scan_words(content, WASTED_WORDS, "废词")
    issues += scan_words(content, GENDER_RULES, "性别标记")
    issues += scan_colons(content)
    issues += scan_pronouns(content)
    issues.sort(key=lambda item: (KIND_ORDER.get(item["kind"], 9), item["line"]))
    terms = collect_terms(content)
    return {
        "issues": issues,
        "terms": terms,
        "stats": {
            "issue_count": len(issues),
            "term_count": len(terms),
            "char_count": len(content),
        },
        "notes": [GAZE_NOTE],
    }


def print_report(result):
    stats = result["stats"]
    print(f"\n共查到 {stats['issue_count']} 处可疑，涉及 {stats['term_count']} 条已定设定。\n")
    for index, issue in enumerate(result["issues"], 1):
        print(f"{index}. 第{issue['line']}行 [{issue['kind']}] {issue['word']}")
        print(f"   原文：{issue['text']}")
        if issue["use"]:
            print(f"   建议：{issue['use']}")
        if issue["note"]:
            print(f"   理由：{issue['note']}")
        if issue["source"]:
            print(f"   出处：{issue['source']}")
        print()
    if result["terms"]:
        print("文中涉及的已定设定，供核对")
        for term in result["terms"]:
            print(f"   {term['term']} —— {term['source']}")


def main():
    parser = argparse.ArgumentParser(description="产出审计：把文案拿去对设定")
    parser.add_argument("file", nargs="?", help="要审的文案文件，不填则从标准输入读")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    if args.file:
        content = Path(args.file).read_text(encoding="utf-8")
    else:
        content = sys.stdin.read()

    result = audit(content)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_report(result)


if __name__ == "__main__":
    main()
