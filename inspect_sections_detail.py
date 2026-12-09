import sys

sys.stdout.reconfigure(encoding='utf-8')

with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    text = f.read()

# Let's inspect Section #70:908 ("Luồng login/register user") and #141:2443 ("Luồng dashboard")
import re

for sec_match in re.finditer(r'\[SECTION\]\s*"([^"]+)"\s*#([0-9:]+)', text):
    sec_name = sec_match.group(1)
    sec_id = sec_match.group(2)
    start_pos = sec_match.start()
    snippet = text[start_pos:start_pos+3000]
    frames = re.findall(r'\[FRAME\]\s*"([^"]+)"\s*#([0-9:]+)', snippet)
    print(f"\nSection '{sec_name}' (#{sec_id}): {len(frames)} subframes:")
    for fn, fid in frames[:10]:
        print(f"  - {fn} (#{fid})")
