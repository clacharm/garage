-- ======================================================================
-- Base documentaire Toyota Land Cruiser HDJ100 (1HD-FTE, BVA, 2002)
-- Schéma SQLite — conçu pour export JSON/CSV et exploitation Python.
--
-- PRINCIPE ANTI-INVENTION :
--   * Toute référence de pièce vit dans part_ref et DOIT porter source_1
--     (et source_2 pour passer "verified"). tool: verify_refs.py refuse
--     de marquer 'verified' une réf. sans 2 sources distinctes.
--   * Les variantes (VX/VXE, BVA/BVM, Europe/Japon/Australie) et les
--     conflits par VIN/frame sont explicites (table fitment).
--   * Provenance systématique : champ 'source' + 'source_url' partout.
-- ======================================================================

PRAGMA foreign_keys = ON;

-- --- Registre des sources/catalogues (EPC, partsouq, Denso, FSM...) -----
CREATE TABLE source_catalog (
    id           INTEGER PRIMARY KEY,
    code         TEXT UNIQUE NOT NULL,      -- 'EPC','PARTSOUQ','AMAYAMA','DENSO','FSM',...
    name         TEXT NOT NULL,
    kind         TEXT,                      -- 'oem_catalog','aftermarket','fsm','shop'
    base_url     TEXT,
    trust        INTEGER DEFAULT 3          -- 1..5 (fiabilité)
);

-- --- Véhicule de référence (le tien) ------------------------------------
CREATE TABLE vehicle (
    id           INTEGER PRIMARY KEY,
    model        TEXT,                      -- 'Land Cruiser 100'
    chassis      TEXT,                      -- 'HDJ100'
    engine       TEXT,                      -- '1HD-FTE'
    transmission TEXT,                      -- 'A/T' / 'M/T'
    year         INTEGER,
    grade        TEXT,                      -- 'VX','VXE',...
    market       TEXT,                      -- 'Europe','Japan','Australia'
    vin          TEXT,
    frame_code   TEXT                       -- ex 'HDJ100-00xxxxx' (clé EPC)
);

-- --- Catégories / sous-catégories ---------------------------------------
CREATE TABLE category (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,             -- 'Filtres','Roulements','Clips',...
    parent_id    INTEGER REFERENCES category(id)
);

-- --- Pièce (fiche) ------------------------------------------------------
CREATE TABLE part (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    category_id   INTEGER REFERENCES category(id),
    function      TEXT,
    location      TEXT,
    dimensions    TEXT,
    weight_g      REAL,
    qty_vehicle   INTEGER,                  -- quantité sur le véhicule
    criticality   INTEGER,                  -- 1..5 (5 = immobilisant)
    difficulty    INTEGER,                  -- 1..5 (pose)
    wear_part     INTEGER DEFAULT 0,        -- pièce d'usure 0/1
    consumable    INTEGER DEFAULT 0,        -- consommable 0/1
    interval_km   INTEGER,                  -- périodicité remplacement (km)
    interval_month INTEGER,
    travel_kit    TEXT,                     -- NULL|'indispensable'|'tres_utile'|'confort'
    exploded_ref  TEXT,                     -- renvoi vue éclatée (EPC group / FSM page)
    notes         TEXT
);

-- --- Références (OEM + adaptables) : cœur de la règle "2 sources" --------
CREATE TABLE part_ref (
    id            INTEGER PRIMARY KEY,
    part_id       INTEGER NOT NULL REFERENCES part(id) ON DELETE CASCADE,
    ref           TEXT NOT NULL,            -- '90915-YZZE1', 'DENSO ...'
    brand         TEXT,                     -- 'Toyota','Denso','Aisin','NSK'...
    ref_type      TEXT NOT NULL,            -- 'OEM' | 'aftermarket' | 'equivalent'
    source_1      TEXT,                     -- code source_catalog
    source_1_url  TEXT,
    source_2      TEXT,                     -- 2e source (obligatoire pour verified)
    source_2_url  TEXT,
    verified      INTEGER DEFAULT 0,        -- 0 = à vérifier, 1 = croisé sur 2 sources
    vin_conflict  TEXT,                     -- note si la réf dépend du VIN/frame
    variant       TEXT                      -- 'VX','BVA','Japan'... si spécifique
);

-- --- Applicabilité par version/marché/frame -----------------------------
CREATE TABLE fitment (
    id            INTEGER PRIMARY KEY,
    part_id       INTEGER NOT NULL REFERENCES part(id) ON DELETE CASCADE,
    grade         TEXT,
    market        TEXT,
    transmission  TEXT,
    frame_from    TEXT,
    frame_to      TEXT,
    also_fits     TEXT,                     -- '80,105,HZJ105...' compat autres LC
    note          TEXT
);

