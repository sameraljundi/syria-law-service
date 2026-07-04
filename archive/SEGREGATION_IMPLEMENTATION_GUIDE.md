# Segregation Implementation Guide

You asked to implement the segregation into separate repositories.
This package contains three folders:

1. `syrian-legal-assistant/`
2. `syrian-investment-assistant/`
3. `syrian-ai-schemas/` (optional)

## Recommended migration sequence

### 1) Create the new repos
```bash
gh repo create syrian-legal-assistant --private
gh repo create syrian-investment-assistant --private
gh repo create syrian-ai-schemas --private
```

### 2) Push the generated scaffolds
```bash
cd syrian-legal-assistant && git init && git add . && git commit -m "Initial scaffold" && git branch -M main && git remote add origin <your-legal-repo-url> && git push -u origin main
cd ../syrian-investment-assistant && git init && git add . && git commit -m "Initial scaffold" && git branch -M main && git remote add origin <your-investment-repo-url> && git push -u origin main
cd ../syrian-ai-schemas && git init && git add . && git commit -m "Initial shared schemas" && git branch -M main && git remote add origin <your-schemas-repo-url> && git push -u origin main
```

### 3) Move your current legal code into `syrian-legal-assistant/`
- Keep existing legal parser, graph, retrieval code.
- Merge into the scaffold folders under `src/legal_assistant/`.
- Preserve the API contract in `api/main.py`.

### 4) Move investor guide content into `syrian-investment-assistant/data/raw/`
- Copy your guide PDF and extracted artifacts.
- Replace placeholder opportunities and procedures.

### 5) Keep the bridge minimal
Investment Assistant must only call:
- `GET /laws/search`
- `GET /laws/{law_id}`
- optionally `GET /laws/{law_id}/related`

## Hard boundary rule
Investment Assistant must never directly import modules from Legal Assistant.
Only HTTP calls are allowed.
