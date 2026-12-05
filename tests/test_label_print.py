"""Hall label planning, guarded printing, edition rollover and word occupancy."""
from tests import GalleryTest


class LabelPrintTests(GalleryTest):
    def pick(self, cabinet, accession, region="RIDGE"):
        return {"cabinet": cabinet, "accession": accession, "region": region}

    def plan(self, picks, hall="NORTH-HALL"):
        return self.command("plan-hall-labels", {"hall": hall, "picks": picks}, "operator")

    def entry(self, view, cabinet):
        return next(row for row in view["plan"]["entries"] if row["cabinet"] == cabinet)

    def display(self, accession, mineral, cabinet, condition="permanent"):
        self.command("register-specimen", {
            "accession": accession, "mineral": mineral, "source_label": "Ridge loan shelf",
            "loan_condition": condition, "acquisition_year": 2001,
        }, "operator")
        move = {"move": f"MOVE-{accession}", "accession": accession, "from_cabinet": None,
                "to_cabinet": cabinet, "receipt": f"TAG-{accession}"}
        self.command("start-move", move, "operator")
        self.command("check-move", {
            "move": move["move"], "receipt": move["receipt"], "decision": "place",
            "note": "Foil tag checked at the cabinet",
        })

    def test_plan_prefers_local_wording_and_explains_rejects(self):
        view = self.plan([self.pick("CAB-A12", "JG-F01")])
        chosen = self.entry(view, "CAB-A12")
        self.assertEqual(chosen["decision"], "chosen")
        self.assertEqual(chosen["alias"], "glow spar")
        self.assertEqual(chosen["reason"], "selected")
        self.assertEqual(chosen["claim"], {"region": "RIDGE", "hall": "NORTH-HALL", "source_ref": "FOLIO-Y11"})
        self.assertEqual(chosen["rejected"], [{"alias_key": "lamp crystal", "reason": "not_preferred"}])
        again = self.command("read-hall-plan", {"hall": "NORTH-HALL"}, "operator")
        self.assertEqual(again["plan"]["entries"], view["plan"]["entries"])
        self.assertEqual(again["active_labels"], [])

    def test_same_hall_never_prints_a_word_twice(self):
        self.display("JG-F02", "MIN-FLUORITE", "CAB-A20")
        view = self.plan([self.pick("CAB-A12", "JG-F01"), self.pick("CAB-A20", "JG-F02")])
        self.assertEqual(self.entry(view, "CAB-A12")["alias"], "glow spar")
        self.assertEqual(self.entry(view, "CAB-A20")["alias"], "lamp crystal")
        printout = self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N1"}, "operator")
        self.assertEqual([row["alias"] for row in printout["printed"]], ["glow spar", "lamp crystal"])
        labels = self.command("read-hall-plan", {"hall": "NORTH-HALL"})["active_labels"]
        self.assertEqual({row["cabinet"]: row["state"] for row in labels}, {"CAB-A12": "printed", "CAB-A20": "printed"})

    def test_blank_when_no_claim_covers_the_marked_origin(self):
        self.command("register-cabinet", {"code": "CAB-E09", "hall": "EAST-HALL", "caption": "Loan shelf", "slots": 2})
        self.display("JG-C09", "MIN-CALCITE", "CAB-E09")
        view = self.plan([self.pick("CAB-E09", "JG-C09", "GLOBAL"),
                          self.pick("CAB-E02", "JG-Q17", "GLOBAL")], hall="EAST-HALL")
        blank = self.entry(view, "CAB-E09")
        self.assertEqual((blank["decision"], blank["reason"]), ("blank", "no_suitable_name"))
        self.assertEqual(blank["rejected"], [])
        self.assertEqual(self.entry(view, "CAB-E02")["alias"], "glow spar")

    def test_replan_keeps_proofed_drafts_stable(self):
        self.display("JG-F02", "MIN-FLUORITE", "CAB-A20")
        picks = [self.pick("CAB-A12", "JG-F01"), self.pick("CAB-A20", "JG-F02")]
        first = self.plan(picks)
        second = self.plan(picks)
        self.assertEqual(self.entry(second, "CAB-A12")["reason"], "kept_previous_draft")
        self.assertEqual(self.entry(second, "CAB-A12")["alias"], self.entry(first, "CAB-A12")["alias"])
        self.draft()
        self.review({"edition": "GLOSS-D2", "alias": "glow spar", "mineral": "MIN-FLUORITE",
                     "region": "RIDGE", "hall": "NORTH-HALL"}, "removed")
        self.sign()
        third = self.plan(picks)
        self.assertEqual(self.entry(third, "CAB-A20")["reason"], "kept_previous_draft")
        blank = self.entry(third, "CAB-A12")
        self.assertEqual((blank["decision"], blank["reason"]), ("blank", "no_suitable_name"))
        self.assertEqual(blank["rejected"], [{"alias_key": "lamp crystal", "reason": "taken_in_plan"}])

    def test_print_rechecks_specimen_and_current_edition(self):
        self.plan([self.pick("CAB-A12", "JG-F01")])
        move = self.move()
        self.rejected("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N2"},
                      role="operator", code="stale_cabinet")
        self.place(move, action="return")
        printed = self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N2"}, "operator")
        self.assertEqual([row["alias"] for row in printed["printed"]], ["glow spar"])
        self.plan([self.pick("CAB-A20", "JG-F01", "GLOBAL")])
        self.draft()
        self.sign()
        self.rejected("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N3"},
                      role="operator", code="stale_edition")

    def test_print_retry_replays_without_double_occupancy(self):
        self.plan([self.pick("CAB-A12", "JG-F01")])
        body = {"hall": "NORTH-HALL", "batch_ref": "BATCH-N4"}
        first = self.command("print-hall-labels", body, "operator")
        self.assertEqual(self.command("print-hall-labels", body, "operator"), first)
        self.assertEqual(self.count("print_batches"), 1)
        self.assertEqual(self.count("cabinet_labels"), 1)
        self.rejected("print-hall-labels", {"hall": "EAST-HALL", "batch_ref": "BATCH-N4"}, role="operator")
        self.assertEqual(self.count("cabinet_labels"), 1)

    def test_second_shift_cannot_take_an_occupied_word(self):
        self.display("JG-F02", "MIN-FLUORITE", "CAB-A20")
        self.plan([self.pick("CAB-A12", "JG-F01"), self.pick("CAB-A20", "JG-F02")])
        self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N5"}, "operator")
        self.rejected("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N6"},
                      role="operator", code="word_occupied")
        self.assertEqual(self.count("cabinet_labels"), 2)

    def test_rollover_marks_unrecognized_and_word_stays_occupied_until_removed(self):
        self.display("JG-F02", "MIN-FLUORITE", "CAB-A20")
        self.plan([self.pick("CAB-A12", "JG-F01")])
        self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N7"}, "operator")
        self.draft()
        self.review({"edition": "GLOSS-D2", "alias": "glow spar", "mineral": "MIN-FLUORITE",
                     "region": "RIDGE", "hall": "NORTH-HALL"}, "removed")
        self.review(self.alias("glow spar", "MIN-FLUORITE", region="COAST", hall="NORTH-HALL"))
        signed = self.sign()
        self.assertEqual(signed["labels_pending_replacement"], 1)
        labels = self.command("read-hall-plan", {"hall": "NORTH-HALL"})["active_labels"]
        self.assertEqual(labels[0]["state"], "pending_replace")
        view = self.plan([self.pick("CAB-A12", "JG-F01"), self.pick("CAB-A20", "JG-F02", "COAST")])
        stuck = self.entry(view, "CAB-A12")
        self.assertEqual((stuck["decision"], stuck["reason"]), ("blank", "label_pending_removal"))
        self.assertEqual(stuck["occupying"], "glow spar")
        waiting = self.entry(view, "CAB-A20")
        self.assertEqual(waiting["alias"], "lamp crystal")
        self.assertIn({"alias_key": "glow spar", "reason": "occupied_in_hall"}, waiting["rejected"])
        freed = self.command("remove-label", {"cabinet": "CAB-A12", "note": "Worn tag taken down"}, "operator")
        self.assertEqual(freed["previous_state"], "pending_replace")
        steady = self.plan([self.pick("CAB-A20", "JG-F02", "COAST")])
        self.assertEqual(self.entry(steady, "CAB-A20")["reason"], "kept_previous_draft")
        replanned = self.plan([self.pick("CAB-A12", "JG-F01", "COAST")])
        self.assertEqual(self.entry(replanned, "CAB-A12")["alias"], "glow spar")
        final = self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N8"}, "operator")
        self.assertEqual([row["alias"] for row in final["printed"]], ["glow spar"])

    def test_replan_keeps_a_still_valid_printed_label(self):
        self.plan([self.pick("CAB-A12", "JG-F01")])
        self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N9"}, "operator")
        view = self.plan([self.pick("CAB-A12", "JG-F01")])
        kept = self.entry(view, "CAB-A12")
        self.assertEqual((kept["decision"], kept["reason"]), ("keep", "already_printed"))
        rerun = self.command("print-hall-labels", {"hall": "NORTH-HALL", "batch_ref": "BATCH-N10"}, "operator")
        self.assertEqual(rerun["printed"], [])
        self.assertEqual(rerun["kept"], [{"alias": "glow spar", "cabinet": "CAB-A12"}])
        self.assertEqual(self.count("cabinet_labels"), 1)

    def test_ambiguous_word_is_never_offered_for_a_cabinet(self):
        self.draft()
        self.review(self.alias("glow spar", "MIN-QUARTZ"))
        self.sign()
        view = self.plan([self.pick("CAB-A12", "JG-F01", "GLOBAL")])
        chosen = self.entry(view, "CAB-A12")
        self.assertEqual(chosen["alias"], "lamp crystal")
        self.assertIn({"alias_key": "glow spar", "reason": "ambiguous_in_context"}, chosen["rejected"])

    def test_pick_and_role_validation(self):
        self.rejected("plan-hall-labels", {"hall": "NORTH-HALL", "picks": [self.pick("CAB-E02", "JG-Q17")]},
                      role="operator", status=422)
        self.rejected("plan-hall-labels", {"hall": "NORTH-HALL", "picks": [self.pick("CAB-A12", "JG-F01")] * 2},
                      role="operator", status=422)
        self.rejected("plan-hall-labels", {"hall": "NORTH-HALL", "picks": [self.pick("CAB-A12", "JG-Z99")]},
                      role="operator", status=404)
        self.rejected("plan-hall-labels", {"hall": "NORTH-HALL", "picks": [self.pick("CAB-A12", "JG-F01")]},
                      role="viewer", status=403)
        self.rejected("read-hall-plan", {"hall": "NORTH-HALL"}, role="viewer", status=403)
        self.rejected("remove-label", {"cabinet": "CAB-A12", "note": "Viewer attempt"}, role="viewer", status=403)
        self.rejected("remove-label", {"cabinet": "CAB-A12", "note": "Nothing mounted"}, status=404)
        view = self.plan([self.pick("CAB-A20", "JG-F01")])
        self.assertEqual(self.entry(view, "CAB-A20")["reason"], "specimen_not_on_display")
