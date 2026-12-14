"""Unit tests for the technology lens rules (no database needed)."""
from backend.tech import taxonomy as tx
from backend.tech.build import _terms, classify_patent, contract_body


def _area(key):
    return {a.key: a for a in tx.areas()}[key]


def test_all_fourteen_nssts_areas_are_defined():
    assert len(tx.areas()) == 14
    assert len({a.key for a in tx.areas()}) == 14


def test_main_group_prefix_does_not_match_longer_group_numbers():
    ai = _area("ai_autonomy")
    assert tx.cpc_hit(ai.cpc, ["G06N3/08"]) == "G06N3/08"
    assert tx.cpc_hit(ai.cpc, ["G06N30/00"]) is None          # G06N3 must not swallow a G06N30 group
    assert tx.cpc_hit(_area("quantum").cpc, ["G06N10/40"]) == "G06N10/40"


def test_exclusions_remove_lookalike_phrases_only():
    q = _area("quantum")
    assert tx.text_hit(q, "a quantum dot display") is None
    assert tx.text_hit(q, "quantum dot sensor for quantum computing") is not None
    space = _area("space")
    assert tx.text_hit(space, "construction of a satellite fire station") is None
    assert tx.text_hit(space, "wideband satellite communications terminals") is not None
    assert tx.text_hit(_area("computing"), "lidar point cloud registration") is None
    assert tx.text_hit(_area("nuclear"), "a small modular reactor for forward bases") is not None
    assert tx.text_hit(_area("pnt"), "resilient navigation in GPS-denied environments") is not None


def test_contract_text_drops_awardee_and_contracting_office():
    raw = ("CyberCore Technologies, Elkridge, Maryland, has been awarded a $20,000,000 contract for engine spare parts. "
           "Work will be performed in Elkridge. The Air Force Research Laboratory Directed Energy Directorate, "
           "Kirtland Air Force Base, New Mexico, is the contracting activity.")
    body = contract_body(raw)
    assert "engine spare parts" in body
    assert "CyberCore" not in body and "Directed Energy" not in body
    assert tx.text_hit(_area("cyber"), body) is None
    assert tx.text_hit(_area("directed_energy"), body) is None


def test_contract_lead_sentence_is_kept_even_with_boilerplate_words():
    raw = "Acme Corp., Tucson, Arizona, is awarded a sole-source contract for hypersonic glide body testing."
    assert tx.text_hit(_area("hypersonics"), contract_body(raw)) is not None


def test_patent_classification_records_rule_and_first_cpc():
    areas, doms = classify_patent("Radar target tracking with a neural network", None,
                                  ["G01S13/72", "G06N3/08"], ["G01S13/72"])
    got = {a[0]: a for a in areas}
    assert got["sensing"][1] and got["sensing"][3]           # by CPC, and it is the first CPC
    assert got["ai_autonomy"][1] and got["ai_autonomy"][2] and not got["ai_autonomy"][3]
    assert doms == []


def test_rd_stage_reads_description_not_code_digit():
    assert tx.rd_stage("AC12", "NATIONAL DEFENSE R&D SERVICES; DEPARTMENT OF DEFENSE - MILITARY; APPLIED RESEARCH") == "Applied research"
    assert tx.rd_stage("AC64", "R&D- DEFENSE SYSTEM: ELECTRONICS/COMMUNICATION EQUIPMENT (ENGINEERING DEVELOPMENT)") == "Experimental development"
    assert tx.rd_stage("AC14", "NATIONAL DEFENSE R&D SERVICES; DEPARTMENT OF DEFENSE - MILITARY; R&D ADMINISTRATIVE EXPENSES") == "R&D support and facilities"
    assert tx.rd_stage("1940", "SMALL CRAFT") is None


def test_terms_skip_stopwords_and_contract_numbers():
    t = _terms("A method for counter-UAS directed energy weapon under contract N00024-17-C-5405")
    assert "directed energy weapon" in t and "counter-uas" in t
    assert not any("n00024" in x for x in t)
    assert "method" not in t and "contract" not in t


def test_nmf_separates_two_planted_topics():
    import numpy as np
    from backend.tech.themes import _matrix, label_terms, nmf, project
    vocab = ["radar", "antenna", "target tracking", "battery", "electrolyte", "fuel cell"]
    idx = {t: i for i, t in enumerate(vocab)}
    docs = [{"radar", "antenna", "target tracking"}] * 20 + [{"battery", "electrolyte", "fuel cell"}] * 20
    X = _matrix(docs, idx, np.ones(len(vocab), dtype=np.float32))
    W, H = nmf(X, 2, iterations=200)
    tops = sorted({label_terms(vocab, H[k], 3)[0][0] for k in range(2)})
    groups = [{"radar", "antenna", "target tracking"}, {"battery", "electrolyte", "fuel cell"}]
    assert all(any(t in g for t in tops) for g in groups)          # one theme per planted topic
    w = project(_matrix([{"radar", "antenna"}], idx, np.ones(6, dtype=np.float32)), H)
    k = int(w.argmax())
    assert label_terms(vocab, H[k], 3)[0][0] in groups[0]


