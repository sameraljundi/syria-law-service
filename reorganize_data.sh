#!/bin/zsh
# Data folder reorganization — move non-live/unused files out of active data/ tree.
# Nothing is deleted; everything is moved to _archive/ or pending_review/.

set -e
cd "$(dirname "$0")"

mkdir -p data/_archive
mkdir -p data/_archive/syria_law_archive
mkdir -p data/_archive/logs
mkdir -p data/pending_review

# 1. Backup snapshots of legislation_master -> _archive
mv data/legislation_master.aliases_backup.json data/_archive/ 2>/dev/null || true
mv data/legislation_master.backup.json data/_archive/ 2>/dev/null || true
mv data/legislation_master.files_backup.json data/_archive/ 2>/dev/null || true
mv data/legislation_master.fix2026_backup.json data/_archive/ 2>/dev/null || true

# 2. Not-yet-wired raw source -> pending_review
mv "data/raw/misc_ar" data/pending_review/ 2>/dev/null || true

# 3. Superseded duplicate English law PDFs -> _archive
mv "data/syria_law/Archive"/* data/_archive/syria_law_archive/ 2>/dev/null || true
rmdir "data/syria_law/Archive" 2>/dev/null || true

# 4. Runtime log -> _archive/logs
mv data/routing_misses.log data/_archive/logs/ 2>/dev/null || true

echo "Done. Live data/ root should now contain only:"
echo "  legislation_master.json, case_law_manifest.json, sync_state.json, law_index.py"
echo "  faqs/, official_sources/, thematic/, raw/ (minus misc_ar), syria_law/ (minus Archive), _archive/, pending_review/"