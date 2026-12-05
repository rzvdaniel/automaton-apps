"""Local IP-to-country lookup using a compact binary table built from CC0 RIR data."""

from __future__ import annotations

import bisect
import gzip
import ipaddress
import os
import struct
import urllib.request

RECORD = struct.Struct(">II2s")
SOURCE_URL = "https://raw.githubusercontent.com/sapics/ip-location-db/main/geo-whois-asn-country/geo-whois-asn-country-ipv4.csv"

COUNTRIES: dict[str, str] = {
    "AD": "Andorra", "AE": "United Arab Emirates", "AF": "Afghanistan", "AG": "Antigua and Barbuda",
    "AL": "Albania", "AM": "Armenia", "AO": "Angola", "AR": "Argentina", "AT": "Austria",
    "AU": "Australia", "AZ": "Azerbaijan", "BA": "Bosnia and Herzegovina", "BB": "Barbados",
    "BD": "Bangladesh", "BE": "Belgium", "BF": "Burkina Faso", "BG": "Bulgaria", "BH": "Bahrain",
    "BI": "Burundi", "BJ": "Benin", "BN": "Brunei", "BO": "Bolivia", "BR": "Brazil", "BS": "Bahamas",
    "BT": "Bhutan", "BW": "Botswana", "BY": "Belarus", "BZ": "Belize", "CA": "Canada",
    "CD": "DR Congo", "CF": "Central African Republic", "CG": "Congo", "CH": "Switzerland",
    "CI": "Cote d'Ivoire", "CL": "Chile", "CM": "Cameroon", "CN": "China", "CO": "Colombia",
    "CR": "Costa Rica", "CU": "Cuba", "CV": "Cabo Verde", "CY": "Cyprus", "CZ": "Czechia",
    "DE": "Germany", "DJ": "Djibouti", "DK": "Denmark", "DO": "Dominican Republic", "DZ": "Algeria",
    "EC": "Ecuador", "EE": "Estonia", "EG": "Egypt", "ER": "Eritrea", "ES": "Spain", "ET": "Ethiopia",
    "FI": "Finland", "FJ": "Fiji", "FR": "France", "GA": "Gabon", "GB": "United Kingdom",
    "GE": "Georgia", "GH": "Ghana", "GM": "Gambia", "GN": "Guinea", "GQ": "Equatorial Guinea",
    "GR": "Greece", "GT": "Guatemala", "GW": "Guinea-Bissau", "GY": "Guyana", "HK": "Hong Kong",
    "HN": "Honduras", "HR": "Croatia", "HT": "Haiti", "HU": "Hungary", "ID": "Indonesia",
    "IE": "Ireland", "IL": "Israel", "IN": "India", "IQ": "Iraq", "IR": "Iran", "IS": "Iceland",
    "IT": "Italy", "JM": "Jamaica", "JO": "Jordan", "JP": "Japan", "KE": "Kenya", "KG": "Kyrgyzstan",
    "KH": "Cambodia", "KP": "North Korea", "KR": "South Korea", "KW": "Kuwait", "KZ": "Kazakhstan",
    "LA": "Laos", "LB": "Lebanon", "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia",
    "LS": "Lesotho", "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia", "LY": "Libya",
    "MA": "Morocco", "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MG": "Madagascar",
    "MK": "North Macedonia", "ML": "Mali", "MM": "Myanmar", "MN": "Mongolia", "MO": "Macao",
    "MR": "Mauritania", "MT": "Malta", "MU": "Mauritius", "MV": "Maldives", "MW": "Malawi",
    "MX": "Mexico", "MY": "Malaysia", "MZ": "Mozambique", "NA": "Namibia", "NE": "Niger",
    "NG": "Nigeria", "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal",
    "NZ": "New Zealand", "OM": "Oman", "PA": "Panama", "PE": "Peru", "PG": "Papua New Guinea",
    "PH": "Philippines", "PK": "Pakistan", "PL": "Poland", "PR": "Puerto Rico", "PS": "Palestine",
    "PT": "Portugal", "PY": "Paraguay", "QA": "Qatar", "RO": "Romania", "RS": "Serbia",
    "RU": "Russia", "RW": "Rwanda", "SA": "Saudi Arabia", "SB": "Solomon Islands", "SC": "Seychelles",
    "SD": "Sudan", "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia", "SK": "Slovakia",
    "SL": "Sierra Leone", "SN": "Senegal", "SO": "Somalia", "SR": "Suriname", "SS": "South Sudan",
    "SV": "El Salvador", "SY": "Syria", "SZ": "Eswatini", "TD": "Chad", "TG": "Togo",
    "TH": "Thailand", "TJ": "Tajikistan", "TL": "Timor-Leste", "TM": "Turkmenistan", "TN": "Tunisia",
    "TR": "Turkey", "TT": "Trinidad and Tobago", "TW": "Taiwan", "TZ": "Tanzania", "UA": "Ukraine",
    "UG": "Uganda", "US": "United States", "UY": "Uruguay", "UZ": "Uzbekistan", "VE": "Venezuela",
    "VN": "Vietnam", "YE": "Yemen", "ZA": "South Africa", "ZM": "Zambia", "ZW": "Zimbabwe",
}


def country_name(code: str | None) -> str:
    if not code:
        return ""
    return COUNTRIES.get(code.upper(), code.upper())


class GeoIP:
    def __init__(self, starts: list[int], ends: list[int], codes: list[str]):
        self._starts = starts
        self._ends = ends
        self._codes = codes

    @classmethod
    def empty(cls) -> GeoIP:
        return cls([], [], [])

    @classmethod
    def load(cls, path: str) -> GeoIP:
        if not path or not os.path.isfile(path):
            return cls.empty()
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rb") as handle:
            data = handle.read()
        starts: list[int] = []
        ends: list[int] = []
        codes: list[str] = []
        for start, end, raw_code in RECORD.iter_unpack(data):
            starts.append(start)
            ends.append(end)
            codes.append(raw_code.decode("ascii", errors="ignore").upper())
        return cls(starts, ends, codes)

    def lookup(self, address: str) -> str | None:
        if not self._starts:
            return None
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return None
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not isinstance(ip, ipaddress.IPv4Address) or not ip.is_global:
            return None
        value = int(ip)
        idx = bisect.bisect_right(self._starts, value) - 1
        if idx >= 0 and value <= self._ends[idx]:
            return self._codes[idx] or None
        return None


def build_table(csv_lines, out_path: str) -> int:
    rows: list[tuple[int, int, bytes]] = []
    for raw in csv_lines:
        parts = raw.strip().split(",")
        if len(parts) < 3:
            continue
        code = parts[2].strip().upper()
        if len(code) != 2 or not code.isalpha():
            continue
        try:
            start = int(ipaddress.IPv4Address(parts[0].strip()))
            end = int(ipaddress.IPv4Address(parts[1].strip()))
        except ValueError:
            continue
        if start <= end:
            rows.append((start, end, code.encode("ascii")))
    rows.sort(key=lambda r: r[0])
    opener = gzip.open if out_path.endswith(".gz") else open
    with opener(out_path, "wb") as handle:
        for start, end, code in rows:
            handle.write(RECORD.pack(start, end, code))
    return len(rows)


def download_and_build(out_path: str, url: str = SOURCE_URL, timeout: float = 30) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "Automaton-Gate-Keeper-Build/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        lines = resp.read().decode("utf-8", errors="ignore").splitlines()
    return build_table(lines, out_path)


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "geoip-v4.bin.gz")
    count = download_and_build(target)
    print(f"Built {target} ({count} IPv4 ranges)")
