import sys
sys.stdout.reconfigure(encoding='utf-8')

with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    lines = f.readlines()

current_canvas = ""
for i in range(16427, len(lines)):
    line = lines[i]
    if line.startswith("[CANVAS]"):
        current_canvas = line.strip()
        print(f"\n=== {current_canvas} ===")
    elif line.startswith("  [FRAME]") or line.startswith("  [SECTION]"):
        print(f"  {line.strip()[:100]}")
