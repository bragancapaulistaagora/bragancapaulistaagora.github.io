#!/usr/bin/env python3
"""
Data collector for Bragança Paulista Agora.

Runs on GitHub Actions every 30 minutes and writes JSON files to data/.
Each source is independent: if one fails, the others still run and the last
good data is kept (with a "last_error" field so you can see what happened).

Sources:
  - Sabesp ........ Cantareira system level (Jaguari/Jacareí reservoirs)
  - ANP ........... fuel prices for each gas station in the city
  - INPE .......... wildfire hotspots within a 40 km radius
  - INMET ......... weather alerts covering the region
  - Google News ... local headlines (with a politics filter)
  - InfoDengue .... weekly dengue alert level and cases (Fiocruz/FGV)

Usage:
  python scripts/collect.py            # run every collector
  python scripts/collect.py fuel news  # run only the named ones
"""
import csv
import io
import json
import math
import os
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- config
CITY = "BRAGANCA PAULISTA"
LAT, LON = -22.9527, -46.5419
FIRE_RADIUS_KM = 40
# Area names used by INMET alerts that cover Bragança Paulista (lowercase, no accents)
INMET_AREAS = ["braganca paulista", "macro metropolitana paulista", "3507605"]
IBGE_CODE = "3507605"

TZ = timezone(timedelta(hours=-3))  # America/Sao_Paulo (no DST since 2019)
HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "..", "data")
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 BragancaPaulistaAgora/1.0")


# ---------------------------------------------------------------- helpers
def now():
    return datetime.now(TZ)


def fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def normalize(s):
    """Lowercase and strip accents, for text comparison."""
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


def to_number(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace("%", "").replace(",", ".").strip())
    except Exception:
        return None


def read_json(name, default=None):
    try:
        with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(name, obj):
    with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


# Unchanged data is rewritten (with a new updated_at) at most this often, so the
# workflow only commits and deploys when something actually changed.
HEARTBEAT_HOURS = 3


def content(data):
    """The data without its bookkeeping fields, to tell whether it really changed."""
    return {k: v for k, v in (data or {}).items() if k not in ("updated_at", "last_error")}


def run(filename, collector):
    """Run one collector; on failure keep the last good data."""
    previous = read_json(filename, {}) or {}
    try:
        data = collector()
        if (content(data) == content(previous) and "last_error" not in previous
                and updated_recently(filename, HEARTBEAT_HOURS)):
            print(f"[same]  {filename}")
            return
        data["updated_at"] = now().isoformat(timespec="minutes")
        write_json(filename, data)
        print(f"[ok]    {filename}")
    except Exception as e:  # noqa: BLE001
        error = str(e)
        # Keep the time of the first failure, so a source that stays down doesn't change the file
        if not previous.get("last_error", "").endswith(": " + error):
            previous["last_error"] = f"{now().isoformat(timespec='minutes')}: {error}"
            write_json(filename, previous)
        print(f"[error] {filename}: {error}", file=sys.stderr)


# ---------------------------------------------------------------- Sabesp
SABESP_API = "https://mananciais.sabesp.com.br/api/v4"
CANTAREIRA_ID = 64  # looked up by name below; this is only the fallback


def sabesp_get(path):
    body = json.loads(fetch(f"{SABESP_API}/{path}"))
    if isinstance(body, dict) and body.get("succeeded") is False:
        raise RuntimeError(f"Sabesp API error on {path}: {body.get('errors')}")
    return body.get("data") if isinstance(body, dict) else body


def cantareira_id():
    try:
        for system in sabesp_get("sistemas") or []:
            if normalize(system.get("name")) == "cantareira":
                return system["id"]
    except Exception:
        pass
    return CANTAREIRA_ID


def cantareira_on(day, system_id):
    """Daily summary of the Cantareira system for one date (YYYY-MM-DD), or None."""
    rows = sabesp_get(f"sistemas/dados/resumo-diario/{day}") or []
    return next((r for r in rows if r.get("idSistema") == system_id), None)


