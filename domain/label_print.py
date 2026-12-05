"""Draft, print and retire per-cabinet vernacular labels for one exhibition hall."""
import json
from hashlib import sha256

from runtime.dispatch import canonical
from runtime.errors import BusinessError

from domain import cabinet_catalog as catalog, glossary, label_resolution, museum_types as types

ACTIVE = "state IN ('printed','pending_replace')"


def read_picks(conn, raw, hall_code):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 48:
        raise BusinessError("picks must list 1 through 48 cabinet choices", 422)
    picks = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise BusinessError("Each pick must be an object", 422)
        types.object_shape(item, {"cabinet", "accession", "region"})
        cabinet = types.identifier(item["cabinet"], "cabinet")
        accession = types.identifier(item["accession"], "accession")
        region = types.enum_value(item["region"], "region", types.ALLOWED_REGION)
        if cabinet in seen:
            raise BusinessError("A cabinet can appear only once in a hall plan", 422)
        seen.add(cabinet)
        location = catalog.require_cabinet(conn, cabinet)
        if location["hall"] != hall_code:
            raise BusinessError("A pick names a cabinet outside this hall", 422)
        picks.append({"cabinet": cabinet, "accession": accession, "region": region})
    return picks


def active_labels(conn, hall_code):
    return [
        dict(row) for row in conn.execute(
            f"SELECT * FROM cabinet_labels WHERE hall=? AND {ACTIVE} ORDER BY cabinet", (hall_code,),
        )
    ]


def latest_run(conn, hall_code):
    return conn.execute(
        "SELECT * FROM label_plan_runs WHERE hall=? ORDER BY plan_seq DESC LIMIT 1", (hall_code,),
    ).fetchone()


def run_entries(conn, hall_code, plan_seq):
    return [
        dict(row) for row in conn.execute(
            "SELECT * FROM label_plan_entries WHERE hall=? AND plan_seq=? ORDER BY cabinet",
            (hall_code, plan_seq),
        )
    ]


def specificity(claim, requested):
    return types.AliasScope(claim["region"], claim["hall_scope"]).specificity_for(requested)


def best_claims(accepted, mineral, requested):
    """Most specific accepted spelling per normalized word that covers the requested context."""
    best = {}
    for row in accepted:
        if row["mineral"] != mineral:
            continue
        scope = types.AliasScope(row["region"], row["hall_scope"])
        if not scope.covers(requested):
            continue
        current = best.get(row["alias_key"])
        if current is None or scope.specificity_for(requested) > specificity(current, requested):
            best[row["alias_key"]] = row
    return best


def shadowed(accepted, alias_key, mineral, requested):
    """A word is unsafe when the same spelling can point at another mineral in this context."""
    return any(
        row["alias_key"] == alias_key
        and row["mineral"] != mineral
        and types.AliasScope(row["region"], row["hall_scope"]).covers(requested)
        for row in accepted
    )


def compute_entries(conn, hall_code, picks, accepted, active, previous):
    by_cabinet = {row["cabinet"]: row for row in active}
    occupied = {row["alias_key"]: row["cabinet"] for row in active}
    settled = []
    pendings = []
    for pick in picks:
        specimen = catalog.current(conn, pick["accession"])
        base = {**pick, "mineral": specimen["mineral"]}
        if specimen["status"] != "display" or specimen["cabinet"] != pick["cabinet"]:
            settled.append({**base, "decision": "blank",
                            "reasons": {"reason": "specimen_not_on_display", "rejected": []}})
            continue
        mounted = by_cabinet.get(pick["cabinet"])
        if mounted is not None:
            fits = (mounted["state"] == "printed" and mounted["mineral"] == specimen["mineral"]
                    and mounted["region"] == pick["region"])
            if fits:
                settled.append({**base, "decision": "keep", "alias": mounted["alias"],
                                "alias_key": mounted["alias_key"],
                                "reasons": {"reason": "already_printed", "rejected": []}})
            else:
                settled.append({**base, "decision": "blank",
                                "reasons": {"reason": "label_pending_removal",
                                            "occupying": mounted["alias_key"], "rejected": []}})
            continue
        requested = types.AliasScope(pick["region"], hall_code)
        eligible = {}
        rejected = {}
        for key, row in best_claims(accepted, specimen["mineral"], requested).items():
            if key in occupied:
                rejected[key] = "occupied_in_hall"
            elif shadowed(accepted, key, specimen["mineral"], requested):
                rejected[key] = "ambiguous_in_context"
            else:
                eligible[key] = row
        pendings.append({**base, "requested": requested, "eligible": eligible, "rejected": rejected})
    taken = {}
    # A proofed draft word stays with its cabinet while it remains eligible.
    for pending in pendings:
        prior = previous.get(pending["cabinet"])
        if prior and prior["decision"] == "chosen" and prior["alias_key"] in pending["eligible"] \
                and prior["alias_key"] not in taken:
            pending["choice"] = prior["alias_key"]
            pending["how"] = "kept_previous_draft"
            taken[prior["alias_key"]] = pending["cabinet"]
    for pending in pendings:
        if "choice" in pending:
            continue
        free = [key for key in pending["eligible"] if key not in taken]
        if free:
            # Prefer the most local wording so more regions see their own names.
            choice = min(free, key=lambda key: (-specificity(pending["eligible"][key], pending["requested"]), key))
            pending["choice"] = choice
            pending["how"] = "selected"
            taken[choice] = pending["cabinet"]
    for pending in pendings:
        choice = pending.get("choice")
        rejected = dict(pending["rejected"])
        for key in pending["eligible"]:
            if key != choice:
                rejected[key] = "taken_in_plan" if key in taken else "not_preferred"
        listing = [{"alias_key": key, "reason": rejected[key]} for key in sorted(rejected)]
        base = {key: pending[key] for key in ("cabinet", "accession", "mineral", "region")}
        if choice is None:
            settled.append({**base, "decision": "blank",
                            "reasons": {"reason": "no_suitable_name", "rejected": listing}})
            continue
        claim = pending["eligible"][choice]
        settled.append({
            **base, "decision": "chosen", "alias": claim["alias"], "alias_key": choice,
            "claim_region": claim["region"], "claim_hall": claim["hall_scope"],
            "source_ref": claim["source_ref"], "reasons": {"reason": pending["how"], "rejected": listing},
        })
    return settled


