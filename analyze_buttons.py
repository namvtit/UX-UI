import sys
import re

sys.stdout.reconfigure(encoding='utf-8')

with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    text = f.read()

# Let's inspect buttons, touch targets, and prototypes in Section "Luồng login/register user" and "Demo"
# Search for button dimensions, padding, heights
buttons = re.findall(r'(\[FRAME\]\s*"[^"]*button[^"]*"[^\n]*)', text, re.IGNORECASE)
print(f"Found {len(buttons)} button frames. Sample:")
for b in buttons[:15]:
    print(" ", b[:120])

# Search for interactions / reactions / prototype flows
reactions = re.findall(r'(\[REACTION\][^\n]*)', text)
print(f"\nFound {len(reactions)} reactions/prototype links.")
for r in reactions[:15]:
    print(" ", r[:120])

# Let's find small touch targets (height < 44 or width < 44)
small_targets = re.findall(r'(\[(?:FRAME|RECTANGLE|INSTANCE)\]\s*"[^"]*"[^\n]*"height":\s*([0-9.]+)[^\n]*)', text)
print(f"\nChecked dimensions...")