def collect_reservoir():
    """Cantareira system level (the Jaguari/Jacareí reservoirs sit in Bragança/Vargem)."""
    system_id = cantareira_id()
    latest = sabesp_get("dados/ultima-data")
    latest_day = (latest.get("data") if isinstance(latest, dict) else latest) or now().strftime("%Y-%m-%d")
    row = cantareira_on(latest_day, system_id)
    if not row or row.get("volumeUtilArmazenadoPorcentagem") is None:
        raise RuntimeError(f"no Cantareira data for {latest_day}")

    volume = to_number(row.get("volumeUtilArmazenadoPorcentagem"))
    result = {
        "reference_date": latest_day,
        "volume_pct": round(volume, 1),
        "change": to_number(row.get("variacaoVolumeUtil")),
        "rain_day_mm": to_number(row.get("chuva")),
        "rain_month_mm": to_number(row.get("chuvaAcumuladaNoMes")),
        "rain_month_avg_mm": to_number(row.get("chuvaMediaHistorica")),
        "raw": row,
    }

    # Daily history (up to 2 years) for the chart
    history = read_json("reservoir_history.json", {"series": []}) or {"series": []}
    series = {p["d"]: p["v"] for p in history.get("series", []) if "d" in p}
    if len(series) < 10:
        # First run: backfill one point per week for the past year
        start = datetime.strptime(latest_day, "%Y-%m-%d")
        for weeks_back in range(1, 53):
            day = (start - timedelta(weeks=weeks_back)).strftime("%Y-%m-%d")
            try:
                past = cantareira_on(day, system_id)
                if past and past.get("volumeUtilArmazenadoPorcentagem") is not None:
                    series[day] = round(to_number(past["volumeUtilArmazenadoPorcentagem"]), 1)
            except Exception:
                continue
    series[latest_day] = round(volume, 1)
    points = [{"d": d, "v": v} for d, v in sorted(series.items())][-730:]
    write_json("reservoir_history.json", {"series": points})
    return result


# ---------------------------------------------------------------- ANP
ANP_PAGE = ("https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/"
            "precos/levantamento-de-precos-de-combustiveis-ultimas-semanas-pesquisadas")
# Column header hints in the ANP spreadsheet (lowercase, no accents)
ANP_COLUMNS = {
    "city": ["munic"], "state": ["estado", "uf"], "product": ["produto"],
    "price": ["preco de revenda", "valor de venda", "preco"],
    "trade_name": ["fantasia"], "company": ["razao"], "street": ["endereco"],
    "number": ["numero"], "district": ["bairro"], "brand": ["bandeira"],
    "date": ["data da coleta", "data"],
}
PRODUCT_ORDER = ["GASOLINA", "GASOLINA ADITIVADA", "ETANOL", "DIESEL S10", "DIESEL S500", "GNV", "GLP"]
# ANP product names → the names the site expects
PRODUCT_ALIASES = {"GASOLINA COMUM": "GASOLINA", "DIESEL": "DIESEL S500"}


