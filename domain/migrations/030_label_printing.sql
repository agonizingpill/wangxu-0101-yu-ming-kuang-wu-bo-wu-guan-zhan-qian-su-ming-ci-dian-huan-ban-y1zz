CREATE TABLE label_plan_runs (
    hall TEXT NOT NULL REFERENCES gallery_halls(code),
    plan_seq INTEGER NOT NULL CHECK (plan_seq>=1),
    edition TEXT NOT NULL REFERENCES glossary_editions(id),
    picks TEXT NOT NULL,
    planned_by TEXT NOT NULL,
    planned_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (hall,plan_seq)
);

CREATE TABLE label_plan_entries (
    hall TEXT NOT NULL,
    plan_seq INTEGER NOT NULL,
    cabinet TEXT NOT NULL REFERENCES display_cabinets(code),
    accession TEXT NOT NULL REFERENCES specimen_cards(accession),
    mineral TEXT NOT NULL REFERENCES mineral_species(code),
    region TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('chosen','blank','keep')),
    alias TEXT,
    alias_key TEXT,
    claim_region TEXT,
    claim_hall TEXT,
    source_ref TEXT,
    reasons TEXT NOT NULL,
    PRIMARY KEY (hall,plan_seq,cabinet),
    FOREIGN KEY (hall,plan_seq) REFERENCES label_plan_runs(hall,plan_seq),
    CHECK (decision='blank' OR alias_key IS NOT NULL)
);

CREATE TABLE print_batches (
    batch_ref TEXT PRIMARY KEY,
    hall TEXT NOT NULL REFERENCES gallery_halls(code),
    fingerprint TEXT NOT NULL CHECK (length(fingerprint)=64),
    edition TEXT NOT NULL REFERENCES glossary_editions(id),
    plan_seq INTEGER NOT NULL,
    printed_count INTEGER NOT NULL CHECK (printed_count>=0),
    result TEXT NOT NULL,
    printed_by TEXT NOT NULL,
    printed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE cabinet_labels (
    id INTEGER PRIMARY KEY,
    batch_ref TEXT NOT NULL REFERENCES print_batches(batch_ref),
    hall TEXT NOT NULL REFERENCES gallery_halls(code),
    cabinet TEXT NOT NULL REFERENCES display_cabinets(code),
    accession TEXT NOT NULL REFERENCES specimen_cards(accession),
    mineral TEXT NOT NULL REFERENCES mineral_species(code),
    alias TEXT NOT NULL,
    alias_key TEXT NOT NULL,
    region TEXT NOT NULL,
    edition TEXT NOT NULL REFERENCES glossary_editions(id),
    state TEXT NOT NULL CHECK (state IN ('printed','pending_replace','removed')),
    removed_by TEXT,
    removed_at TEXT
);
CREATE UNIQUE INDEX active_word_per_hall ON cabinet_labels(hall,alias_key) WHERE state IN ('printed','pending_replace');
CREATE UNIQUE INDEX active_label_per_cabinet ON cabinet_labels(cabinet) WHERE state IN ('printed','pending_replace');
