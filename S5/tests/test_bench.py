import csv
import importlib.util
import random
import tempfile
import unittest
from pathlib import Path

from bench import (
    analyze_phase,
    cheetah,
    cheetah_report,
    common,
    generate,
    plot,
    run,
    summarize,
    sweep,
    translate,
)


class GeneratorTests(unittest.TestCase):
    def test_generated_formula_is_solvable(self):
        spec = generate.FormulaSpec(
            variables=3,
            clauses=6,
            clause_size=3,
            diamonds=3,
            boxes=2,
            worlds=2,
        )
        text = generate.generate_formula(spec, random.Random(7))
        self.assertIn("E", text)
        self.assertIn("A", text)

        from core import solver

        result = solver.solve_formula(text, emit=lambda _: None)
        self.assertIn(result.status, ("SAT", "UNSAT"))

    def test_invalid_spec_rejected(self):
        spec = generate.FormulaSpec(
            variables=2,
            clauses=1,
            clause_size=1,
            diamonds=1,
            boxes=2,
            worlds=2,
        )
        with self.assertRaises(ValueError):
            spec.validate()


class OutputParsingTests(unittest.TestCase):
    def test_parse_s5_output(self):
        output = "\n".join(
            [
                "Stage: Parse",
                "Parse time: 0.010000",
                "DCC Worlds: 2 (Max limit: 2)",
                "DCC time: 0.020000",
                "To SAT time: 0.030000",
                "Z3 time: 0.040000",
                "Model Checker: VERIFIED",
                "The formula is SAT.",
                "DCC Worlds: 2 (Max limit: 2)",
                "Total time: 0.050000",
            ]
        )
        metrics = common.parse_s5_output(output)
        self.assertEqual(metrics["result"], "SAT")
        self.assertEqual(metrics["worlds"], 2)
        self.assertEqual(metrics["parse_time"], 0.01)
        self.assertEqual(metrics["total_time"], 0.05)
        self.assertTrue(metrics["model_verified"])

    def test_parse_s5_output_unsat_verdict(self):
        for verdict in ("UNSAT", "unsat"):
            metrics = common.parse_s5_output(f"The formula is {verdict}.")
            self.assertEqual(metrics["result"], "UNSAT")

    def test_parse_cheetah_output(self):
        output = "\n".join(
            [
                "s SATISFIABLE",
                "possible worlds: 4",
                "Tran2SAT_time(ms): 2.0",
                "SAT-Solver time: 3.0 ms",
                "Total_time(ms): 5.0",
            ]
        )
        metrics = cheetah.parse_cheetah_output(output)
        self.assertEqual(metrics["result"], "SAT")
        self.assertEqual(metrics["worlds"], 4)
        self.assertAlmostEqual(metrics["total_time"], 0.005)

    def test_build_comparison_row(self):
        s5_metrics = common.empty_solver_metrics()
        s5_metrics.update(result="SAT", total_time=0.2, model_verified=True, worlds=2)
        cheetah_metrics = {
            "result": "SAT",
            "worlds": 2,
            "sat_time": 0.01,
            "total_time": 0.4,
            "error": "",
            "return_code": 0,
        }
        row = cheetah.build_row(
            "default", Path("formula.s5"), 1, s5_metrics, cheetah_metrics, 5.0
        )
        self.assertTrue(row["match"])
        self.assertEqual(row["speedup_s5_vs_cheetah"], 2.0)


class CheetahManifestTests(unittest.TestCase):
    def test_default_manifest_loads(self):
        manifest = cheetah.load_manifest(cheetah.DEFAULT_MANIFEST)
        self.assertEqual(manifest["id"], "cheetah-2.0")
        self.assertEqual(manifest["cheetah_version"], "2.0")
        self.assertEqual(list(manifest["variants"]), ["default", "model"])
        self.assertEqual(manifest["variants"]["model"]["args"], ["-model"])

    def test_select_variants(self):
        manifest = cheetah.load_manifest(cheetah.DEFAULT_MANIFEST)
        default = cheetah.select_variants(manifest)
        self.assertEqual([variant["name"] for variant in default], ["default"])
        model = cheetah.select_variants(manifest, ["model", "model"])
        self.assertEqual([variant["name"] for variant in model], ["model"])
        with self.assertRaises(ValueError):
            cheetah.select_variants(manifest, ["does-not-exist"])

    def test_build_cheetah_command(self):
        binary = Path("/tmp/cheetah/Cheetah2.0")
        formula = Path("/tmp/formulas/sample.intohylo")
        command, cwd = cheetah.build_cheetah_command(
            binary, formula, ["-minimal=1"]
        )
        self.assertEqual(
            command,
            [str(binary.resolve()), "-minimal=1", str(formula.resolve())],
        )
        self.assertEqual(cwd, str(binary.resolve().parent))

        docker_command, docker_cwd = cheetah.build_cheetah_command(
            binary, formula, ["-model"], docker_image="s5-cheetah:2.0"
        )
        self.assertIsNone(docker_cwd)
        self.assertEqual(docker_command[:4], ["docker", "run", "--rm", "-v"])
        self.assertIn(
            f"{binary.resolve().parent}:/opt/cheetah:ro", docker_command
        )
        self.assertIn(f"{formula.resolve()}:/formula:ro", docker_command)
        self.assertIn("s5-cheetah:2.0", docker_command)
        self.assertEqual(docker_command[-2:], ["-model", "/formula"])