def collect_fuel():
    import openpyxl  # installed by the workflow

    html = fetch(ANP_PAGE).decode("utf-8", "ignore")
    links = re.findall(r'href="([^"]*revendas_lpc[^"]*\.xlsx)', html, flags=re.I)
    if not links:
        raise RuntimeError("per-station spreadsheet link not found on the ANP page")
    url = links[0]
    if url.startswith("/"):
        url = "https://www.gov.br" + url

    workbook = openpyxl.load_workbook(io.BytesIO(fetch(url, timeout=180)), read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    columns, stations = None, []
    for row in sheet.iter_rows(values_only=True):
        if columns is None:  # skip title rows until the header shows up
            headers = [normalize(x) for x in row]
            if any("munic" in h for h in headers) and any("produto" in h for h in headers):
                columns = {}
                for i, h in enumerate(headers):
                    for key, hints in ANP_COLUMNS.items():
                        if key not in columns and any(hint in h for hint in hints):
                            columns[key] = i
            continue

        def cell(key):
            i = columns.get(key)
            return row[i] if i is not None and i < len(row) else None

        if normalize(cell("city")) != normalize(CITY):
            continue
        if "state" in columns and normalize(cell("state")) not in ("sp", "sao paulo"):
            continue
        price = to_number(cell("price"))
        if not price:
            continue
        date = cell("date")
        stations.append({
            "product": PRODUCT_ALIASES.get(str(cell("product") or "").strip().upper(),
                                           str(cell("product") or "").strip().upper()),
            "price": round(price, 3),
            "name": str(cell("trade_name") or cell("company") or "Posto").strip().title(),
            "address": " ".join(str(x) for x in [cell("street"), cell("number")] if x).title(),
            "district": str(cell("district") or "").title(),
            "brand": str(cell("brand") or "").title(),
            "date": date.strftime("%d/%m") if hasattr(date, "strftime") else str(date or ""),
        })
    if columns is None:
        raise RuntimeError("ANP spreadsheet header not recognized")
    if not stations:
        raise RuntimeError("no Bragança Paulista stations in this week's spreadsheet")

    by_product = {}
    for s in stations:
        by_product.setdefault(s["product"], []).append(s)
    products = []
    for product, items in by_product.items():
        items.sort(key=lambda s: s["price"])
        prices = [s["price"] for s in items]
        products.append({
            "product": product,
            "avg": round(sum(prices) / len(prices), 3),
            "min": prices[0], "max": prices[-1], "count": len(prices),
            "stations": items,
        })
    products.sort(key=lambda p: PRODUCT_ORDER.index(p["product"]) if p["product"] in PRODUCT_ORDER else 99)

    m = re.search(r"(\d{4})_(\d{2})_(\d{2})-(\d{4})_(\d{2})_(\d{2})", url)
    week = f"{m.group(3)}/{m.group(2)} a {m.group(6)}/{m.group(5)}/{m.group(4)}" if m else ""
    return {"week": week, "source": url, "products": products}


# ---------------------------------------------------------------- INPE
def distance_km(lat1, lon1, lat2, lon2):
    r = 6371
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def collect_fires():
    fires, files_read = [], 0
    for days_back in (0, 1):
        day = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y%m%d")
        url = f"https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/diario/Brasil/focos_diario_br_{day}.csv"
        try:
            text = fetch(url, timeout=120).decode("utf-8", "ignore")
        except Exception:
            continue
        files_read += 1
        for row in csv.DictReader(io.StringIO(text)):
            r = {normalize(k): v for k, v in row.items()}
            lat = to_number(r.get("lat") or r.get("latitude"))
            lon = to_number(r.get("lon") or r.get("longitude"))
            if lat is None or lon is None:
                continue
            km = distance_km(LAT, LON, lat, lon)
            if km <= FIRE_RADIUS_KM:
                fires.append({
                    "lat": lat, "lon": lon, "km": round(km, 1),
                    "city": (r.get("municipio") or "").title(),
                    "detected_utc": r.get("data_hora_gmt") or r.get("datahora") or "",
                    "satellite": r.get("satelite") or "",
                })
    if files_read == 0:
        raise RuntimeError("INPE files unavailable")

    # Drop duplicates (same spot and hour) and sort by distance
    seen, unique = set(), []
    for f in sorted(fires, key=lambda x: x["km"]):
        key = (round(f["lat"], 3), round(f["lon"], 3), f["detected_utc"][:13])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return {"radius_km": FIRE_RADIUS_KM, "total": len(unique), "fires": unique[:100]}


# ---------------------------------------------------------------- INMET
def parse_inmet_time(text):
    return datetime.fromisoformat(text.replace(" ", "T")[:19]).replace(tzinfo=TZ)


def is_active(start, end):
    try:
        return parse_inmet_time(start) <= now() <= parse_inmet_time(end)
    except Exception:
        return True  # unknown dates: show it rather than hide a warning


def collect_alerts():
    root = ET.fromstring(fetch("https://apiprevmet3.inmet.gov.br/avisos/rss"))
    alerts = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        description_html = item.findtext("description") or ""
        if not any(area in normalize(re.sub(r"<[^>]+>", " ", description_html)) for area in INMET_AREAS):
            continue
        # The description is an HTML table of label/value pairs
        cells = [re.sub(r"<[^>]+>", "", c).strip()
                 for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", description_html, flags=re.S | re.I)]
        fields = {normalize(cells[i]): cells[i + 1] for i in range(0, len(cells) - 1, 2)}
        start, end = fields.get("inicio", ""), fields.get("fim", "")
        if not is_active(start, end):
            continue  # expired, or only starts on a later day
        severity = normalize(title)
        if "grande" in severity:
            level = "severe"        # "Grande Perigo"
        elif "perigo" in severity and "perigo potencial" not in severity:
            level = "danger"        # "Perigo"
        else:
            level = "potential"     # "Perigo Potencial"
        alerts.append({
            "title": title,
            "event": fields.get("evento", ""),
            "start": start,
            "end": end,
            "description": fields.get("descricao", ""),
            "level": level,
            "link": (item.findtext("link") or "").strip(),
        })
    # INMET often repeats the same warning; keep one per event and level
    unique = {}
    for a in alerts:
        unique.setdefault((normalize(a["event"]), a["level"]), a)
    order = {"severe": 0, "danger": 1, "potential": 2}
    return {"alerts": sorted(unique.values(), key=lambda a: order[a["level"]])}


# ---------------------------------------------------------------- Google News
# Headlines containing any of these terms are skipped (the site has no politics).
# They are matched as whole words, lowercase and without accents. Edit freely.
POLITICAL_TERMS = [
    "prefeito", "prefeita", "vice-prefeito", "vereador", "vereadora", "vereadores", "camara municipal",
    "eleicao", "eleicoes", "eleitoral", "candidato", "candidata", "candidatura", "partido",
    "deputado", "deputada", "senador", "senadora", "governador", "governadora", "presidente lula",
    "lula", "bolsonaro", "tarcisio", "politica", "politico", "politicos", "cpi", "impeachment",
    "cassacao", "stf", "congresso", "ministro", "ministra", "pt", "pl", "psdb", "mdb", "psol",
    "uniao brasil", "republicanos", "psd", "podemos", "tse", "tre", "voto", "votacao", "mandato",
]
POLITICAL_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in POLITICAL_TERMS) + r")\b")


