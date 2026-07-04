import re

with open("backend/app/agents/nodes/legal_research.py", "r", encoding="utf-8") as f:
    content = f.read()

# Replace imports
content = content.replace("from app.rag.catalog_intent import (", "from app.rag.intent_router import (")
content = content.replace("from app.rag.thematic import resolve_named_law, expand_document_ids", "from app.rag.intent_router import resolve_named_law, expand_document_ids")

# Remove _qdrant_search and related methods
# We'll just replace the calls instead, and we can strip the definitions.
content = re.sub(r"def _status_filter\(\) -> list:.*?(?=def _qdrant_search)", "", content, flags=re.DOTALL)
content = re.sub(r"def _qdrant_search\(.*?return json.loads\(resp.read\(\).decode\(\"utf-8\"\)\).get\(\"result\", \[\]\)", "", content, flags=re.DOTALL)
content = re.sub(r"def _qdrant_search_document\(.*?return json.loads\(resp.read\(\).decode\(\"utf-8\"\)\).get\(\"result\", \[\]\)", "", content, flags=re.DOTALL)
content = re.sub(r"def _qdrant_search_documents\(.*?return json.loads\(resp.read\(\).decode\(\"utf-8\"\)\).get\(\"result\", \[\]\)", "", content, flags=re.DOTALL)

# Also need to remove the globals for _QDRANT_URL, _COLLECTION, _SEARCH_LIMIT that were in legal_research.py
content = re.sub(r"_QDRANT_URL = .*?\n", "", content)
content = re.sub(r"_COLLECTION = .*?\n", "", content)
content = re.sub(r"_SEARCH_LIMIT = .*?\n", "", content)

# Update calls to qdrant_search
content = content.replace("_qdrant_search(", "qdrant_search(")
content = content.replace("_qdrant_search_documents(", "qdrant_search_documents(")
content = content.replace("_qdrant_search_document(", "qdrant_search_document(")

# Add import for db_client
if "from app.rag.db_client import" not in content:
    content = content.replace("import json", "import json\nfrom app.rag.db_client import qdrant_search, qdrant_search_documents, qdrant_search_document")

with open("backend/app/agents/nodes/legal_research.py", "w", encoding="utf-8") as f:
    f.write(content)

print("Refactored legal_research.py")