class CheetahReportTests(unittest.TestCase):
    def _row(
        self,
        instance,
        variant="default",
        res_s5="SAT",
        res_cheetah="SAT",
        match=True,
        s5_time="0.2",
        cheetah_time="0.4",
        model_verified=True,
        family="family-a",
    ):
        return {
            "manifest": "cheetah-2.0",
            "variant": variant,
            "algorithm": "solve",
            "formula_family": family,
            "syntax": "intohylo",
            "instance": instance,
            "run": "1",
            "match": match,
            "model_verified": model_verified,
            "res_s5": res_s5,
            "res_cheetah": res_cheetah,
            "total_time_s5": s5_time,
            "total_time_cheetah": cheetah_time,
        }

    def test_summary_counts_winners_and_times(self):
        rows = [
            self._row("a"),
            self._row("b", s5_time="0.5", cheetah_time="0.3"),
            self._row("c", s5_time="0.4", cheetah_time="0.4"),
            self._row(
                "d",
                res_cheetah="UNSAT",
                match=False,
                model_verified=False,
            ),
            self._row(
                "e",
                res_s5="TO",
                match="",
                s5_time="120",
                cheetah_time="0.2",
                model_verified=False,
            ),
            self._row("f", s5_time="0.1", cheetah_time="0.2"),
        ]
        summary = cheetah_report.summarize(rows)
        self.assertEqual(len(summary), 1)
        row = summary[0]
        self.assertEqual(row["rows"], 6)
        self.assertEqual(row["instances"], 6)
        self.assertEqual(row["comparable"], 5)
        self.assertEqual(row["matches"], 4)
        self.assertEqual(row["mismatches"], 1)
        self.assertEqual(row["timed_pairs"], 4)
        self.assertEqual(row["s5_faster"], 2)
        self.assertEqual(row["cheetah_faster"], 1)
        self.assertEqual(row["ties"], 1)
        self.assertEqual(row["s5_timeout"], 1)
        self.assertEqual(row["s5_sat"], 5)
        self.assertEqual(row["cheetah_unsat"], 1)
        self.assertEqual(row["verified_models"], 4)
        self.assertAlmostEqual(row["median_total_time_s5"], 0.3)
        self.assertAlmostEqual(row["median_total_time_cheetah"], 0.35)
        self.assertAlmostEqual(row["median_speedup"], 1.5)
        self.assertNotIn("mean_total_time_s5", row)
        self.assertNotIn("sum_total_time_s5", row)
        self.assertNotIn("max_total_time_s5", row)

    def test_summary_groups_by_variant(self):
        rows = [
            self._row("a"),
            self._row("b", variant="model", s5_time="0.2", cheetah_time="0.3"),
        ]
        summary = cheetah_report.summarize(rows)
        self.assertEqual([row["variant"] for row in summary], ["default", "model"])
        model = summary[1]
        self.assertEqual(model["s5_faster"], 1)
        self.assertEqual(model["cheetah_faster"], 0)

    def test_write_summary_uses_selected_fields(self):
        rows = [self._row("a")]
        summary = cheetah_report.summarize(rows)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.csv"
            cheetah_report.write_summary(path, summary)
            with path.open(newline="", encoding="utf-8") as handle:
                header = next(csv.reader(handle))
        self.assertIn("s5_faster", header)
        self.assertIn("geomean_speedup", header)


