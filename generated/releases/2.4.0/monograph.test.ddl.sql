-- MONOGRAPH drug product model 2.4.0, test profile. Generated from core/models.py; do not edit.
-- Run inside an empty schema. Constraint names are stable and used by the integration test.

CREATE TABLE substance (
    iri text PRIMARY KEY,
    unii text NOT NULL,
    name text NOT NULL,
    CONSTRAINT ck_substance_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_substance_unii_charset CHECK (unii !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_substance_unii_pattern CHECK (unii ~ '^[0-9A-Z]{10}$'),
    CONSTRAINT ck_substance_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_substance_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_substance_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT uq_substance_key UNIQUE (unii)
);
COMMENT ON TABLE substance IS 'A chemical or biological substance identified by its FDA Unique Ingredient Identifier.';
COMMENT ON COLUMN substance.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN substance.unii IS 'FDA UNII code.';
COMMENT ON COLUMN substance.name IS 'Preferred name.';

CREATE TABLE substance__active_moiety (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES substance (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    moiety_iri text NOT NULL REFERENCES substance (iri) DEFERRABLE INITIALLY IMMEDIATE,
    source text NOT NULL,
    CONSTRAINT ck_substance__active_moiety_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_substance__active_moiety_owner UNIQUE (owner_iri),
    CONSTRAINT ck_substance__active_moiety_moiety_iri_pattern CHECK (moiety_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_substance__active_moiety_source_charset CHECK (source !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_substance__active_moiety_source_min_length CHECK (char_length(source) >= 1),
    CONSTRAINT ck_substance__active_moiety_source_max_length CHECK (char_length(source) <= 200)
);
COMMENT ON TABLE substance__active_moiety IS 'Substance.active_moiety: For a salt, ester or other form, its active moiety (for example ampicillin sodium to ampicillin). Absent when the substance is its own moiety or no label states one. The active moiety of a substance that is a salt, ester or other form of it, with where that is stated.';
COMMENT ON COLUMN substance__active_moiety.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN substance__active_moiety.owner_iri IS 'The owning Substance row (substance.iri).';
COMMENT ON COLUMN substance__active_moiety.moiety_iri IS 'The active moiety (parent substance).';
COMMENT ON COLUMN substance__active_moiety.source IS 'Provenance: ''spl:<set id>'' of the label that states it.';

CREATE TABLE organization (
    iri text PRIMARY KEY,
    slug text NOT NULL,
    name text NOT NULL,
    CONSTRAINT ck_organization_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_organization_slug_charset CHECK (slug !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_organization_slug_pattern CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
    CONSTRAINT ck_organization_slug_max_length CHECK (char_length(slug) <= 120),
    CONSTRAINT ck_organization_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_organization_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_organization_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT uq_organization_key UNIQUE (slug)
);
COMMENT ON TABLE organization IS 'A company acting as manufacturer, labeler or recalling firm.';
COMMENT ON COLUMN organization.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN organization.slug IS 'Stable key: the normalized name, lowercase, words joined by hyphens.';
COMMENT ON COLUMN organization.name IS 'Preferred name.';

CREATE TABLE organization__aliases (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES organization (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    name text NOT NULL,
    source text NOT NULL,
    evidence text NOT NULL,
    CONSTRAINT ck_organization__aliases_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_organization__aliases_key UNIQUE (owner_iri, name),
    CONSTRAINT ck_organization__aliases_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_organization__aliases_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_organization__aliases_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT ck_organization__aliases_source_enum CHECK (source IN ('ndc_directory', 'enforcement', 'rxnav')),
    CONSTRAINT ck_organization__aliases_evidence_charset CHECK (evidence !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_organization__aliases_evidence_min_length CHECK (char_length(evidence) >= 1),
    CONSTRAINT ck_organization__aliases_evidence_max_length CHECK (char_length(evidence) <= 500)
);
COMMENT ON TABLE organization__aliases IS 'Organization.aliases: Other names this firm appears under, each with its source and evidence. A name variant of an organization, tied to it by an identifier (the NDC labeler code), not by
    similarity.';
COMMENT ON COLUMN organization__aliases.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN organization__aliases.owner_iri IS 'The owning Organization row (organization.iri).';
COMMENT ON COLUMN organization__aliases.name IS 'The variant.';
COMMENT ON COLUMN organization__aliases.source IS 'Record kind. One of: ndc_directory, enforcement, rxnav.';
COMMENT ON COLUMN organization__aliases.evidence IS 'The record and identifier that tie the name to the firm.';

CREATE TABLE clinical_drug (
    iri text PRIMARY KEY,
    rxcui text NOT NULL,
    name text,
    term_type text,
    CONSTRAINT ck_clinical_drug_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_clinical_drug_rxcui_charset CHECK (rxcui !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_clinical_drug_rxcui_pattern CHECK (rxcui ~ '^[0-9]{1,8}$'),
    CONSTRAINT ck_clinical_drug_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_clinical_drug_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_clinical_drug_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT ck_clinical_drug_term_type_charset CHECK (term_type !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_clinical_drug_term_type_pattern CHECK (term_type ~ '^[A-Z]{2,6}$'),
    CONSTRAINT uq_clinical_drug_key UNIQUE (rxcui)
);
COMMENT ON TABLE clinical_drug IS 'A clinical drug concept in RxNorm, identified by its RxCUI.

    Several NDC products can share one clinical drug. The name is optional because openFDA carries
    RxCUIs without their RxNorm names.';
COMMENT ON COLUMN clinical_drug.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN clinical_drug.rxcui IS 'RxNorm CUI.';
COMMENT ON COLUMN clinical_drug.name IS 'RxNorm name.';
COMMENT ON COLUMN clinical_drug.term_type IS 'RxNorm term type: SCD generic clinical drug, SBD branded drug, GPCK/BPCK packs.';

CREATE TABLE clinical_drug__generic (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES clinical_drug (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    drug_iri text NOT NULL REFERENCES clinical_drug (iri) DEFERRABLE INITIALLY IMMEDIATE,
    source text NOT NULL,
    CONSTRAINT ck_clinical_drug__generic_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_clinical_drug__generic_owner UNIQUE (owner_iri),
    CONSTRAINT ck_clinical_drug__generic_drug_iri_pattern CHECK (drug_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_clinical_drug__generic_source_charset CHECK (source !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_clinical_drug__generic_source_min_length CHECK (char_length(source) >= 1),
    CONSTRAINT ck_clinical_drug__generic_source_max_length CHECK (char_length(source) <= 200)
);
COMMENT ON TABLE clinical_drug__generic IS 'ClinicalDrug.generic: For a branded drug (SBD or BPCK), the generic clinical drug it is a brand of. The generic clinical drug a branded drug is a trade name of, with where that is stated.';
COMMENT ON COLUMN clinical_drug__generic.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN clinical_drug__generic.owner_iri IS 'The owning ClinicalDrug row (clinical_drug.iri).';
COMMENT ON COLUMN clinical_drug__generic.drug_iri IS 'The generic clinical drug.';
COMMENT ON COLUMN clinical_drug__generic.source IS 'Provenance: the RxNav request and RxNorm data version.';

CREATE TABLE product (
    iri text PRIMARY KEY,
    product_ndc text NOT NULL,
    name text NOT NULL,
    dosage_form text NOT NULL,
    product_type text NOT NULL,
    finished boolean NOT NULL,
    routes text[] NOT NULL DEFAULT '{}',
    clinical_drug_iri text REFERENCES clinical_drug (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_product_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_product_product_ndc_charset CHECK (product_ndc !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_product_product_ndc_pattern CHECK (product_ndc ~ '^([0-9]{4}-[0-9]{4}|[0-9]{5}-[0-9]{3}|[0-9]{5}-[0-9]{4})$'),
    CONSTRAINT ck_product_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_product_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_product_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT ck_product_dosage_form_charset CHECK (dosage_form !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_product_dosage_form_min_length CHECK (char_length(dosage_form) >= 1),
    CONSTRAINT ck_product_dosage_form_max_length CHECK (char_length(dosage_form) <= 100),
    CONSTRAINT ck_product_product_type_enum CHECK (product_type IN ('HUMAN PRESCRIPTION DRUG', 'HUMAN OTC DRUG', 'PLASMA DERIVATIVE', 'CELLULAR THERAPY', 'VACCINE', 'STANDARDIZED ALLERGENIC', 'NON-STANDARDIZED ALLERGENIC', 'BULK INGREDIENT', 'DRUG FOR FURTHER PROCESSING', 'LICENSED VACCINE BULK INTERMEDIATE')),
    CONSTRAINT ck_product_routes_enum CHECK (routes <@ ARRAY['AURICULAR (OTIC)', 'BUCCAL', 'CONJUNCTIVAL', 'CUTANEOUS', 'DENTAL', 'ELECTRO-OSMOSIS', 'ENDOCERVICAL', 'ENDOSINUSIAL', 'ENDOTRACHEAL', 'ENTERAL', 'EPIDURAL', 'EXTRA-AMNIOTIC', 'EXTRACORPOREAL', 'HEMODIALYSIS', 'INFILTRATION', 'INTERSTITIAL', 'INTRA-ABDOMINAL', 'INTRA-AMNIOTIC', 'INTRA-ARTERIAL', 'INTRA-ARTICULAR', 'INTRABILIARY', 'INTRABRONCHIAL', 'INTRABURSAL', 'INTRACAMERAL', 'INTRACANALICULAR', 'INTRACARDIAC', 'INTRACARTILAGINOUS', 'INTRACAUDAL', 'INTRACAVERNOUS', 'INTRACAVITARY', 'INTRACEREBRAL', 'INTRACISTERNAL', 'INTRACORNEAL', 'INTRACORONAL, DENTAL', 'INTRACORONARY', 'INTRACORPORUS CAVERNOSUM', 'INTRACRANIAL', 'INTRADERMAL', 'INTRADISCAL', 'INTRADUCTAL', 'INTRADUODENAL', 'INTRADURAL', 'INTRAEPICARDIAL', 'INTRAEPIDERMAL', 'INTRAESOPHAGEAL', 'INTRAGASTRIC', 'INTRAGINGIVAL', 'INTRAHEPATIC', 'INTRAILEAL', 'INTRALESIONAL', 'INTRALINGUAL', 'INTRALUMINAL', 'INTRALYMPHATIC', 'INTRAMAMMARY', 'INTRAMEDULLARY', 'INTRAMENINGEAL', 'INTRAMUSCULAR', 'INTRANODAL', 'INTRAOCULAR', 'INTRAOMENTUM', 'INTRAOVARIAN', 'INTRAPERICARDIAL', 'INTRAPERITONEAL', 'INTRAPLEURAL', 'INTRAPROSTATIC', 'INTRAPULMONARY', 'INTRARUMINAL', 'INTRASINAL', 'INTRASPINAL', 'INTRASYNOVIAL', 'INTRATENDINOUS', 'INTRATESTICULAR', 'INTRATHECAL', 'INTRATHORACIC', 'INTRATUBULAR', 'INTRATUMOR', 'INTRATYMPANIC', 'INTRAUTERINE', 'INTRAVASCULAR', 'INTRAVENOUS', 'INTRAVENTRICULAR', 'INTRAVESICAL', 'INTRAVITREAL', 'IONTOPHORESIS', 'IRRIGATION', 'LARYNGEAL', 'NASAL', 'NASOGASTRIC', 'NOT APPLICABLE', 'OCCLUSIVE DRESSING TECHNIQUE', 'OPHTHALMIC', 'ORAL', 'OROPHARYNGEAL', 'PARENTERAL', 'PERCUTANEOUS', 'PERIARTICULAR', 'PERIDURAL', 'PERINEURAL', 'PERIODONTAL', 'RECTAL', 'RESPIRATORY (INHALATION)', 'RETROBULBAR', 'SOFT TISSUE', 'SUBARACHNOID', 'SUBCONJUNCTIVAL', 'SUBCUTANEOUS', 'SUBGINGIVAL', 'SUBLINGUAL', 'SUBMUCOSAL', 'SUBRETINAL', 'SUPRACHOROIDAL', 'TOPICAL', 'TRANSDERMAL', 'TRANSENDOCARDIAL', 'TRANSMUCOSAL', 'TRANSPLACENTAL', 'TRANSTRACHEAL', 'TRANSTYMPANIC', 'URETERAL', 'URETHRAL', 'VAGINAL']::text[]),
    CONSTRAINT ck_product_clinical_drug_iri_pattern CHECK (clinical_drug_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_product_key UNIQUE (product_ndc),
    CONSTRAINT ck_product_rule_finished_rx_otc_requires_route CHECK (finished IS NULL OR finished NOT IN (true) OR product_type IS NULL OR product_type NOT IN ('HUMAN PRESCRIPTION DRUG', 'HUMAN OTC DRUG') OR cardinality(routes) >= 1)
);
COMMENT ON TABLE product IS 'A drug product as listed with FDA, identified by its product NDC (labeler and product segments).';
COMMENT ON COLUMN product.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN product.product_ndc IS 'Product NDC in 4-4, 5-3 or 5-4 form.';
COMMENT ON COLUMN product.name IS 'Name as listed.';
COMMENT ON COLUMN product.dosage_form IS 'Dosage form as written in the source.';
COMMENT ON COLUMN product.product_type IS 'NDC directory product type. One of: HUMAN PRESCRIPTION DRUG, HUMAN OTC DRUG, PLASMA DERIVATIVE, CELLULAR THERAPY, VACCINE, STANDARDIZED ALLERGENIC, NON-STANDARDIZED ALLERGENIC, BULK INGREDIENT, DRUG FOR FURTHER PROCESSING, LICENSED VACCINE BULK INTERMEDIATE.';
COMMENT ON COLUMN product.finished IS 'Whether this is a finished product (False for bulk ingredients and intermediates).';
COMMENT ON COLUMN product.routes IS 'Routes of administration. Required for finished prescription and OTC products.';
COMMENT ON COLUMN product.clinical_drug_iri IS 'The RxNorm clinical drug, when the source names exactly one.';

CREATE TABLE product__ingredients (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES product (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    substance_iri text NOT NULL REFERENCES substance (iri) DEFERRABLE INITIALLY IMMEDIATE,
    strength_value numeric NOT NULL,
    strength_unit text NOT NULL,
    CONSTRAINT ck_product__ingredients_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_product__ingredients_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_product__ingredients_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_product__ingredients_substance_iri_pattern CHECK (substance_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_product__ingredients_strength_value_finite CHECK (strength_value NOT IN ('NaN', 'Infinity', '-Infinity')),
    CONSTRAINT ck_product__ingredients_strength_value_min_exclusive CHECK (strength_value > 0),
    CONSTRAINT ck_product__ingredients_strength_unit_charset CHECK (strength_unit !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_product__ingredients_strength_unit_min_length CHECK (char_length(strength_unit) >= 1),
    CONSTRAINT ck_product__ingredients_strength_unit_max_length CHECK (char_length(strength_unit) <= 50),
    CONSTRAINT uq_product__ingredients_substance UNIQUE (owner_iri, substance_iri)
);
COMMENT ON TABLE product__ingredients IS 'Product.ingredients: Active ingredients, in order. An active ingredient of a product with its strength.';
COMMENT ON COLUMN product__ingredients.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN product__ingredients.owner_iri IS 'The owning Product row (product.iri).';
COMMENT ON COLUMN product__ingredients.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN product__ingredients.substance_iri IS 'The substance.';
COMMENT ON COLUMN product__ingredients.strength_value IS 'Numeric strength.';
COMMENT ON COLUMN product__ingredients.strength_unit IS 'Unit of the strength, for example mg/1.';

CREATE TABLE product__drug_mappings (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES product (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    clinical_drug_iri text NOT NULL REFERENCES clinical_drug (iri) DEFERRABLE INITIALLY IMMEDIATE,
    source text NOT NULL,
    evidence text NOT NULL,
    CONSTRAINT ck_product__drug_mappings_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_product__drug_mappings_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_product__drug_mappings_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_product__drug_mappings_clinical_drug_iri_pattern CHECK (clinical_drug_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_product__drug_mappings_source_enum CHECK (source IN ('openfda_ndc', 'rxnav_ndcproperties')),
    CONSTRAINT ck_product__drug_mappings_evidence_charset CHECK (evidence !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_product__drug_mappings_evidence_min_length CHECK (char_length(evidence) >= 1),
    CONSTRAINT ck_product__drug_mappings_evidence_max_length CHECK (char_length(evidence) <= 500)
);
COMMENT ON TABLE product__drug_mappings IS 'Product.drug_mappings: Crosswalk to RxNorm clinical drugs (RxCUIs), one entry per source, sorted. A crosswalk entry from a product to an RxNorm clinical drug, with its provenance.';
COMMENT ON COLUMN product__drug_mappings.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN product__drug_mappings.owner_iri IS 'The owning Product row (product.iri).';
COMMENT ON COLUMN product__drug_mappings.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN product__drug_mappings.clinical_drug_iri IS 'The RxCUI.';
COMMENT ON COLUMN product__drug_mappings.source IS 'Source. One of: openfda_ndc, rxnav_ndcproperties.';
COMMENT ON COLUMN product__drug_mappings.evidence IS 'The request or record the mapping was read from.';

CREATE TABLE packaged_product (
    iri text PRIMARY KEY,
    ndc text NOT NULL,
    product_iri text NOT NULL REFERENCES product (iri) DEFERRABLE INITIALLY IMMEDIATE,
    labeler_iri text NOT NULL REFERENCES organization (iri) DEFERRABLE INITIALLY IMMEDIATE,
    description text,
    ndc11 text,
    CONSTRAINT ck_packaged_product_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_packaged_product_ndc_charset CHECK (ndc !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_packaged_product_ndc_pattern CHECK (ndc ~ '^([0-9]{4}-[0-9]{4}-[0-9]{2}|[0-9]{5}-[0-9]{3}-[0-9]{2}|[0-9]{5}-[0-9]{4}-[0-9])$'),
    CONSTRAINT ck_packaged_product_product_iri_pattern CHECK (product_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_packaged_product_labeler_iri_pattern CHECK (labeler_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_packaged_product_description_charset CHECK (description !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_packaged_product_description_min_length CHECK (char_length(description) >= 1),
    CONSTRAINT ck_packaged_product_description_max_length CHECK (char_length(description) <= 2000),
    CONSTRAINT ck_packaged_product_ndc11_charset CHECK (ndc11 !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_packaged_product_ndc11_pattern CHECK (ndc11 ~ '^[0-9]{11}$'),
    CONSTRAINT uq_packaged_product_key UNIQUE (ndc)
);
COMMENT ON TABLE packaged_product IS 'A package of a product, identified by its 10-digit hyphenated package NDC.';
COMMENT ON COLUMN packaged_product.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN packaged_product.ndc IS 'Package NDC in 4-4-2, 5-3-2 or 5-4-1 form.';
COMMENT ON COLUMN packaged_product.product_iri IS 'The packaged product.';
COMMENT ON COLUMN packaged_product.labeler_iri IS 'The labeler firm.';
COMMENT ON COLUMN packaged_product.description IS 'Package description as written in the source.';
COMMENT ON COLUMN packaged_product.ndc11 IS 'The same NDC in the 11-digit 5-4-2 form without hyphens (HIPAA form): a leading zero is added to the short segment.';

CREATE TABLE label (
    iri text PRIMARY KEY,
    set_id text NOT NULL,
    version bigint NOT NULL,
    effective_date date NOT NULL,
    CONSTRAINT ck_label_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_set_id_charset CHECK (set_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label_set_id_pattern CHECK (set_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
    CONSTRAINT ck_label_version_min_inclusive CHECK (version >= 1),
    CONSTRAINT ck_label_version_max_exclusive CHECK (version < 1000000),
    CONSTRAINT uq_label_key UNIQUE (set_id, version)
);
COMMENT ON TABLE label IS 'One version of a structured product label (SPL).';
COMMENT ON COLUMN label.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label.set_id IS 'SPL set ID, a lowercase UUID.';
COMMENT ON COLUMN label.version IS 'SPL version.';
COMMENT ON COLUMN label.effective_date IS 'SPL effective time.';

CREATE TABLE label__products (
    owner_iri text NOT NULL REFERENCES label (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    target_iri text NOT NULL REFERENCES product (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_label__products_target_iri_pattern CHECK (target_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT pk_label__products PRIMARY KEY (owner_iri, target_iri)
);
COMMENT ON TABLE label__products IS 'Label.products: Products.';
COMMENT ON COLUMN label__products.owner_iri IS 'The Label row (label.iri).';
COMMENT ON COLUMN label__products.target_iri IS 'The Product row (product.iri).';

CREATE TABLE label__sections (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES label (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    code text NOT NULL,
    title text NOT NULL,
    text text NOT NULL,
    CONSTRAINT ck_label__sections_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_label__sections_key UNIQUE (owner_iri, code),
    CONSTRAINT ck_label__sections_code_charset CHECK (code !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label__sections_code_pattern CHECK (code ~ '^[0-9]{1,7}-[0-9]$'),
    CONSTRAINT ck_label__sections_title_charset CHECK (title !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label__sections_title_min_length CHECK (char_length(title) >= 1),
    CONSTRAINT ck_label__sections_title_max_length CHECK (char_length(title) <= 200),
    CONSTRAINT ck_label__sections_text_charset CHECK (text !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label__sections_text_min_length CHECK (char_length(text) >= 1)
);
COMMENT ON TABLE label__sections IS 'Label.sections: Coded sections. One LOINC-coded section of a structured product label.';
COMMENT ON COLUMN label__sections.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label__sections.owner_iri IS 'The owning Label row (label.iri).';
COMMENT ON COLUMN label__sections.code IS 'LOINC code.';
COMMENT ON COLUMN label__sections.title IS 'Title.';
COMMENT ON COLUMN label__sections.text IS 'Plain text.';

CREATE TABLE adverse_event_report (
    iri text PRIMARY KEY,
    report_id text NOT NULL,
    source_system text NOT NULL,
    receipt_date date NOT NULL,
    serious boolean NOT NULL,
    seriousness_criteria text[] NOT NULL DEFAULT '{}',
    patient_age_years numeric,
    CONSTRAINT ck_adverse_event_report_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_adverse_event_report_report_id_charset CHECK (report_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_adverse_event_report_report_id_pattern CHECK (report_id ~ '^[0-9]{1,12}(-[0-9]{1,3})?$'),
    CONSTRAINT ck_adverse_event_report_source_system_enum CHECK (source_system IN ('openfda_e2b', 'faers_qde')),
    CONSTRAINT ck_adverse_event_report_seriousness_criteria_enum CHECK (seriousness_criteria <@ ARRAY['death', 'life threatening', 'hospitalization', 'disabling', 'congenital anomaly', 'other']::text[]),
    CONSTRAINT ck_adverse_event_report_seriousness_criteria_max_count CHECK (cardinality(seriousness_criteria) <= 6),
    CONSTRAINT ck_adverse_event_report_patient_age_years_finite CHECK (patient_age_years NOT IN ('NaN', 'Infinity', '-Infinity')),
    CONSTRAINT ck_adverse_event_report_patient_age_years_min_inclusive CHECK (patient_age_years >= 0),
    CONSTRAINT ck_adverse_event_report_patient_age_years_max_inclusive CHECK (patient_age_years <= 150),
    CONSTRAINT uq_adverse_event_report_key UNIQUE (report_id),
    CONSTRAINT ck_adverse_event_report_rule_serious_requires_criterion CHECK (serious IS NULL OR serious NOT IN (true) OR cardinality(seriousness_criteria) >= 1)
);
COMMENT ON TABLE adverse_event_report IS 'A safety report from FDA adverse event data (FAERS, now FDA AEMS), via openFDA.';
COMMENT ON COLUMN adverse_event_report.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN adverse_event_report.report_id IS 'Safety report ID, optionally with a -digits version suffix.';
COMMENT ON COLUMN adverse_event_report.source_system IS 'Where the report came from. One of: openfda_e2b, faers_qde.';
COMMENT ON COLUMN adverse_event_report.receipt_date IS 'Date FDA received the report.';
COMMENT ON COLUMN adverse_event_report.serious IS 'Whether the report is serious.';
COMMENT ON COLUMN adverse_event_report.seriousness_criteria IS 'Seriousness criteria met. One of: death, life threatening, hospitalization, disabling, congenital anomaly, other.';
COMMENT ON COLUMN adverse_event_report.patient_age_years IS 'Patient age at onset, in years.';

CREATE TABLE adverse_event_report__drugs (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES adverse_event_report (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    drug_name text NOT NULL,
    clinical_drug_iri text REFERENCES clinical_drug (iri) DEFERRABLE INITIALLY IMMEDIATE,
    role text NOT NULL,
    CONSTRAINT ck_adverse_event_report__drugs_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_adverse_event_report__drugs_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_adverse_event_report__drugs_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_adverse_event_report__drugs_drug_name_charset CHECK (drug_name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_adverse_event_report__drugs_drug_name_min_length CHECK (char_length(drug_name) >= 1),
    CONSTRAINT ck_adverse_event_report__drugs_drug_name_max_length CHECK (char_length(drug_name) <= 500),
    CONSTRAINT ck_adverse_event_report__drugs_clinical_drug_iri_pattern CHECK (clinical_drug_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_adverse_event_report__drugs_role_enum CHECK (role IN ('primary suspect', 'secondary suspect', 'suspect', 'concomitant', 'interacting'))
);
COMMENT ON TABLE adverse_event_report__drugs IS 'AdverseEventReport.drugs: Drugs, in reported order. A drug mentioned in an adverse event report, as reported.';
COMMENT ON COLUMN adverse_event_report__drugs.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN adverse_event_report__drugs.owner_iri IS 'The owning AdverseEventReport row (adverse_event_report.iri).';
COMMENT ON COLUMN adverse_event_report__drugs.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN adverse_event_report__drugs.drug_name IS 'Drug name exactly as reported.';
COMMENT ON COLUMN adverse_event_report__drugs.clinical_drug_iri IS 'The RxNorm clinical drug, when the source resolves the name to exactly one RxCUI.';
COMMENT ON COLUMN adverse_event_report__drugs.role IS 'Role in the report. One of: primary suspect, secondary suspect, suspect, concomitant, interacting.';

CREATE TABLE adverse_event_report__drugs__harmonized_clinical_drugs (
    owner_iri text NOT NULL REFERENCES adverse_event_report__drugs (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    target_iri text NOT NULL REFERENCES clinical_drug (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_adverse_event_report__drugs__harmonized_clinical__cbc4cbd0f5 CHECK (target_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT pk_adverse_event_report__drugs__harmonized_clinical_drugs PRIMARY KEY (owner_iri, target_iri)
);
COMMENT ON TABLE adverse_event_report__drugs__harmonized_clinical_drugs IS 'DrugInvolvement.harmonized_clinical_drugs: Every RxCUI openFDA''s harmonization assigns to the reported drug (openfda.rxcui).';
COMMENT ON COLUMN adverse_event_report__drugs__harmonized_clinical_drugs.owner_iri IS 'The DrugInvolvement row (adverse_event_report__drugs.iri).';
COMMENT ON COLUMN adverse_event_report__drugs__harmonized_clinical_drugs.target_iri IS 'The ClinicalDrug row (clinical_drug.iri).';

CREATE TABLE adverse_event_report__reactions (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES adverse_event_report (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    term text NOT NULL,
    CONSTRAINT ck_adverse_event_report__reactions_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_adverse_event_report__reactions_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_adverse_event_report__reactions_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_adverse_event_report__reactions_term_charset CHECK (term !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_adverse_event_report__reactions_term_min_length CHECK (char_length(term) >= 1),
    CONSTRAINT ck_adverse_event_report__reactions_term_max_length CHECK (char_length(term) <= 100)
);
COMMENT ON TABLE adverse_event_report__reactions IS 'AdverseEventReport.reactions: Reactions, in order. A reaction, as a MedDRA preferred term string. No MedDRA hierarchy is shipped (licensed).';
COMMENT ON COLUMN adverse_event_report__reactions.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN adverse_event_report__reactions.owner_iri IS 'The owning AdverseEventReport row (adverse_event_report.iri).';
COMMENT ON COLUMN adverse_event_report__reactions.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN adverse_event_report__reactions.term IS 'MedDRA PT text (at most 100 characters).';

CREATE TABLE recall (
    iri text PRIMARY KEY,
    recall_number text NOT NULL,
    classification text NOT NULL,
    reason text NOT NULL,
    report_date date NOT NULL,
    recalling_firm_iri text NOT NULL REFERENCES organization (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_recall_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_recall_recall_number_charset CHECK (recall_number !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_recall_recall_number_pattern CHECK (recall_number ~ '^D-[0-9]{3,4}-[0-9]{4}$'),
    CONSTRAINT ck_recall_classification_enum CHECK (classification IN ('I', 'II', 'III')),
    CONSTRAINT ck_recall_reason_charset CHECK (reason !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_recall_reason_min_length CHECK (char_length(reason) >= 1),
    CONSTRAINT ck_recall_recalling_firm_iri_pattern CHECK (recalling_firm_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_recall_key UNIQUE (recall_number)
);
COMMENT ON TABLE recall IS 'A drug recall from the FDA enforcement report.';
COMMENT ON COLUMN recall.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN recall.recall_number IS 'FDA recall number, for example D-321-2016 or D-0123-2025.';
COMMENT ON COLUMN recall.classification IS 'Class. One of: I, II, III.';
COMMENT ON COLUMN recall.reason IS 'Reason for the recall.';
COMMENT ON COLUMN recall.report_date IS 'Enforcement report date.';
COMMENT ON COLUMN recall.recalling_firm_iri IS 'The recalling firm.';

CREATE TABLE recall__products (
    owner_iri text NOT NULL REFERENCES recall (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    target_iri text NOT NULL REFERENCES product (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_recall__products_target_iri_pattern CHECK (target_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT pk_recall__products PRIMARY KEY (owner_iri, target_iri)
);
COMMENT ON TABLE recall__products IS 'Recall.products: Products.';
COMMENT ON COLUMN recall__products.owner_iri IS 'The Recall row (recall.iri).';
COMMENT ON COLUMN recall__products.target_iri IS 'The Product row (product.iri).';

CREATE TABLE label_extraction (
    iri text PRIMARY KEY,
    set_id text NOT NULL,
    version bigint NOT NULL,
    CONSTRAINT ck_label_extraction_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_extraction_set_id_charset CHECK (set_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label_extraction_set_id_pattern CHECK (set_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
    CONSTRAINT ck_label_extraction_version_min_inclusive CHECK (version >= 1),
    CONSTRAINT ck_label_extraction_version_max_exclusive CHECK (version < 1000000),
    CONSTRAINT uq_label_extraction_key UNIQUE (set_id, version)
);
COMMENT ON TABLE label_extraction IS 'What an extractor read from one label''s narrative, plus the label it came from.';
COMMENT ON COLUMN label_extraction.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label_extraction.set_id IS 'SPL set ID of the label read.';
COMMENT ON COLUMN label_extraction.version IS 'SPL version read.';

CREATE TABLE label_extraction__products (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES label_extraction (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    name text NOT NULL,
    dosage_form text NOT NULL,
    routes text[] NOT NULL DEFAULT '{}',
    CONSTRAINT ck_label_extraction__products_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_extraction__products_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_label_extraction__products_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_label_extraction__products_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label_extraction__products_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_label_extraction__products_name_max_length CHECK (char_length(name) <= 500),
    CONSTRAINT ck_label_extraction__products_dosage_form_enum CHECK (dosage_form IN ('AEROSOL', 'AEROSOL, FOAM', 'AEROSOL, METERED', 'AEROSOL, POWDER', 'AEROSOL, SPRAY', 'BAR, CHEWABLE', 'BEAD', 'CAPSULE', 'CAPSULE, COATED', 'CAPSULE, COATED PELLETS', 'CAPSULE, COATED, EXTENDED RELEASE', 'CAPSULE, DELAYED RELEASE', 'CAPSULE, DELAYED RELEASE PELLETS', 'CAPSULE, EXTENDED RELEASE', 'CAPSULE, FILM COATED, EXTENDED RELEASE', 'CAPSULE, GELATIN COATED', 'CAPSULE, LIQUID FILLED', 'CELLULAR SHEET', 'CHEWABLE GEL', 'CLOTH', 'CONCENTRATE', 'CREAM', 'CREAM, AUGMENTED', 'CRYSTAL', 'DISC', 'DOUCHE', 'DRESSING', 'DRUG-ELUTING CONTACT LENS', 'ELIXIR', 'EMULSION', 'ENEMA', 'EXTRACT', 'FIBER, EXTENDED RELEASE', 'FILM', 'FILM, EXTENDED RELEASE', 'FILM, SOLUBLE', 'FOR SOLUTION', 'FOR SUSPENSION', 'FOR SUSPENSION, EXTENDED RELEASE', 'GAS', 'GEL', 'GEL, DENTIFRICE', 'GEL, METERED', 'GLOBULE', 'GRANULE', 'GRANULE, DELAYED RELEASE', 'GRANULE, EFFERVESCENT', 'GRANULE, FOR SOLUTION', 'GRANULE, FOR SUSPENSION', 'GRANULE, FOR SUSPENSION, EXTENDED RELEASE', 'GUM, CHEWING', 'IMPLANT', 'INHALANT', 'INJECTABLE FOAM', 'INJECTABLE, LIPOSOMAL', 'INJECTION', 'INJECTION, EMULSION', 'INJECTION, LIPID COMPLEX', 'INJECTION, POWDER, FOR SOLUTION', 'INJECTION, POWDER, FOR SUSPENSION', 'INJECTION, POWDER, FOR SUSPENSION, EXTENDED RELEASE', 'INJECTION, POWDER, LYOPHILIZED, FOR LIPOSOMAL SUSPENSION', 'INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION', 'INJECTION, POWDER, LYOPHILIZED, FOR SUSPENSION', 'INJECTION, POWDER, LYOPHILIZED, FOR SUSPENSION, EXTENDED RELEASE', 'INJECTION, SOLUTION', 'INJECTION, SOLUTION, CONCENTRATE', 'INJECTION, SUSPENSION', 'INJECTION, SUSPENSION, EXTENDED RELEASE', 'INJECTION, SUSPENSION, LIPOSOMAL', 'INJECTION, SUSPENSION, SONICATED', 'INSERT', 'INSERT, EXTENDED RELEASE', 'INTRAUTERINE DEVICE', 'IRRIGANT', 'JELLY', 'KIT', 'LINIMENT', 'LIPSTICK', 'LIQUID', 'LIQUID, EXTENDED RELEASE', 'LOTION', 'LOTION, AUGMENTED', 'LOTION/SHAMPOO', 'LOZENGE', 'MOUTHWASH', 'NOT APPLICABLE', 'OIL', 'OINTMENT', 'OINTMENT, AUGMENTED', 'PASTE', 'PASTE, DENTIFRICE', 'PASTILLE', 'PATCH', 'PATCH, EXTENDED RELEASE', 'PATCH, EXTENDED RELEASE, ELECTRICALLY CONTROLLED', 'PELLET', 'PELLET, IMPLANTABLE', 'PELLETS, COATED, EXTENDED RELEASE', 'PILL', 'PLASTER', 'POULTICE', 'POWDER', 'POWDER, DENTIFRICE', 'POWDER, FOR SOLUTION', 'POWDER, FOR SUSPENSION', 'POWDER, METERED', 'RING', 'RINSE', 'SALVE', 'SHAMPOO', 'SHAMPOO, SUSPENSION', 'SOAP', 'SOLUTION', 'SOLUTION, CONCENTRATE', 'SOLUTION, FOR SLUSH', 'SOLUTION, GEL FORMING / DROPS', 'SOLUTION, GEL FORMING, EXTENDED RELEASE', 'SOLUTION/ DROPS', 'SPONGE', 'SPRAY', 'SPRAY, METERED', 'SPRAY, SUSPENSION', 'STICK', 'STRIP', 'SUPPOSITORY', 'SUPPOSITORY, EXTENDED RELEASE', 'SUSPENSION', 'SUSPENSION, EXTENDED RELEASE', 'SUSPENSION/ DROPS', 'SWAB', 'SYRUP', 'SYSTEM', 'TABLET', 'TABLET, CHEWABLE', 'TABLET, CHEWABLE, EXTENDED RELEASE', 'TABLET, COATED', 'TABLET, COATED PARTICLES', 'TABLET, DELAYED RELEASE', 'TABLET, DELAYED RELEASE PARTICLES', 'TABLET, EFFERVESCENT', 'TABLET, EXTENDED RELEASE', 'TABLET, FILM COATED', 'TABLET, FILM COATED, EXTENDED RELEASE', 'TABLET, FOR SOLUTION', 'TABLET, FOR SUSPENSION', 'TABLET, MULTILAYER', 'TABLET, MULTILAYER, EXTENDED RELEASE', 'TABLET, ORALLY DISINTEGRATING', 'TABLET, ORALLY DISINTEGRATING, DELAYED RELEASE', 'TABLET, SOLUBLE', 'TABLET, SUGAR COATED', 'TABLET WITH SENSOR', 'TAMPON', 'TAPE', 'TINCTURE', 'TROCHE', 'WAFER')),
    CONSTRAINT ck_label_extraction__products_routes_enum CHECK (routes <@ ARRAY['AURICULAR (OTIC)', 'BUCCAL', 'CONJUNCTIVAL', 'CUTANEOUS', 'DENTAL', 'ELECTRO-OSMOSIS', 'ENDOCERVICAL', 'ENDOSINUSIAL', 'ENDOTRACHEAL', 'ENTERAL', 'EPIDURAL', 'EXTRA-AMNIOTIC', 'EXTRACORPOREAL', 'HEMODIALYSIS', 'INFILTRATION', 'INTERSTITIAL', 'INTRA-ABDOMINAL', 'INTRA-AMNIOTIC', 'INTRA-ARTERIAL', 'INTRA-ARTICULAR', 'INTRABILIARY', 'INTRABRONCHIAL', 'INTRABURSAL', 'INTRACAMERAL', 'INTRACANALICULAR', 'INTRACARDIAC', 'INTRACARTILAGINOUS', 'INTRACAUDAL', 'INTRACAVERNOUS', 'INTRACAVITARY', 'INTRACEREBRAL', 'INTRACISTERNAL', 'INTRACORNEAL', 'INTRACORONAL, DENTAL', 'INTRACORONARY', 'INTRACORPORUS CAVERNOSUM', 'INTRACRANIAL', 'INTRADERMAL', 'INTRADISCAL', 'INTRADUCTAL', 'INTRADUODENAL', 'INTRADURAL', 'INTRAEPICARDIAL', 'INTRAEPIDERMAL', 'INTRAESOPHAGEAL', 'INTRAGASTRIC', 'INTRAGINGIVAL', 'INTRAHEPATIC', 'INTRAILEAL', 'INTRALESIONAL', 'INTRALINGUAL', 'INTRALUMINAL', 'INTRALYMPHATIC', 'INTRAMAMMARY', 'INTRAMEDULLARY', 'INTRAMENINGEAL', 'INTRAMUSCULAR', 'INTRANODAL', 'INTRAOCULAR', 'INTRAOMENTUM', 'INTRAOVARIAN', 'INTRAPERICARDIAL', 'INTRAPERITONEAL', 'INTRAPLEURAL', 'INTRAPROSTATIC', 'INTRAPULMONARY', 'INTRARUMINAL', 'INTRASINAL', 'INTRASPINAL', 'INTRASYNOVIAL', 'INTRATENDINOUS', 'INTRATESTICULAR', 'INTRATHECAL', 'INTRATHORACIC', 'INTRATUBULAR', 'INTRATUMOR', 'INTRATYMPANIC', 'INTRAUTERINE', 'INTRAVASCULAR', 'INTRAVENOUS', 'INTRAVENTRICULAR', 'INTRAVESICAL', 'INTRAVITREAL', 'IONTOPHORESIS', 'IRRIGATION', 'LARYNGEAL', 'NASAL', 'NASOGASTRIC', 'NOT APPLICABLE', 'OCCLUSIVE DRESSING TECHNIQUE', 'OPHTHALMIC', 'ORAL', 'OROPHARYNGEAL', 'PARENTERAL', 'PERCUTANEOUS', 'PERIARTICULAR', 'PERIDURAL', 'PERINEURAL', 'PERIODONTAL', 'RECTAL', 'RESPIRATORY (INHALATION)', 'RETROBULBAR', 'SOFT TISSUE', 'SUBARACHNOID', 'SUBCONJUNCTIVAL', 'SUBCUTANEOUS', 'SUBGINGIVAL', 'SUBLINGUAL', 'SUBMUCOSAL', 'SUBRETINAL', 'SUPRACHOROIDAL', 'TOPICAL', 'TRANSDERMAL', 'TRANSENDOCARDIAL', 'TRANSMUCOSAL', 'TRANSPLACENTAL', 'TRANSTRACHEAL', 'TRANSTYMPANIC', 'URETERAL', 'URETHRAL', 'VAGINAL']::text[]),
    CONSTRAINT ck_label_extraction__products_routes_min_count CHECK (cardinality(routes) >= 1)
);
COMMENT ON TABLE label_extraction__products IS 'LabelExtraction.products: Products the label describes. One product described by a label: what it is made of, its form, its routes, its packages.';
COMMENT ON COLUMN label_extraction__products.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label_extraction__products.owner_iri IS 'The owning LabelExtraction row (label_extraction.iri).';
COMMENT ON COLUMN label_extraction__products.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN label_extraction__products.name IS 'Product name.';
COMMENT ON COLUMN label_extraction__products.dosage_form IS 'Dosage form.';
COMMENT ON COLUMN label_extraction__products.routes IS 'Routes of administration.';

CREATE TABLE label_extraction__products__ingredients (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES label_extraction__products (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    substance_name text NOT NULL,
    strength_value numeric NOT NULL,
    strength_unit text NOT NULL,
    basis_value numeric NOT NULL,
    basis_unit text NOT NULL,
    resolved_substance_iri text REFERENCES substance (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_label_extraction__products__ingredients_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_extraction__products__ingredients_position__8091bcbd9f CHECK (position >= 0),
    CONSTRAINT uq_label_extraction__products__ingredients_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_label_extraction__products__ingredients_substance_07cd8d704c CHECK (substance_name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label_extraction__products__ingredients_substance_47b7553e89 CHECK (char_length(substance_name) >= 1),
    CONSTRAINT ck_label_extraction__products__ingredients_substance_c9bb4ecf3d CHECK (char_length(substance_name) <= 500),
    CONSTRAINT ck_label_extraction__products__ingredients_strength__09151b1b37 CHECK (strength_value NOT IN ('NaN', 'Infinity', '-Infinity')),
    CONSTRAINT ck_label_extraction__products__ingredients_strength__6a7785ca0c CHECK (strength_value > 0),
    CONSTRAINT ck_label_extraction__products__ingredients_strength_unit_enum CHECK (strength_unit IN ('1', '[AU]', '[Amb''a''1''U]', '[BAU]', '[arb''U]', '[CCID_50]', '[CFU]', 'Ci', 'd', '[D''ag''U]', 'dL', '[FFU]', '[FNU]', '{GC}', 'g', '[hp_C]', '{kp_C}', '[hp_M]', '[hp_Q]', '[hp_X]', 'h', '[iU]', 'kg', '[Lf]', 'L', 'uCi', 'ug', 'uL', 'umol', 'um', 'mCi', 'meq', 'mg', 'mL', 'mm', 'mmol', 'min', 'mol', 'mo', 'ng', 'nmol', '[NTU]', '[PFU]', '[PNU]', 's', 'cm2', '[TCID_50]', 'U', '[USP''U]', '{VP}', 'wk', 'a')),
    CONSTRAINT ck_label_extraction__products__ingredients_basis_value_finite CHECK (basis_value NOT IN ('NaN', 'Infinity', '-Infinity')),
    CONSTRAINT ck_label_extraction__products__ingredients_basis_val_c0bbedfb57 CHECK (basis_value > 0),
    CONSTRAINT ck_label_extraction__products__ingredients_basis_unit_enum CHECK (basis_unit IN ('1', '[AU]', '[Amb''a''1''U]', '[BAU]', '[arb''U]', '[CCID_50]', '[CFU]', 'Ci', 'd', '[D''ag''U]', 'dL', '[FFU]', '[FNU]', '{GC}', 'g', '[hp_C]', '{kp_C}', '[hp_M]', '[hp_Q]', '[hp_X]', 'h', '[iU]', 'kg', '[Lf]', 'L', 'uCi', 'ug', 'uL', 'umol', 'um', 'mCi', 'meq', 'mg', 'mL', 'mm', 'mmol', 'min', 'mol', 'mo', 'ng', 'nmol', '[NTU]', '[PFU]', '[PNU]', 's', 'cm2', '[TCID_50]', 'U', '[USP''U]', '{VP}', 'wk', 'a')),
    CONSTRAINT ck_label_extraction__products__ingredients_resolved__addec18160 CHECK (resolved_substance_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$')
);
COMMENT ON TABLE label_extraction__products__ingredients IS 'ExtractedProduct.ingredients: Active ingredients with strengths, in label order. An active ingredient as stated in label narrative: name, strength and the basis of the strength.';
COMMENT ON COLUMN label_extraction__products__ingredients.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label_extraction__products__ingredients.owner_iri IS 'The owning ExtractedProduct row (label_extraction__products.iri).';
COMMENT ON COLUMN label_extraction__products__ingredients.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN label_extraction__products__ingredients.substance_name IS 'Substance name exactly as the label states it.';
COMMENT ON COLUMN label_extraction__products__ingredients.strength_value IS 'Numeric strength.';
COMMENT ON COLUMN label_extraction__products__ingredients.strength_unit IS 'Unit of the strength.';
COMMENT ON COLUMN label_extraction__products__ingredients.basis_value IS 'Amount the strength refers to, for example 5 in ''per 5 mL''; 1 for per unit.';
COMMENT ON COLUMN label_extraction__products__ingredients.basis_unit IS 'Unit of the basis: mL in ''per 5 mL'', ''1'' for per tablet or capsule.';
COMMENT ON COLUMN label_extraction__products__ingredients.resolved_substance_iri IS 'The Substance this name resolves to in the reference graph.';

CREATE TABLE label_extraction__products__packages (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES label_extraction__products (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    ndc text NOT NULL,
    resolved_package_iri text REFERENCES packaged_product (iri) DEFERRABLE INITIALLY IMMEDIATE,
    registry_lists_product boolean,
    CONSTRAINT ck_label_extraction__products__packages_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_extraction__products__packages_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_label_extraction__products__packages_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_label_extraction__products__packages_ndc_charset CHECK (ndc !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_label_extraction__products__packages_ndc_pattern CHECK (ndc ~ '^([0-9]{4}-[0-9]{4}-[0-9]{2}|[0-9]{5}-[0-9]{3}-[0-9]{2}|[0-9]{5}-[0-9]{4}-[0-9])$'),
    CONSTRAINT ck_label_extraction__products__packages_resolved_pac_fb679e35d4 CHECK (resolved_package_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_label_extraction__products__packages_rule_listed__fac0d5f639 CHECK (registry_lists_product IS NULL OR registry_lists_product NOT IN (true) OR resolved_package_iri IS NOT NULL)
);
COMMENT ON TABLE label_extraction__products__packages IS 'ExtractedProduct.packages: Package NDCs the label lists for this product. A package NDC mentioned in label narrative (for example in How Supplied).';
COMMENT ON COLUMN label_extraction__products__packages.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN label_extraction__products__packages.owner_iri IS 'The owning ExtractedProduct row (label_extraction__products.iri).';
COMMENT ON COLUMN label_extraction__products__packages.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN label_extraction__products__packages.ndc IS 'Package NDC in 4-4-2, 5-3-2 or 5-4-1 form.';
COMMENT ON COLUMN label_extraction__products__packages.resolved_package_iri IS 'The PackagedProduct with this NDC in the reference graph.';
COMMENT ON COLUMN label_extraction__products__packages.registry_lists_product IS 'True when the registry knows this label''s products, so its packages must resolve.';

CREATE TABLE qms_user (
    iri text PRIMARY KEY,
    user_id text NOT NULL,
    name text NOT NULL,
    roles text[] NOT NULL DEFAULT '{}',
    CONSTRAINT ck_qms_user_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_qms_user_user_id_charset CHECK (user_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_qms_user_user_id_pattern CHECK (user_id ~ '^U-[0-9]{3}$'),
    CONSTRAINT ck_qms_user_name_charset CHECK (name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_qms_user_name_min_length CHECK (char_length(name) >= 1),
    CONSTRAINT ck_qms_user_name_max_length CHECK (char_length(name) <= 200),
    CONSTRAINT ck_qms_user_roles_enum CHECK (roles <@ ARRAY['operator', 'qa_reviewer', 'qa_approver', 'qualified_person', 'admin']::text[]),
    CONSTRAINT ck_qms_user_roles_min_count CHECK (cardinality(roles) >= 1),
    CONSTRAINT uq_qms_user_key UNIQUE (user_id)
);
COMMENT ON TABLE qms_user IS 'A person with an account in the quality management system.';
COMMENT ON COLUMN qms_user.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN qms_user.user_id IS 'Account ID.';
COMMENT ON COLUMN qms_user.name IS 'Full name.';
COMMENT ON COLUMN qms_user.roles IS 'The account''s roles. One of: operator, qa_reviewer, qa_approver, qualified_person, admin.';

CREATE TABLE batch (
    iri text PRIMARY KEY,
    batch_number text NOT NULL,
    product_iri text NOT NULL REFERENCES product (iri) DEFERRABLE INITIALLY IMMEDIATE,
    sterile boolean NOT NULL,
    status text NOT NULL,
    status_reason text,
    manufactured_on date NOT NULL,
    prepared_by_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approver_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    record_approved_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    released_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_batch_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_batch_batch_number_charset CHECK (batch_number !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_batch_batch_number_pattern CHECK (batch_number ~ '^B-[0-9]{5}$'),
    CONSTRAINT ck_batch_product_iri_pattern CHECK (product_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_batch_status_enum CHECK (status IN ('in_production', 'qa_review', 'on_hold', 'released', 'quarantined', 'rejected')),
    CONSTRAINT ck_batch_status_reason_charset CHECK (status_reason !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_batch_status_reason_min_length CHECK (char_length(status_reason) >= 1),
    CONSTRAINT ck_batch_status_reason_max_length CHECK (char_length(status_reason) <= 2000),
    CONSTRAINT ck_batch_prepared_by_iri_pattern CHECK (prepared_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_batch_approver_iri_pattern CHECK (approver_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_batch_record_approved_by_iri_pattern CHECK (record_approved_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_batch_released_by_iri_pattern CHECK (released_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_batch_key UNIQUE (batch_number)
);
COMMENT ON TABLE batch IS 'A manufactured batch (lot) of a product, with its disposition.';
COMMENT ON COLUMN batch.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN batch.batch_number IS 'Batch number.';
COMMENT ON COLUMN batch.product_iri IS 'The product made.';
COMMENT ON COLUMN batch.sterile IS 'Whether the product is a sterile product.';
COMMENT ON COLUMN batch.status IS 'Disposition status. One of: in_production, qa_review, on_hold, released, quarantined, rejected.';
COMMENT ON COLUMN batch.status_reason IS 'Why the batch is on hold, quarantined or rejected.';
COMMENT ON COLUMN batch.manufactured_on IS 'Date of manufacture.';
COMMENT ON COLUMN batch.prepared_by_iri IS 'Who prepared the executed batch record.';
COMMENT ON COLUMN batch.approver_iri IS 'The assigned approver.';
COMMENT ON COLUMN batch.record_approved_by_iri IS 'Who approved the batch record.';
COMMENT ON COLUMN batch.released_by_iri IS 'Who released the batch.';

CREATE TABLE deviation (
    iri text PRIMARY KEY,
    deviation_id text NOT NULL,
    batch_iri text NOT NULL REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    severity text NOT NULL,
    status text NOT NULL,
    description text NOT NULL,
    opened_by_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approver_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approved_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    root_cause text,
    root_cause_category text,
    impact_assessment text,
    severity_rationale text,
    closed_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_deviation_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_deviation_deviation_id_charset CHECK (deviation_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_deviation_deviation_id_pattern CHECK (deviation_id ~ '^DEV-[0-9]{5}$'),
    CONSTRAINT ck_deviation_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_deviation_severity_enum CHECK (severity IN ('minor', 'major', 'critical')),
    CONSTRAINT ck_deviation_status_enum CHECK (status IN ('open', 'closed')),
    CONSTRAINT ck_deviation_description_charset CHECK (description !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_deviation_description_min_length CHECK (char_length(description) >= 1),
    CONSTRAINT ck_deviation_description_max_length CHECK (char_length(description) <= 4000),
    CONSTRAINT ck_deviation_opened_by_iri_pattern CHECK (opened_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_deviation_approver_iri_pattern CHECK (approver_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_deviation_approved_by_iri_pattern CHECK (approved_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_deviation_root_cause_charset CHECK (root_cause !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_deviation_root_cause_min_length CHECK (char_length(root_cause) >= 1),
    CONSTRAINT ck_deviation_root_cause_max_length CHECK (char_length(root_cause) <= 4000),
    CONSTRAINT ck_deviation_root_cause_category_enum CHECK (root_cause_category IN ('human_error', 'equipment', 'material', 'method', 'environment', 'undetermined')),
    CONSTRAINT ck_deviation_impact_assessment_charset CHECK (impact_assessment !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_deviation_impact_assessment_min_length CHECK (char_length(impact_assessment) >= 1),
    CONSTRAINT ck_deviation_impact_assessment_max_length CHECK (char_length(impact_assessment) <= 4000),
    CONSTRAINT ck_deviation_severity_rationale_charset CHECK (severity_rationale !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_deviation_severity_rationale_min_length CHECK (char_length(severity_rationale) >= 1),
    CONSTRAINT ck_deviation_severity_rationale_max_length CHECK (char_length(severity_rationale) <= 4000),
    CONSTRAINT ck_deviation_closed_by_iri_pattern CHECK (closed_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_deviation_key UNIQUE (deviation_id)
);
COMMENT ON TABLE deviation IS 'A departure from an approved procedure or specification during manufacture of a batch.';
COMMENT ON COLUMN deviation.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN deviation.deviation_id IS 'Deviation number.';
COMMENT ON COLUMN deviation.batch_iri IS 'The batch affected.';
COMMENT ON COLUMN deviation.severity IS 'Classification. One of: minor, major, critical.';
COMMENT ON COLUMN deviation.status IS 'Open or closed. One of: open, closed.';
COMMENT ON COLUMN deviation.description IS 'What happened.';
COMMENT ON COLUMN deviation.opened_by_iri IS 'Who opened it.';
COMMENT ON COLUMN deviation.approver_iri IS 'The assigned approver.';
COMMENT ON COLUMN deviation.approved_by_iri IS 'Who approved the investigation report.';
COMMENT ON COLUMN deviation.root_cause IS 'The root cause found.';
COMMENT ON COLUMN deviation.root_cause_category IS 'The root cause''s category. One of: human_error, equipment, material, method, environment, undetermined.';
COMMENT ON COLUMN deviation.impact_assessment IS 'The assessed impact on product quality.';
COMMENT ON COLUMN deviation.severity_rationale IS 'Why the classification was changed.';
COMMENT ON COLUMN deviation.closed_by_iri IS 'Who closed it.';

CREATE TABLE oos_investigation (
    iri text PRIMARY KEY,
    oos_id text NOT NULL,
    batch_iri text NOT NULL REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    test_name text NOT NULL,
    result text NOT NULL,
    specification text NOT NULL,
    status text NOT NULL,
    opened_by_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approver_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approved_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    root_cause text,
    root_cause_category text,
    impact_assessment text,
    closed_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_oos_investigation_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_oos_investigation_oos_id_charset CHECK (oos_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_oos_id_pattern CHECK (oos_id ~ '^OOS-[0-9]{5}$'),
    CONSTRAINT ck_oos_investigation_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_oos_investigation_test_name_charset CHECK (test_name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_test_name_min_length CHECK (char_length(test_name) >= 1),
    CONSTRAINT ck_oos_investigation_test_name_max_length CHECK (char_length(test_name) <= 200),
    CONSTRAINT ck_oos_investigation_result_charset CHECK (result !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_result_min_length CHECK (char_length(result) >= 1),
    CONSTRAINT ck_oos_investigation_result_max_length CHECK (char_length(result) <= 2000),
    CONSTRAINT ck_oos_investigation_specification_charset CHECK (specification !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_specification_min_length CHECK (char_length(specification) >= 1),
    CONSTRAINT ck_oos_investigation_specification_max_length CHECK (char_length(specification) <= 500),
    CONSTRAINT ck_oos_investigation_status_enum CHECK (status IN ('open', 'closed')),
    CONSTRAINT ck_oos_investigation_opened_by_iri_pattern CHECK (opened_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_oos_investigation_approver_iri_pattern CHECK (approver_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_oos_investigation_approved_by_iri_pattern CHECK (approved_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_oos_investigation_root_cause_charset CHECK (root_cause !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_root_cause_min_length CHECK (char_length(root_cause) >= 1),
    CONSTRAINT ck_oos_investigation_root_cause_max_length CHECK (char_length(root_cause) <= 4000),
    CONSTRAINT ck_oos_investigation_root_cause_category_enum CHECK (root_cause_category IN ('human_error', 'equipment', 'material', 'method', 'environment', 'undetermined')),
    CONSTRAINT ck_oos_investigation_impact_assessment_charset CHECK (impact_assessment !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_oos_investigation_impact_assessment_min_length CHECK (char_length(impact_assessment) >= 1),
    CONSTRAINT ck_oos_investigation_impact_assessment_max_length CHECK (char_length(impact_assessment) <= 4000),
    CONSTRAINT ck_oos_investigation_closed_by_iri_pattern CHECK (closed_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_oos_investigation_key UNIQUE (oos_id)
);
COMMENT ON TABLE oos_investigation IS 'An investigation of an out-of-specification (OOS) test result on a batch.';
COMMENT ON COLUMN oos_investigation.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN oos_investigation.oos_id IS 'Investigation number.';
COMMENT ON COLUMN oos_investigation.batch_iri IS 'The batch tested.';
COMMENT ON COLUMN oos_investigation.test_name IS 'The test.';
COMMENT ON COLUMN oos_investigation.result IS 'The result.';
COMMENT ON COLUMN oos_investigation.specification IS 'The acceptance criterion.';
COMMENT ON COLUMN oos_investigation.status IS 'Open or closed. One of: open, closed.';
COMMENT ON COLUMN oos_investigation.opened_by_iri IS 'Who opened it.';
COMMENT ON COLUMN oos_investigation.approver_iri IS 'The assigned approver.';
COMMENT ON COLUMN oos_investigation.approved_by_iri IS 'Who approved the investigation report.';
COMMENT ON COLUMN oos_investigation.root_cause IS 'The root cause found.';
COMMENT ON COLUMN oos_investigation.root_cause_category IS 'The root cause''s category. One of: human_error, equipment, material, method, environment, undetermined.';
COMMENT ON COLUMN oos_investigation.impact_assessment IS 'The assessed impact on product quality.';
COMMENT ON COLUMN oos_investigation.closed_by_iri IS 'Who closed it.';

CREATE TABLE capa (
    iri text PRIMARY KEY,
    capa_id text NOT NULL,
    batch_iri text NOT NULL REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    deviation_iri text REFERENCES deviation (iri) DEFERRABLE INITIALLY IMMEDIATE,
    oos_iri text REFERENCES oos_investigation (iri) DEFERRABLE INITIALLY IMMEDIATE,
    status text NOT NULL,
    action text NOT NULL,
    owner_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approver_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    approved_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    effectiveness_check text,
    closed_by_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    CONSTRAINT ck_capa_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_capa_id_charset CHECK (capa_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_capa_capa_id_pattern CHECK (capa_id ~ '^CAPA-[0-9]{5}$'),
    CONSTRAINT ck_capa_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_deviation_iri_pattern CHECK (deviation_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_oos_iri_pattern CHECK (oos_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_status_enum CHECK (status IN ('open', 'closed')),
    CONSTRAINT ck_capa_action_charset CHECK (action !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_capa_action_min_length CHECK (char_length(action) >= 1),
    CONSTRAINT ck_capa_action_max_length CHECK (char_length(action) <= 4000),
    CONSTRAINT ck_capa_owner_iri_pattern CHECK (owner_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_approver_iri_pattern CHECK (approver_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_approved_by_iri_pattern CHECK (approved_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_capa_effectiveness_check_charset CHECK (effectiveness_check !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_capa_effectiveness_check_min_length CHECK (char_length(effectiveness_check) >= 1),
    CONSTRAINT ck_capa_effectiveness_check_max_length CHECK (char_length(effectiveness_check) <= 4000),
    CONSTRAINT ck_capa_closed_by_iri_pattern CHECK (closed_by_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_capa_key UNIQUE (capa_id)
);
COMMENT ON TABLE capa IS 'A corrective and preventive action (CAPA) raised for a batch.';
COMMENT ON COLUMN capa.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN capa.capa_id IS 'CAPA number.';
COMMENT ON COLUMN capa.batch_iri IS 'The batch it was raised for.';
COMMENT ON COLUMN capa.deviation_iri IS 'The deviation it addresses.';
COMMENT ON COLUMN capa.oos_iri IS 'The OOS investigation it addresses.';
COMMENT ON COLUMN capa.status IS 'Open or closed. One of: open, closed.';
COMMENT ON COLUMN capa.action IS 'The corrective or preventive action.';
COMMENT ON COLUMN capa.owner_iri IS 'Who owns the action.';
COMMENT ON COLUMN capa.approver_iri IS 'The assigned approver.';
COMMENT ON COLUMN capa.approved_by_iri IS 'Who approved the plan.';
COMMENT ON COLUMN capa.effectiveness_check IS 'How the action was shown to work.';
COMMENT ON COLUMN capa.closed_by_iri IS 'Who closed it.';

CREATE TABLE signature (
    iri text PRIMARY KEY,
    signature_id text NOT NULL,
    batch_iri text NOT NULL REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    signer_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    meaning text NOT NULL,
    signed_at timestamptz NOT NULL,
    CONSTRAINT ck_signature_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_signature_signature_id_charset CHECK (signature_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_signature_signature_id_pattern CHECK (signature_id ~ '^SIG-[0-9]{6}$'),
    CONSTRAINT ck_signature_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_signature_signer_iri_pattern CHECK (signer_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_signature_meaning_enum CHECK (meaning IN ('reviewed', 'approved_for_release', 'qp_certified')),
    CONSTRAINT uq_signature_key UNIQUE (signature_id)
);
COMMENT ON TABLE signature IS 'An electronic signature on a batch, with its meaning (21 CFR 11.50 and 11.70).';
COMMENT ON COLUMN signature.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN signature.signature_id IS 'Signature number.';
COMMENT ON COLUMN signature.batch_iri IS 'The batch signed.';
COMMENT ON COLUMN signature.signer_iri IS 'Who signed.';
COMMENT ON COLUMN signature.meaning IS 'What the signature means. One of: reviewed, approved_for_release, qp_certified.';
COMMENT ON COLUMN signature.signed_at IS 'When.';

CREATE TABLE comment (
    iri text PRIMARY KEY,
    comment_id text NOT NULL,
    batch_iri text NOT NULL REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    about text NOT NULL,
    author_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    kind text NOT NULL,
    text text NOT NULL,
    addressed_to_iri text REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    created_at timestamptz NOT NULL,
    CONSTRAINT ck_comment_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_comment_comment_id_charset CHECK (comment_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_comment_comment_id_pattern CHECK (comment_id ~ '^CMT-[0-9]{6}$'),
    CONSTRAINT ck_comment_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_comment_about_charset CHECK (about !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_comment_about_min_length CHECK (char_length(about) >= 1),
    CONSTRAINT ck_comment_about_max_length CHECK (char_length(about) <= 40),
    CONSTRAINT ck_comment_author_iri_pattern CHECK (author_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_comment_kind_enum CHECK (kind IN ('note', 'review_request')),
    CONSTRAINT ck_comment_text_charset CHECK (text !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_comment_text_min_length CHECK (char_length(text) >= 1),
    CONSTRAINT ck_comment_text_max_length CHECK (char_length(text) <= 4000),
    CONSTRAINT ck_comment_addressed_to_iri_pattern CHECK (addressed_to_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT uq_comment_key UNIQUE (comment_id)
);
COMMENT ON TABLE comment IS 'A comment on a batch or one of its records, or a request for a review.';
COMMENT ON COLUMN comment.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN comment.comment_id IS 'Comment number.';
COMMENT ON COLUMN comment.batch_iri IS 'The batch it concerns.';
COMMENT ON COLUMN comment.about IS 'The record it is about: the batch or one of its records.';
COMMENT ON COLUMN comment.author_iri IS 'Who wrote it.';
COMMENT ON COLUMN comment.kind IS 'Note or review request. One of: note, review_request.';
COMMENT ON COLUMN comment.text IS 'The comment.';
COMMENT ON COLUMN comment.addressed_to_iri IS 'For a review request, the person asked (none: QA in general).';
COMMENT ON COLUMN comment.created_at IS 'When.';

CREATE TABLE audit_event (
    iri text PRIMARY KEY,
    event_id text NOT NULL,
    actor_iri text NOT NULL REFERENCES qms_user (iri) DEFERRABLE INITIALLY IMMEDIATE,
    tool text NOT NULL,
    subject text NOT NULL,
    batch_iri text REFERENCES batch (iri) DEFERRABLE INITIALLY IMMEDIATE,
    detail text NOT NULL,
    at timestamptz NOT NULL,
    CONSTRAINT ck_audit_event_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_audit_event_event_id_charset CHECK (event_id !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_audit_event_event_id_pattern CHECK (event_id ~ '^EVT-[0-9]{7}$'),
    CONSTRAINT ck_audit_event_actor_iri_pattern CHECK (actor_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_audit_event_tool_charset CHECK (tool !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_audit_event_tool_pattern CHECK (tool ~ '^[a-z_]{1,40}$'),
    CONSTRAINT ck_audit_event_subject_charset CHECK (subject !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_audit_event_subject_min_length CHECK (char_length(subject) >= 1),
    CONSTRAINT ck_audit_event_subject_max_length CHECK (char_length(subject) <= 40),
    CONSTRAINT ck_audit_event_batch_iri_pattern CHECK (batch_iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_audit_event_detail_charset CHECK (detail !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_audit_event_detail_min_length CHECK (char_length(detail) >= 1),
    CONSTRAINT ck_audit_event_detail_max_length CHECK (char_length(detail) <= 8000),
    CONSTRAINT uq_audit_event_key UNIQUE (event_id)
);
COMMENT ON TABLE audit_event IS 'One entry of the audit trail: who changed what, when, and through which tool (21 CFR 11.10(e)).';
COMMENT ON COLUMN audit_event.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN audit_event.event_id IS 'Event number.';
COMMENT ON COLUMN audit_event.actor_iri IS 'Who made the change.';
COMMENT ON COLUMN audit_event.tool IS 'The tool or system function used.';
COMMENT ON COLUMN audit_event.subject IS 'The record changed.';
COMMENT ON COLUMN audit_event.batch_iri IS 'The batch the record belongs to.';
COMMENT ON COLUMN audit_event.detail IS 'What changed: field, old value, new value.';
COMMENT ON COLUMN audit_event.at IS 'When.';

CREATE TABLE assertion_extraction (
    iri text PRIMARY KEY,
    turn bigint NOT NULL,
    CONSTRAINT ck_assertion_extraction_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_assertion_extraction_turn_min_inclusive CHECK (turn >= 1),
    CONSTRAINT ck_assertion_extraction_turn_max_exclusive CHECK (turn < 1000000),
    CONSTRAINT uq_assertion_extraction_key UNIQUE (turn)
);
COMMENT ON TABLE assertion_extraction IS 'What an extractor read from one session turn: possibly nothing.';
COMMENT ON COLUMN assertion_extraction.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN assertion_extraction.turn IS 'The session turn read.';

CREATE TABLE assertion_extraction__assertions (
    iri text PRIMARY KEY,
    owner_iri text NOT NULL REFERENCES assertion_extraction (iri) ON DELETE CASCADE DEFERRABLE INITIALLY IMMEDIATE,
    position integer NOT NULL,
    kind text NOT NULL,
    entity_type text NOT NULL,
    entity text NOT NULL,
    entity_name text,
    attribute text NOT NULL,
    value text NOT NULL,
    valid_from date NOT NULL,
    told_by text NOT NULL,
    CONSTRAINT ck_assertion_extraction__assertions_iri_pattern CHECK (iri ~ '^https?://[A-Za-z0-9._~:/?#@!$&''()*+,;=%\-]+$'),
    CONSTRAINT ck_assertion_extraction__assertions_position_min_inclusive CHECK (position >= 0),
    CONSTRAINT uq_assertion_extraction__assertions_position UNIQUE (owner_iri, position),
    CONSTRAINT ck_assertion_extraction__assertions_kind_enum CHECK (kind IN ('assert', 'retract')),
    CONSTRAINT ck_assertion_extraction__assertions_entity_type_enum CHECK (entity_type IN ('label', 'recall', 'organization', 'batch', 'deviation', 'oos')),
    CONSTRAINT ck_assertion_extraction__assertions_entity_charset CHECK (entity !~ '[\x01-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_assertion_extraction__assertions_entity_pattern CHECK (entity ~ '^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|D-[0-9]{3,4}-[0-9]{4}|[0-9]{4,5}|B-[0-9]{5}|DEV-[0-9]{5}|OOS-[0-9]{5})$'),
    CONSTRAINT ck_assertion_extraction__assertions_entity_name_charset CHECK (entity_name !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_assertion_extraction__assertions_entity_name_min_length CHECK (char_length(entity_name) >= 1),
    CONSTRAINT ck_assertion_extraction__assertions_entity_name_max_length CHECK (char_length(entity_name) <= 300),
    CONSTRAINT ck_assertion_extraction__assertions_attribute_enum CHECK (attribute IN ('version', 'boxed_warning', 'contraindications', 'status', 'classification', 'name', 'batch')),
    CONSTRAINT ck_assertion_extraction__assertions_value_charset CHECK (value !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_assertion_extraction__assertions_value_min_length CHECK (char_length(value) >= 1),
    CONSTRAINT ck_assertion_extraction__assertions_value_max_length CHECK (char_length(value) <= 300),
    CONSTRAINT ck_assertion_extraction__assertions_told_by_charset CHECK (told_by !~ '[\x01-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]'),
    CONSTRAINT ck_assertion_extraction__assertions_told_by_min_length CHECK (char_length(told_by) >= 1),
    CONSTRAINT ck_assertion_extraction__assertions_told_by_max_length CHECK (char_length(told_by) <= 200)
);
COMMENT ON TABLE assertion_extraction__assertions IS 'AssertionExtraction.assertions: The facts the turn states or takes back; empty if none. One fact a turn states (or takes back): an entity''s attribute has a value from a date.';
COMMENT ON COLUMN assertion_extraction__assertions.iri IS 'Canonical identifier (IRI).';
COMMENT ON COLUMN assertion_extraction__assertions.owner_iri IS 'The owning AssertionExtraction row (assertion_extraction.iri).';
COMMENT ON COLUMN assertion_extraction__assertions.position IS 'Position in the owner''s list, from 0.';
COMMENT ON COLUMN assertion_extraction__assertions.kind IS 'assert: the turn states the fact; retract: the turn says an earlier statement was wrong. One of: assert, retract.';
COMMENT ON COLUMN assertion_extraction__assertions.entity_type IS 'The entity''s type. One of: label, recall, organization, batch, deviation, oos.';
COMMENT ON COLUMN assertion_extraction__assertions.entity IS 'The entity''s key: a label''s set ID, a recall number (D-1234-2021), a labeler code, a batch number (B-12345), a deviation (DEV-12345) or an OOS investigation (OOS-12345).';
COMMENT ON COLUMN assertion_extraction__assertions.entity_name IS 'How the turn names the entity (a product, a firm).';
COMMENT ON COLUMN assertion_extraction__assertions.attribute IS 'The attribute stated. One of: version, boxed_warning, contraindications, status, classification, name, batch.';
COMMENT ON COLUMN assertion_extraction__assertions.value IS 'The value (for a retraction: the value taken back).';
COMMENT ON COLUMN assertion_extraction__assertions.valid_from IS 'The date the value became true in the world (for a retraction: the retracted fact''s).';
COMMENT ON COLUMN assertion_extraction__assertions.told_by IS 'The person or system that stated it.';
