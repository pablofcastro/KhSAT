#!/usr/bin/env python3
"""Command-line entrypoint for the S5 SAT solver."""

from core.solver import get_model, main, solve_formula

__all__ = ["get_model", "main", "solve_formula"]

if __name__ == "__main__":
    raise SystemExit(main())
