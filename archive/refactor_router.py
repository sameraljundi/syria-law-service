import re
import os

with open("backend/app/rag/intent_router_WIP.py", "r", encoding="utf-8") as f:
    content = f.read()

# Remove the hardcoded _SECTOR_KEYWORDS, _TOPIC_PACKS, _PRIORITY_IDS, _RESTRICTED_FOR_FOREIGNERS, COLLOQUIAL_LAW_ALIASES
# We'll just replace their declarations with a loader function.

# First, find and remove _SECTOR_KEYWORDS
content = re.sub(r"_SECTOR_KEYWORDS: dict\[str, tuple\[str, \.\.\.\]\] = \{.*?\n\}\n", "", content, flags=re.DOTALL)
# _TOPIC_PACKS
content = re.sub(r"# Curated packs per broad topic\n_TOPIC_PACKS: dict\[str, list\[str\]\] = \{.*?\n\}\n", "", content, flags=re.DOTALL)
# _PRIORITY_IDS
content = re.sub(r"# Laws especially relevant when filtering.*?\n_PRIORITY_IDS: dict\[str, list\[str\]\] = \{.*?\n\}\n", "", content, flags=re.DOTALL)
# _RESTRICTED_FOR_FOREIGNERS
content = re.sub(r"# SYRIA\.LAW / manifest notes on sectors mainly restricted for non-Syrians\n_RESTRICTED_FOR_FOREIGNERS = \[.*?\n\]\n", "", content, flags=re.DOTALL)
# COLLOQUIAL_LAW_ALIASES
content = re.sub(r"# Colloquial names → canonical_id.*?\nCOLLOQUIAL_LAW_ALIASES: dict\[str, list\[str\]\] = \{.*?\n\}\n", "", content, flags=re.DOTALL)

# Add JSON loading logic at the top (after imports)
loader_logic = """
import json
from pathlib import Path

_ROUTING_RULES = None

def _load_routing_rules() -> dict:
    global _ROUTING_RULES
    if _ROUTING_RULES is not None:
        return _ROUTING_RULES
    
    # Try to load from data/thematic/routing_rules.json
    rules_path = Path(__file__).resolve().parents[3] / "data" / "thematic" / "routing_rules.json"
    try:
        with open(rules_path, "r", encoding="utf-8") as f:
            _ROUTING_RULES = json.load(f)
    except Exception as e:
        print(f">>> Failed to load routing_rules.json: {e}")
        _ROUTING_RULES = {
            "sector_keywords": {},
            "topic_packs": {},
            "priority_ids": {},
            "restricted_for_foreigners": [],
            "colloquial_law_aliases": {}
        }
    return _ROUTING_RULES

def _get_sector_keywords():
    return _load_routing_rules().get("sector_keywords", {})

def _get_topic_packs():
    return _load_routing_rules().get("topic_packs", {})

def _get_priority_ids():
    return _load_routing_rules().get("priority_ids", {})

def _get_restricted_for_foreigners():
    return _load_routing_rules().get("restricted_for_foreigners", [])

def _get_colloquial_law_aliases():
    return _load_routing_rules().get("colloquial_law_aliases", {})
"""

# Now replace variable usages
content = content.replace("_SECTOR_KEYWORDS", "_get_sector_keywords()")
content = content.replace("_TOPIC_PACKS", "_get_topic_packs()")
content = content.replace("_PRIORITY_IDS", "_get_priority_ids()")
content = content.replace("_RESTRICTED_FOR_FOREIGNERS", "_get_restricted_for_foreigners()")
content = content.replace("COLLOQUIAL_LAW_ALIASES", "_get_colloquial_law_aliases()")

# Fix any double () if they existed
content = content.replace("_get_sector_keywords()()", "_get_sector_keywords()")

# We have duplicate imports and overlapping code because we cat'd three files.
# Let's clean up the imports manually in python.
lines = content.split('\n')
final_lines = []
imports = set()
for line in lines:
    if line.startswith("import ") or line.startswith("from "):
        if line not in imports:
            imports.add(line)
            final_lines.append(line)
    elif line.startswith("# backend/app/rag/"):
        continue
    else:
        final_lines.append(line)

new_content = "\n".join(final_lines)
# Insert loader logic after the imports
import_block_end = 0
for i, line in enumerate(final_lines):
    if line.startswith("import ") or line.startswith("from "):
        import_block_end = i

final_lines.insert(import_block_end + 1, loader_logic)

with open("backend/app/rag/intent_router.py", "w", encoding="utf-8") as f:
    f.write("\n".join(final_lines))

print("Created backend/app/rag/intent_router.py")
