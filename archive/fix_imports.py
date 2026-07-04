with open("backend/app/rag/intent_router.py", "r") as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    if "from app.rag.thematic" in line:
        continue
    if "from app.rag.catalog_intent" in line:
        continue
    if "from app.rag.law_discovery" in line:
        continue
    new_lines.append(line)

with open("backend/app/rag/intent_router.py", "w") as f:
    f.writelines(new_lines)

with open("backend/app/agents/nodes/legal_research.py", "r") as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    if "from app.rag.law_discovery import" in line:
        line = line.replace("from app.rag.law_discovery import", "from app.rag.intent_router import")
    if "from app.rag.thematic import" in line:
        line = line.replace("from app.rag.thematic import", "from app.rag.intent_router import")
    if "from app.rag.catalog_intent import" in line:
        line = line.replace("from app.rag.catalog_intent import", "from app.rag.intent_router import")
    new_lines.append(line)

with open("backend/app/agents/nodes/legal_research.py", "w") as f:
    f.writelines(new_lines)
