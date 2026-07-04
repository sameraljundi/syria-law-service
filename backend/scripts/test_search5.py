import os
os.environ["QDRANT_URL"] = "http://qdrant:6333"
from app.memory.embeddings import get_embedder
from app.rag.official_sources import retrieve_official_sources

query = "list all decrees related to investment from 2024"
vector = get_embedder().encode(query).tolist()
hits = retrieve_official_sources(vector, query)
print(f"Found {len(hits)} hits:")
for h in hits:
    p = h.get("payload", {})
    print(p.get("document_id"), p.get("document_type"), p.get("title_en"), p.get("year"), h.get("score"))
