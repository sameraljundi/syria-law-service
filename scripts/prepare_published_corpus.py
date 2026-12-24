#!/usr/bin/env python3
"""Unpack `data/published/` into a ready-to-serve database and vector index (run by the image build)."""
from __future__ import annotations

import argparse

from law_service.infrastructure.published_corpus import prepare_published_corpus


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published-dir", default="data/published")
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    count = prepare_published_corpus(args.published_dir, args.output_dir)
    print(f"Prepared {count} laws in {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
