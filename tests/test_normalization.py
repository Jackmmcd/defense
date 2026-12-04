from backend.classification.classifier import classify
from backend.normalization.agencies import normalize_agency
from backend.normalization.companies import compatible_suffix, normalize_company_name


def test_boeing_variants_share_match_key():
    keys = {normalize_company_name(n).match_key for n in ["The Boeing Co.", "Boeing Company", "The Boeing Company"]}
    assert keys == {"BOEING"}
    a, b = normalize_company_name("The Boeing Co."), normalize_company_name("Boeing Company")
    assert a.normalized == b.normalized == "BOEING CO"


def test_different_legal_forms_not_merged():
    a, b = normalize_company_name("Acme Inc."), normalize_company_name("Acme LLC")
    assert a.match_key == b.match_key
    assert not compatible_suffix(a.suffix_class, b.suffix_class)


def test_joint_venture_detected_and_division_kept():
    assert normalize_company_name("Kappa/Sigma JV").is_joint_venture
    a = normalize_company_name("Raytheon Co., Integrated Defense Systems")
    assert a.match_key != normalize_company_name("Raytheon Co.").match_key


def test_l3_hyphen_preserved():
    assert normalize_company_name("L-3 Communications Corp.").normalized.startswith("L-3")


def test_agency_normalization():
    assert normalize_agency("ARMY").canonical_name == "Army"
    assert normalize_agency("U.S. SPECIAL OPERATIONS COMMAND").canonical_name == "U.S. Special Operations Command"
    unk = normalize_agency("DEFENSE WIDGET AGENCY")
    assert not unk.recognized and unk.agency_type == "unrecognized"


def test_classification_helicopter_sustainment():
    c = classify("engineering logistical support services for the H-47 Chinook helicopter", "H-47 Chinook", "helicopter")
    assert c.category == "Aircraft and Aviation"
    assert c.subcategory == "Helicopter Sustainment"
    assert "Maintenance and Sustainment" in c.secondary_categories


def test_classification_does_not_force_uncertain():
    c = classify("miscellaneous items")
    assert c.category == "Other / Unclassified"


def test_technology_tags():
    c = classify("research on machine learning and autonomous navigation for small unmanned aircraft systems")
    tags = {t for t, _ in c.tags}
    assert {"machine learning", "autonomy"} <= tags


def test_affiliation_parent_pattern():
    """'Anduril Federal, a Division of Anduril Industries Inc.' names its parent explicitly;
    'a Lockheed Martin Co.' does not state division/subsidiary and stays text only."""
    from backend.services.normalizer import _AFFILIATION_PARENT_RE
    m = _AFFILIATION_PARENT_RE.match("a Division of Anduril Industries Inc.")
    assert m and m.group("parent") == "Anduril Industries Inc."
    m = _AFFILIATION_PARENT_RE.match("a wholly owned subsidiary of The Boeing Co.")
    assert m and m.group("parent") == "Boeing Co."
    assert _AFFILIATION_PARENT_RE.match("a Lockheed Martin Co.") is None


def test_name_families():
    from backend.normalization.families import CompanyKey, family_links
    cos = [
        CompanyKey(1, "PALANTIR", False, 2), CompanyKey(2, "PALANTIR USG", False, 28),
        CompanyKey(3, "PALANTIR TECHNOLOGIES", False, 5),
        CompanyKey(10, "GENERAL DYNAMICS", False, 9), CompanyKey(11, "GENERAL DYNAMICS LAND SYSTEMS", False, 4),
        CompanyKey(12, "GENERAL ATOMICS", False, 3),
        CompanyKey(20, "GLOBAL", False, 1), CompanyKey(21, "GLOBAL LOGISTICS", False, 1), CompanyKey(22, "ACME GLOBAL", False, 1),
        CompanyKey(23, "XYZ GLOBAL", False, 1),
        CompanyKey(30, "PHOENIX", False, 1), CompanyKey(31, "PHOENIX DATA", False, 1),
        CompanyKey(40, "AGILE", False, 1), CompanyKey(41, "AGILE DEFENSE", False, 1),
        CompanyKey(50, "RAYTHEON", False, 1), CompanyKey(51, "RAYTHEON BAE", True, 1),
    ]
    links = family_links(cos, {}, places={"PHOENIX"}, generic=frozenset({"AGILE", "GENERAL"}))
    assert links[2][0] == 1 and links[3][0] == 1          # Palantir family
    assert links[11][0] == 10 and 12 not in links         # multi-word head; 'General' alone is generic
    assert 21 not in links                                # 'Global' appears inside names more than it starts them
    assert 31 not in links                                # place name
    assert 41 not in links                                # listed generic word
    assert 51 not in links                                # joint ventures stay separate


def test_name_family_alias_head():
    """After merging 'Palantir' into 'Palantir Technologies', the alias key still heads the family."""
    from backend.normalization.families import CompanyKey, family_links
    cos = [CompanyKey(3, "PALANTIR TECHNOLOGIES", False, 7), CompanyKey(2, "PALANTIR USG", False, 28)]
    links = family_links(cos, {3: {"PALANTIR", "PALANTIR TECHNOLOGIES"}}, places=set())
    assert links == {2: (3, "PALANTIR")}


def test_name_family_same_name_other_legal_form():
    from backend.normalization.families import CompanyKey, family_links
    cos = [CompanyKey(1, "BOEING", False, 1299), CompanyKey(2, "BOEING", False, 11), CompanyKey(3, "BOEING DEFENSE", False, 4)]
    links = family_links(cos, {}, places=set())
    assert links[2][0] == 1 and links[3][0] == 1 and 1 not in links


def test_patent_holders_merge_spellings():
    from backend.patents.holders import government_name, merge_holders
    navy = ["The United States of America, as represented by the Secretary of the Navy",
            "The Government of the United States of America, as represented by the Secretary of the Navy",
            "The United States of America, as represented by Secretary of the Navy"]
    assert {government_name(n) for n in navy} == {"US Navy"}
    assert government_name("United States of America as represented by the Secretary of the Air Force") == "US Air Force"
    rows = [{"name": n, "owner_type": "government", "n": 10} for n in navy] + [
        {"name": "Raytheon Company", "owner_type": "DoD contractor", "group_company_id": 7, "group_company_name": "Raytheon", "n": 5},
        {"name": "Raytheon Technologies Corporation", "owner_type": "DoD contractor", "group_company_id": 7,
         "group_company_name": "Raytheon", "n": 4},
        {"name": "THE TRUSTEES OF ACME UNIVERSITY", "owner_type": "university", "n": 3},
        {"name": "The Trustees of Acme University", "owner_type": "university", "n": 1}]
    out = merge_holders(rows, ("n",))
    assert [(r["name"], r["n"]) for r in out] == [("US Navy", 30), ("Raytheon", 9), ("The Trustees of Acme University", 4)]
