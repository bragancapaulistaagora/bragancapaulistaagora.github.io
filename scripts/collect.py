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
  - Sympla ........ shows and paid events listed in the city
  - IngressoMaster  shows and paid events in the city (mostly at the Casa de Cultura)
  - Prefeitura .... free events announced on the city hall website
  - Querido Diário  public job contests (concursos) in the city's official gazette
  - Prefeitura .... public health units: clinics and UPAs, with phones and opening hours
  - Open-Meteo .... 7-day forecast, for the static previsao.html page, and the full forecast
                    (weather.json), used by index.html when Open-Meteo refuses the visitor
                    (the main page fetches the weather itself, in the browser)

Usage:
  python scripts/collect.py            # run every collector
  python scripts/collect.py fuel news  # run only the named ones
"""
import csv
import html
import io
import json
import math
import os
import re
import sys
import unicodedata
import urllib.parse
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


def fetch(url, timeout=60, limit=None):
    """Download a page; with a limit, only its first bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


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
    # Exact point one year back, for the "same time last year" comparison
    year_ago = datetime.strptime(latest_day, "%Y-%m-%d") - timedelta(days=365)
    if not any(abs((datetime.strptime(d, "%Y-%m-%d") - year_ago).days) <= 1 for d in series):
        try:
            past = cantareira_on(year_ago.strftime("%Y-%m-%d"), system_id)
            if past and past.get("volumeUtilArmazenadoPorcentagem") is not None:
                series[year_ago.strftime("%Y-%m-%d")] = round(to_number(past["volumeUtilArmazenadoPorcentagem"]), 1)
        except Exception:
            pass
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


def anp_week(url):
    m = re.search(r"(\d{4})_(\d{2})_(\d{2})-(\d{4})_(\d{2})_(\d{2})", url)
    return f"{m.group(3)}/{m.group(2)} a {m.group(6)}/{m.group(5)}/{m.group(4)}" if m else ""


def collect_fuel():
    page = fetch(ANP_PAGE).decode("utf-8", "ignore")
    links = []
    for link in re.findall(r'href="([^"]*revendas_lpc[^"]*\.xlsx)', page, flags=re.I):
        link = "https://www.gov.br" + link if link.startswith("/") else link
        if link not in links:
            links.append(link)
    if not links:
        raise RuntimeError("per-station spreadsheet link not found on the ANP page")
    url = links[0]
    week = anp_week(url)
    products = fuel_products(url)

    # Previous survey, to show how the city average moved since last week
    previous = read_json("fuel.json", {}) or {}
    prev_week, prev_products = None, None
    if previous.get("week") and previous.get("week") != week and previous.get("products"):
        prev_week, prev_products = previous["week"], previous["products"]
    elif previous.get("week") == week and previous.get("prev_week"):
        prev_week = previous["prev_week"]
        prev_products = [{"product": p["product"], "avg": p["prev_avg"], "min": p.get("prev_min")}
                         for p in previous.get("products", []) if p.get("prev_avg") is not None]
    elif len(links) > 1:
        try:
            prev_week, prev_products = anp_week(links[1]), fuel_products(links[1])
        except Exception:
            pass
    result = {"week": week, "source": url, "products": products}
    if prev_products:
        before = {PRODUCT_ALIASES.get(p["product"], p["product"]): p for p in prev_products}
        for p in products:
            if p["product"] in before:
                p["prev_avg"] = before[p["product"]]["avg"]
                p["prev_min"] = before[p["product"]].get("min")
        result["prev_week"] = prev_week
    return result


def fuel_products(url):
    """Per-product prices for the city's stations in one ANP spreadsheet."""
    import openpyxl  # installed by the workflow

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
    return products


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


# Rain, storm, hail and wind warnings describe the same weather: shown as one event
STORM_WORDS = ("tempestade", "chuva", "granizo", "vendaval")


def alert_group(event):
    e = normalize(event)
    return "tempestade" if any(w in e for w in STORM_WORDS) else e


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
    # INMET often repeats a warning, publishes the same storm at two grades at once ("Perigo Potencial"
    # and "Perigo"), and issues "Chuvas Intensas" alongside a "Tempestade" that already covers the rain:
    # keep only the most serious one per event, counting the rain/storm events as one
    order = {"severe": 0, "danger": 1, "potential": 2}
    unique = {}
    for a in sorted(alerts, key=lambda a: (order[a["level"]], "tempestade" not in normalize(a["event"]))):
        unique.setdefault(alert_group(a["event"]), a)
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


