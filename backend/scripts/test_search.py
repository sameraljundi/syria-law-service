import urllib.request
import json
import urllib.parse
from sentence_transformers import SentenceTransformer

model = SentenceTransformer("BAAI/bge-m3", device="cpu")
vector = model.encode("list all decrees related to investment from 2024").tolist()

payload = {
    "vector": vector,
    "limit": 5,
    "with_payload": True,
    "filter": {"must": [{"key": "status", "match": {"any": ["in_force", "amended"]}}, {"key": "document_type", "match": {"any": ["official_instrument", "official_gazette"]}}]}
}

req = urllib.request.Request(
    "http://qdrant:6333/collections/sovereign_legal_nodes/points/search",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)
try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        for hit in res.get("result", []):
            print(hit["payload"]["document_type"], hit["payload"]["title_ar"], hit["score"])
except Exception as e:
    print(e)
