#!/usr/bin/env python3
"""
Builds the static topic pages (combustivel.html, represa.html, dengue.html)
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


def page(slug, title, description, h1, body, updated_iso):
    other = [("combustivel.html", "Combustível"), ("represa.html", "Represa"), ("dengue.html", "Dengue")]
    nav = " · ".join(f'<a href="{s}">{n}</a>' for s, n in other if s != slug)
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(description)}">
<link rel="canonical" href="{SITE}{slug}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(description)}">
<meta property="og:type" content="article"><meta property="og:url" content="{SITE}{slug}"><meta property="og:locale" content="pt_BR">
<meta property="og:image" content="{SITE}og-image.png"><meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="icon-180.png"><meta name="theme-color" content="#0c5b57">
<script type="application/ld+json">{json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title, "description": description, "url": SITE + slug, "inLanguage": "pt-BR", "dateModified": updated_iso[:10], "isPartOf": {"@type": "WebSite", "name": "Bragança Paulista Agora", "url": SITE}}, ensure_ascii=False)}</script>
<style>body{{margin:0;font:16px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f3f6f5;color:#15221f}}
header{{background:linear-gradient(135deg,#0c5b57,#1a9a8f);color:#fff;padding:18px 16px}}header a{{color:#fff;text-decoration:none;font-weight:800;font-size:20px}}
main{{max-width:760px;margin:20px auto;background:#fff;border:1px solid #e1e8e6;border-radius:16px;padding:8px 24px 24px}}h1{{font-size:26px;line-height:1.25}}h2{{font-size:18px;margin-top:28px}}a{{color:#12807a}}
.lead{{font-size:18px}}.muted{{color:#5d6f6a;font-size:14px}}.btn{{display:inline-block;background:#0c5b57;color:#fff;border-radius:999px;padding:10px 18px;text-decoration:none;font-weight:600}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:15px}}th,td{{text-align:left;padding:7px 6px;border-bottom:1px solid #e1e8e6;vertical-align:top}}td.r,th.r{{text-align:right;white-space:nowrap}}
footer{{max-width:760px;margin:0 auto;padding:0 16px 40px;color:#5d6f6a;font-size:13px}}footer a{{color:#5d6f6a}}
@media (prefers-color-scheme:dark){{body{{background:#0e1514;color:#e6efec}}main{{background:#16201e;border-color:#24312e}}a{{color:#3fb6ad}}th,td{{border-color:#24312e}}.muted,footer,footer a{{color:#93a7a1}}.btn{{background:#3fb6ad;color:#0e1514}}}}
@media (max-width:600px){{main{{margin:0;border-radius:0;border-width:0 0 1px;padding:4px 16px 20px}}}}</style></head>
<body><header><a href="./">← Bragança Paulista Agora</a></header><main>
<h1>{e(h1)}</h1>
{body}
</main>
<footer>Veja também: {nav} · <a href="./">painel completo ao vivo</a> · <a href="sobre.html">Sobre</a> · <a href="privacidade.html">Privacidade</a><br>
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
                    f"{'compensa abastecer com etanol' if ratio <= 0.7 else 'a gasolina compensa mais'} (regra dos 70%). "
                    f"O etanol mais barato é {brl(ethanol['min'])}, no {e(ethanol['stations'][0]['name'])}.")

    summary = "".join(
        f"<tr><td><b>{e(FUEL_NAMES.get(p['product'], p['product']))}</b></td><td class='r'>{brl(p['min'])}</td>"
        f"<td class='r'>{brl(p['avg'])}</td><td class='r'>{brl(p['max'])}</td><td class='r'>{change(p) or '–'}</td></tr>"
        for p in products)
    sections = []
    for p in products:
        rows = "".join(
            f"<tr><td class='r'><b>{brl(s['price'])}</b></td><td>{e(s['name'])}<br><span class='muted'>{e(s.get('brand') or '')}"
            f"</span></td><td>{e(s['address'])}{' – ' + e(s['district']) if s.get('district') else ''}</td></tr>"
            for s in p["stations"])
        sections.append(f"<h2>{e(FUEL_NAMES.get(p['product'], p['product']))} em Bragança Paulista</h2>"
                        f"<table><tr><th class='r'>Preço</th><th>Posto</th><th>Endereço</th></tr>{rows}</table>")
    body = (f"<p class='lead'>{' '.join(lead)}</p>"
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


# ---------------------------------------------------------------- main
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
                                            ("combustivel.html", "represa.html", "dengue.html") if n in lastmods] + \
           [("sobre.html", "monthly", "0.4", None), ("privacidade.html", "yearly", "0.2", None)]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, freq, prio, mod in urls:
        lines.append(f" <url><loc>{SITE}{path}</loc>{f'<lastmod>{mod}</lastmod>' if mod else ''}"
                     f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>")
    return "\n".join(lines + ["</urlset>", ""])


if __name__ == "__main__":
    lastmods = {}
    for name, build in (("combustivel.html", fuel_page), ("represa.html", reservoir_page), ("dengue.html", dengue_page)):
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