def store_run(conn, hall_code, seq, release, picks, entries, role):
    conn.execute(
        "INSERT INTO label_plan_runs(hall,plan_seq,edition,picks,planned_by) VALUES (?,?,?,?,?)",
        (hall_code, seq, release["id"], canonical(picks), role),
    )
    for entry in entries:
        conn.execute(
            "INSERT INTO label_plan_entries(hall,plan_seq,cabinet,accession,mineral,region,decision,alias,alias_key,"
            "claim_region,claim_hall,source_ref,reasons) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (hall_code, seq, entry["cabinet"], entry["accession"], entry["mineral"], entry["region"],
             entry["decision"], entry.get("alias"), entry.get("alias_key"), entry.get("claim_region"),
             entry.get("claim_hall"), entry.get("source_ref"), canonical(entry["reasons"])),
        )


def entry_view(row):
    reasons = json.loads(row["reasons"])
    view = {
        "cabinet": row["cabinet"], "accession": row["accession"], "mineral": row["mineral"],
        "region": row["region"], "decision": row["decision"], "reason": reasons["reason"],
        "rejected": reasons.get("rejected", []),
    }
    if "occupying" in reasons:
        view["occupying"] = reasons["occupying"]
    if row["alias_key"] is not None:
        view["alias"] = row["alias"]
        view["alias_key"] = row["alias_key"]
        if row["claim_region"] is not None:
            view["claim"] = {
                "region": row["claim_region"], "hall": row["claim_hall"], "source_ref": row["source_ref"],
            }
    return view


def hall_view(conn, hall_code):
    release = glossary.edition(conn)
    run = latest_run(conn, hall_code)
    plan = None
    if run is not None:
        plan = {
            "plan_seq": run["plan_seq"], "edition": run["edition"], "planned_by": run["planned_by"],
            "planned_at": run["planned_at"], "stale": run["edition"] != release["id"],
            "entries": [entry_view(row) for row in run_entries(conn, hall_code, run["plan_seq"])],
        }
    return {
        "hall": hall_code,
        "current_edition": release["id"],
        "plan": plan,
        "active_labels": [
            {key: row[key] for key in
             ("cabinet", "accession", "mineral", "alias", "alias_key", "region", "state", "batch_ref", "edition")}
            for row in active_labels(conn, hall_code)
        ],
    }


def plan_hall(conn, body, role):
    types.object_shape(body, {"hall", "picks"})
    hall_code = types.identifier(body["hall"], "hall")
    if not conn.execute("SELECT 1 FROM gallery_halls WHERE code=?", (hall_code,)).fetchone():
        raise BusinessError("Hall not registered", 404)
    picks = read_picks(conn, body["picks"], hall_code)
    release = glossary.edition(conn)
    accepted = glossary.claims(conn, release["id"], accepted=True)
    run = latest_run(conn, hall_code)
    previous = {row["cabinet"]: row for row in run_entries(conn, hall_code, run["plan_seq"])} if run else {}
    seq = run["plan_seq"] + 1 if run else 1
    entries = compute_entries(conn, hall_code, picks, accepted, active_labels(conn, hall_code), previous)
    store_run(conn, hall_code, seq, release, picks, entries, role)
    return hall_view(conn, hall_code)


def read_plan(conn, body, _role):
    types.object_shape(body, {"hall"})
    hall_code = types.identifier(body["hall"], "hall")
    if not conn.execute("SELECT 1 FROM gallery_halls WHERE code=?", (hall_code,)).fetchone():
        raise BusinessError("Hall not registered", 404)
    return hall_view(conn, hall_code)


