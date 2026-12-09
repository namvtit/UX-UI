import json

json_path = r"C:\Users\veget\.gemini\antigravity\brain\c9cf213a-14e3-4e6c-9ab0-03dc5ae5d20b\.system_generated\steps\138\output.txt"
with open(json_path, "r", encoding="utf-8") as f:
    data = json.load(f)

print("Name:", data.get("name"))
print("Version:", data.get("version"))
print("Role:", data.get("role"))

doc = data.get("document", {})
for page in doc.get("children", []):
    print(f"\nPage: {page.get('name')} (id: {page.get('id')})")
    for child in page.get("children", []):
        bbox = child.get("absoluteBoundingBox", {})
        print(f"  [{child.get('type')}] '{child.get('name')}' id={child.get('id')} size=({bbox.get('width')}x{bbox.get('height')})")