# ---------------------------------------------------------------- events (Sympla + IngressoMaster + Prefeitura)
SYMPLA_URL = "https://www.sympla.com.br/eventos?city=braganca-paulista-sp"
PREFEITURA = "https://www.braganca.sp.gov.br"
PREFEITURA_TAGS = {"cultural", "esportivo"}  # skip education and health posts (mostly services)
MONTHS = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
          "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}
MONTH_WORDS = "janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"


def text_of(fragment):
    return html.unescape(re.sub(r"<[^>]+>|<!-- -->", "", fragment)).replace("\xa0", " ").strip()


def make_date(day, month, year, ref):
    """A date from day/month; without a year, the next occurrence after ref (allowing 60 days back)."""
    if year:
        return datetime(int(year), month, int(day)).date()
    d = datetime(ref.year, month, int(day)).date()
    return d if d >= ref - timedelta(days=60) else datetime(ref.year + 1, month, int(day)).date()


def parse_sympla_when(text, today):
    """'Sáb, 19 dez · 21h', '16 a 17 jan 2027', '31 dez 2026 a 3 jan 2027' -> (start, end, time)."""
    when, _, hour = normalize(text).partition("·")
    when = re.sub(r"^[a-z]+,\s*", "", when.strip())
    m = re.match(r"(\d{1,2})(?:\s+([a-z]{3})\w*)?(?:\s+(\d{4}))?"
                 r"(?:\s+a\s+(\d{1,2})\s+([a-z]{3})\w*(?:\s+(\d{4}))?)?$", when)
    if not m:
        return None, None, None
    d1, m1, y1, d2, m2, y2 = m.groups()
    m1 = m1 or m2
    if m1 not in MONTHS:
        return None, None, None
    start = make_date(d1, MONTHS[m1], y1 or (y2 if not d2 or (m2 and MONTHS[m2] >= MONTHS[m1]) else None), today)
    end = start
    if d2:
        end = make_date(d2, MONTHS[m2], y2, start)
        if end < start:
            end = make_date(d2, MONTHS[m2], start.year + 1, start)
    t = re.search(r"(\d{1,2})h(\d{2})?", hour)
    time = f"{int(t.group(1)):02d}:{t.group(2) or '00'}" if t else None
    return start, end, time