def print_hall(conn, body, role):
    types.object_shape(body, {"hall", "batch_ref"})
    hall_code = types.identifier(body["hall"], "hall")
    if not conn.execute("SELECT 1 FROM gallery_halls WHERE code=?", (hall_code,)).fetchone():
        raise BusinessError("Hall not registered", 404)
    batch = types.identifier(body["batch_ref"], "batch_ref")
    checksum = sha256(canonical(body).encode()).hexdigest()
    previous = conn.execute("SELECT * FROM print_batches WHERE batch_ref=?", (batch,)).fetchone()
    if previous is not None:
        if previous["fingerprint"] != checksum:
            raise BusinessError("Print batch number is attached to a different payload")
        return json.loads(previous["result"])
    run = latest_run(conn, hall_code)
    if run is None:
        raise BusinessError("Plan the hall labels before printing")
    release = glossary.edition(conn)
    if run["edition"] != release["id"]:
        raise BusinessError("The glossary changed after planning; draft a fresh hall plan", code="stale_edition")
    entries = run_entries(conn, hall_code, run["plan_seq"])
    chosen = [row for row in entries if row["decision"] == "chosen"]
    active = active_labels(conn, hall_code)
    by_word = {row["alias_key"]: row for row in active}
    by_cabinet = {row["cabinet"]: row for row in active}
    for row in chosen:
        specimen = catalog.current(conn, row["accession"])
        if specimen["status"] != "display" or specimen["cabinet"] != row["cabinet"]:
            raise BusinessError(
                f"Specimen {row['accession']} is no longer on display in {row['cabinet']}", code="stale_cabinet")
        if row["alias_key"] in by_word:
            raise BusinessError(
                f"An active label in this hall already carries '{row['alias_key']}'", code="word_occupied")
        if row["cabinet"] in by_cabinet:
            raise BusinessError(f"Cabinet {row['cabinet']} already carries an active label", code="cabinet_occupied")
    result = {
        "batch_ref": batch, "hall": hall_code, "edition": release["id"], "plan_seq": run["plan_seq"],
        "printed": [
            {"cabinet": row["cabinet"], "accession": row["accession"], "alias": row["alias"], "region": row["region"]}
            for row in chosen
        ],
        "kept": [
            {"cabinet": row["cabinet"], "alias": row["alias"]} for row in entries if row["decision"] == "keep"
        ],
        "blank": [
            {"cabinet": row["cabinet"], "reason": json.loads(row["reasons"])["reason"]}
            for row in entries if row["decision"] == "blank"
        ],
    }
    conn.execute(
        "INSERT INTO print_batches(batch_ref,hall,fingerprint,edition,plan_seq,printed_count,result,printed_by) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (batch, hall_code, checksum, release["id"], run["plan_seq"], len(chosen), canonical(result), role),
    )
    for row in chosen:
        conn.execute(
            "INSERT INTO cabinet_labels(batch_ref,hall,cabinet,accession,mineral,alias,alias_key,region,edition,state) "
            "VALUES (?,?,?,?,?,?,?,?,?,'printed')",
            (batch, hall_code, row["cabinet"], row["accession"], row["mineral"], row["alias"], row["alias_key"],
             row["region"], release["id"]),
        )
    return result


def remove_label(conn, body, role):
    types.object_shape(body, {"cabinet", "note"})
    code = types.identifier(body["cabinet"], "cabinet")
    catalog.require_cabinet(conn, code)
    types.name(body["note"], "note", lo=5)
    row = conn.execute(
        f"SELECT * FROM cabinet_labels WHERE cabinet=? AND {ACTIVE}", (code,),
    ).fetchone()
    if row is None:
        raise BusinessError("No active label is mounted on this cabinet", 404)
    conn.execute(
        "UPDATE cabinet_labels SET state='removed',removed_by=?,"
        "removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
        (role, row["id"]),
    )
    return {
        "cabinet": code, "alias": row["alias"], "alias_key": row["alias_key"],
        "previous_state": row["state"], "state": "removed",
    }


def recognized(conn, release, label):
    """The current dictionary must read the printed word back to the same mineral in this hall."""
    request = types.SearchInput(label["alias"], types.AliasScope(label["region"], label["hall"]), 1, None)
    outcome = label_resolution.rewrite(conn, release, request)
    return outcome["state"] == "resolved" and outcome["owners"] == [label["mineral"]]


def retire_unrecognized(conn, release):
    rows = conn.execute("SELECT * FROM cabinet_labels WHERE state='printed'").fetchall()
    stale = [row for row in rows if not recognized(conn, release, row)]
    for row in stale:
        conn.execute("UPDATE cabinet_labels SET state='pending_replace' WHERE id=?", (row["id"],))
    return len(stale)
