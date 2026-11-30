#!/usr/bin/env bash
# Проверка, что все утилиты набора запускаются и дают ожидаемое.
# Запуск: bash tests/smoke.sh  (из корня репозитория или из установленной папки скиллов:
#         SKILLS=~/.claude/skills bash tests/smoke.sh)
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SKILLS="${SKILLS:-$ROOT/skills}"
FIX="$ROOT/tests/fixtures"
TMP="$(mktemp -d)"
PY="${PYTHON:-python3}"
fail=0
ok()   { echo "ОК    $1"; }
bad()  { echo "ОШИБКА $1"; fail=1; }

# 1. Все 13 скиллов на месте, имя в шапке совпадает с папкой.
n=0
for d in "$SKILLS"/ig-*; do
  name="$(basename "$d")"
  grep -q "^name: $name$" "$d/SKILL.md" 2>/dev/null && n=$((n+1)) || bad "шапка $name/SKILL.md"
done
[ "$n" -eq 13 ] && ok "13 скиллов, шапки совпадают с папками" || bad "скиллов с правильной шапкой: $n из 13"

# 2. JSON читается.
for f in "$SKILLS/ig-reel/hooks.json" "$SKILLS/ig-human/slop.json" "$SKILLS/ig-profile/rubric.json"; do
  "$PY" -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$f" && ok "JSON $(basename "$f")" || bad "JSON $f"
done
"$PY" - "$SKILLS/ig-reel/hooks.json" <<'PYEOF' && ok "26 формул, регулярки компилируются" || bad "формулы hooks.json"
import json, re, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(d["hooks"]) == 26 and sorted(d["classify_order"]) == list(range(1, 27))
for h in d["hooks"]:
    re.compile(h["match"], re.IGNORECASE)
PYEOF

# 3. Оценщик крючков: приветствие последнее, первый крючок сильный.
"$PY" "$SKILLS/ig-reel/hookscore.py" "$FIX/hooks.txt" --json > "$TMP/h.json"
"$PY" - "$TMP/h.json" <<'PYEOF' && ok "hookscore: приветствие слабее всех, лучший >= 70" || bad "hookscore"
import json, sys
rows = sorted(json.load(open(sys.argv[1], encoding="utf-8")), key=lambda r: -r["score"])
assert rows[0]["score"] >= 70, rows[0]
assert rows[-1]["hook"].startswith("Всем привет") and rows[-1]["flags"], rows[-1]
PYEOF

# 4. Раскадровка: петля найдена, крючок помечен.
"$PY" "$SKILLS/ig-reel/beats.py" "$FIX/script.txt" --target 30 > "$TMP/b.txt"
grep -q "Петля есть" "$TMP/b.txt" && grep -q "КРЮЧОК" "$TMP/b.txt" && ok "beats: петля и крючок" || bad "beats"

# 5. Очистка: невидимый символ убран, оценка выросла.
"$PY" "$SKILLS/ig-human/humanize.py" "$FIX/caption_bad.txt" -o "$TMP/clean.txt" 2>/dev/null
if "$PY" -c "import sys; t=open(sys.argv[1],encoding='utf-8').read(); sys.exit(0 if '​' not in t and '—' not in t else 1)" "$TMP/clean.txt"; then
  ok "humanize: невидимые символы и длинное тире убраны"
else bad "humanize"; fi
"$PY" "$SKILLS/ig-human/detect.py" "$FIX/caption_bad.txt" "$TMP/clean.txt" --json > "$TMP/d.json"
"$PY" - "$TMP/d.json" <<'PYEOF' && ok "detect: после очистки человечность выше" || bad "detect"
import json, sys
a, b = json.load(open(sys.argv[1], encoding="utf-8"))
assert b["human_score"] > a["human_score"], (a["human_score"], b["human_score"])
PYEOF

# 6. Подпись: 7 хэштегов — ошибка.
"$PY" "$SKILLS/ig-caption/caption.py" "$FIX/caption_bad.txt" --json > "$TMP/c.json"
"$PY" - "$TMP/c.json" <<'PYEOF' && ok "caption: 7 хэштегов отмечены как ошибка" || bad "caption"
import json, sys
a = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(a["hashtags"]) == 7 and a["verdict"] == "ИСПРАВИТЬ"
assert any(c["check"] == "ХЭШТЕГИ" and c["status"] == "ОШИБКА" for c in a["checks"])
PYEOF

# 7. Находки: русские колонки, формула названа, рейтинг по кратности.
"$PY" "$SKILLS/ig-viral/swipe.py" "$FIX/captured.tsv" --json --out "$TMP/swipe.md" > "$TMP/s.json" 2>/dev/null
"$PY" - "$TMP/s.json" <<'PYEOF' && ok "swipe: рейтинг по кратности, формулы названы" || bad "swipe"
import json, sys
a = json.load(open(sys.argv[1], encoding="utf-8"))
r = a["reels"]
assert r[0]["account"] == "@c" and r[0]["formula"] == "Забирай"
assert any(x["formula"] == "Никто не говорит" for x in r)
assert a["baseline"] == "медиана аккаунта"
PYEOF
[ -s "$TMP/swipe.md" ] && ok "swipe: файл находок записан" || bad "swipe.md"

rm -rf "$TMP"
[ "$fail" -eq 0 ] && echo "ВСЁ ОК" || echo "ЕСТЬ ОШИБКИ"
exit "$fail"