def collect_sympla(today):
    page = fetch(SYMPLA_URL).decode("utf-8", "ignore")
    cards = re.findall(r'<article[^>]*data-testid="event-card".*?</article>', page, re.S)
    if not cards:
        raise RuntimeError("no event cards on the Sympla page")
    events = []
    for card in cards:
        title = re.search(r'<h3[^>]*>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
        lines = [text_of(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", card, re.S)]
        if not title or not lines:
            continue
        start, end, time = parse_sympla_when(lines[0], today)
        if not start:
            continue
        rest = " ".join(lines[1:])
        price = re.search(r"R\$\s*([\d.]+,\d{2})", rest)
        events.append({
            "source": "sympla",
            "name": text_of(title.group(2)),
            "link": title.group(1).split("?")[0],
            "start": start.isoformat(), "end": end.isoformat(), "time": time,
            "price": to_number(price.group(1).replace(".", "")) if price else None,
            "free": "gratis" in normalize(rest),
        })
    return events


INGRESSOMASTER = "https://ingressomaster.com"
INGRESSOMASTER_HEAD = 150_000  # bytes: the event data sits near the top of a page of over 1 MB


def event_data(page):
    """The schema.org Event block of a page, or None."""
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Event":
            return data
    return None


def collect_ingressomaster(today):
    """The site has no list by city: read each event page in its sitemap and keep the ones here."""
    sitemap = fetch(INGRESSOMASTER + "/sitemap.xml").decode("utf-8", "ignore")
    links = sorted(set(re.findall(r"<loc>\s*(" + re.escape(INGRESSOMASTER) + r"/\d+/[^<\s]*)", sitemap)))
    if not links:
        raise RuntimeError("no events in the IngressoMaster sitemap")
    previous = {ev.get("link"): ev for ev in (read_json("events.json", {}) or {}).get("events", [])}
    events, read, failed = [], 0, 0
    for link in links:
        try:
            data = event_data(fetch(link, timeout=20, limit=INGRESSOMASTER_HEAD).decode("utf-8", "ignore"))
            if not data:
                continue
            read += 1
            place = data.get("location") or {}
            if (normalize((place.get("address") or {}).get("addressLocality")) != normalize(CITY)
                    or "Cancelled" in (data.get("eventStatus") or "")):
                continue
            start = datetime.fromisoformat(data["startDate"])
            events.append({
                "source": "ingressomaster",
                "name": html.unescape(data["name"]).strip(),
                "link": link,
                "start": start.date().isoformat(),
                "end": max(start.date().isoformat(), (data.get("endDate") or "")[:10]),
                "time": start.strftime("%H:%M") if "T" in data["startDate"] else None,
                "place": html.unescape(place.get("name") or "").strip(),
                "price": None,  # the one in the page data is not always the lowest
                "free": False,
            })
        except Exception as e:  # one bad page: keep what we knew about that event
            failed += 1
            if failed == 5:  # the site is down or refusing us: don't wait for every page
                raise RuntimeError(f"IngressoMaster pages keep failing: {e}")
            if link in previous:
                events.append(previous[link])
    if not read:
        raise RuntimeError("no event data on the IngressoMaster pages")
    return events


def dates_in_text(text, ref):
    """Dates in a text: 'dia 18 de dezembro', 'de 12 a 18 de dezembro', 'dias 5 e 12 de dezembro'.
    Returns (dates, end_dates): end_dates come from 'até 28 de fevereiro' or 'até o fim de dezembro'."""
    text = normalize(text)
    dates, ends = [], []
    pattern = r"(\bate\s+(?:o\s+)?(?:dia\s+)?)?((?:\d{1,2}\s*(?:,|a|e|ao)\s*)*\d{1,2})\s+de\s+(" + MONTH_WORDS + ")"
    for until, days, month in re.findall(pattern, text):
        for day in re.findall(r"\d{1,2}", days):
            try:
                (ends if until else dates).append(make_date(day, MONTHS[month[:3]], None, ref))
            except ValueError:
                pass
    for month in re.findall(r"(?:fim|final) de (" + MONTH_WORDS + ")", text):
        first = make_date(1, MONTHS[month[:3]], None, ref)
        ends.append((first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
    return dates, ends


# Words too common in city hall titles to tell two events apart
TITLE_STOPWORDS = {"braganca", "paulista", "cidade", "para", "pela", "pelo", "como", "com", "sera", "tera",
                   "esta", "evento", "eventos", "programacao", "especial", "prefeitura", "municipal"}


def title_words(name):
    return set(w for w in re.findall(r"[a-z0-9]{4,}|\d{2,}", normalize(name)) if w not in TITLE_STOPWORDS)


def collect_prefeitura(today):
    page = fetch(PREFEITURA + "/eventos").decode("utf-8", "ignore")
    items = re.findall(r'<li class="list-item[^"]*">(.*?)</li>', page, re.S)
    if not items:
        raise RuntimeError("no items on the city hall events page")
    events, seen = [], set()
    for item in items:
        tag = re.search(r'class="list-tag">(.*?)<', item, re.S)
        posted = re.search(r'class="list-date">\s*(\d{2})/(\d{2})/(\d{4})', item)
        title = re.search(r'class="list-title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', item, re.S)
        if not (tag and posted and title) or normalize(text_of(tag.group(1))) not in PREFEITURA_TAGS:
            continue
        slug = title.group(1).rstrip("/").rsplit("/", 1)[-1]
        if slug in seen:
            continue
        seen.add(slug)
        posted = datetime(int(posted.group(3)), int(posted.group(2)), int(posted.group(1))).date()
        name = text_of(title.group(2))
        summary = text_of(" ".join(re.findall(r"<p[^>]*>(.*?)</p>", item, re.S)))
        dates, ends = dates_in_text(name + " " + summary, posted)
        if not dates and not ends:
            # Look for the dates in the post itself (its schedule, if it has one)
            try:
                body = fetch(PREFEITURA + title.group(1)).decode("utf-8", "ignore")
                body = body.split("Postagens Relacionadas")[0]
                for paragraph in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S):
                    found, found_ends = dates_in_text(text_of(paragraph), posted)
                    dates += found
                    ends += found_ends
            except Exception:
                pass
        # The city hall often posts about the same event more than once: keep the newest post
        # (same end date and at least 3 words of the title in common, numbers like "263" included)
        end = max(dates + ends).isoformat() if dates or ends else None
        words = title_words(name)
        if end and any(ev["end"] == end and len(ev["words"] & words) >= 3 for ev in events):
            continue
        events.append({
            "words": words,
            "source": "prefeitura",
            "name": name,
            "summary": summary[:220],
            "link": PREFEITURA + title.group(1),
            # "até 28 de fevereiro" alone: running from the post date until then
            "start": (min(dates) if dates else posted).isoformat() if dates or ends else None,
            "end": end,
            "posted": posted.isoformat(),
            "free": True,
        })
    for ev in events:
        del ev["words"]
    return events


# The city hall site sits behind Cloudflare, which often refuses GitHub's servers (HTTP 403).
# Google News indexes its event posts, so new posts still arrive, with only the title to read
# dates from. Titles with these words are announcements, not events.
PREFEITURA_NEWS_URL = ("https://news.google.com/rss/search?q=site:braganca.sp.gov.br/eventos+when:30d"
                       "&hl=pt-BR&gl=BR&ceid=BR:pt-419")
NOT_EVENT_WORDS = re.compile(r"\b(reuniao|inscricoes|licitacao|chamamento|capacita\w*|habilitad\w*|"
                             r"avaliacao|edital|resultado|balanco|vacinacao|matriculas?)\b")


def collect_prefeitura_news(today):
    root = ET.fromstring(fetch(PREFEITURA_NEWS_URL))
    events = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        title = re.sub(r"\s+-\s+Prefeitura de Bragan[cç]a Paulista\s*$", "", title)
        if len(title) < 25 or NOT_EVENT_WORDS.search(normalize(title)):
            continue   # "Cultural" (a category page) and announcements
        try:
            posted = (datetime.strptime(it.findtext("pubDate") or "", "%a, %d %b %Y %H:%M:%S %Z")
                      .replace(tzinfo=timezone.utc).astimezone(TZ).date())
        except ValueError:
            continue
        words = title_words(title)
        if any(len(ev["words"] & words) >= 3 for ev in events):
            continue
        dates, ends = dates_in_text(title, posted)
        events.append({
            "words": words,
            "source": "prefeitura",
            "via": "google-news",
            "name": title,
            "link": it.findtext("link") or PREFEITURA + "/eventos",
            "start": (min(dates) if dates else posted).isoformat() if dates or ends else None,
            "end": max(dates + ends).isoformat() if dates or ends else None,
            "posted": posted.isoformat(),
            "free": True,
        })
    events.sort(key=lambda ev: ev["posted"], reverse=True)
    return events


def prefeitura_fallback(today, previous):
    """City hall events when its site refuses us: the last ones read from the site itself
    (they have full dates) plus newer posts found on Google News."""
    kept = [ev for ev in previous if ev.get("source") == "prefeitura" and not ev.get("via")]
    try:
        news = collect_prefeitura_news(today)
    except Exception:
        return [ev for ev in previous if ev.get("source") == "prefeitura"]
    known = [title_words(ev["name"]) for ev in kept]
    added = [ev for ev in news if not any(len(ev["words"] & words) >= 3 for words in known)]
    for ev in added:
        del ev["words"]
    return kept + added


def collect_events():
    today = now().date()
    previous = (read_json("events.json", {}) or {}).get("events", [])
    events, errors = [], []
    sources = (("sympla", collect_sympla), ("ingressomaster", collect_ingressomaster),
               ("prefeitura", collect_prefeitura))
    for source, collector in sources:
        try:
            events += collector(today)
        except Exception as e:  # keep this source's last good events
            errors.append(f"{source}: {e}")
            events += (prefeitura_fallback(today, previous) if source == "prefeitura"
                       else [ev for ev in previous if ev.get("source") == source])
    if len(errors) == len(sources):
        raise RuntimeError("; ".join(errors))

    # Keep what hasn't ended; posts without a date only while they are recent
    recent = (today - timedelta(days=10)).isoformat()
    events = [ev for ev in events if (ev["end"] or "") >= today.isoformat()
              or (not ev["end"] and ev.get("posted", "") >= recent)]
    events.sort(key=lambda ev: (ev["start"] is None, ev["start"] or "", ev.get("time") or ""))
    result = {"events": events[:40]}
    if errors:
        result["source_errors"] = errors
    return result


# ---------------------------------------------------------------- Open-Meteo (forecast page)
def collect_forecast():
    fields = ("weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
              "precipitation_probability_max,wind_speed_10m_max,uv_index_max,sunrise,sunset")
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           f"&daily={fields}&timezone=America%2FSao_Paulo&forecast_days=7")
    d = json.loads(fetch(url))["daily"]
    days = []
    for i, day in enumerate(d["time"]):
        def val(key, digits=0):
            v = d[key][i]
            return None if v is None else (round(v) if digits == 0 else round(v, digits))
        days.append({
            "date": day,
            "code": d["weather_code"][i],
            "max": val("temperature_2m_max"), "min": val("temperature_2m_min"),
            "rain_mm": val("precipitation_sum", 1), "rain_chance": val("precipitation_probability_max"),
            "wind_kmh": val("wind_speed_10m_max"), "uv": val("uv_index_max"),
            "sunrise": (d["sunrise"][i] or "")[11:16], "sunset": (d["sunset"][i] or "")[11:16],
        })
    return {"days": days}


def collect_weather():
    """The same answer the browser asks for in loadWeather() (index.html): keep both field lists equal."""
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,"
           "wind_speed_10m,wind_gusts_10m,is_day,uv_index"
           "&hourly=temperature_2m,precipitation_probability,weather_code,is_day"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
           "precipitation_probability_max,sunrise,sunset,uv_index_max"
           "&timezone=America%2FSao_Paulo&forecast_days=7")
    d = json.loads(fetch(url))
    return {key: d[key] for key in ("current", "hourly", "daily")}


# ---------------------------------------------------------------- Diário Oficial: concursos (Querido Diário)
QD_API = "https://api.queridodiario.org.br"
# The city's own gazette platform: its PDFs open in the browser (Querido Diário's download instead)
DOSP_EDITIONS = "https://dosp.com.br/api/index.php/dioe.js/4735?callback=dioe"
CONTEST_DAYS = 60    # how far back to look
CONTEST_MAX = 40     # notices kept in the file
CONTEST_PARSER = 2   # bump when contest_notices() changes, so gazettes read before are read again
# A notice header: "CONCURSO PÚBLICO - 01/2026 – Edital 03", "CONCURSO PÚBLICO EDITAL Nº 03/2026",
# "PROCESSO SELETIVO SIMPLIFICADO Nº 02/2026", "RETIFICAÇÃO DO EDITAL DE ABERTURA DO CONCURSO PÚBLICO Nº 01/2026 –"
CONTEST_HEADER = re.compile(r"^(?:RETIFICA\S+ D[OA] EDITAL.{0,30})?(CONCURSO P\S+|PROCESSO SELETIVO)\b.{0,50}?\d{1,3}/\d{4}")
# What the notice is about, checked in this order against its title and first sentence
CONTEST_KINDS = [
    ("posse", ["nomeacao/posse", "nomeacao e posse", "para posse", "para nomeacao"]),
    ("retificacao", ["retifica"]),
    ("inscricoes", ["periodo de inscric", "abertura de inscric", "inscricoes abertas", "edital de abertura", "torna publica a abertura",
                    "abertas as inscric", "realizacao de concurso", "realizacao do concurso", "realizacao de processo"]),
    ("habilitados", ["candidatos habilitados na prova", "relacao de candidatos habilitados"]),
    ("recursos", ["recurs"]),
    ("final", ["classificacao final", "homologa"]),
    ("preliminar", ["classificacao preliminar"]),
    ("notas", ["notas", "gabarito", "resultado"]),
    ("prova", ["convoca"]),
]
CONTEST_LABELS = {
    "posse": "Convocação para posse", "inscricoes": "Inscrições abertas", "retificacao": "Retificação do edital",
    "recursos": "Resultado de recursos", "final": "Classificação final", "preliminar": "Classificação preliminar",
    "habilitados": "Lista de aprovados na prova", "notas": "Notas divulgadas", "prova": "Convocação para prova", "outro": "Publicação",
}
SMALL_WORDS = {"de", "da", "do", "das", "dos", "e", "em", "a", "o", "para", "com"}


def nice_case(s):
    """'PROFESSOR DE ENSINO FUNDAMENTAL' -> 'Professor de Ensino Fundamental'."""
    words = re.sub(r"\s+", " ", s).strip(" .,;:").lower().split(" ")
    return " ".join(w if (i and w in SMALL_WORDS) else w[:1].upper() + w[1:] for i, w in enumerate(words))


def contest_roles(block, kind):
    """Job titles in a notice: bullet lists, 'para os cargos de A, B e C', or the uppercase
    headings above each list of names. Names of candidates are never kept."""
    roles = []
    for line in block:
        s = line.strip().lstrip("●•▪-– ​").strip()
        if line.strip()[:1] in "●•▪" and 3 < len(s) < 80:
            roles.append(s)
    if not roles:
        text = re.sub(r"\s+", " ", " ".join(block))
        m = re.search(r"para os (?:cargos|empregos|empregos públicos|cargos públicos) de (.{5,300}?)(?:[.;:]|, conforme| nos termos)", text)
        if m:
            listed = re.split(r"\s+para (?:a |o )?(?:entrega|realiza|apresenta|prova)", m.group(1), flags=re.I)[0]
            roles = [r for r in re.split(r",\s*|\s+E\s+|\s+e\s+", listed) if 3 < len(r) < 80]
    if not roles and kind == "posse":
        # Posse lists: "ASSISTENTE SOCIAL" then "4º NAME", "5º NAME"... (one name per line).
        # Never used on ranking lists, where long names wrap and a surname alone could pass for a job.
        for i, line in enumerate(block):
            s = line.strip()
            prev = next((b.strip() for b in reversed(block[:i]) if b.strip()), "")
            if prev == prev.upper() and not re.search(r"[\d:.,]", prev):
                continue  # the line above is a bare uppercase line: s is probably the rest of a name
            # the next line with text, past a "CLASSIFICAÇÃO NOME" table header
            nxt = next((b.strip() for b in block[i + 1:]
                        if b.strip() and not re.search(r"classif|nome", normalize(b))), "")
            if (s and s == s.upper() and not re.search(r"\d", s) and 3 < len(s) < 70
                    and re.match(r"^\d{1,4}\s*[º°ª]", nxt) and not s.startswith(("EDITAL", "ANEXO", "COMISS"))):
                roles.append(s)
    seen, out = set(), []
    for r in roles:
        r = nice_case(r)
        if r and normalize(r) not in seen and not re.search(r"\b(nome|classif|inscri|nota)", normalize(r)):
            seen.add(normalize(r))
            out.append(r)
    return out


def contest_notices(text):
    """Contest notices in one gazette's text: [{contest, kind, title, roles, deadline}]."""
    lines = text.splitlines()
    heads = [i for i, l in enumerate(lines) if len(l.strip()) < 110 and CONTEST_HEADER.match(l.strip())]
    notices = []
    for n, i in enumerate(heads):
        end = min(heads[n + 1] if n + 1 < len(heads) else len(lines), i + 120)
        block = lines[i + 1:end]
        header = re.sub(r"\s+", " ", lines[i]).strip(" –-")
        flat = re.sub(r"\s+", " ", " ".join(block[:40]))
        # Title: the "EDITAL DE ..." line under the header, else the "torna pública ..." clause
        title = next((re.sub(r"\s+", " ", b).strip() for b in block[:6]
                      if re.match(r"^\s*EDITAL\b", b) and not re.search(r"\d+/\d{4}", b)), "")
        clause = re.search(r"(?:torna[m]? p\S+|CONVOCA)\s(.{0,160})", flat)
        key = normalize(header + " " + title + " " + (clause.group(1) if clause else flat[:200]))
        kind = next((k for k, words in CONTEST_KINDS if any(w in key for w in words)), "outro")
        what = "Processo seletivo" if "SELETIVO" in header.upper() else "Concurso"
        # The gazette names the same notice two ways: "CONCURSO PÚBLICO - 01/2026 – Edital 03" during the
        # contest and "CONCURSO PÚBLICO EDITAL Nº 03/2026" when calling people to take office. Both become
        # "Concurso de 2026 (edital 03)", so readers see at once which year's contest it is.
        edital_num = re.search(r"EDITAL\s*N\S*\s*(\d{1,3})/(\d{4})", header, re.I)
        if edital_num:
            number, year, sub = None, edital_num.group(2), int(edital_num.group(1))
        else:
            num = re.search(r"(\d{1,3})/(\d{4})", header)
            sub = re.search(r"Edital\s*(?:n\S*\s*)?(\d{1,3})(?![\d/])", header, re.I)
            number, year, sub = int(num.group(1)), num.group(2), sub and int(sub.group(1))
        # Only the year when it is the year's first (or only) contest
        contest = (f"{what} de {year}" if number in (None, 1) else f"{what} {number:02d}/{year}") + (f" (edital {sub:02d})" if sub else "")
        deadline = None
        m = re.search(r"at[ée] (?:o )?(?:dia )?(\d{1,2})/(\d{1,2})/(\d{4})", flat)
        if m:
            deadline = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        notices.append({"contest": contest, "kind": kind, "title": CONTEST_LABELS[kind],
                        "roles": contest_roles(block, kind)[:12], "deadline": deadline})
    return notices


def official_gazette_links():
    """{(date, edition): link to the PDF on the city's gazette platform}; empty if it is down."""
    try:
        text = fetch(DOSP_EDITIONS, timeout=60).decode("utf-8", "replace")
        data = json.loads(text[text.index("(") + 1:text.rindex(")")])["data"]
        return {(e["data"], str(e["edicao_do"]).upper()): e["link"] for e in data if e.get("link")}
    except Exception as e:  # noqa: BLE001
        print(f"[warn]  official gazette links: {e}", file=sys.stderr)
        return {}


def collect_contests():
    """Public job contests (concursos, processos seletivos) in the city's official gazette,
    read from Querido Diário (Open Knowledge Brasil), which publishes each gazette as text."""
    since = (now() - timedelta(days=CONTEST_DAYS)).date().isoformat()
    query = urllib.parse.quote('"concurso público" | "processo seletivo"')
    url = (f"{QD_API}/gazettes?territory_ids={IBGE_CODE}&querystring={query}"
           f"&published_since={since}&size=100&sort_by=descending_date")
    gazettes = None
    for attempt in range(3):  # the API often times out
        try:
            gazettes = json.loads(fetch(url, timeout=90))["gazettes"]
            break
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
    previous = read_json("contests.json", {}) or {}
    # A gazette never changes once published: reuse what was read from it before
    known = {}
    for n in previous.get("notices", []):
        known.setdefault(n["gazette"], []).append(n)
    read_before = set(previous.get("gazettes_read", [])) if previous.get("parser") == CONTEST_PARSER else set()
    notices, read = [], []
    for g in gazettes:
        src = g.get("txt_url")
        if not src:
            continue
        if src in read_before:
            found = known.get(g["url"], [])
        else:
            text = fetch(src, timeout=90).decode("utf-8", "replace")
            found = [{**n, "date": g["date"], "gazette": g["url"], "edition": g.get("edition")}
                     for n in contest_notices(text)]
        read.append(src)
        notices.extend(found)
    # One entry per contest, kind and day (a gazette often repeats a notice per job group)
    merged = {}
    for n in notices:
        k = (n["date"], n["contest"], n["kind"])
        if k in merged:
            m = merged[k]
            m["roles"] = m["roles"] + [r for r in n["roles"] if r not in m["roles"]]
            m["deadline"] = m["deadline"] or n["deadline"]
        else:
            merged[k] = dict(n)
    out = sorted(merged.values(), key=lambda n: (n["date"], n["kind"] == "inscricoes"), reverse=True)[:CONTEST_MAX]
    official = official_gazette_links()
    for n in out:
        # Keep a link found before if the platform is down this time
        n["link"] = official.get((n["date"], str(n.get("edition") or "").upper())) or n.get("link")
    return {"source": "Diário Oficial de Bragança Paulista, via Querido Diário", "parser": CONTEST_PARSER, "notices": out,
            "gazettes_read": sorted(read)}


# ---------------------------------------------------------------- health units (city hall)
# The city's own list has the right phones and exact hours. The Ministry of Health registry (CNES)
# was tried first and dropped: in Dec 2026 its phones for both UPAs and both hospitals were wrong.
HEALTH_URL = PREFEITURA + "/secretarias-municipais/saude/unidades-de-saude"
# Not run by the city, so not on its list. Checked on each hospital's own website (Dec 2026).
HOSPITALS = [
    {"name": "Santa Casa de Bragança Paulista", "address": "Rua Coronel Assis Gonçalves, 700, Centro",
     "phone": "(11) 4481-8000", "hours": "24 horas"},
    {"name": "Hospital Universitário São Francisco (HUSF)", "address": "Avenida São Francisco de Assis, 260, Cidade Universitária",
     "phone": "(11) 2490-1130", "hours": "24 horas"},
]
HEALTH_UNIT = re.compile(
    r"(?P<name>[^:]{3,160}?)\s*Endereço:\s*(?P<address>(?:(?!E-mail:|Telefone|Fone|Endereço:).)+)(?:E-mail:|Telefone|Fone)"
    r"(?P<middle>(?:(?!Endereço:).)*?)Atendimento (?:ao )?público:\s*(?P<hours>24h|segunda a sexta, (?:das )?\d+h\d* às \d+h\d*)", re.I | re.S)


def health_units(text):
    units = []
    for m in HEALTH_UNIT.finditer(text):
        # 'PENHA “DR. FABIANO...” (ESF)' -> 'Penha'; the heading may follow leftovers of the previous unit
        raw = re.split(r"[.\n]\s*(?=[A-ZÀ-Ú])", re.sub(r"(DRA?|ENF)\.", r"\1", m["name"]).strip())[-1]
        name = re.split(r"[“”\"(]", raw)[0].strip(" –-") or re.sub(r"[“”\"]", "", raw)
        name = re.sub(r"\b(Ii?i?)\b", lambda r: r[0].upper(), nice_case(name))
        name = re.sub(r"^Unidade de Pronto Atendimento", "UPA", name).replace("Cdhu", "CDHU")
        phones = re.findall(r"(?:\(11\)\s*)?(\d{4,5})-(\d{4})(\s*[–-]\s*Apenas WhatsApp)?", m["middle"])
        hours = m["hours"].lower()
        units.append({
            "name": name,
            "address": re.sub(r"\s+", " ", m["address"]).strip(" ."),
            "phone": f"(11) {phones[0][0]}-{phones[0][1]}" if phones else "",   # the first is the front desk
            "whatsapp_only": bool(phones and phones[0][2]),
            "hours": "24 horas" if hours == "24h" else hours,
        })
    return units


def collect_health():
    page = fetch(HEALTH_URL).decode("utf-8", "ignore")
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"</(p|div|li|h\d|tr)>|<br[^>]*>", "\n", page, flags=re.I)
    text = re.sub(r"[ \t\r\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", "", page)))
    care = re.search(r"ATENÇÃO PRIMÁRIA(.*?)\n\s*ESPECIALIDADES\s*\n", text, re.S)
    emergency = re.search(r"URGÊNCIA E EMERGÊNCIA(.*?)SERVIÇOS SOB GESTÃO", text, re.S)
    if not care or not emergency:
        raise RuntimeError("the city hall health page changed: sections not found")
    clinics = [u for u in health_units(care[1]) if not re.match(r"Academia|Programa|Saúde Móvel", u["name"])]
    upas = [u for u in health_units(emergency[1]) if u["hours"] == "24 horas"]
    if len(clinics) < 20 or len(upas) < 2:   # a partial reading must not replace the good list
        raise RuntimeError(f"city hall health page: only {len(clinics)} clinics and {len(upas)} UPAs read")
    return {"urgent": upas + HOSPITALS, "clinics": sorted(clinics, key=lambda u: normalize(u["name"]))}



# ---------------------------------------------------------------- main
COLLECTORS = {
    "reservoir": ("reservoir.json", collect_reservoir),
    "fuel": ("fuel.json", collect_fuel),
    "fires": ("fires.json", collect_fires),
    "alerts": ("alerts.json", collect_alerts),
    "news": ("news.json", collect_news),
    "dengue": ("dengue.json", collect_dengue),
    "events": ("events.json", collect_events),
    "forecast": ("forecast.json", collect_forecast),
    "weather": ("weather.json", collect_weather),
    "contests": ("contests.json", collect_contests),
    "health": ("health.json", collect_health),
}
# Slow-changing sources are downloaded only every few hours (keep these >= HEARTBEAT_HOURS)
MIN_INTERVAL_HOURS = {"fuel": 12, "dengue": 6, "events": 3, "forecast": 3, "weather": 3, "contests": 3, "health": 168}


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
