"""Anshin shared engine.

Three rules (docs/ARCHITECTURE.md):
  1. The LLM only *proposes* (replies and tool calls).
  2. Code *decides* (journey state machine + tool guards).
  3. People *confirm* (duty nurse / front desk).
"""

__version__ = "0.1.0"
