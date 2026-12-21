#!/usr/bin/env python3
"""Generate random S5 formulas with controlled variables, clauses, and modalities."""

import argparse
import math
import random
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FormulaSpec:
    variables: int
    clauses: int
    clause_size: int
    diamonds: int
    boxes: int
    worlds: int

    def validate(self):
        required_diamond_clauses = max(self.worlds - 1, 0)
        if required_diamond_clauses > self.diamonds:
            raise ValueError(
                f"Need at least {required_diamond_clauses} diamonds for "
                f"{self.worlds} worlds."
            )
        if required_diamond_clauses > self.clauses:
            raise ValueError(
                f"Need at least {required_diamond_clauses} clauses for "
                f"{self.worlds} worlds."
            )
        if required_diamond_clauses == 0 and self.diamonds:
            raise ValueError("Formulas with one world cannot contain diamonds.")
        if required_diamond_clauses > 0 and self.diamonds > required_diamond_clauses * self.clause_size:
            raise ValueError(
                f"Need at least {math.ceil(self.diamonds / self.clause_size)} "
                f"world clauses for {self.diamonds} diamonds."
            )
        if self.diamonds + self.boxes > self.clauses * self.clause_size:
            raise ValueError("More modal operators than available literal slots.")


def generate_formula(spec, rng=None):
    spec.validate()
    rng = random.Random() if rng is None else rng
    required = max(spec.worlds - 1, 0)
    operators = [["" for _ in range(spec.clause_size)] for _ in range(spec.clauses)]

    world_clauses = rng.sample(range(spec.clauses), required)
    for clause_index in world_clauses:
        position = rng.randrange(spec.clause_size)
        operators[clause_index][position] = "E"

    remaining_diamonds = spec.diamonds - required
    diamond_slots = [
        (clause_index, position)
        for clause_index in world_clauses
        for position in range(spec.clause_size)
        if operators[clause_index][position] == ""
    ]
    if remaining_diamonds > len(diamond_slots):
        raise ValueError("Not enough slots for the requested diamonds.")
    for clause_index, position in rng.sample(diamond_slots, remaining_diamonds):
        operators[clause_index][position] = "E"

    box_slots = [
        (clause_index, position)
        for clause_index in range(spec.clauses)
        for position in range(spec.clause_size)
        if operators[clause_index][position] == ""
    ]
    if spec.boxes > len(box_slots):
        raise ValueError("Not enough slots for the requested boxes.")
    for clause_index, position in rng.sample(box_slots, spec.boxes):
        operators[clause_index][position] = "A"

    clauses = []
    for clause_index in range(spec.clauses):
        literals = []
        for position in range(spec.clause_size):
            variable = f"p{rng.randrange(spec.variables)}"
            if rng.random() < 0.5:
                variable = f"~{variable}"
            operator = operators[clause_index][position]
            literals.append(f"{operator} {variable}".strip())
        clauses.append("(" + " | ".join(literals) + ")")
    return " & ".join(clauses)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variables", type=int, required=True)
    ratio_group = parser.add_mutually_exclusive_group(required=True)
    ratio_group.add_argument("--clauses", type=int)
    ratio_group.add_argument("--ratio", type=float, help="clauses / variables")
    parser.add_argument("--clause-size", type=int, default=3)
    parser.add_argument("--diamonds", type=int, required=True)
    parser.add_argument("--boxes", type=int, required=True)
    parser.add_argument("--worlds", type=int, required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output-dir", type=Path, default=Path("data/formulas"))
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def main():
    args = parse_arguments()
    clauses = args.clauses
    if clauses is None:
        clauses = int(round(args.variables * args.ratio))
    args.output_dir.mkdir(parents=True, exist_ok=True)

    spec = FormulaSpec(
        variables=args.variables,
        clauses=clauses,
        clause_size=args.clause_size,
        diamonds=args.diamonds,
        boxes=args.boxes,
        worlds=args.worlds,
    )
    spec.validate()

    created = 0
    for index in range(1, args.count + 1):
        filename = (
            f"formula{index}-{spec.variables}-{spec.clauses}-"
            f"{spec.clause_size}-{spec.diamonds}-{spec.boxes}.s5"
        )
        output_path = args.output_dir / filename
        if output_path.exists() and not args.overwrite:
            continue
        rng = random.Random(args.seed + index)
        output_path.write_text(generate_formula(spec, rng), encoding="utf-8")
        created += 1
    print(f"Generated {created} formulas in {args.output_dir}")


if __name__ == "__main__":
    main()
