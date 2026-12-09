import sys

sys.stdout.reconfigure(encoding='utf-8')

with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    lines = f.readlines()

# Search for section children in "Luồng login/register user" and "Luồng dashboard"
recording = False
current_sec = ""
for i, line in enumerate(lines):
    if "[SECTION]" in line:
        current_sec = line.strip()
        print(f"\n{current_sec}")
        continue
    if current_sec and line.startswith("    [FRAME]") or line.startswith("  [FRAME]"):
        print(f"  {line.strip()[:110]}")
