#!/usr/bin/env python3
"""
Builds the static topic pages (combustivel.html, represa.html, dengue.html,
previsao.html, eventos.html)
and sitemap.xml from data/*.json.

The main page is drawn by JavaScript, which search engines read poorly. These
pages carry the same numbers as plain text, so searches like "preço gasolina
Bragança Paulista" or "nível represa Jaguari" can find the site.

Dates in the pages come from the data (survey week, reference date), never from
the clock, so a page only changes when its data changes.

Usage:
  python scripts/build_pages.py
"""
import html
import json
import os
import re
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SITE = "https://bragancapaulistaagora.github.io/"

FUEL_NAMES = {"GASOLINA": "Gasolina comum", "GASOLINA ADITIVADA": "Gasolina aditivada", "ETANOL": "Etanol",
              "DIESEL S10": "Diesel S10", "DIESEL S500": "Diesel S500", "GNV": "GNV", "GLP": "Gás de cozinha (botijão 13 kg)"}
FUEL_ALIASES = {"GASOLINA COMUM": "GASOLINA", "DIESEL": "DIESEL S500"}
RESERVOIR_BANDS = [(60, "Normal"), (40, "Atenção"), (30, "Alerta"), (20, "Restrição"), (0, "Especial (crítico)")]
DENGUE_LEVELS = {1: ("Verde", "clima pouco favorável ao mosquito e sem transmissão contínua"),
                 2: ("Amarelo", "atenção: o clima está favorável ao mosquito"),
                 3: ("Laranja", "transmissão contínua de dengue na cidade"),
                 4: ("Vermelho", "casos acima do esperado para a época (epidemia)")}
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro"]

e = html.escape


def read(name):
    try:
        with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def num(v, digits=1):
    return f"{v:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def brl(v):
    return "R$ " + num(v, 2)


def long_date(iso):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} de {MONTHS[d.month - 1]} de {d.year}"


def map_link(s):
    """Google Maps link for a station (opens the app on phones that have it)."""
    from urllib.parse import quote
    q = " - ".join(x for x in (s.get("address"), s.get("district")) if x) + ", Bragança Paulista - SP"
    return f" <a href='https://www.google.com/maps/search/?api=1&query={quote(q)}' rel='noopener' style='white-space:nowrap'>📍 Mapa</a>"


# Same look as the live page: dark, the Lexend font served from fonts/, a sky header closed by the Mantiqueira ridge
PAGE_CSS = '@font-face{font-family:"Lexend";src:url(fonts/lexend-latin.woff2) format("woff2");font-weight:200 800;font-display:swap;unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}\n@font-face{font-family:"Lexend";src:url(fonts/lexend-latin-ext.woff2) format("woff2");font-weight:200 800;font-display:swap;unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF}\n:root{color-scheme:dark}body{margin:0;font:17px/1.6 "Lexend",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#0e1514;color:#e6efec}\nheader{position:relative;background:linear-gradient(180deg,#17476b,#2a6f9e);color:#fff;padding:18px 16px 50px}header a{position:relative;z-index:1;color:#fff;text-decoration:none;font-weight:700;font-size:20px}\nheader svg{position:absolute;left:0;bottom:-1px;width:100%;height:44px}header .far{fill:#000;fill-opacity:.22}header .near{fill:#0e1514}\nmain{max-width:760px;margin:8px auto 20px;background:#16201e;border:1px solid #24312e;border-radius:16px;padding:8px 24px 24px}h1{font-size:28px;line-height:1.25}h2{font-size:19px;margin-top:28px}a{color:#7cc0e0}\n.lead{font-size:19px}.muted{color:#9aaca7;font-size:15px}.btn{display:inline-block;background:#5aaed3;color:#06201e;border-radius:999px;padding:10px 18px;text-decoration:none;font-weight:700}\ntable{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:16px}th,td{text-align:left;padding:7px 6px;border-bottom:1px solid #24312e;vertical-align:top}td.r,th.r{text-align:right;white-space:nowrap}main li{margin-bottom:12px}\nfooter{max-width:760px;margin:0 auto;padding:0 16px 40px;color:#9aaca7;font-size:14px}footer a{color:#9aaca7}footer .links a{display:inline-block;margin-right:16px}\n:focus-visible{outline:3px solid #8ab4f8;outline-offset:2px}\n@media (max-width:600px){main{margin:0;border-radius:0;border-width:0 0 1px;padding:4px 16px 20px}}'
PAGE_HEADER = '<header><a href="./">← Bragança Paulista Agora</a><svg viewBox="0 0 1440 56" preserveAspectRatio="none" aria-hidden="true"><path class="far" d="M0 34 L70 28 L130 31 L210 17 L260 22 L330 12 L390 20 L450 16 L520 26 L600 14 L660 9 L720 18 L800 13 L870 22 L940 15 L1010 19 L1080 8 L1140 14 L1210 11 L1280 21 L1350 16 L1440 24 V56 H0Z"/><path class="near" d="M0 44 L90 38 L170 42 L250 33 L320 37 L400 30 L480 39 L560 34 L640 41 L720 32 L800 36 L880 29 L960 38 L1040 35 L1120 42 L1200 33 L1290 39 L1370 35 L1440 40 V56 H0Z"/></svg></header>'


