import sys
import re

sys.stdout.reconfigure(encoding='utf-8')

with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    text = f.read()

colors = set(re.findall(r'#([A-Fa-f0-9]{6})', text))
print("Palette hex colors:", sorted([f"#{c.upper()}" for c in colors]))

# Let's see primary brand colors
for color in ['E50914', 'E51937', 'FF2D55', 'FF3B30', '1A1B1F', '0D0D0E', '2A2A30']:
    count = text.count(color)
    print(f"Color #{color}: {count} occurrences")
