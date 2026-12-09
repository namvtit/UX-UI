with open(r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt", "r", encoding="utf-8") as f:
    lines = f.readlines()

print(f"Total lines: {len(lines)}")
for i, line in enumerate(lines[:1000]):
    # check for screens or top-level components/frames
    if line.startswith("Screen") or line.startswith("FRAME") or "id: " in line or "name: " in line or line.startswith("- "):
        if any(keyword in line for keyword in ["Screen", "Page", "Frame", "name:", "id:"]):
            print(f"{i}: {line.strip()[:100]}")
