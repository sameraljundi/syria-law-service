import fitz
import re

pdf_path = "data/syria_law/case_law/السوابق القضائية _ القانون السوري.pdf"
text = "\n".join(page.get_text() for page in fitz.open(pdf_path))
print(f"Total PDF length: {len(text)}")

matches = list(re.finditer(r"37/1977", text))
print(f"Found {len(matches)} matches for 37/1977")
for m in matches:
    start = max(0, m.start() - 100)
    end = min(len(text), m.end() + 200)
    print("--- Context ---")
    print(text[start:end])
