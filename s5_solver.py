#!/usr/bin/env python3
"""Command-line wrapper and compatibility API for the legacy S5 solver."""

from khsat.s5.legacy import get_model, main, solve_formula

__all__ = ["get_model", "main", "solve_formula"]

if __name__ == "__main__":
    raise SystemExit(main())
