import fitz
import re

pdf_path = "/app/data/syria_law/case_law/السوابق القضائية _ القانون السوري.pdf"
text = "\n".join(page.get_text() for page in fitz.open(pdf_path))

matches = list(re.finditer("12/1994", text))
for m in matches:
    start = max(0, m.start() - 200)
    end = min(len(text), m.end() + 500)
    print("--- 12/1994 ---")
    print(text[start:end])