class AnalysisTests(unittest.TestCase):
    def test_interpolated_threshold(self):
        points = [(4.0, 1.0), (5.0, 0.5), (6.0, 0.0)]
        self.assertEqual(analyze_phase.interpolate_threshold(points), 5.0)
        points = [(4.0, 1.0), (5.0, 0.25), (6.0, 0.0)]
        self.assertAlmostEqual(analyze_phase.interpolate_threshold(points), 4.6666666667)

    def test_linear_regression(self):
        slope, intercept, r_squared = analyze_phase.linear_regression(
            [1, 2, 3], [3, 5, 7]
        )
        self.assertAlmostEqual(slope, 2.0)
        self.assertAlmostEqual(intercept, 1.0)
        self.assertAlmostEqual(r_squared, 1.0)

    def test_phase_analysis_groups_by_worlds(self):
        rows = []
        for worlds, values in {
            100: [(4.0, "UNSAT"), (5.0, "SAT"), (6.0, "SAT")],
            200: [(6.0, "UNSAT"), (7.0, "SAT"), (8.0, "SAT")],
        }.items():
            for ratio, result in values:
                rows.append(
                    {
                        "worlds": str(worlds),
                        "ratio": str(ratio),
                        "result": result,
                        "time": "0.1",
                    }
                )
        summaries = analyze_phase.analyze_rows(rows)
        self.assertEqual(len(summaries), 2)
        self.assertAlmostEqual(summaries[0]["critical_ratio"], 4.5)
        self.assertAlmostEqual(summaries[1]["critical_ratio"], 6.5)

class SweepTests(unittest.TestCase):
    def _config(self, **overrides):
        config = {
            "campaign": "test-campaign",
            "seed": 7,
            "replicates": 1,
            "clause_size": 3,
            "worlds": [2, 10],
            "ratio": {"min": 2, "max": 3, "step": 1},
            "variables": {"mode": "auto", "min": 2},
        }
        config.update(overrides)
        return config

    def test_auto_scaled_campaign_generates_valid_formulas(self):
        resolved = sweep.resolve_campaign(self._config(replicates=2))
        self.assertEqual(sweep.campaign_summary(resolved)["total_formulas"], 8)
        self.assertEqual(resolved["world_resolution"][2].variables, 2)
        self.assertEqual(resolved["world_resolution"][10].variables, 5)
        with tempfile.TemporaryDirectory() as tmp:
            rows = sweep.generate_campaign(resolved, Path(tmp))
            self.assertEqual(len(rows), 8)
            manifest_path = Path(tmp) / "manifest.csv"
            with manifest_path.open(newline="", encoding="utf-8") as handle:
                manifest = list(csv.DictReader(handle))
            self.assertEqual(len(manifest), 8)
            for row in manifest:
                path = Path(tmp) / row["instance"]
                metadata = common.analyze_formula(path)
                self.assertEqual(metadata["worlds"], int(row["worlds"]))
                self.assertEqual(metadata["diamonds"], int(row["diamonds"]))
                self.assertEqual(metadata["boxes"], int(row["boxes"]))

    def test_fixed_variables_and_diamond_offset(self):
        config = self._config(
            worlds=[10],
            ratio=[5],
            variables={"mode": "fixed", "value": 4},
            diamond_offset=2,
        )
        resolved = sweep.resolve_campaign(config)
        resolution = resolved["world_resolution"][10]
        self.assertEqual(resolution.variables, 4)
        self.assertEqual(resolution.diamonds, 12)
        self.assertEqual(resolution.boxes, 12)
        rows = list(sweep._point_stream(resolved))
        self.assertEqual(rows[0]["diamonds"], 12)
        self.assertEqual(rows[0]["boxes"], 12)

    def test_predictive_ratio_windows_and_near_replicates(self):
        config = self._config(
            worlds=[100, 1000],
            ratio={
                "mode": "predictive",
                "slope": 0.005,
                "intercept": 5.2,
                "window": 1.5,
                "step": 0.5,
                "min": 4.5,
            },
            variables={"mode": "fixed", "value": 120},
            diamond_offset=10,
            replicates=1,
            near_replicates=3,
            near_window=0.5,
        )
        resolved = sweep.resolve_campaign(config)
        ratios = resolved["axes"]["ratio_by_world"]
        self.assertEqual(ratios[100][0], 4.5)
        self.assertEqual(ratios[100][-1], 7.0)
        self.assertEqual(ratios[1000][0], 8.7)
        self.assertEqual(ratios[1000][-1], 11.7)
        center = resolved["axes"]["ratio_center_by_world"][100]
        self.assertEqual(sweep._replicates_for_ratio(resolved, 100, center), 3)
        self.assertEqual(sweep._replicates_for_ratio(resolved, 100, 4.5), 1)

    def test_campaign_configs_have_expected_sizes(self):
        config_dir = Path(__file__).resolve().parents[1] / "bench" / "configs"
        expected = {
            "phase_transition.json": 325,
            "phase_regression_predictive.json": 1770,
        }
        for filename, total in expected.items():
            with self.subTest(filename=filename):
                config = sweep.load_config(config_dir / filename)
                summary = sweep.campaign_summary(sweep.resolve_campaign(config))
                self.assertEqual(summary["total_formulas"], total)

    def test_infeasible_diamond_offset_is_rejected(self):
        config = self._config(worlds=[2], diamond_offset=10)
        with self.assertRaises(ValueError):
            sweep.resolve_campaign(config)

    def test_run_keeps_formula_worlds_separate_from_solver_worlds(self):
        metadata = {"worlds": 4, "boxes": 4, "diamonds": 4, "modal_ratio": 1.0}
        metrics = common.empty_solver_metrics()
        metrics.update(result="SAT", worlds=3, total_time=0.1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "formula1-2-4-3-4-4.s5"
            path.write_text("p0", encoding="utf-8")
            row = run.build_row(
                path,
                1,
                "s5",
                metadata,
                metrics,
                "",
                10.0,
            )
        self.assertEqual(row["worlds"], 4)
        self.assertEqual(row["solver_worlds"], 3)


class PlotTests(unittest.TestCase):
    def test_summarize_rows_computes_phase_probability_and_medians(self):
        rows = [
            {"worlds": "100", "ratio": "4", "result": "SAT", "total_time": "0.2"},
            {"worlds": "100", "ratio": "4", "result": "UNSAT", "total_time": "0.4"},
            {"worlds": "100", "ratio": "5", "result": "SAT", "total_time": "0.6"},
        ]
        summary = plot.summarize_rows(rows)
        self.assertAlmostEqual(summary[100.0][4.0]["p_sat"], 0.5)
        self.assertAlmostEqual(summary[100.0][4.0]["median_total"], 0.3)
        self.assertAlmostEqual(summary[100.0][5.0]["p_sat"], 1.0)

    @unittest.skipUnless(importlib.util.find_spec("matplotlib"), "matplotlib not installed")
    def test_plot_all_writes_png_and_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "results.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "worlds", "ratio", "result", "total_time",
                        "z3_time", "translation_time", "modal_ratio",
                    ],
                )
                writer.writeheader()
                for worlds in (100, 200):
                    for ratio in (4, 5, 6):
                        for result in ("SAT", "UNSAT"):
                            writer.writerow(
                                {
                                    "worlds": worlds,
                                    "ratio": ratio,
                                    "result": result,
                                    "total_time": 0.1 * ratio,
                                    "z3_time": 0.05 * ratio,
                                    "translation_time": 0.02 * ratio,
                                    "modal_ratio": 1.0,
                                }
                            )
            output_dir = Path(tmp) / "figures"
            paths = plot.plot_all([csv_path], output_dir)
            self.assertEqual(len(paths), 10)
            self.assertTrue(all(path.exists() for path in paths))