-- --- Prix / dispo par fournisseur (volatil : horodaté) ------------------
CREATE TABLE supplier_offer (
    id            INTEGER PRIMARY KEY,
    part_ref_id   INTEGER REFERENCES part_ref(id) ON DELETE CASCADE,
    supplier      TEXT,                     -- 'Amayama','Partsouq','Euro4x4','RoughTrax','Amazon'...
    price         REAL,
    currency      TEXT DEFAULT 'EUR',
    availability  TEXT,
    url           TEXT,
    checked_on    TEXT                      -- date ISO
);

-- --- Couples de serrage (FSM) -------------------------------------------
CREATE TABLE torque_spec (
    id            INTEGER PRIMARY KEY,
    component     TEXT NOT NULL,
    value_nm      REAL,
    value_kgfcm   REAL,
    value_lbfft   REAL,
    raw           TEXT,                     -- ligne brute du manuel
    section       TEXT,                     -- 'Engine Mechanical'...
    page_code     TEXT,                     -- 'EM-15'
    source        TEXT DEFAULT 'FSM'
);

-- --- Fluides & capacités (FSM) ------------------------------------------
CREATE TABLE fluid (
    id            INTEGER PRIMARY KEY,
    system        TEXT NOT NULL,            -- 'Moteur','BVA','Différentiel AV'...
    fluid_type    TEXT,                     -- 'Huile 5W-30','ATF Type T-IV','LLC'...
    spec          TEXT,                     -- 'API CF-4','SAE 75W-90'...
    capacity_l    REAL,
    raw           TEXT,
    page_code     TEXT,
    source        TEXT DEFAULT 'FSM'
);

-- --- Calendrier d'entretien ---------------------------------------------
CREATE TABLE maintenance_task (
    id            INTEGER PRIMARY KEY,
    task          TEXT NOT NULL,
    system        TEXT,
    action        TEXT,                     -- 'contrôler','remplacer','vidanger'...
    interval_km   INTEGER,
    interval_month INTEGER,
    severe        INTEGER DEFAULT 0,        -- conditions sévères (piste, poussière) 0/1
    part_id       INTEGER REFERENCES part(id),
    page_code     TEXT,
    source        TEXT DEFAULT 'FSM'
);

-- --- Outillage : SST (FSM) + outillage courant --------------------------
CREATE TABLE tool (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    sst_number    TEXT,                     -- '09213-58012' si SST Toyota
    kind          TEXT,                     -- 'SST','clé','douille','clé dynamo','multimètre'...
    size          TEXT,                     -- '14mm','1/2"','8-...'
    used_for      TEXT,
    travel_kit    INTEGER DEFAULT 0,        -- à emporter 0/1
    page_code     TEXT,
    source        TEXT DEFAULT 'FSM'
);

-- --- Pannes courantes -> outils + pièces (trousse "90% des pannes") -----
CREATE TABLE common_repair (
    id            INTEGER PRIMARY KEY,
    symptom       TEXT NOT NULL,            -- 'Alternateur HS','Durite refroidissement'...
    system        TEXT,
    frequency     INTEGER,                  -- 1..5 (5 = très fréquent)
    difficulty    INTEGER,                  -- 1..5
    time_min      INTEGER,
    fsm_page      TEXT,
    notes         TEXT
);
CREATE TABLE repair_tool (
    repair_id     INTEGER REFERENCES common_repair(id) ON DELETE CASCADE,
    tool_id       INTEGER REFERENCES tool(id)
);
CREATE TABLE repair_part (
    repair_id     INTEGER REFERENCES common_repair(id) ON DELETE CASCADE,
    part_id       INTEGER REFERENCES part(id),
    qty           INTEGER DEFAULT 1
);

-- --- Clips (catégorie spécifique demandée) ------------------------------
CREATE TABLE clip (
    id            INTEGER PRIMARY KEY,
    part_id       INTEGER REFERENCES part(id),
    head_dia_mm   REAL,
    hole_dia_mm   REAL,
    length_mm     REAL,
    color         TEXT,
    material      TEXT,
    oem_ref       TEXT,
    location      TEXT,
    qty_vehicle   INTEGER,
    link_amazon   TEXT,
    link_ebay     TEXT,
    link_ali      TEXT,
    photo         TEXT
);

-- --- Voyage (ex : Maroc) : pièces à emporter ----------------------------
CREATE TABLE travel_spare (
    id            INTEGER PRIMARY KEY,
    part_id       INTEGER REFERENCES part(id),
    category      TEXT,                     -- 'indispensable'|'tres_utile'|'confort'
    reason        TEXT,
    failure_prob  INTEGER,                  -- 1..5
    bulk          TEXT,                     -- encombrement
    weight_g      REAL,
    cost_eur      REAL
);

-- --- Vues pratiques -----------------------------------------------------
CREATE VIEW v_refs_a_verifier AS
    SELECT p.name, r.ref, r.brand, r.ref_type, r.source_1, r.source_2
    FROM part_ref r JOIN part p ON p.id=r.part_id
    WHERE r.verified=0;
