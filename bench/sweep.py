#!/usr/bin/env python3
"""Generate reproducible S5 benchmark campaigns from parameter ranges."""

import argparse
import csv
import json
import math
import random
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import generate

MANIFEST_FIELDS = [
    "formula_id",
    "instance",
    "campaign",
    "worlds",
    "n",
    "m",
    "l",
    "ratio",
    "diamonds",
    "boxes",
    "modal_ratio",
    "diamond_density",
    "replicate",
    "seed",
]

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ResolvedAxis:
    values: tuple
    is_grid: bool = True


@dataclass(frozen=True)
class WorldResolution:
    worlds: int
    variables: int
    modal_min_clauses: int
    diamonds: tuple
    boxes: tuple
    min_clauses: tuple

    def as_dict(self):
        return {
            "variables": self.variables,
            "modal_min_clauses": self.modal_min_clauses,
            "diamonds": list(self.diamonds),
            "boxes": list(self.boxes),
            "min_clauses": list(self.min_clauses),
        }


def _unique(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _parse_axis(raw, name, converter, kind="list"):
    if raw is None:
        raise ValueError(f"Missing required axis: {name}")
    if isinstance(raw, (int, float)):
        return ResolvedAxis((converter(raw),))
    if isinstance(raw, list):
        if not raw:
            raise ValueError(f"Axis {name} must not be empty")
        return ResolvedAxis(tuple(_unique(converter(value) for value in raw)))

    if not isinstance(raw, dict):
        raise ValueError(f"Axis {name} must be a scalar, list, or range object")

    if "values" in raw:
        values = raw["values"]
        if not isinstance(values, list) or not values:
            raise ValueError(f"Axis {name} values must be a non-empty list")
        return ResolvedAxis(tuple(_unique(converter(value) for value in values)))

    for key in ("min", "max", "step"):
        if key not in raw:
            raise ValueError(f"Axis {name} range is missing {key!r}")
    low = converter(raw["min"])
    high = converter(raw["max"])
    step = float(raw["step"])
    if step <= 0:
        raise ValueError(f"Axis {name} step must be positive")
    if high < low:
        raise ValueError(f"Axis {name} max must be >= min")

    count = int(math.floor((float(high) - float(low)) / step + 1e-9)) + 1
    values = []
    for index in range(count):
        value = float(low) + index * step
        if value > float(high) + 1e-9:
            break
        values.append(converter(round(value, 9)))
    if not values:
        values = [low]
    return ResolvedAxis(tuple(_unique(values)))


def _to_int(value):
    number = float(value)
    if not number.is_integer():
        raise ValueError(f"Expected an integer value, got {value!r}")
    return int(number)


def _to_positive_float(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"Expected a positive number, got {value!r}")
    return number


def _to_finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Expected a finite number, got {value!r}")
    return number


def _to_worlds(value):
    worlds = _to_int(value)
    if worlds < 2:
        raise ValueError("worlds must be at least 2")
    return worlds


def _to_ratio(value):
    return _to_positive_float(value)


def _to_modal_ratio(value):
    return _to_positive_float(value)


def _to_density(value):
    return _to_positive_float(value)


def _round_half_up(value):
    return int(math.floor(float(value) + 0.5))


def _axis(raw, name, converter):
    return _parse_axis(raw, name, converter)


def _predictive_ratios(raw, worlds_values):
    if not isinstance(raw, dict):
        raise ValueError("Predictive ratio must be an object")
    for key in ("slope", "intercept", "window", "step", "min"):
        if key not in raw:
            raise ValueError(f"Predictive ratio is missing {key!r}")
    slope = _to_finite_float(raw["slope"])
    intercept = _to_finite_float(raw["intercept"])
    window = _to_finite_float(raw["window"])
    if window < 0:
        raise ValueError("Predictive ratio window must be non-negative")
    step = _to_positive_float(raw["step"])
    minimum = _to_positive_float(raw["min"])

    ratios_by_world = {}
    centers_by_world = {}
    for worlds in worlds_values:
        center = slope * worlds + intercept
        low = max(minimum, round(center - window, 1))
        high = round(center + window, 1)
        if high < low:
            raise ValueError(
                f"Predictive ratio window is empty for worlds={worlds}"
            )
        values = _axis(
            {"min": low, "max": high, "step": step},
            "ratio",
            _to_ratio,
        ).values
        ratios_by_world[worlds] = values
        centers_by_world[worlds] = center
    return ratios_by_world, centers_by_world


def resolve_axes(config):
    worlds = _axis(config.get("worlds"), "worlds", _to_worlds)
    ratio_raw = config.get("ratio")
    predictive = isinstance(ratio_raw, dict) and ratio_raw.get("mode") == "predictive"
    if predictive:
        ratio_by_world, centers_by_world = _predictive_ratios(
            ratio_raw, worlds.values
        )
        ratio_axis = None
        ratio_mode = "predictive"
    else:
        ratio_axis = _axis(ratio_raw, "ratio", _to_ratio)
        ratio_by_world = {
            world: ratio_axis.values for world in worlds.values
        }
        centers_by_world = {}
        ratio_mode = "range"
    return {
        "worlds": worlds,
        "ratio": ratio_axis,
        "ratio_by_world": ratio_by_world,
        "ratio_center_by_world": centers_by_world,
        "ratio_mode": ratio_mode,
        "modal_ratio": _axis(
            config.get("modal_ratio", 1.0), "modal_ratio", _to_modal_ratio
        ),
        "diamond_density": _axis(
            config.get("diamond_density", 1.0), "diamond_density", _to_density
        ),
    }


def modal_spec(
    worlds, modal_ratio, diamond_density, clause_size, diamond_offset=0
):
    required = worlds - 1
    diamonds = max(
        required, _round_half_up(diamond_density * worlds) + diamond_offset
    )
    if required <= 0:
        if diamonds:
            raise ValueError("Formulas with one world cannot have diamonds")
        boxes = 0
    else:
        if diamonds > required * clause_size:
            raise ValueError(
                f"diamonds={diamonds} do not fit in {required} world clauses "
                f"with clause_size={clause_size}"
            )
        boxes = max(1, _round_half_up(diamonds / modal_ratio))
    min_clauses = max(required, math.ceil((diamonds + boxes) / clause_size))
    return diamonds, boxes, min_clauses


def resolve_campaign(config):
    if not isinstance(config, dict):
        raise ValueError("Campaign config must be a JSON object")
    clause_size = _to_int(config.get("clause_size", 3))
    if clause_size < 1:
        raise ValueError("clause_size must be positive")
    replicates = _to_int(config.get("replicates", 1))
    if replicates < 1:
        raise ValueError("replicates must be positive")

    axes = resolve_axes(config)
    all_ratios = [
        ratio
        for values in axes["ratio_by_world"].values()
        for ratio in values
    ]
    if not all_ratios:
        raise ValueError("Ratio axis must contain at least one value")
    ratio_min = min(all_ratios)
    diamond_offset = _to_int(config.get("diamond_offset", 0))
    if diamond_offset < 0:
        raise ValueError("diamond_offset must be non-negative")
    variables_config = config.get("variables", {})
    if not isinstance(variables_config, dict):
        raise ValueError("variables must be an object such as {\"min\": 10}")
    variable_mode = variables_config.get("mode", "auto")
    if variable_mode == "auto":
        min_variables = _to_int(variables_config.get("min", 1))
        if min_variables < 1:
            raise ValueError("variables.min must be positive")
        fixed_variables = None
    elif variable_mode == "fixed":
        fixed_variables = _to_int(variables_config.get("value"))
        if fixed_variables < 1:
            raise ValueError("variables.value must be positive")
        min_variables = None
    else:
        raise ValueError("variables.mode must be 'auto' or 'fixed'")

    near_replicates = None
    near_window = 0.0
    if config.get("near_replicates") is not None:
        near_replicates = _to_int(config.get("near_replicates"))
        if near_replicates < replicates:
            raise ValueError(
                "near_replicates must be greater than or equal to replicates"
            )
        if axes["ratio_mode"] != "predictive":
            raise ValueError("near_replicates requires predictive ratio mode")
        near_window = _to_finite_float(config.get("near_window", 0.5))
        if near_window < 0:
            raise ValueError("near_window must be non-negative")

    world_resolution = {}
    modal_by_world = {}
    for worlds in axes["worlds"].values:
        modal_rows = []
        for modal_ratio in axes["modal_ratio"].values:
            for density in axes["diamond_density"].values:
                diamonds, boxes, min_clauses = modal_spec(
                    worlds,
                    modal_ratio,
                    density,
                    clause_size,
                    diamond_offset=diamond_offset,
                )
                modal_rows.append(
                    {
                        "modal_ratio": modal_ratio,
                        "diamond_density": density,
                        "diamonds": diamonds,
                        "boxes": boxes,
                        "min_clauses": min_clauses,
                    }
                )
        modal_rows = sorted(
            modal_rows,
            key=lambda row: (row["modal_ratio"], row["diamond_density"]),
        )
        modal_min_clauses = max(row["min_clauses"] for row in modal_rows)
        if fixed_variables is None:
            variables = max(
                min_variables,
                int(math.ceil(modal_min_clauses / ratio_min)),
            )
        else:
            variables = fixed_variables
            for ratio in axes["ratio_by_world"][worlds]:
                requested_clauses = _round_half_up(variables * ratio)
                if requested_clauses < modal_min_clauses:
                    raise ValueError(
                        f"ratio={ratio} is infeasible for worlds={worlds} "
                        f"with fixed variables={variables}; minimum ratio is "
                        f"{modal_min_clauses / variables:.3f}"
                    )
        world_resolution[worlds] = WorldResolution(
            worlds=worlds,
            variables=variables,
            modal_min_clauses=modal_min_clauses,
            diamonds=tuple(sorted({row["diamonds"] for row in modal_rows})),
            boxes=tuple(sorted({row["boxes"] for row in modal_rows})),
            min_clauses=tuple(sorted({row["min_clauses"] for row in modal_rows})),
        )
        modal_by_world[worlds] = modal_rows

    sampling = config.get("sampling", "grid")
    if sampling not in ("grid", "uniform"):
        raise ValueError("sampling must be 'grid' or 'uniform'")
    if sampling == "uniform" and axes["ratio_mode"] == "predictive":
        raise ValueError(
            "uniform sampling is not supported with predictive ratio mode"
        )
    samples = None
    if sampling == "uniform":
        samples = _to_int(config.get("samples"))
        if samples < 1:
            raise ValueError("samples must be positive for uniform sampling")
        grid_points = sum(
            len(axes["ratio_by_world"][worlds])
            * len(modal_by_world[worlds])
            for worlds in axes["worlds"].values
        )
        if samples > grid_points:
            raise ValueError(
                f"samples={samples} exceeds the number of feasible grid points "
                f"({grid_points}); increase replicates or reduce step"
            )

    seed = _to_int(config.get("seed", 0))
    if seed < 0:
        raise ValueError("seed must be non-negative")
    campaign = str(config.get("campaign", "campaign"))
    variables_summary = {"mode": variable_mode}
    if variable_mode == "auto":
        variables_summary["min"] = min_variables
    else:
        variables_summary["value"] = fixed_variables
    return {
        "schema_version": SCHEMA_VERSION,
        "campaign": campaign,
        "sampling": sampling,
        "samples": samples,
        "seed": seed,
        "replicates": replicates,
        "near_replicates": near_replicates,
        "near_window": near_window,
        "clause_size": clause_size,
        "diamond_offset": diamond_offset,
        "variables": variables_summary,
        "axes": axes,
        "world_resolution": world_resolution,
        "modal_by_world": modal_by_world,
    }


def _stratified_indices(size, count, rng):
    if count <= size:
        result = []
        for index in range(count):
            start = index * size // count
            end = (index + 1) * size // count
            result.append(rng.randrange(start, end))
        rng.shuffle(result)
        return result
    result = list(range(size)) * (count // size)
    result.extend(rng.sample(range(size), count % size))
    rng.shuffle(result)
    return result


def _replicates_for_ratio(resolved, worlds, ratio):
    near_replicates = resolved.get("near_replicates")
    if near_replicates is None:
        return resolved["replicates"]
    center = resolved["axes"]["ratio_center_by_world"].get(worlds)
    if center is not None and abs(ratio - center) <= resolved["near_window"]:
        return near_replicates
    return resolved["replicates"]


def _point_stream(resolved):
    axes = resolved["axes"]
    seed_rng = random.Random(resolved["seed"])
    if resolved["sampling"] == "grid":
        for worlds in axes["worlds"].values:
            for ratio in axes["ratio_by_world"][worlds]:
                for modal_ratio in axes["modal_ratio"].values:
                    for density in axes["diamond_density"].values:
                        modal = next(
                            row
                            for row in resolved["modal_by_world"][worlds]
                            if row["modal_ratio"] == modal_ratio
                            and row["diamond_density"] == density
                        )
                        replicate_count = _replicates_for_ratio(
                            resolved, worlds, ratio
                        )
                        for replicate in range(1, replicate_count + 1):
                            yield {
                                "worlds": worlds,
                                "ratio": ratio,
                                "diamonds": modal["diamonds"],
                                "boxes": modal["boxes"],
                                "min_clauses": modal["min_clauses"],
                                "diamond_density": density,
                                "modal_ratio": modal_ratio,
                                "replicate": replicate,
                                "seed": seed_rng.randrange(0, 2**32),
                            }
        return

    count = resolved["samples"]
    rng = random.Random(resolved["seed"])
    axes_values = [
        list(axes["worlds"].values),
        list(axes["ratio"].values),
        list(axes["modal_ratio"].values),
        list(axes["diamond_density"].values),
    ]
    index_streams = [_stratified_indices(len(values), count, rng) for values in axes_values]
    for point_index in range(count):
        worlds, ratio, modal_ratio, density = [
            values[index_streams[axis_index][point_index]]
            for axis_index, values in enumerate(axes_values)
        ]
        modal = next(
            row
            for row in resolved["modal_by_world"][worlds]
            if row["modal_ratio"] == modal_ratio
            and row["diamond_density"] == density
        )
        for replicate in range(1, resolved["replicates"] + 1):
            yield {
                "worlds": worlds,
                "ratio": ratio,
                "diamonds": modal["diamonds"],
                "boxes": modal["boxes"],
                "min_clauses": modal["min_clauses"],
                "diamond_density": density,
                "modal_ratio": modal_ratio,
                "replicate": replicate,
                "seed": seed_rng.randrange(0, 2**32),
            }


def _count_points(resolved):
    if resolved["sampling"] == "grid":
        points = 0
        for worlds in resolved["axes"]["worlds"].values:
            modal_count = len(resolved["modal_by_world"][worlds])
            for ratio in resolved["axes"]["ratio_by_world"][worlds]:
                points += (
                    modal_count
                    * _replicates_for_ratio(resolved, worlds, ratio)
                )
        return points
    return resolved["samples"] * resolved["replicates"]


def campaign_summary(resolved):
    axes = resolved["axes"]
    return {
        "campaign": resolved["campaign"],
        "sampling": resolved["sampling"],
        "samples": resolved["samples"],
        "seed": resolved["seed"],
        "replicates": resolved["replicates"],
        "near_replicates": resolved["near_replicates"],
        "near_window": resolved["near_window"],
        "clause_size": resolved["clause_size"],
        "diamond_offset": resolved["diamond_offset"],
        "variables": resolved["variables"],
        "axes": {
            "worlds": list(axes["worlds"].values),
            "ratio": (
                list(axes["ratio"].values)
                if axes["ratio"] is not None
                else None
            ),
            "ratio_mode": axes["ratio_mode"],
            "ratio_by_world": {
                str(worlds): list(values)
                for worlds, values in axes["ratio_by_world"].items()
            },
            "modal_ratio": list(axes["modal_ratio"].values),
            "diamond_density": list(axes["diamond_density"].values),
        },
        "total_formulas": _count_points(resolved),
        "world_resolution": {
            str(worlds): resolution.as_dict()
            for worlds, resolution in resolved["world_resolution"].items()
        },
    }


def print_summary(summary):
    replicate_text = f"{summary['replicates']} replicates"
    if summary["near_replicates"] is not None:
        replicate_text += (
            f" (+{summary['near_replicates']} near threshold within "
            f"±{summary['near_window']})"
        )
    print(
        f"Campaign {summary['campaign']}: {summary['total_formulas']} formulas "
        f"({summary['sampling']}, {replicate_text})"
    )
    print("Worlds:", ", ".join(str(value) for value in summary["axes"]["worlds"]))
    if summary["axes"]["ratio_mode"] == "predictive":
        print("Ratios: predictive per-world windows")
    else:
        print("Ratios:", ", ".join(str(value) for value in summary["axes"]["ratio"]))
    print(
        "Modal ratios (D/B):",
        ", ".join(str(value) for value in summary["axes"]["modal_ratio"]),
    )
    print(
        "Diamond densities (D/W):",
        ", ".join(str(value) for value in summary["axes"]["diamond_density"]),
    )
    print(
        f"{'worlds':>8} {'n':>8} {'m_min':>8} {'D':>8} {'B':>8} "
        f"{'ratio_min':>10} {'ratio_max':>10}"
    )
    for worlds, item in summary["world_resolution"].items():
        ratios = summary["axes"]["ratio_by_world"][str(worlds)]
        print(
            f"{int(worlds):>8} {item['variables']:>8} "
            f"{item['modal_min_clauses']:>8} "
            f"{min(item['diamonds']):>8} {min(item['boxes']):>8} "
            f"{min(ratios):>10.3f} {max(ratios):>10.3f}"
        )


def generate_campaign(resolved, output_dir, overwrite=False):
    output_dir = Path(output_dir)
    manifest_path = output_dir / "manifest.csv"
    config_path = output_dir / "resolved_config.json"
    if output_dir.exists() and any(output_dir.iterdir()):
        if not overwrite:
            raise ValueError(
                f"Output directory {output_dir} is not empty; pass --overwrite"
            )
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    formula_index = 0
    for point in _point_stream(resolved):
        formula_index += 1
        worlds = point["worlds"]
        variables = resolved["world_resolution"][worlds].variables
        clauses = max(
            point["min_clauses"], _round_half_up(variables * point["ratio"])
        )
        spec = generate.FormulaSpec(
            variables=variables,
            clauses=clauses,
            clause_size=resolved["clause_size"],
            diamonds=point["diamonds"],
            boxes=point["boxes"],
            worlds=worlds,
        )
        spec.validate()
        formula_id = f"{resolved['campaign']}-{formula_index:05d}"
        filename = (
            f"formula{formula_index}-{variables}-{clauses}-"
            f"{resolved['clause_size']}-{point['diamonds']}-{point['boxes']}.s5"
        )
        output_path = output_dir / filename
        rng = random.Random(point["seed"])
        output_path.write_text(generate.generate_formula(spec, rng), encoding="utf-8")
        rows.append(
            {
                "formula_id": formula_id,
                "instance": filename,
                "campaign": resolved["campaign"],
                "worlds": worlds,
                "n": variables,
                "m": clauses,
                "l": resolved["clause_size"],
                "ratio": round(clauses / variables, 6),
                "diamonds": point["diamonds"],
                "boxes": point["boxes"],
                "modal_ratio": round(point["diamonds"] / point["boxes"], 6),
                "diamond_density": round(point["diamonds"] / worlds, 6),
                "replicate": point["replicate"],
                "seed": point["seed"],
            }
        )

    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    config_path.write_text(
        json.dumps(campaign_summary(resolved), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return rows


def load_config(path):
    path = Path(path)
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read campaign config {path}: {exc}") from exc
    return config


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).with_name("configs") / "phase_transition.json",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def main():
    args = parse_arguments()
    try:
        config = load_config(args.config)
        resolved = resolve_campaign(config)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    summary = campaign_summary(resolved)
    print_summary(summary)
    if args.dry_run:
        return

    output_dir = args.output_dir
    if output_dir is None:
        output_dir = config.get("output_dir")
    if output_dir is None:
        output_dir = Path("data/formulas") / resolved["campaign"]
    try:
        rows = generate_campaign(resolved, output_dir, overwrite=args.overwrite)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Generated {len(rows)} formulas in {output_dir}")


if __name__ == "__main__":
    main()