class FilenameMetadataTests(unittest.TestCase):
    def test_filename_metadata(self):
        metadata = common.filename_metadata(
            Path("formula3-120-720-3-1100-366.s5")
        )
        self.assertEqual(metadata["form"], 3)
        self.assertEqual(metadata["n"], 120)
        self.assertEqual(metadata["m"], 720)
        self.assertEqual(metadata["ratio"], 6.0)
        self.assertIsInstance(metadata["boxes"], int)

    def test_merge_formula_metadata(self):
        metadata = common.filename_metadata(Path("other.s5"))
        self.assertEqual(metadata, {})

    def test_formula_family(self):
        nested = Path("/data/lwb_s4-sat/s4_ph_n.txt.1.intohylo")
        self.assertEqual(common.formula_family(nested, Path("/data")), "lwb_s4-sat")
        self.assertEqual(
            common.formula_family(Path("formula1-120-720-3-1100-366.s5")),
            "generated",
        )
        self.assertEqual(
            common.formula_family(Path("k_ph_n.txt.10.intohylo")), "k_ph"
        )


class LegacyRunnerTests(unittest.TestCase):
    def test_legacy_flag_selects_legacy_solver_and_rejects_opt_flags(self):
        args = run.parse_arguments(["--folder", "Examples", "--legacy"])
        script, extra_args = run.resolve_solver_invocation(args)
        self.assertEqual(script, run.SOLVER_SCRIPT)
        self.assertEqual(extra_args, ["--legacy"])

        with self.assertRaises(SystemExit):
            run.parse_arguments(
                ["--folder", "Examples", "--legacy", "--encoding", "cnf"]
            )

    def test_default_flag_selects_dcc_solver(self):
        args = run.parse_arguments(["--folder", "Examples"])
        script, extra_args = run.resolve_solver_invocation(args)
        self.assertEqual(script, run.SOLVER_SCRIPT)
        self.assertIn("--encoding", extra_args)