def collect_news():
    url = ("https://news.google.com/rss/search?q=%22Bragan%C3%A7a+Paulista%22+when:7d"
           "&hl=pt-BR&gl=BR&ceid=BR:pt-419")
    root = ET.fromstring(fetch(url))
    items, seen = [], set()
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        source = (it.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        if POLITICAL_RE.search(normalize(title)):
            continue
        key = normalize(title)[:60]
        if key in seen:
            continue
        seen.add(key)
        date = it.findtext("pubDate") or ""
        try:
            date = (datetime.strptime(date, "%a, %d %b %Y %H:%M:%S %Z")
                    .replace(tzinfo=timezone.utc).astimezone(TZ).isoformat())
        except Exception:
            pass
        items.append({"title": title, "source": source, "link": it.findtext("link") or "", "date": date})
    items.sort(key=lambda x: x["date"], reverse=True)
    return {"news": items[:15]}


# ---------------------------------------------------------------- InfoDengue
DENGUE_WEEKS = 16  # weeks of history shown in the chart


def collect_dengue():
    year = now().year
    # The API returns every epidemiological week between (ey_start, ew_start) and (ey_end, ew_end)
    url = ("https://info.dengue.mat.br/api/alertcity?disease=dengue&format=json"
           f"&geocode={IBGE_CODE}&ew_start=1&ew_end=53&ey_start={year - 1}&ey_end={year}")
    rows = json.loads(fetch(url))
    if not rows:
        raise RuntimeError("InfoDengue returned no weeks")
    rows.sort(key=lambda r: r["SE"])
    weeks = [{
        "week": r["SE"],  # YYYYWW
        "start": datetime.fromtimestamp(r["data_iniSE"] / 1000, timezone.utc).date().isoformat(),
        "cases": int(r.get("casos") or 0),          # notified so far (recent weeks are still incomplete)
        "estimated": round(r.get("casos_est") or 0),  # nowcast that accounts for reporting delay
        "level": int(r.get("nivel") or 1),          # 1 green, 2 yellow, 3 orange, 4 red
        "per_100k": round(r.get("p_inc100k") or 0, 1),
        "rt": round(r["Rt"], 2) if r.get("Rt") is not None else None,
    } for r in rows][-DENGUE_WEEKS:]
    last = rows[-1]
    return {
        "disease": "dengue",
        "weeks": weeks,
        "year": int(str(last["SE"])[:4]),
        "year_total": int(last.get("notif_accum_year") or 0),
        "population": int(float(last.get("pop") or 0)),
        "climate_favorable": bool(last.get("receptivo")),
        "transmission": bool(last.get("transmissao")),
    }


# ---------------------------------------------------------------- main
COLLECTORS = {
    "reservoir": ("reservoir.json", collect_reservoir),
    "fuel": ("fuel.json", collect_fuel),
    "fires": ("fires.json", collect_fires),
    "alerts": ("alerts.json", collect_alerts),
    "news": ("news.json", collect_news),
    "dengue": ("dengue.json", collect_dengue),
}
# ANP and InfoDengue publish once a week, so download them only every few hours
MIN_INTERVAL_HOURS = {"fuel": 12, "dengue": 6}


def updated_recently(filename, hours):
    data = read_json(filename, {}) or {}
    if "last_error" in data or not data.get("updated_at"):
        return False
    try:
        return now() - datetime.fromisoformat(data["updated_at"]) < timedelta(hours=hours)
    except Exception:
        return False


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    only = set(sys.argv[1:])
    for name, (filename, collector) in COLLECTORS.items():
        if only and name not in only:
            continue
        if not only and name in MIN_INTERVAL_HOURS and updated_recently(filename, MIN_INTERVAL_HOURS[name]):
            print(f"[skip]  {filename} (updated recently)")
            continue
        run(filename, collector)
