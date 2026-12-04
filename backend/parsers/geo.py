"""Geographic reference data used to anchor "Company, City, State" parsing."""
from __future__ import annotations

US_STATES = {
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut",
    "Delaware", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa",
    "Kansas", "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan",
    "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire",
    "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota",
    "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington", "West Virginia",
    "Wisconsin", "Wyoming", "District of Columbia",
}

US_TERRITORIES = {"Puerto Rico", "Guam", "U.S. Virgin Islands", "American Samoa", "Northern Mariana Islands"}

# Abbreviations occasionally used instead of AP-style full names.
STATE_ABBREVIATIONS = {
    "Ala.": "Alabama", "Ariz.": "Arizona", "Ark.": "Arkansas", "Calif.": "California",
    "Colo.": "Colorado", "Conn.": "Connecticut", "Del.": "Delaware", "Fla.": "Florida",
    "Ga.": "Georgia", "Ill.": "Illinois", "Ind.": "Indiana", "Kan.": "Kansas", "Ky.": "Kentucky",
    "La.": "Louisiana", "Md.": "Maryland", "Mass.": "Massachusetts", "Mich.": "Michigan",
    "Minn.": "Minnesota", "Miss.": "Mississippi", "Mo.": "Missouri", "Mont.": "Montana",
    "Neb.": "Nebraska", "Nev.": "Nevada", "N.H.": "New Hampshire", "N.J.": "New Jersey",
    "N.M.": "New Mexico", "N.Y.": "New York", "N.C.": "North Carolina", "N.D.": "North Dakota",
    "Okla.": "Oklahoma", "Ore.": "Oregon", "Pa.": "Pennsylvania", "R.I.": "Rhode Island",
    "S.C.": "South Carolina", "S.D.": "South Dakota", "Tenn.": "Tennessee", "Va.": "Virginia",
    "Vt.": "Vermont", "Wash.": "Washington", "W.Va.": "West Virginia", "Wis.": "Wisconsin",
    "Wyo.": "Wyoming", "D.C.": "District of Columbia", "DC": "District of Columbia",
}

COUNTRIES = {
    "Afghanistan", "Australia", "Austria", "Bahrain", "Belgium", "Brazil", "Bulgaria", "Canada",
    "Colombia", "Czech Republic", "Denmark", "Djibouti", "Egypt", "Estonia", "Finland", "France",
    "Germany", "Greece", "Hungary", "India", "Iraq", "Ireland", "Israel", "Italy", "Japan",
    "Jordan", "Kenya", "Kosovo", "Kuwait", "Latvia", "Lithuania", "Luxembourg", "Mexico",
    "Netherlands", "the Netherlands", "New Zealand", "Norway", "Oman", "Pakistan", "Philippines",
    "Poland", "Portugal", "Qatar", "Romania", "Saudi Arabia", "Singapore", "Slovakia", "South Korea",
    "Republic of Korea", "Korea", "Spain", "Sweden", "Switzerland", "Taiwan", "Thailand", "Turkey",
    "Ukraine", "United Arab Emirates", "United Kingdom", "England", "Scotland", "Wales",
    "Northern Ireland", "Bosnia and Herzegovina", "Croatia", "Cyprus", "Georgia (country)",
    "Honduras", "Iceland", "Malaysia", "Morocco", "Peru", "Serbia", "Slovenia", "South Africa",
    "Tunisia", "Vietnam", "Chile", "Argentina", "Indonesia", "Bangladesh", "Greenland",
}

# Values that occupy the "state" slot but are not states (e.g. Washington, D.C.).
_ALL_REGIONS = {s.lower(): s for s in US_STATES | US_TERRITORIES}
_ALL_COUNTRIES = {c.lower(): c for c in COUNTRIES}


def classify_region(token: str) -> tuple[str | None, str | None]:
    """Return (state, country) when `token` names a US state/territory or a country."""
    t = token.strip().strip(".").strip()
    raw = token.strip()
    if raw in STATE_ABBREVIATIONS:
        return STATE_ABBREVIATIONS[raw], "United States"
    if t + "." in STATE_ABBREVIATIONS:
        return STATE_ABBREVIATIONS[t + "."], "United States"
    low = t.lower()
    if low in _ALL_REGIONS:
        return _ALL_REGIONS[low], "United States"
    if low in _ALL_COUNTRIES:
        name = _ALL_COUNTRIES[low]
        return None, "Netherlands" if name == "the Netherlands" else name
    return None, None


def is_region(token: str) -> bool:
    s, c = classify_region(token)
    return bool(s or c)
