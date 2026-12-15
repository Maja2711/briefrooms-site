import json
import tempfile
import unittest
from pathlib import Path

from scripts.hypothesis_shadow_engine_v2 import (
    FSE_PHASE_CONTRACT_PATH,
    REGISTRY_FILE,
    SOURCE_PATHS,
    ZERO_AUTHORITY,
    run_cycle,
    supersede_fse_routing_duplicates,
    verify,
)


def write(root: Path, rel: str, value):
    p=root/rel
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value),encoding="utf-8")


class HSE2Tests(unittest.TestCase):
    def populate_sources(self, root: Path):
        write(root,"data/investments/eurusd_x_public_pl.json",{
            "generated_at":"2026-09-28T10:00:00Z","champion_setup_id":"X-BASE","active_challenger_id":"X-TREND","resolved_4h":5,
            "setups":[
                {"setup_id":"X-BASE","n":5,"mean_signed_return_bps":1.0},
                {"setup_id":"X-TREND","n":5,"mean_signed_return_bps":1.5},
            ],"calibration_policy":{"primary_horizon_hours":4}
        })
        write(root,"data/investments/daily_stock_challenger_intents.json",{
            "generated_at":"2026-09-28T10:00:00Z",
            "hypothesis_only":[{
                "hypothesis_id":"stock-h1","market":"gpw","gate":"shortlist_rank",
                "evidence":{"observations":70,"mean_candidate_minus_selected_percent":0.4,"pattern_id":"p1"}
            }]
        })
        write(root,"data/public/brace_spx_platform_public.json",{
            "generated_at":"2026-09-28T10:00:00Z",
            "frozen_track":{"generation_id":"G6"},
            "adaptive_research":{"challengers":[
                {"candidate_id":"G6-R-C01","status":"ACTIVE_RESEARCH","prospective_n":10,"cumulative_return":0.02,"rule":"r1","origin":"test"}
            ]}
        })
        write(root,"data/investments/wes_incremental_alpha_report.json",{
            "historical_backfill_allowed":False,
            "overall":{"resolved_pairs":5,"mean_incremental_alpha_percent":0.10}
        })
        write(root,"data/gse/gse_v2_learning_review_status.json",{
            "published_at":"2026-09-28T10:00:00Z","status":"shadow_learning",
            "prospective":{"paired_n":100,"delta_brier_v2_minus_v1":-0.01,"methodology_version":"GSE-V2-PROSPECTIVE-FREEZE-2"}
        })
        write(root,"data/investments/research_lab_report.json",{
            "generated_at":"2026-09-28T10:00:00Z",
            "top_candidates":[{
                "candidate_id":"strat-1","status":"prospective_shadow",
                "shadow_metrics":{"count":4,"mean_net_percent":0.1},
                "spec":{"instrument_id":"eurusd","side":"long","timeframe":"H4","rule":"full_stack"}
            }]
        })
        write(root,"data/investments/fse_public.json",{
            "generated_at":"2026-09-28T10:00:00Z","module_id":"IN-09","mode":"SHADOW_ONLY","production_impact":False,
            "hse_measurements":[
                {"proposal_key":"fse-fractal-memory-eurusd-4h-brier","claim":"FSE Fractal Memory improves Brier.",
                 "champion":"50/50 directional baseline","challenger":"FSE Fractal Memory",
                 "metric_name":"brier_improvement_vs_0_5","target_n":40,
                 "success_mean_edge":0.0025,"reject_mean_edge":-0.0025,"counter":0,"total":0.0,
                 "details":{"instrument":"EURUSD","kind":"directional_memory"}},
                {"proposal_key":"fse-structural-risk-eurusd-4h-brier","claim":"FSE structural risk improves Brier.",
                 "champion":"50/50 large-move baseline","challenger":"FSE Structural Risk",
                 "metric_name":"risk_brier_improvement_vs_0_5","target_n":40,
                 "success_mean_edge":0.0025,"reject_mean_edge":-0.0025,"counter":0,"total":0.0,
                 "details":{"instrument":"EURUSD","kind":"risk_calibration"}}
            ]
        })
        write(root,"data/investments/fse_v2_public.json",{
            "generated_at":"2026-10-06T05:00:00Z","module_id":"IN-09","component_id":"FSE-PHASE",
            "mode":"SHADOW_ONLY","production_impact":False,
            "hse_measurements":[
                {"proposal_key":"fse-phase-memory-eurusd-4h-brier","claim":"FSE Phase Fractal Memory improves Brier.",
                 "champion":"50/50 directional baseline","challenger":"FSE Phase Fractal Memory",
                 "metric_name":"phase_brier_improvement_vs_0_5","target_n":40,
                 "success_mean_edge":0.0025,"reject_mean_edge":-0.0025,"counter":0,"total":0.0,
                 "details":{"instrument":"EURUSD","kind":"phase_memory","methodology_version":"FSE-PHASE-1.0"}},
                {"proposal_key":"fse-regime-phase-calibration-eurusd-4h-brier","claim":"FSE Regime-Phase calibration improves Brier.",
                 "champion":"FSE v2 Deep Fractal Memory P","challenger":"FSE Regime-Phase P Calibration Challenger",
                 "metric_name":"calibration_brier_improvement_vs_fse_v2_base","target_n":40,
                 "success_mean_edge":0.0025,"reject_mean_edge":-0.0025,"counter":0,"total":0.0,
                 "details":{"instrument":"EURUSD","kind":"p_calibration_regime_phase","methodology_version":"FSE-PHASE-1.0"}}
            ]
        })

    def test_gse_old_cohort_does_not_create_new_discovery(self):
        from scripts.hypothesis_shadow_engine_v2 import proposals_gse
        old={"prospective":{"paired_n":4381,"delta_brier_v2_minus_v1":-0.008965}}
        self.assertEqual(proposals_gse(old,"gse.json","sha"),[])
        old["prospective"]["methodology_version"]="GSE-V2-PROSPECTIVE-FREEZE-2"
        rows=proposals_gse(old,"gse.json","sha")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["methodology_version"],"GSE-V2-PROSPECTIVE-FREEZE-2")
        self.assertNotEqual(rows[0]["proposal_key"],"gse-v2-regime-vs-v1-brier")

    def test_all_seven_sources_register_without_backfill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            self.populate_sources(root)
            out=run_cycle(root,state,public,"2026-09-28T10:10:00Z")
            self.assertEqual(out["summary"]["sources_available"],7)
            self.assertGreaterEqual(out["summary"]["experiments_total"],10)
            self.assertEqual(out["sources"]["FSE"]["proposal_count"],4)
            self.assertEqual(out["sources"]["FSE"]["supplemental_path"],"data/investments/fse_v2_public.json")
            self.assertEqual(out["summary"]["prospective_evidence_n"],0)
            self.assertEqual(out["authority"],ZERO_AUTHORITY)
            self.assertTrue(verify(state)["zero_authority"])

    def test_wes_fixed_n_uses_only_post_freeze_evidence_and_creates_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            self.populate_sources(root)
            first=run_cycle(root,state,public,"2026-09-28T10:10:00Z")
            wes=[x for x in first["experiments"] if x["source_engine"]=="WES"][0]
            self.assertEqual(wes["prospective_n"],0)

            write(root,"data/investments/wes_incremental_alpha_report.json",{
                "historical_backfill_allowed":False,
                "overall":{"resolved_pairs":17,"mean_incremental_alpha_percent":0.20}
            })
            second=run_cycle(root,state,public,"2026-10-05T10:10:00Z")
            wes=[x for x in second["experiments"] if x["source_engine"]=="WES"][0]
            self.assertEqual(wes["status"],"SUPPORTED")
            self.assertEqual(wes["prospective_n"],12)
            self.assertEqual(second["summary"]["lessons_total"],1)
            results=second["recent_results"]
            result=next(x for x in results if x["experiment_id"]==wes["experiment_id"])
            self.assertEqual(result["formal_evaluation_number"],1)
            self.assertEqual(result["sample_n"],12)
            self.assertFalse(result["authority"]["automatic_promotion"])
            self.assertIn(result, second["current_supported_results"])

            write(root,"data/investments/wes_incremental_alpha_report.json",{
                "historical_backfill_allowed":False,
                "overall":{"resolved_pairs":29,"mean_incremental_alpha_percent":-1.0}
            })
            third=run_cycle(root,state,public,"2026-10-12T10:10:00Z")
            wes3=[x for x in third["experiments"] if x["source_engine"]=="WES"][0]
            self.assertEqual(wes3["status"],"SUPPORTED")
            self.assertEqual(len([x for x in third["recent_results"] if x["experiment_id"]==wes["experiment_id"]]),1)


    def test_fse_core_contract_path_stays_stable_and_phase_uses_frozen_phase_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            self.populate_sources(root)
            run_cycle(root,state,public,"2026-10-06T05:10:00Z")
            registry=json.loads((state/REGISTRY_FILE).read_text())
            fse=[x for x in registry["experiments"] if x["source_engine"]=="FSE"]
            core=[x for x in fse if x["proposal_key"].startswith(("fse-fractal-memory-","fse-structural-risk-"))]
            phase=[x for x in fse if x["proposal_key"].startswith(("fse-phase-memory-","fse-regime-phase-calibration-"))]
            self.assertTrue(core)
            self.assertTrue(phase)
            self.assertTrue(all(x["source_path"]==SOURCE_PATHS["FSE"] for x in core))
            self.assertTrue(all(x["source_path"]==FSE_PHASE_CONTRACT_PATH for x in phase))

    def test_administrative_duplicate_is_superseded_but_not_deleted(self):
        registry={"experiments":[
            {"experiment_id":"canonical","source_engine":"FSE","proposal_key":"fse-fractal-memory-eurusd-4h-brier",
             "source_path":SOURCE_PATHS["FSE"],"source_active":True},
            {"experiment_id":"duplicate","source_engine":"FSE","proposal_key":"fse-fractal-memory-eurusd-4h-brier",
             "source_path":FSE_PHASE_CONTRACT_PATH,"source_active":True,"prospective_n":1},
            {"experiment_id":"phase","source_engine":"FSE","proposal_key":"fse-phase-memory-eurusd-4h-brier",
             "source_path":FSE_PHASE_CONTRACT_PATH,"source_active":True},
        ]}
        changed=supersede_fse_routing_duplicates(registry)
        self.assertEqual(changed,1)
        dup=registry["experiments"][1]
        self.assertTrue(dup["administrative_superseded"])
        self.assertFalse(dup["source_active"])
        self.assertEqual(dup["superseded_by_experiment_id"],"canonical")
        self.assertEqual(registry["experiments"][2]["source_active"],True)

    def test_fse_phase_evidence_is_only_counted_after_hse_freeze(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            self.populate_sources(root)
            first=run_cycle(root,state,public,"2026-10-06T05:10:00Z")
            phase=next(x for x in first["experiments"] if x["metric_name"]=="phase_brier_improvement_vs_0_5")
            self.assertEqual(phase["prospective_n"],0)

            data=json.loads((root/"data/investments/fse_v2_public.json").read_text())
            for row in data["hse_measurements"]:
                row["counter"]=3
                row["total"]=0.03
            data["generated_at"]="2026-10-06T09:00:00Z"
            write(root,"data/investments/fse_v2_public.json",data)
            second=run_cycle(root,state,public,"2026-10-06T09:05:00Z")
            phase2=next(x for x in second["experiments"] if x["metric_name"]=="phase_brier_improvement_vs_0_5")
            calibration=next(x for x in second["experiments"] if x["metric_name"]=="calibration_brier_improvement_vs_fse_v2_base")
            self.assertEqual(phase2["prospective_n"],3)
            self.assertEqual(calibration["prospective_n"],3)
            self.assertEqual(phase2["status"],"RUNNING_SHADOW")

    def test_methodology_version_change_creates_fresh_experiment_without_inheriting_n(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            self.populate_sources(root)
            first=run_cycle(root,state,public,"2026-10-06T05:10:00Z")
            phase1=next(x for x in first["experiments"] if x["metric_name"]=="phase_brier_improvement_vs_0_5")
            first_id=phase1["experiment_id"]

            data=json.loads((root/"data/investments/fse_v2_public.json").read_text())
            for row in data["hse_measurements"]:
                row["details"]["methodology_version"]="FSE-PHASE-1.1"
                row["counter"]=5
                row["total"]=0.05
            data["methodology_version"]="FSE-PHASE-1.1"
            data["generated_at"]="2026-10-06T10:00:00Z"
            write(root,"data/investments/fse_v2_public.json",data)

            second=run_cycle(root,state,public,"2026-10-06T10:05:00Z")
            phase_rows=[
                x for x in second["experiments"]
                if x["metric_name"]=="phase_brier_improvement_vs_0_5"
            ]
            self.assertEqual(len(phase_rows),2)
            active=next(x for x in phase_rows if x["source_active"])
            inactive=next(x for x in phase_rows if not x["source_active"])
            self.assertNotEqual(active["experiment_id"],first_id)
            self.assertEqual(inactive["experiment_id"],first_id)
            self.assertEqual(active["prospective_n"],0)
            self.assertEqual(inactive["prospective_n"],0)
            self.assertEqual(active["frozen_at"],"2026-10-06T10:05:00Z")

            registry=json.loads((state/REGISTRY_FILE).read_text())
            active_reg=next(x for x in registry["experiments"] if x["experiment_id"]==active["experiment_id"])
            old_reg=next(x for x in registry["experiments"] if x["experiment_id"]==first_id)
            self.assertEqual(active_reg["methodology_version"],"FSE-PHASE-1.1")
            self.assertEqual(old_reg["methodology_version"],"FSE-PHASE-1.0")

            for row in data["hse_measurements"]:
                row["counter"]=6
                row["total"]=0.06
            data["generated_at"]="2026-10-06T11:00:00Z"
            write(root,"data/investments/fse_v2_public.json",data)
            third=run_cycle(root,state,public,"2026-10-06T11:05:00Z")
            active3=next(
                x for x in third["experiments"]
                if x["experiment_id"]==active["experiment_id"]
            )
            self.assertEqual(active3["prospective_n"],1)

    def test_fse_v1_restore_is_fail_closed_when_public_state_exists(self):
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/fse-fractal-structure-engine.yml").read_text(encoding="utf-8")
        self.assertIn('/actions/artifacts?name=$STATE_ARTIFACT&per_page=100', workflow)
        self.assertIn('select(.expired == false)', workflow)
        self.assertIn('if [[ -s "$PUBLIC_PATH" ]]', workflow)
        self.assertIn("FSE_STATE_RESTORE_FAIL", workflow)
        self.assertIn("FSE_STATE_RESTORE_PASS", workflow)
        self.assertNotIn(
            'gh run list --workflow fse-fractal-structure-engine.yml --branch main --status success --limit 1',
            workflow,
        )

    def test_hse2_restore_is_fail_closed_when_public_state_exists(self):
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/hypothesis-shadow-engine-v2.yml").read_text(encoding="utf-8")
        self.assertIn('/actions/artifacts?name=$STATE_ARTIFACT&per_page=100', workflow)
        self.assertIn('select(.expired == false)', workflow)
        self.assertIn('if [[ -s "$PUBLIC_PATH" ]]', workflow)
        self.assertIn("HSE2_STATE_RESTORE_FAIL", workflow)
        self.assertIn("HSE2_STATE_RESTORE_PASS", workflow)
        self.assertNotIn(
            'gh run list --workflow hypothesis-shadow-engine-v2.yml --branch main --status success --limit 1',
            workflow,
        )

    def test_missing_source_does_not_create_fake_hypothesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"state"; public=root/"public.json"
            write(root,"data/investments/wes_incremental_alpha_report.json",{
                "historical_backfill_allowed":False,
                "overall":{"resolved_pairs":0,"mean_incremental_alpha_percent":None}
            })
            out=run_cycle(root,state,public,"2026-09-28T10:10:00Z")
            self.assertEqual(out["summary"]["sources_available"],1)
            self.assertEqual(out["summary"]["experiments_total"],1)
            self.assertEqual(out["summary"]["prospective_evidence_n"],0)


class FSERepairCohortTests(unittest.TestCase):
    def test_all_five_phase_metrics_per_instrument_survive_adapter_and_keep_prior_ids(self):
        from scripts import fractal_structure_engine as core
        from scripts import fractal_structure_engine_v2 as phase
        instruments=("EURUSD","BTCUSD","SPX")
        core_rows=[row for instrument in instruments for row in core.measurements([],instrument)]
        phase_rows=[row for instrument in instruments for row in phase.hse_measurements([],instrument)]
        self.assertEqual(len(core_rows),6)
        self.assertEqual(len(phase_rows),15)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/"state";public=root/"public.json"
            def sources(rows,at):
                write(root,SOURCE_PATHS["FSE"],{"generated_at":at,"methodology_version":core.METHODOLOGY_VERSION,"hse_measurements":core_rows})
                write(root,"data/investments/fse_v2_public.json",{"generated_at":at,"methodology_version":phase.METHODOLOGY_VERSION,"hse_measurements":rows})
                return run_cycle(root,state,public,at)
            initial=sources(phase_rows[:12],"2026-10-21T20:00:00Z")
            frozen={row["experiment_id"]:row["frozen_at"] for row in initial["experiments"]}
            self.assertEqual(len(frozen),18)
            expanded=sources(phase_rows,"2026-10-21T20:05:00Z")
            current={row["experiment_id"]:row for row in expanded["experiments"]}
            self.assertEqual(len(current),21)
            for eid,at in frozen.items():
                self.assertEqual(current[eid]["frozen_at"],at)
                self.assertEqual(current[eid]["prospective_n"],0)
            for instrument in instruments:
                self.assertEqual(sum(row["instrument"]==instrument for row in current.values()),7)
            for row in phase_rows:row.update(counter=1,total=.01)
            advanced=sources(phase_rows,"2026-10-21T20:10:00Z")
            phase_current=[row for row in advanced["experiments"] if row["methodology_version"]!=core.METHODOLOGY_VERSION]
            self.assertEqual(len(phase_current),15)
            self.assertTrue(all(row["prospective_n"]==1 for row in phase_current))
            self.assertEqual(advanced["historical_fse_experiments"],[])
            self.assertTrue(verify(state)["ok"])

    def test_stale_publication_cannot_quarantine_new_methodology_or_resume_old_evidence(self):
        cases=(("FSE-CORE", "data/investments/fse_public.json", "fse-fractal-memory-eurusd-4h-brier"),
               ("FSE-PHASE", "data/investments/fse_v2_public.json", "fse-phase-memory-eurusd-4h-brier"),
               ("FSE-ADAPTIVE", "data/investments/fse_v2_public.json", "fse-adaptive-ensemble-eurusd-4h-brier-v1"))
        for prefix,path,key in cases:
            with self.subTest(prefix=prefix),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);state=root/"state";public=root/"public.json"
                def publish(version,counter,total,at):
                    write(root,path,{"generated_at":at,"methodology_version":version,"hse_measurements":[{
                        "proposal_key":key,"metric_name":"paired_brier","target_n":40,"counter":counter,"total":total,
                        "details":{"methodology_version":version}}]})
                    return run_cycle(root,state,public,at)
                first=publish(prefix+"-3.0",0,0,"2026-10-21T10:00:00Z")
                eid=first["experiments"][0]["experiment_id"]
                stale=publish(prefix+"-2.0",80,8,"2026-10-21T10:05:00Z")
                self.assertEqual(len(stale["experiments"]),1)
                self.assertEqual(stale["experiments"][0]["experiment_id"],eid)
                self.assertEqual(stale["experiments"][0]["prospective_n"],0)
                restored=publish(prefix+"-3.0",1,.02,"2026-10-21T10:10:00Z")
                self.assertEqual(restored["experiments"][0]["experiment_id"],eid)
                self.assertEqual(restored["experiments"][0]["prospective_n"],1)
                self.assertEqual(restored["historical_fse_experiments"],[])
                self.assertTrue(verify(state)["ok"])

    def test_corrected_cohorts_archive_prior_verdicts_without_rewriting_evidence(self):
        cases = (
            ("briefrooms-fse-public-v1", "FSE-CORE-2.0", "data/investments/fse_public.json", "fse-fractal-memory-eurusd-4h-brier"),
            ("FSE-PHASE-1.0", "FSE-PHASE-2.0", "data/investments/fse_v2_public.json", "fse-phase-memory-eurusd-4h-brier"),
            ("FSE-ADAPTIVE-1.0", "FSE-ADAPTIVE-2.0", "data/investments/fse_v2_public.json", "fse-adaptive-ensemble-eurusd-4h-brier-v1"),
            ("FSE-CORE-2.0", "FSE-CORE-3.0", "data/investments/fse_public.json", "fse-fractal-memory-eurusd-4h-brier"),
            ("FSE-PHASE-2.0", "FSE-PHASE-3.0", "data/investments/fse_v2_public.json", "fse-phase-memory-eurusd-4h-brier"),
            ("FSE-ADAPTIVE-2.0", "FSE-ADAPTIVE-3.0", "data/investments/fse_v2_public.json", "fse-adaptive-ensemble-eurusd-4h-brier-v1"),
        )
        for old_version, new_version, path, key in cases:
            with self.subTest(methodology=new_version), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); state=root/"state"; public=root/"public.json"
                data={"generated_at":"2026-10-21T10:00:00Z", "module_id":"IN-09", "mode":"SHADOW_ONLY",
                      "production_impact":False, "methodology_version":old_version,
                      "hse_measurements":[{"proposal_key":key, "metric_name":"paired_brier",
                          "target_n":2, "counter":0, "total":0.0,
                          "details":{"methodology_version":old_version}}]}
                write(root,path,data)
                initial=run_cycle(root,state,public,"2026-10-21T10:01:00Z")
                old_id=initial["experiments"][0]["experiment_id"]
                data["hse_measurements"][0].update(counter=2,total=0.1)
                write(root,path,data)
                old=run_cycle(root,state,public,"2026-10-21T11:01:00Z")
                self.assertEqual(old["experiments"][0]["status"],"SUPPORTED")
                ledgers={p.name:p.read_bytes() for p in state.glob("*.jsonl")}
                data["methodology_version"]=new_version
                data["hse_measurements"][0]["details"]["methodology_version"]=new_version
                data["hse_measurements"][0].update(counter=0,total=0.0)
                write(root,path,data)
                repaired=run_cycle(root,state,public,"2026-10-21T12:01:00Z")
                current=repaired["experiments"][0]
                self.assertNotEqual(current["experiment_id"],old_id)
                self.assertEqual(current["methodology_version"],new_version)
                self.assertEqual(current["prospective_n"],0)
                self.assertEqual(current["status"],"RUNNING_SHADOW")
                self.assertEqual(repaired["summary"]["supported"],0)
                archive=repaired["historical_fse_experiments"]
                self.assertEqual(len(archive),1)
                self.assertEqual(archive[0]["experiment_id"],old_id)
                self.assertEqual(archive[0]["status"],"SUPPORTED")
                self.assertEqual(archive[0]["prospective_n"],2)
                self.assertEqual(len(repaired["historical_fse_results"]),1)
                self.assertEqual(repaired["recent_results"],[])
                for name, frozen in ledgers.items():
                    after=(state/name).read_bytes()
                    if name=="hse2_validation_epochs.jsonl":
                        self.assertTrue(after.startswith(frozen))
                    else:
                        self.assertEqual(after,frozen)
                data["hse_measurements"][0].update(counter=1,total=0.02)
                write(root,path,data)
                next_cycle=run_cycle(root,state,public,"2026-10-21T13:01:00Z")
                self.assertEqual(next_cycle["experiments"][0]["prospective_n"],1)
                self.assertEqual(next_cycle["historical_fse_experiments"][0]["prospective_n"],2)
                self.assertTrue(verify(state)["ok"])


if __name__=="__main__":
    unittest.main()
