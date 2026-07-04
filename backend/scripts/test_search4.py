import urllib.request
import json
req = urllib.request.Request("http://qdrant:6333/collections/sovereign_legal_nodes/points/scroll", data=json.dumps({"limit": 500, "with_payload": ["document_type", "title_ar"]}).encode("utf-8"), headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        types = set()
        for hit in res.get("result", {}).get("points", []):
            t = hit.get("payload", {}).get("document_type")
            types.add(t)
        print("Unique document types:", types)
except Exception as e:
    print(e)
