"""
Offline LLM-Powered Metadata Extraction Pipeline for Syrian Laws (Article Level)

This script connects to the Qdrant database, fetches every single article chunk individually,
and uses a local LLM to extract structured metadata (article domain, sub-domain, keywords).
It saves progress iteratively to a JSON file to support checkpointing.
"""

import os
import json
import time
import requests
from qdrant_client import QdrantClient, models

# Environment configuration
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
COLLECTION_NAME = "sovereign_legal_nodes"
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b") # Replace with your qwen14b model name if different
CHECKPOINT_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "article_enrichment.json")

# Expanded Taxonomy
ALLOWED_DOMAINS = [
    "مدني", "جزائي", "تجاري", "أحوال شخصية", "إداري",
    "دستوري", "عمل", "ضريبي", "مالي", "عسكري", "دولي", "استثمار", "عام",
    "عقاري", "أصول محاكمات"
]

ALLOWED_SUB_DOMAINS = [
    "شركات", "بيئة", "جمارك", "أجانب", "بنوك", "تأمين", "ملكية فكرية",
    "اتصالات", "صحة", "تعليم", "نقل", "زراعة", "سياحة", "بلديات", "تموين",
    "جرائم إلكترونية", "تنفيذ", "عقود", "ملكية", "موظفين"
]

PROMPT_TEMPLATE = """أنت خبير قانوني سوري. اقرأ المادة القانونية التالية المنتمية لـ "{law_title}" واستخرج البيانات الوصفية المطلوبة.
يجب أن تكون إجابتك بصيغة JSON فقط وبدون أي نص إضافي، وتحتوي على الحقول التالية:
1. "article_domain": اختر تصنيفاً أساسياً واحداً فقط لهذه المادة من هذه القائمة بدقة: {domains}
2. "article_sub_domain": اختر تصنيفاً فرعياً واحداً من هذه القائمة: {sub_domains}. (إذا لم ينطبق أي منها، اكتب null)
3. "keywords": مصفوفة تحتوي على 3 إلى 5 كلمات مفتاحية ذكية (Smart Keywords) تعبر عن جوهر هذه المادة بالذات لتسهيل البحث عنها.
4. "short_summary": ملخص من جملة واحدة أو جملتين يشرح ما تنص عليه هذه المادة.
5. "colloquial_law_name": الاسم الشائع للقانون بأكمله في الشارع السوري (مثال: "قانون الشركات"). إذا لم يكن له اسم شائع اكتب null.

النص القانوني للمادة {article_number}:
{text}

النتيجة (JSON فقط):
"""

def get_qdrant_client():
    return QdrantClient(url=QDRANT_URL)

def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            print("Warning: Checkpoint file is corrupted. Starting fresh.")
    return {}

def save_checkpoint(data):
    # Atomic save to prevent corruption
    tmp_file = CHECKPOINT_FILE + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, CHECKPOINT_FILE)

def fetch_all_chunks(client: QdrantClient) -> list[dict]:
    """Fetch all individual chunks from Qdrant."""
    print(f"Fetching all chunks from Qdrant at {QDRANT_URL}...")
    chunks = []
    offset = None
    while True:
        resp, offset = client.scroll(
            collection_name=COLLECTION_NAME,
            limit=2000,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for point in resp:
            p = point.payload
            chunks.append({
                "chunk_id": point.id,
                "document_id": p.get("document_id"),
                "title_ar": p.get("title_ar", "قانون مجهول"),
                "article_number": p.get("article_number", "غير محدد"),
                "text": p.get("text_arabic", "") or p.get("text", "")
            })
            
        print(f"  ... retrieved {len(chunks)} chunks so far...")
        if offset is None:
            break
            
    print(f"Total individual chunks identified: {len(chunks)}")
    return chunks

def call_llm(law_title: str, article_number: str, text: str) -> dict:
    prompt = PROMPT_TEMPLATE.format(
        domains=json.dumps(ALLOWED_DOMAINS, ensure_ascii=False),
        sub_domains=json.dumps(ALLOWED_SUB_DOMAINS, ensure_ascii=False),
        law_title=law_title,
        article_number=article_number,
        text=text
    )
    
    headers = {"Content-Type": "application/json"}
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": "You are a helpful assistant that strictly outputs JSON."},
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"}
    }
    
    try:
        response = requests.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json=payload, timeout=300)
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        print(f"  [ERROR] LLM Call Failed: {e}")
        return None

def main():
    print(f"Starting Article-Level Metadata Enrichment Pipeline...")
    print(f"Model: {LLM_MODEL}")
    
    client = get_qdrant_client()
    chunks = fetch_all_chunks(client)
    
    checkpoint = load_checkpoint()
    completed_ids = set(checkpoint.keys())
    print(f"Resuming from checkpoint: {len(completed_ids)} articles already processed.")
    
    chunks_to_process = [c for c in chunks if c["chunk_id"] not in completed_ids]
    print(f"Remaining articles to process: {len(chunks_to_process)}")
    
    for i, chunk in enumerate(chunks_to_process, 1):
        chunk_id = chunk["chunk_id"]
        doc_id = chunk["document_id"]
        article_num = chunk["article_number"]
        law_title = chunk["title_ar"]
        
        # Limit text length just in case an article is strangely huge
        text = chunk["text"][:3000]
        
        print(f"[{i}/{len(chunks_to_process)}] Processing Doc: {doc_id} | Art: {article_num}...")
        
        start_time = time.time()
        result = call_llm(law_title=law_title, article_number=article_num, text=text)
        elapsed = time.time() - start_time
        
        if result:
            print(f"  => Extracted: {result.get('article_domain')} | {result.get('article_sub_domain')} ({elapsed:.1f}s)")
            checkpoint[chunk_id] = {
                "chunk_id": chunk_id,
                "document_id": doc_id,
                "article_number": article_num,
                "colloquial_law_name": result.get("colloquial_law_name"),
                "article_domain": result.get("article_domain"),
                "article_sub_domain": result.get("article_sub_domain"),
                "keywords": result.get("keywords", []),
                "article_summary": result.get("short_summary")
            }
            # Save checkpoint every document to prevent data loss
            save_checkpoint(checkpoint)
        else:
            print("  => Extraction failed. Retrying later.")
            time.sleep(2) # Backoff
            
    print("Enrichment complete!")

if __name__ == "__main__":
    main()
