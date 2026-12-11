#!/bin/bash
cd ~/goedel
for c in oracle agentic; do
  echo "=== OPUS COND $c start $(date) ==="
  python3 claude_batch.py --cond $c --n 50 --workers 2 --tag opus
done
echo "OPUS PAIR DONE $(date)"