def page(slug, title, description, h1, body, updated_iso):
    other = [("previsao.html", "Previsão do tempo"), ("eventos.html", "Eventos"), ("combustivel.html", "Combustível"),
             ("represa.html", "Represa"), ("dengue.html", "Dengue")]
    nav = "".join(f'<a href="{s}">{n}</a>' for s, n in other if s != slug)
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(description)}">
<link rel="canonical" href="{SITE}{slug}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(description)}">
<meta property="og:type" content="article"><meta property="og:url" content="{SITE}{slug}"><meta property="og:locale" content="pt_BR">
<meta property="og:image" content="{SITE}og-image.png"><meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="icon-180.png"><meta name="theme-color" content="#17476b">
<script type="application/ld+json">{json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title, "description": description, "url": SITE + slug, "inLanguage": "pt-BR", "dateModified": updated_iso[:10], "isPartOf": {"@type": "WebSite", "name": "Bragança Paulista Agora", "url": SITE}}, ensure_ascii=False)}</script>
<style>{PAGE_CSS}</style></head>
<body>{PAGE_HEADER}<main>
<h1>{e(h1)}</h1>
{body}
</main>
<footer><p class="links">{nav}<a href="./">Painel ao vivo</a><a href="sobre.html">Sobre</a><a href="privacidade.html">Privacidade</a></p>
Site independente, sem vínculo com a prefeitura ou órgãos públicos.</footer>
<script data-goatcounter="https://bragancapaulistaagora.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>
</body></html>
"""


# ---------------------------------------------------------------- fuel
def fuel_page():
    f = read("fuel.json")
    if not f or not f.get("products"):
        return None
    products = []
    for p in f["products"]:
        p = dict(p, product=FUEL_ALIASES.get(p["product"], p["product"]))
        products.append(p)
    order = list(FUEL_NAMES)
    products.sort(key=lambda p: order.index(p["product"]) if p["product"] in order else 99)
    by = {p["product"]: p for p in products}
    gas, ethanol = by.get("GASOLINA"), by.get("ETANOL")
    week = f.get("week") or ""
    end = week.split(" a ")[-1] if week else ""
    updated = f"{end[6:10]}-{end[3:5]}-{end[0:2]}" if len(end) == 10 else (f.get("updated_at") or "")[:10]

    def change(p):
        if p.get("prev_avg") is None:
            return ""
        diff = p["avg"] - p["prev_avg"]
        if abs(diff) < 0.005:
            return "estável"
        return f"{'subiu' if diff > 0 else 'caiu'} {brl(abs(diff))}"

    lead = []
    if gas:
        s = gas["stations"][0]
        lead.append(f"A gasolina comum mais barata de Bragança Paulista na pesquisa da ANP de {e(week)} custa "
                    f"<b>{brl(gas['min'])}</b>, no <b>{e(s['name'])}</b> ({e(s['address'])}"
                    f"{' – ' + e(s['district']) if s.get('district') else ''}). "
                    f"A média da cidade é {brl(gas['avg'])}, em {gas['count']} postos pesquisados"
                    f"{', e ' + change(gas) + ' em relação à semana anterior' if change(gas) and change(gas) != 'estável' else ''}.")
    if gas and ethanol:
        ratio = ethanol["avg"] / gas["avg"]
        lead.append(f"O etanol está a {num(ratio * 100, 0)}% do preço da gasolina: "
                    f"{'na média, o etanol rende mais por real' if ratio <= 0.7 else 'na média, a gasolina rende mais por real'} (regra dos 70%). "
                    f"O etanol mais barato é {brl(ethanol['min'])}, no {e(ethanol['stations'][0]['name'])}.")

    summary = "".join(
        f"<tr><td><b>{e(FUEL_NAMES.get(p['product'], p['product']))}</b></td><td class='r'>{brl(p['min'])}</td>"
        f"<td class='r'>{brl(p['avg'])}</td><td class='r'>{brl(p['max'])}</td><td class='r'>{change(p) or '–'}</td></tr>"
        for p in products)
    sections = []
    for p in products:
        rows = "".join(
            f"<tr><td class='r'><b>{brl(s['price'])}</b></td><td>{e(s['name'])}<br><span class='muted'>{e(s.get('brand') or '')}"
            f"</span></td><td>{e(s['address'])}{' – ' + e(s['district']) if s.get('district') else ''}{map_link(s)}</td></tr>"
            for s in p["stations"])
        sections.append(f"<h2>{e(FUEL_NAMES.get(p['product'], p['product']))} em Bragança Paulista</h2>"
                        f"<table><tr><th class='r'>Preço</th><th>Posto</th><th>Endereço</th></tr>{rows}</table>")
    body = (f"<p class='lead'>{' '.join(lead)}</p>"
            f"<p class='muted'><b>Não é recomendação.</b> Mostramos os preços da pesquisa da ANP, do menor para o maior, "
            f"e não temos ligação com nenhum posto ou revenda.</p>"
            f"<p><a class='btn' href='./#transito'>Ver o painel ao vivo</a></p>"
            f"<h2>Resumo por combustível</h2><table><tr><th>Combustível</th><th class='r'>Menor</th><th class='r'>Média</th>"
            f"<th class='r'>Maior</th><th class='r'>Na semana</th></tr>{summary}</table>"
            + "".join(sections) +
            f"<p class='muted'>Fonte: levantamento semanal de preços da ANP (Agência Nacional do Petróleo), semana de {e(week)}. "
            f"Os preços são os coletados pela ANP nos postos e podem ter mudado desde então. Atualizado automaticamente toda semana.</p>")
    price = f" a partir de {brl(gas['min'])}" if gas else ""
    return page("combustivel.html",
                "Preço da gasolina e etanol em Bragança Paulista hoje · posto mais barato",
                f"Gasolina{price} em Bragança Paulista: preço em cada posto, o mais barato, etanol, diesel e gás de cozinha. Pesquisa ANP de {week}.",
                "Preço dos combustíveis em Bragança Paulista", body, updated)


# ---------------------------------------------------------------- reservoir
def reservoir_page():
    r = read("reservoir.json")
    if not r or r.get("volume_pct") is None:
        return None
    v = r["volume_pct"]
    band = next(b[1] for b in RESERVOIR_BANDS if v >= b[0])
    ref = r["reference_date"]
    series = (read("reservoir_history.json") or {}).get("series", [])
    target = date.fromisoformat(ref).replace(year=date.fromisoformat(ref).year - 1)
    year_ago = min(series, key=lambda p: abs((date.fromisoformat(p["d"]) - target).days), default=None)
    if year_ago and abs((date.fromisoformat(year_ago["d"]) - target).days) > 7:
        year_ago = None
    change = r.get("change")
    lead = (f"O Sistema Cantareira, que inclui as represas Jaguari e Jacareí em Bragança Paulista e Vargem, "
            f"está com <b>{num(v)}% do volume útil</b> em {long_date(ref)}, na faixa <b>{e(band)}</b> da ANA.")
    if change is not None:
        lead += f" No dia, o volume {'subiu' if change > 0 else 'caiu' if change < 0 else 'ficou estável'}" \
                f"{' ' + num(abs(change)) + ' ponto percentual' if change else ''}."
    if year_ago:
        diff = v - year_ago["v"]
        lead += (f" Na mesma época do ano passado ({long_date(year_ago['d'])}) o nível era {num(year_ago['v'])}%: "
                 f"hoje há {num(abs(diff))} pontos percentuais {'a mais' if diff >= 0 else 'a menos'}.")
    rain = ""
    if r.get("rain_month_mm") is not None:
        rain = (f"<h2>Chuva no Cantareira</h2><p>Choveu {num(r['rain_month_mm'], 0)} mm no mês até agora"
                f"{', contra uma média histórica de ' + num(r['rain_month_avg_mm'], 0) + ' mm para o mês inteiro' if r.get('rain_month_avg_mm') else ''}"
                f"{'. No dia, ' + num(r['rain_day_mm'], 1) + ' mm' if r.get('rain_day_mm') else ''}.</p>")
    # One row per month (last value of each month)
    monthly = {}
    for p in series:
        monthly[p["d"][:7]] = p
    rows = "".join(f"<tr><td>{MONTHS[int(k[5:7]) - 1].capitalize()} de {k[:4]}</td><td class='r'>{num(p['v'])}%</td></tr>"
                   for k, p in sorted(monthly.items(), reverse=True)[:24])
    bands = "".join(f"<li><b>{e(n)}</b>: {'a partir de ' + str(lo) + '%' if lo else 'abaixo de 20%'}</li>" for lo, n in RESERVOIR_BANDS)
    body = (f"<p class='lead'>{lead}</p><p><a class='btn' href='./#agua'>Ver o painel ao vivo</a></p>{rain}"
            + (f"<h2>Histórico do nível</h2><table><tr><th>Mês</th><th class='r'>Volume</th></tr>{rows}</table>" if rows else "")
            + f"<h2>Faixas de operação da ANA</h2><ul>{bands}</ul>"
            f"<p class='muted'>Fonte: Sabesp (mananciais.sabesp.com.br). O volume é do Sistema Cantareira como um todo. "
            f"Atualizado automaticamente todos os dias.</p>")
    return page("represa.html",
                "Nível da represa Jaguari / Cantareira hoje · Bragança Paulista",
                f"Represa Jaguari e Sistema Cantareira com {num(v)}% em {long_date(ref)} (faixa {band}). Histórico, chuva e comparação com o ano passado.",
                "Nível da represa Jaguari e do Sistema Cantareira", body, ref)


# ---------------------------------------------------------------- dengue
def dengue_page():
    d = read("dengue.json")
    if not d or not d.get("weeks"):
        return None
    weeks = d["weeks"]
    last = weeks[-1]
    name, text = DENGUE_LEVELS.get(last["level"], DENGUE_LEVELS[1])
    start = long_date(last["start"])
    lead = (f"Bragança Paulista está em <b>alerta {name.lower()}</b> para dengue na semana de {start}: {text}. "
            f"A estimativa é de cerca de <b>{last['estimated']} casos</b> na semana "
            f"({num(last['per_100k'])} por 100 mil habitantes). Em {d['year']}, foram {num(d['year_total'], 0)} casos notificados até agora.")
    rows = "".join(f"<tr><td>{long_date(w['start'])}</td><td>{DENGUE_LEVELS.get(w['level'], DENGUE_LEVELS[1])[0]}</td>"
                   f"<td class='r'>{w['cases']}</td><td class='r'>~{w['estimated']}</td></tr>" for w in reversed(weeks))
    body = (f"<p class='lead'>{lead}</p><p><a class='btn' href='./#cidade'>Ver o painel ao vivo</a></p>"
            f"<h2>Casos por semana</h2><table><tr><th>Semana de</th><th>Alerta</th><th class='r'>Notificados</th><th class='r'>Estimados</th></tr>{rows}</table>"
            f"<p class='muted'>As semanas mais recentes ainda recebem notificações, por isso o número estimado é maior que o notificado.</p>"
            f"<h2>O que fazer</h2><p>Elimine água parada em vasos, pneus, calhas e caixas d'água. Em caso de febre alta, dor no corpo "
            f"e atrás dos olhos, procure a unidade de saúde mais próxima e evite se automedicar.</p>"
            f"<p class='muted'>Fonte: InfoDengue (Fiocruz e FGV). Atualizado automaticamente toda semana.</p>")
    return page("dengue.html",
                "Dengue em Bragança Paulista hoje · nível de alerta e casos por semana",
                f"Dengue em Bragança Paulista: alerta {name.lower()} e ~{last['estimated']} casos estimados na semana de {start}. Casos por semana e o que fazer.",
                "Dengue em Bragança Paulista", body, last["start"])


# ---------------------------------------------------------------- forecast
WMO = {0: "céu limpo", 1: "poucas nuvens", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina",
       51: "garoa fraca", 53: "garoa", 55: "garoa forte", 56: "garoa gelada", 57: "garoa gelada",
       61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva gelada", 67: "chuva gelada",
       80: "pancadas de chuva", 81: "pancadas de chuva", 82: "temporal", 95: "trovoadas",
       96: "trovoadas com granizo", 99: "trovoadas com granizo"}
WMO_ICON = {0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️", 45: "🌫️", 48: "🌫️", 82: "⛈️", 95: "⛈️", 96: "⛈️", 99: "⛈️"}
WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def weather_icon(code):
    return WMO_ICON.get(code) or ("🌧️" if code in (55, 57, 63, 65, 66, 67, 81) else "🌦️" if code >= 51 else "🌡️")


def day_name(iso, first):
    d = date.fromisoformat(iso)
    if iso == first:
        return "Hoje"
    if (d - date.fromisoformat(first)).days == 1:
        return "Amanhã"
    return WEEKDAYS[d.weekday()].capitalize()


def forecast_page():
    f = read("forecast.json")
    if not f or not f.get("days"):
        return None
    days = f["days"]
    first = days[0]["date"]

    def sentence(d):
        rain = ""
        if (d.get("rain_chance") or 0) >= 20:
            rain = f", {d['rain_chance']}% de chance de chuva" + (f" ({num(d['rain_mm'])} mm)" if (d.get("rain_mm") or 0) >= 1 else "")
        return (f"{WMO.get(d['code'], 'tempo variável')}, máxima de {d['max']}° e mínima de {d['min']}°{rain}")

    today, tomorrow = days[0], days[1] if len(days) > 1 else None
    lead = f"<b>Hoje</b> ({long_date(first)}) em Bragança Paulista: {sentence(today)}."
    if tomorrow:
        lead += f" <b>Amanhã</b>: {sentence(tomorrow)}."
    weekend = [d for d in days[1:] if date.fromisoformat(d["date"]).weekday() >= 5]
    if weekend:
        hot = max(d["max"] for d in weekend)
        wet = [d for d in weekend if (d.get("rain_chance") or 0) >= 50]
        lead += (f" No fim de semana, máxima de até {hot}°" +
                 (f" e chuva provável no {' e no '.join(WEEKDAYS[date.fromisoformat(d['date']).weekday()] for d in wet)}." if wet
                  else " e pouca chance de chuva."))
    rows = "".join(
        f"<tr><td><b>{day_name(d['date'], first)}</b><br><span class='muted'>{date.fromisoformat(d['date']).strftime('%d/%m')}</span></td>"
        f"<td>{weather_icon(d['code'])} {e(WMO.get(d['code'], '—').capitalize())}</td>"
        f"<td class='r'><b>{d['max']}°</b> / {d['min']}°</td>"
        f"<td class='r'>{(str(d['rain_chance']) + '%') if d.get('rain_chance') is not None else '–'}"
        f"{'<br><span class=muted>' + num(d['rain_mm']) + ' mm</span>' if (d.get('rain_mm') or 0) >= 1 else ''}</td></tr>"
        for d in days)
    uv = today.get("uv")
    extra = (f"<h2>Sol e índice UV hoje</h2><p>O sol nasce às {e(today['sunrise'])} e se põe às {e(today['sunset'])}."
             + (f" O índice UV chega a {uv}" + (": use protetor solar e evite o sol entre 10h e 16h." if uv >= 6 else ".") if uv is not None else "")
             + "</p>")
    body = (f"<p class='lead'>{lead}</p><p><a class='btn' href='./#tempo'>Ver radar de chuva e previsão por hora</a></p>"
            f"<h2>Previsão para os próximos 7 dias</h2><table><tr><th>Dia</th><th>Tempo</th><th class='r'>Máx / mín</th>"
            f"<th class='r'>Chuva</th></tr>{rows}</table>{extra}"
            f"<p class='muted'>Fonte: Open-Meteo (modelos meteorológicos), atualizado várias vezes ao dia. "
            f"Para alertas oficiais de tempestade, consulte o INMET e a Defesa Civil (199).</p>")
    return page("previsao.html",
                "Previsão do tempo em Bragança Paulista · hoje, amanhã e 7 dias",
                f"Previsão do tempo para Bragança Paulista: hoje {WMO.get(today['code'], 'tempo variável')}, "
                f"máxima {today['max']}° e mínima {today['min']}°. Chuva, temperatura e UV para os próximos 7 dias.",
                "Previsão do tempo em Bragança Paulista", body, first)


# ---------------------------------------------------------------- events
def events_page():
    ev = read("events.json")
    if not ev or not ev.get("events"):
        return None
    today = (ev.get("updated_at") or date.today().isoformat())[:10]
    events = [x for x in ev["events"] if (x.get("end") or "") >= today or (not x.get("end") and x.get("posted"))]
    if not events:
        return None

    def when(x):
        if not x.get("start"):
            return f"anunciado em {date.fromisoformat(x['posted']).strftime('%d/%m')}"
        s, end = date.fromisoformat(x["start"]), date.fromisoformat(x.get("end") or x["start"])
        if end != s:
            return f"até {end.day}/{end.month:02d}" if x["start"] <= today else f"de {s.strftime('%d/%m')} a {end.strftime('%d/%m')}"
        label = "hoje" if x["start"] == today else f"{WEEKDAYS[s.weekday()]}, {s.strftime('%d/%m')}"
        return label + (f" às {x['time'].replace(':00', 'h').replace(':', 'h')}" if x.get("time") else "")

    def item(x):
        price = "grátis" if x.get("free") else (f"a partir de {brl(x['price'])}" if x.get("price") is not None else "")
        source = {"sympla": "Sympla", "ingressomaster": "IngressoMaster", "prefeitura": "Prefeitura"}.get(x.get("source"), "")
        name = f"<a href='{e(x['link'])}' rel='noopener'>{e(x['name'])}</a>" if x.get("link") else f"<b>{e(x['name'])}</b>"
        meta = " · ".join(p for p in (when(x), x.get("place"), price, source) if p)
        summary = f"<br>{e(x['summary'])}" if x.get("summary") else ""
        return f"<li>{name}<br><span class='muted'>{e(meta)}</span>{summary}</li>"

    dated = [x for x in events if x.get("start") and not (x["start"] < today and (x.get("end") or x["start"]) > x["start"])]
    running = [x for x in events if x not in dated]
    t = date.fromisoformat(today)
    saturday = t.toordinal() + (5 - t.weekday()) % 7
    weekend = [x for x in dated if saturday <= date.fromisoformat(x["start"]).toordinal() <= saturday + 1]
    free = sum(1 for x in events if x.get("free"))
    lead = (f"{len(events)} eventos e shows em Bragança Paulista na agenda, {free} deles gratuitos"
            + (f", {len(weekend)} no próximo fim de semana" if weekend else "") + ".")
    body = (f"<p class='lead'>{lead}</p><p><a class='btn' href='./#cidade'>Ver o painel da cidade</a></p>"
            + (f"<h2>Neste fim de semana</h2><ul>{''.join(item(x) for x in weekend)}</ul>" if weekend else "")
            + (f"<h2>Próximos eventos</h2><ul>{''.join(item(x) for x in dated if x not in weekend)}</ul>" if len(dated) > len(weekend) else "")
            + (f"<h2>Em cartaz e outros anúncios</h2><ul>{''.join(item(x) for x in running)}</ul>" if running else "")
            + "<p class='muted'>Fontes: eventos pagos do Sympla e do IngressoMaster e eventos gratuitos divulgados no site da Prefeitura. "
              "Confira data, horário e preço na página original antes de ir. Atualizado automaticamente várias vezes ao dia.</p>")
    return page("eventos.html",
                "Eventos e shows em Bragança Paulista · agenda e o que fazer no fim de semana",
                f"Agenda de Bragança Paulista: {len(events)} eventos e shows, {free} gratuitos. O que fazer no fim de semana, com data, local e preço.",
                "Agenda de eventos em Bragança Paulista", body, today)


# ---------------------------------------------------------------- main
PAGES = ("previsao.html", "eventos.html", "combustivel.html", "represa.html", "dengue.html")

def write_if_changed(name, text):
    path = os.path.join(ROOT, name)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                print(f"[same]  {name}")
                return
    except FileNotFoundError:
        pass
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[ok]    {name}")


def sitemap(lastmods):
    urls = [("", "hourly", "1.0", None)] + [(n, "daily", "0.8", lastmods.get(n)) for n in
                                            PAGES if n in lastmods] + \
           [("sobre.html", "monthly", "0.4", None), ("privacidade.html", "yearly", "0.2", None)]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, freq, prio, mod in urls:
        lines.append(f" <url><loc>{SITE}{path}</loc>{f'<lastmod>{mod}</lastmod>' if mod else ''}"
                     f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>")
    return "\n".join(lines + ["</urlset>", ""])


if __name__ == "__main__":
    lastmods = {}
    for name, build in (("previsao.html", forecast_page), ("eventos.html", events_page), ("combustivel.html", fuel_page),
                        ("represa.html", reservoir_page), ("dengue.html", dengue_page)):
        try:
            text = build()
        except Exception as err:  # noqa: BLE001  keep the previous page if the data is odd
            print(f"[error] {name}: {err}")
            text = None
        if text:
            write_if_changed(name, text)
        if os.path.exists(os.path.join(ROOT, name)):

            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                m = re.search(r'"dateModified": "([\d-]+)"', f.read())
            if m:
                lastmods[name] = m.group(1)
    write_if_changed("sitemap.xml", sitemap(lastmods))
