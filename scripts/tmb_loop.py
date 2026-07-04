#!/usr/bin/env python3
"""Test–Measure–Build loop orchestrator for Syrian Legal AI.

Usage:
  PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 0
  PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1
  PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 2 --failed-only
  PYTHONPATH=backend python3 scripts/tmb_loop.py --tier all --max-iters 3 --apply-config
  PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 3

Tier 0: offline labels + agent eval (PR smoke)
Tier 1: live hybrid retrieval + live baseline gate
Tier 2: journey E2E + p95 + refinement analytics
Tier 3: live agent eval + feedback sampling (weekly)

Config-only auto-build with --apply-config (never edits Python).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
REPORT_PATH = OUT / "tmb_report.json"
FAILURES_PATH = OUT / "tmb_failures.json"
AGENT_REPORT = OUT / "agent_eval_report.json"
JOURNEY_RESULTS = ROOT / "test_results.json"
LIVE_BASELINE = ROOT / "tests" / "baselines" / "retrieval_recall_live.json"
OFFLINE_BASELINE = ROOT / "tests" / "baselines" / "retrieval_recall.json"

PROFILES_YAML = ROOT / "config" / "retrieval_profiles.yaml"
GRAPH_YAML = ROOT / "config" / "graph_triggers.yaml"
REFINE_YAML = ROOT / "config" / "refinement_policies.yaml"
TRUSTED_FACTS = ROOT / "config" / "trusted_facts.json"

sys.path.insert(0, str(ROOT / "scripts"))
from tmb_diagnose import (  # noqa: E402
    classify_all,
    pick_next_patch,
)

# Config files the loop may touch (revert via backup)
_CONFIG_TARGETS = {
    "demote_customs": PROFILES_YAML,
    "boost_sparse_or_prefer": PROFILES_YAML,
    "add_graph_pattern": GRAPH_YAML,
    "tighten_refinement": REFINE_YAML,
    "add_trusted_fact_stub": TRUSTED_FACTS,
}


def _run(cmd: List[str], *, env: Optional[Dict[str, str]] = None, cwd: Optional[Path] = None) -> Tuple[int, str]:
    full_env = os.environ.copy()
    full_env.setdefault("PYTHONPATH", str(ROOT / "backend"))
    if env:
        full_env.update(env)
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or ROOT),
        env=full_env,
        capture_output=True,
        text=True,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    print(out, end="" if out.endswith("\n") or not out else "\n")
    return proc.returncode, out


def _parse_last_json(text: str) -> Optional[Dict[str, Any]]:
    """Extract last JSON object from command output."""
    text = text.strip()
    if not text:
        return None
    # Try whole text
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass
    # Find last {...} block
    depth = 0
    start = None
    last_obj = None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                chunk = text[start : i + 1]
                try:
                    obj = json.loads(chunk)
                    if isinstance(obj, dict):
                        last_obj = obj
                except json.JSONDecodeError:
                    pass
                start = None
    return last_obj


def measure_tier0() -> Dict[str, Any]:
    result: Dict[str, Any] = {"tier": 0, "ok": True, "steps": {}}

    code, out = _run([
        sys.executable,
        str(ROOT / "tests" / "test_refinement_hybrid.py"),
        "--eval-labels",
        "--check-baseline",
    ])
    labels = _parse_last_json(out) or {}
    result["steps"]["offline_labels"] = {
        "exit": code,
        "report": {k: labels.get(k) for k in (
            "case_count", "recall_at_5", "ndcg_at_5", "recall_by_class",
            "hard_neg_failures", "graph_failures",
        ) if k in labels or labels.get(k) is not None},
    }
    if code != 0:
        result["ok"] = False
        result["steps"]["offline_labels"]["raw_tail"] = out[-500:]
        # Try to recover failure lists from partial report
        if labels.get("hard_neg_failures"):
            result["hard_neg_failures"] = labels["hard_neg_failures"]
        if labels.get("graph_failures"):
            result["graph_failures"] = labels["graph_failures"]

    code2, out2 = _run([
        sys.executable,
        str(ROOT / "scripts" / "run_agent_eval.py"),
        "--min-accuracy",
        "0.8",
    ])
    agent = {}
    if AGENT_REPORT.is_file():
        try:
            agent = json.loads(AGENT_REPORT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            agent = _parse_last_json(out2) or {}
    else:
        agent = _parse_last_json(out2) or {}
    result["steps"]["offline_agent_eval"] = {
        "exit": code2,
        "report": {k: agent.get(k) for k in (
            "case_count", "accuracy_mean", "accuracy_by_class",
            "reliability_plan_ok_rate", "tool_usage_ok_rate",
        )},
    }
    if code2 != 0:
        result["ok"] = False

    return result


def measure_tier1() -> Dict[str, Any]:
    result: Dict[str, Any] = {"tier": 1, "ok": True, "steps": {}}
    code, out = _run([
        sys.executable,
        str(ROOT / "tests" / "test_refinement_hybrid.py"),
        "--eval-labels",
        "--live",
        "--check-baseline",
    ])
    labels = _parse_last_json(out) or {}
    # Live failures are printed as separate JSON lines; also in report["failures"]
    result["steps"]["live_labels"] = {
        "exit": code,
        "report": {
            "case_count": labels.get("case_count"),
            "recall_at_5": labels.get("recall_at_5"),
            "ndcg_at_5": labels.get("ndcg_at_5"),
            "recall_by_class": labels.get("recall_by_class"),
            "failure_count": len(labels.get("failures") or []),
        },
        "failures": labels.get("failures") or [],
    }
    if code != 0:
        result["ok"] = False
    result["live_report"] = labels
    return result


def measure_tier2(*, failed_only: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {"tier": 2, "ok": True, "steps": {}}
    journey_cmd = [sys.executable, str(ROOT / "tests" / "test_query_journey.py")]
    if failed_only:
        journey_cmd.append("--failed-only")
    env = {"P95_ENFORCE": os.getenv("P95_ENFORCE", "0")}
    code, out = _run(journey_cmd, env=env)
    journey: Dict[str, Any] = {}
    if JOURNEY_RESULTS.is_file():
        try:
            journey = json.loads(JOURNEY_RESULTS.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            journey = {}
    results = journey.get("results") or []
    passed = sum(1 for r in results if r.get("ok"))
    total = len(results)
    result["steps"]["journey"] = {
        "exit": code,
        "pass_rate": f"{passed}/{total}",
        "passed": passed,
        "total": total,
    }
    if code != 0 or (total and passed < total):
        result["ok"] = False

    code_p95, out_p95 = _run([
        sys.executable,
        str(ROOT / "scripts" / "check_journey_p95.py"),
        str(JOURNEY_RESULTS),
    ], env=env)
    result["steps"]["p95"] = {"exit": code_p95}
    if code_p95 != 0:
        result["ok"] = False

    refine_script = ROOT / "scripts" / "check_journey_refinement.py"
    if refine_script.is_file():
        code_r, _ = _run([sys.executable, str(refine_script), str(JOURNEY_RESULTS)])
        result["steps"]["journey_refinement"] = {"exit": code_r}
        if code_r != 0:
            result["ok"] = False

    code_a, out_a = _run([
        sys.executable,
        str(ROOT / "scripts" / "analyze_refinement.py"),
        "--results",
        str(JOURNEY_RESULTS),
    ])
    refine_report = _parse_last_json(out_a) or {}
    result["steps"]["analyze_refinement"] = {
        "exit": code_a,
        "report": {
            "queries_with_refinement": refine_report.get("queries_with_refinement"),
            "wasteful_refinement": refine_report.get("wasteful_refinement"),
            "wasteful_rate": refine_report.get("wasteful_rate"),
        },
    }
    result["journey_report"] = journey
    result["refine_report"] = refine_report
    return result


def measure_tier3() -> Dict[str, Any]:
    result: Dict[str, Any] = {"tier": 3, "ok": True, "steps": {}}
    code, out = _run([
        sys.executable,
        str(ROOT / "scripts" / "run_agent_eval.py"),
        "--live",
        "--min-accuracy",
        "0.6",
    ])
    agent = {}
    if AGENT_REPORT.is_file():
        try:
            agent = json.loads(AGENT_REPORT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            agent = _parse_last_json(out) or {}
    result["steps"]["live_agent_eval"] = {
        "exit": code,
        "report": {
            "accuracy_mean": agent.get("accuracy_mean"),
            "latency_p50_ms": agent.get("latency_p50_ms"),
            "latency_p95_ms": agent.get("latency_p95_ms"),
            "tokens_total": agent.get("tokens_total"),
        },
    }
    if code != 0:
        result["ok"] = False

    code_f, out_f = _run([
        sys.executable,
        str(ROOT / "scripts" / "feedback_to_eval.py"),
    ])
    result["steps"]["feedback_to_eval"] = {"exit": code_f}
    # feedback may fail without DB — do not fail tier hard
    if code_f != 0 and "error" not in (out_f or "").lower():
        pass
    return result


def measure(tiers: List[int], *, failed_only: bool = False) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tiers": tiers,
        "ok": True,
        "tier_results": {},
        "metrics": {},
        "patches_applied": 0,
        "patches_reverted": 0,
        "patches_kept": 0,
    }
    for t in tiers:
        if t == 0:
            tr = measure_tier0()
        elif t == 1:
            tr = measure_tier1()
        elif t == 2:
            tr = measure_tier2(failed_only=failed_only)
        elif t == 3:
            tr = measure_tier3()
        else:
            continue
        report["tier_results"][str(t)] = tr
        if not tr.get("ok"):
            report["ok"] = False

    # Flatten key metrics
    t0 = report["tier_results"].get("0") or {}
    t1 = report["tier_results"].get("1") or {}
    t2 = report["tier_results"].get("2") or {}
    if t0.get("steps", {}).get("offline_labels", {}).get("report"):
        report["metrics"]["offline_recall_at_5"] = t0["steps"]["offline_labels"]["report"].get("recall_at_5")
    if t1.get("steps", {}).get("live_labels", {}).get("report"):
        r1 = t1["steps"]["live_labels"]["report"]
        report["metrics"]["live_recall_at_5"] = r1.get("recall_at_5")
        report["metrics"]["live_recall_by_class"] = r1.get("recall_by_class")
    if t2.get("steps", {}).get("journey"):
        report["metrics"]["journey_pass_rate"] = t2["steps"]["journey"].get("pass_rate")
    if t2.get("steps", {}).get("analyze_refinement", {}).get("report"):
        report["metrics"]["wasteful_rate"] = t2["steps"]["analyze_refinement"]["report"].get("wasteful_rate")

    return report


def diagnose_from_report(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    t0 = report.get("tier_results", {}).get("0") or {}
    t1 = report.get("tier_results", {}).get("1") or {}
    t2 = report.get("tier_results", {}).get("2") or {}
    return classify_all(
        live_report=t1.get("live_report"),
        journey_report=t2.get("journey_report"),
        refine_report=t2.get("refine_report"),
        offline_hard_neg=t0.get("hard_neg_failures"),
        graph_failures=t0.get("graph_failures"),
    )


def _backup(path: Path) -> Path:
    bak = path.with_suffix(path.suffix + ".tmb.bak")
    shutil.copy2(path, bak)
    return bak


def _restore(path: Path, bak: Path) -> None:
    if bak.is_file():
        shutil.copy2(bak, path)
        bak.unlink(missing_ok=True)


def apply_patch(failure: Dict[str, Any]) -> Optional[Path]:
    """Apply one config-only patch. Returns backup path or None if not applied."""
    action = failure.get("action")
    target = _CONFIG_TARGETS.get(str(action or ""))
    if not target or not target.is_file():
        return None

    bak = _backup(target)

    if action == "demote_customs":
        import re
        text = target.read_text(encoding="utf-8")
        demote_line = "demote_doc_patterns: [CUSTOMS, جمارك, DOUBLE_TAX, ازدواج]"
        changed = False
        for profile in ("tax_rate_lookup", "tax_query"):
            marker = f"  {profile}:"
            start = text.find(marker)
            if start < 0:
                continue
            rest = text[start:]
            m = re.search(r"\n  [a-z_]+:", rest[len(marker) :])
            end = start + len(marker) + (m.start() if m else len(rest) - len(marker))
            block = text[start:end]
            if "CUSTOMS" in block and "demote_doc_patterns" in block:
                continue
            if "demote_doc_patterns:" in block:
                block2 = re.sub(
                    r"demote_doc_patterns:\s*\[[^\]]*\]",
                    demote_line,
                    block,
                    count=1,
                )
            else:
                block2 = block.replace(marker, marker + f"\n    {demote_line}  # tmb_loop", 1)
            text = text[:start] + block2 + text[end:]
            changed = True
        if not changed:
            bak.unlink(missing_ok=True)
            return None
        target.write_text(text, encoding="utf-8")
        print(f"TMB apply: demote_customs → {target.name}")
        return bak

    if action == "boost_sparse_or_prefer":
        import re
        text = target.read_text(encoding="utf-8")
        changed = False
        for profile, sw in (("tax_rate_lookup", "0.70"), ("exact_law_article", "0.80")):
            pat = rf"(  {profile}:\n(?:    .*\n)*?    sparse_weight:\s*)([0-9.]+)"
            m = re.search(pat, text)
            if m and m.group(2) != sw:
                text = text[: m.start(2)] + sw + text[m.end(2) :]
                changed = True
        if "tax_rate_lookup:" in text and "prefer_doc_patterns: [TAX_EVASION" not in text:
            text = text.replace(
                "  tax_rate_lookup:\n",
                "  tax_rate_lookup:\n    prefer_doc_patterns: [TAX_EVASION, تهرب]  # tmb_loop\n",
                1,
            )
            changed = True
        if not changed:
            bak.unlink(missing_ok=True)
            return None
        target.write_text(text, encoding="utf-8")
        print(f"TMB apply: boost_sparse_or_prefer → {target.name}")
        return bak

    if action == "add_graph_pattern":
        text = target.read_text(encoding="utf-8")
        needle = "current\\s+status|status\\s+of"
        extra = "current status|status of|تم تعديل"
        if "tmb_loop_status" in text:
            bak.unlink(missing_ok=True)
            return None
        # Append a status pattern line
        if "status_patterns:" in text:
            text = text.replace(
                "status_patterns:",
                "status_patterns:\n  # tmb_loop_status\n  - \"(?i)current\\s+status|status\\s+of|تم\\s+تعديل\"",
                1,
            )
            target.write_text(text, encoding="utf-8")
            print(f"TMB apply: add_graph_pattern → {target.name}")
            return bak
        bak.unlink(missing_ok=True)
        return None

    if action == "tighten_refinement":
        text = target.read_text(encoding="utf-8")
        intent = (failure.get("evidence") or {}).get("intent") or "LAW_LOOKUP"
        # Reduce max_rounds by 1 for that intent (min 1)
        import re
        # Find intent block
        pat = rf"(  {re.escape(str(intent))}:\n(?:    .*\n)*?    max_rounds:\s*)(\d+)"
        m = re.search(pat, text)
        if not m:
            # try default light_profile
            pat = r"(light_profile:\n(?:  .*\n)*?  max_rounds:\s*)(\d+)"
            m = re.search(pat, text)
        if m:
            cur = int(m.group(2))
            new = max(1, cur - 1)
            if new == cur:
                bak.unlink(missing_ok=True)
                return None
            text = text[: m.start(2)] + str(new) + text[m.end(2) :]
            # annotate
            text = text.replace(
                f"max_rounds: {new}",
                f"max_rounds: {new}  # tmb_loop",
                1,
            )
            target.write_text(text, encoding="utf-8")
            print(f"TMB apply: tighten_refinement {intent} max_rounds → {new}")
            return bak
        bak.unlink(missing_ok=True)
        return None

    if action == "add_trusted_fact_stub":
        data = json.loads(target.read_text(encoding="utf-8"))
        facts = data.get("facts") or []
        q = (failure.get("evidence") or {}).get("query") or failure.get("case_id") or "unknown"
        stub_id = f"tmb_stub_{abs(hash(q)) % 10_000_000}"
        if any(f.get("id") == stub_id for f in facts if isinstance(f, dict)):
            bak.unlink(missing_ok=True)
            return None
        facts.append({
            "id": stub_id,
            "document_ids": [],
            "law_numbers": [],
            "domains": [],
            "keywords": [str(q)[:80]],
            "summary_en": f"[TMB stub — curate] Query needs curated fact: {str(q)[:200]}",
            "summary_ar": "",
            "needs_curation": True,
        })
        data["facts"] = facts
        target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"TMB apply: trusted_fact stub {stub_id}")
        return bak

    bak.unlink(missing_ok=True)
    return None


def _metric_score(report: Dict[str, Any]) -> float:
    """Higher is better; used to decide keep vs revert."""
    m = report.get("metrics") or {}
    score = 0.0
    if m.get("offline_recall_at_5") is not None:
        score += float(m["offline_recall_at_5"]) * 10
    if m.get("live_recall_at_5") is not None:
        score += float(m["live_recall_at_5"]) * 100
    pr = m.get("journey_pass_rate") or ""
    if "/" in str(pr):
        a, b = str(pr).split("/", 1)
        try:
            score += (float(a) / max(float(b), 1)) * 50
        except ValueError:
            pass
    if report.get("ok"):
        score += 20
    return score


def run_loop(
    tiers: List[int],
    *,
    max_iters: int = 1,
    apply_config: bool = False,
    failed_only: bool = False,
) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    history: List[Dict[str, Any]] = []
    patches_kept = 0
    patches_reverted = 0
    patches_applied = 0

    for iteration in range(1, max_iters + 1):
        print(f"\n=== TMB iteration {iteration}/{max_iters} tiers={tiers} ===\n")
        report = measure(tiers, failed_only=failed_only and iteration == 1)
        failures = diagnose_from_report(report)
        report["iteration"] = iteration
        report["failure_count"] = len(failures)
        report["needs_human"] = [
            f for f in failures if f.get("action") == "needs_human" or not f.get("safe_auto")
        ]
        report["patches_applied"] = patches_applied
        report["patches_kept"] = patches_kept
        report["patches_reverted"] = patches_reverted

        FAILURES_PATH.write_text(
            json.dumps({"iteration": iteration, "failures": failures}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        history.append(report)
        REPORT_PATH.write_text(json.dumps({
            "history": history,
            "latest": report,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

        print(json.dumps({
            "iteration": iteration,
            "ok": report["ok"],
            "metrics": report.get("metrics"),
            "failure_count": len(failures),
            "needs_human_count": len(report["needs_human"]),
        }, indent=2))

        if report["ok"]:
            print("TMB: all gates passed")
            return 0

        if not apply_config:
            print(f"TMB: failures written to {FAILURES_PATH} (use --apply-config to auto-patch)")
            return 1

        # Only needs_human left?
        patchable = [f for f in failures if f.get("safe_auto") and f.get("action") != "needs_human"]
        if not patchable:
            print("TMB: only needs_human failures remain — stop")
            return 1

        failure = pick_next_patch(failures)
        if not failure:
            print("TMB: no safe patch available — stop")
            return 1

        before_score = _metric_score(report)
        bak = apply_patch(failure)
        if not bak:
            print(f"TMB: could not apply {failure.get('action')} — stop")
            return 1
        patches_applied += 1

        # Re-measure (same tiers; for tier2 use failed-only if set)
        re_report = measure(tiers, failed_only=failed_only)
        after_score = _metric_score(re_report)
        target = _CONFIG_TARGETS.get(str(failure.get("action") or ""))

        if after_score >= before_score and (
            re_report.get("ok")
            or after_score > before_score
            or (re_report.get("metrics", {}).get("live_recall_at_5") or 0)
            >= (report.get("metrics", {}).get("live_recall_at_5") or 0)
        ):
            print(f"TMB: keep patch {failure.get('action')} (score {before_score:.2f} → {after_score:.2f})")
            patches_kept += 1
            if bak.is_file():
                bak.unlink(missing_ok=True)
            report = re_report
            if re_report.get("ok"):
                report["patches_applied"] = patches_applied
                report["patches_kept"] = patches_kept
                report["patches_reverted"] = patches_reverted
                history.append(report)
                REPORT_PATH.write_text(json.dumps({
                    "history": history,
                    "latest": report,
                }, indent=2, ensure_ascii=False), encoding="utf-8")
                print("TMB: all gates passed after patch")
                return 0
        else:
            print(f"TMB: revert patch {failure.get('action')} (score {before_score:.2f} → {after_score:.2f})")
            if target:
                _restore(target, bak)
            patches_reverted += 1
            # Mark this action as tried — remove from future picks by not retrying same action
            # Stop if we reverted (avoid infinite loop on same failure)
            print("TMB: patch did not help — stop (needs human)")
            report["patches_applied"] = patches_applied
            report["patches_kept"] = patches_kept
            report["patches_reverted"] = patches_reverted
            history.append(report)
            REPORT_PATH.write_text(json.dumps({
                "history": history,
                "latest": report,
            }, indent=2, ensure_ascii=False), encoding="utf-8")
            return 1

    print(f"TMB: max_iters={max_iters} reached")
    return 1


def parse_tiers(arg: str) -> List[int]:
    arg = (arg or "0").strip().lower()
    if arg == "all":
        return [0, 1, 2]
    if arg == "weekly":
        return [0, 1, 2, 3]
    parts = [p.strip() for p in arg.split(",") if p.strip()]
    tiers: List[int] = []
    for p in parts:
        tiers.append(int(p))
    return tiers


def main() -> int:
    parser = argparse.ArgumentParser(description="Test–Measure–Build loop")
    parser.add_argument(
        "--tier",
        default="0",
        help="0 | 1 | 2 | 3 | all (0+1+2) | weekly (0+1+2+3) | comma list",
    )
    parser.add_argument("--max-iters", type=int, default=1)
    parser.add_argument(
        "--apply-config",
        action="store_true",
        help="Apply one safe config-only patch per iteration; revert if metrics worsen",
    )
    parser.add_argument(
        "--failed-only",
        action="store_true",
        help="For tier 2, re-run only previously failed journey cases",
    )
    args = parser.parse_args()
    tiers = parse_tiers(args.tier)
    return run_loop(
        tiers,
        max_iters=max(1, args.max_iters),
        apply_config=args.apply_config,
        failed_only=args.failed_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())