class TranslateBatchTests(unittest.TestCase):
    def test_translate_batch_filters_unsat_from_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "src"
            out_dir = tmp_path / "out"
            src_dir.mkdir()
            (src_dir / "f_sat.s5").write_text("E p1", encoding="utf-8")
            (src_dir / "f_unsat.s5").write_text("A p1 & E ~p1", encoding="utf-8")

            csv_path = tmp_path / "results.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=["instance", "result"])
                writer.writeheader()
                writer.writerow({"instance": "f_sat.s5", "result": "SAT"})
                writer.writerow({"instance": "f_unsat.s5", "result": "UNSAT"})

            generated = translate.translate_batch(
                src_dir,
                out_dir,
                from_csv=csv_path,
                result_filter="UNSAT",
            )
            self.assertEqual([p.name for p in generated], ["f_unsat.intohylo"])
            content = generated[0].read_text(encoding="utf-8")
            self.assertTrue(content.startswith("begin "))
            self.assertIn("[r1]", content)
            self.assertIn("<r1>", content)


class SummarizeTests(unittest.TestCase):
    def _sample_datasets(self):
        base_rows = [
            {
                "instance": "a.s5",
                "run": "1",
                "result": "SAT",
                "model_verified": "True",
                "parse_time": "0.01",
                "nnf_time": "0.01",
                "dcc_time": "0.01",
                "translation_time": "0.10",
                "solver_setup_time": "0.02",
                "z3_time": "0.25",
                "verification_time": "0.02",
                "total_time": "0.40",
            },
            {
                "instance": "b.s5",
                "run": "1",
                "result": "UNSAT",
                "model_verified": "",
                "parse_time": "0.01",
                "nnf_time": "0.01",
                "dcc_time": "0.01",
                "translation_time": "0.05",
                "solver_setup_time": "0.02",
                "z3_time": "0.10",
                "verification_time": "-1.0",
                "total_time": "0.20",
            },
        ]
        opt_rows = [
            {
                "instance": "a.s5",
                "run": "1",
                "result": "SAT",
                "model_verified": "True",
                "parse_time": "0.01",
                "nnf_time": "0.01",
                "dcc_time": "0.01",
                "translation_time": "0.02",
                "solver_setup_time": "0.01",
                "z3_time": "0.14",
                "verification_time": "0.01",
                "total_time": "0.20",
            },
            {
                "instance": "b.s5",
                "run": "1",
                "result": "UNSAT",
                "model_verified": "",
                "parse_time": "0.01",
                "nnf_time": "0.01",
                "dcc_time": "0.01",
                "translation_time": "0.02",
                "solver_setup_time": "0.01",
                "z3_time": "0.04",
                "verification_time": "-1.0",
                "total_time": "0.10",
            },
        ]
        return [("baseline", base_rows), ("cnf_flatten", opt_rows)]

    def test_summarize_stages_and_verification(self):
        datasets = self._sample_datasets()
        stages = summarize.summarize_stages(datasets)
        self.assertEqual(len(stages), 2)
        self.assertEqual(stages[0]["solved"], 2)
        self.assertAlmostEqual(stages[1]["median_speedup"], 2.0)
        self.assertAlmostEqual(stages[1]["geomean_speedup"], 2.0)

        verif = summarize.summarize_verification(datasets)
        self.assertEqual(verif[0]["sat"], 1)
        self.assertEqual(verif[0]["verified"], 1)
        self.assertAlmostEqual(verif[0]["verified_pct"], 100.0)
        self.assertAlmostEqual(verif[0]["median_overhead_pct"], 5.0)

    def test_render_report_markdown_and_latex(self):
        report = summarize.render_report(
            self._sample_datasets(), mode="both", output_format="both"
        )
        self.assertIn("| Config |", report)
        self.assertIn(r"\begin{tabular}", report)
        self.assertIn(r"cnf\_flatten", report)


if __name__ == "__main__":
    unittest.main()