def test_theme_labels_skip_nested_phrases():
    import numpy as np
    from backend.tech.themes import label_terms
    vocab = ["directed energy", "directed energy weapon", "laser", "beam"]
    got = [t for t, _ in label_terms(vocab, np.array([0.9, 0.8, 0.5, 0.1], dtype=np.float32), 3)]
    assert got == ["directed energy", "laser", "beam"]


def test_lookalike_exclusions_from_patent_precision_sample():
    cases = [
        ("sensing", "paintball loader with mechanism to prevent jamming", False),
        ("sensing", "radar jamming detection", True),
        ("hypersonics", "underwater glide bodies launched from a submarine", False),
        ("hypersonics", "hypersonic glide body", True),
        ("directed_energy", "a high power laser used for drilling a borehole", False),
        ("directed_energy", "high power laser weapon", True),
    ]
    for key, text, want in cases:
        assert bool(tx.text_hit(_area(key), text)) is want, (key, text)


def test_link_top_k_merge_keeps_best_across_chunks():
    import numpy as np
    from backend.tech.links import _merge_top
    s = np.full((2, 0), -1.0, dtype=np.float32)
    i = np.zeros((2, 0), dtype=np.int64)
    s, i = _merge_top(s, i, np.array([[0.1, 0.9, 0.3], [0.5, 0.0, 0.2]], dtype=np.float32), 0, 2)
    s, i = _merge_top(s, i, np.array([[0.95, 0.2], [0.1, 0.6]], dtype=np.float32), 3, 2)
    assert sorted(i[0].tolist()) == [1, 3] and sorted(i[1].tolist()) == [0, 4]


def _mission(key):
    return {m.key: m for m in tx.missions()}[key]


def test_nss_missions_match_and_skip_lookalikes():
    assert tx.text_hit(_mission("c5isr"), "command and control C2 node") is not None
    assert tx.text_hit(_mission("c5isr"), "Intermediates with C1-C2 alkyl at the C2 position") is None
    assert tx.text_hit(_mission("undersea"), "unmanned undersea vehicle for anti-submarine warfare") is not None
    assert tx.text_hit(_mission("undersea"), "a submarine cable repair ship") is None
    assert tx.text_hit(_mission("missile_defense"), "Golden Dome space-based interceptor") is not None
    assert tx.text_hit(_mission("low_cost_mass"), "counter-UAS system for drone swarms") is not None


def test_missions_defined_by_area_copy_the_area_match():
    from backend.tech.build import classify_missions
    areas, _ = classify_patent("Satellite constellation on-orbit servicing", None, ["B64G1/10"], ["B64G1/10"])
    got = {m[0] for m in classify_missions("Satellite constellation on-orbit servicing", ["B64G1/10"], areas)}
    assert "space" in got and "undersea" not in got


def test_mission_lookalikes_from_patent_sample():
    no = [("air", "Air-to-air heat exchanger for gas turbine engines"), ("air", "management of network congestion (CCA)"),
          ("c5isr", "transformed natural killer targeting cell"), ("c5isr", "rear aperture sight C2 for rifle"),
          ("missile_defense", "relational set operations with a data interceptor"), ("missile_defense", "anti-ballistic barrier for facilities"),
          ("low_cost_mass", "exhaustive swarming search using pheromone maps"), ("long_range_strike", "implement scabbard for a tomahawk")]
    yes = [("air", "air-to-air missile seeker"), ("missile_defense", "exo-atmospheric kill vehicle"),
           ("low_cost_mass", "UAV swarm control"), ("long_range_strike", "Tomahawk land-attack missile")]
    for k, t in no:
        assert tx.text_hit(_mission(k), t) is None, (k, t)
    for k, t in yes:
        assert tx.text_hit(_mission(k), t) is not None, (k, t)


def test_specifics_patent_owners_merge_regardless_of_order():
    """An unmatched spelling of a contractor joins the contractor's row even when it comes first, and government
    owners are one holder per service whatever the spelling."""
    import re
    from datetime import date
    from backend.tech.specifics import _one, owner_key
    t = {"key": "x", "name": "X", "area": "a", "_rx": re.compile("widget", re.I)}
    w = {"contract_recent": [2023, 2025], "contract_prior": [2020, 2022], "patent_recent": [2019, 2023],
         "patent_prior": [2014, 2018], "patent_complete_through": 2023, "contract_last_full_year": 2025}
    awards = []    # no award: the contractor row exists only through its matched patent
    def pat(doc, gid, gname, name, owner_type):
        key, nm = owner_key(gid, gname, name, owner_type)
        return {"doc_id": doc, "y": 2020, "title": "widget", "text": "widget", "key": key, "name": nm}
    patents = [pat("1", None, None, "ACME WIDGETS, INC.", "other US company"),
               pat("2", 7, "Acme Widgets", "Acme Widgets Inc", "DoD contractor"),
               pat("3", None, None, "The United States of America, as represented by the Secretary of the Navy", "government"),
               pat("4", None, None, "The Government of the United States of America, as represented by the Secretary of the Navy", "government")]
    out = _one(t, awards, list(reversed(patents)), w, {}), _one(t, awards, patents, w, {})
    for o in out:
        rows = {c["key"]: c for c in o["inventors"]}
        assert rows["c7"]["patents"] == 2 and "n:acme widgets" not in rows
        assert rows["n:us navy"]["patents"] == 2
