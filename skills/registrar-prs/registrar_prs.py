"""Arma las filas de la hoja de control de PRs para los PRs de quien la corre.

Solo lee GitHub (con `gh`) y los JSON que la skill guarda desde Google Sheets. No escribe en la hoja:
imprime JSON con lo que hay que agregar o actualizar y Claude lo aplica con el conector de Sheets.

Subcomandos:
  preparar  --pestanas P            dice cuál es la pestaña de hoy y, si no existe, de cuál se duplica
  rollover  --pestanas P --filas F  requests para duplicar la pestaña anterior y quitar mergeados/cerrados
  registrar --pestanas P --filas F  requests (updateCells de tus filas + appendCells de las nuevas) para la
            [--celdas-pr C]          pestaña de hoy; C = get_spreadsheet de la columna B para saber qué celdas PR
            [--pr repo#N ...]        ya son hipervínculo
            [--sigue repo#N=M ...] [--desde AAAA-MM-DD]

La celda PR se escribe como =HYPERLINK("<url del PR>";"#N"), igual que el resto del equipo. El separador es `;`
porque la hoja está en locale es_ES y la API parsea formulaValue con el locale de la hoja.
"""
import argparse
import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

# ---------- Configuración del equipo: ajústala antes de usar la skill ----------
ORG = "mi-org"  # organización de GitHub dueña de los repos
CORTE = "2026-11-19"  # Sin carga inicial: el barrido solo toma PRs creados desde este día.
# Rama base -> texto de la columna Ambiente. Solo se registran PRs hacia estas ramas.
BASES = {"deploy_DEV": "DEV", "deploy_QA": "QA", "deploy_PRO": "PRO", "master": "master"}
# Repos que entran al barrido: los que empiezan con alguno de estos prefijos, más los de REPOS_EXTRA.
REPOS_PREFIJOS = ("mi-servicio-",)
REPOS_EXTRA = {"mi-bff"}
REPOS_FUERA = {"mi-front"}  # repos de la organización que no lleva esta hoja
# Repos fuera de la organización que sí se registran, por excepción pedida para cada uno. Forma:
#   "repo": {"owner": "<dueño en GitHub>", "bases": {"main": "main"},
#            "nota": "<texto para Notas en filas nuevas>", "jira": "No aplica"}
EXCEPCIONES = {}
# Login de GitHub -> nombre corto en la hoja. Si falta alguien, se usa su primer nombre de GitHub.
NOMBRES = {"login-de-github": "Nombre"}
# Claves de ticket en minúsculas que también se reconocen (por ejemplo "proy-123" en el nombre de la rama).
PROYECTOS_TICKET = ("proy",)
# ---------- Fin de la configuración ----------
ENCABEZADOS = ["Repo", "PR", "Título", "Ambiente", "Ronda", "Aprobado", "Responsables", "Revisor",
               "Jira", "Estado", "Notas"]
ESTADOS = {"OPEN": "Abierto", "MERGED": "Mergeado", "CLOSED": "Cerrado"}
CDMX = timezone(timedelta(hours=-6))  # México sin horario de verano desde 2022
RE_JIRA = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
RE_JIRA_MIN = re.compile(r"\b((?:" + "|".join(map(re.escape, PROYECTOS_TICKET)) + r")-\d+)\b", re.IGNORECASE)
RE_SIGUE = re.compile(r"sigue a #(\d+)", re.IGNORECASE)
RE_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CAMPOS_PR = """
  number title url state isDraft createdAt headRefName baseRefName
  author { login }
  repository { name }
  latestOpinionatedReviews(first: 30) { nodes { state author { __typename login ... on User { name } } } }
  reviews(first: 100) { nodes { state author { __typename login ... on User { name } } } }
  timelineItems(first: 250, itemTypes: [PULL_REQUEST_COMMIT, PULL_REQUEST_REVIEW, REVIEW_REQUESTED_EVENT,
                                        HEAD_REF_FORCE_PUSHED_EVENT]) {
    nodes {
      __typename
      ... on PullRequestCommit { commit { committedDate } }
      ... on PullRequestReview { submittedAt state author { __typename login } }
      ... on ReviewRequestedEvent { createdAt }
      ... on HeadRefForcePushedEvent { createdAt }
    }
  }
"""
CAMPOS_ESTADO = "number state author { login }"


def owner_de(repo):
    return EXCEPCIONES.get(repo, {}).get("owner", ORG)


def bases_de(repo):
    return EXCEPCIONES[repo]["bases"] if repo in EXCEPCIONES else BASES


def gh(args, entrada=None):
    r = subprocess.run(["gh", *args], input=entrada, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"gh {' '.join(args)} falló")
    return r.stdout


def graphql(query):
    return json.loads(gh(["api", "graphql", "--input", "-"], json.dumps({"query": query})))


def leer_prs(pares, campos):
    """pares: [(repo, numero)] -> {(repo, numero): pr | None}. Una consulta por cada 10 PRs."""
    salida, pares = {}, list(dict.fromkeys(pares))
    for i in range(0, len(pares), 10):
        trozo = pares[i:i + 10]
        partes = [f'p{j}: repository(owner: "{owner_de(repo)}", name: "{repo}") {{ pullRequest(number: {num}) {{ {campos} }} }}'
                  for j, (repo, num) in enumerate(trozo)]
        try:
            datos = graphql("query {\n" + "\n".join(partes) + "\n}")
        except RuntimeError as e:
            # Un repo inexistente tumba la consulta entera: se reintenta uno por uno.
            if len(trozo) == 1:
                salida[trozo[0]] = None
                continue
            for par in trozo:
                salida.update(leer_prs([par], campos))
            continue
        for j, par in enumerate(trozo):
            nodo = ((datos.get("data") or {}).get(f"p{j}") or {})
            salida[par] = nodo.get("pullRequest")
    return salida


def hoy():
    return datetime.now(CDMX).strftime("%Y-%m-%d")


def cargar(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def pestanas_de(ruta):
    datos = cargar(ruta)
    hojas = (datos.get("content") or datos).get("sheets", [])
    return [h["properties"] for h in hojas]


def valores_de(ruta):
    datos = cargar(ruta)
    if isinstance(datos, list):
        return datos
    return (datos.get("content") or datos).get("values", [])


def columnas(encabezado):
    pos = {nombre.strip(): i for i, nombre in enumerate(encabezado or [])}
    return {nombre: pos.get(nombre, i) for i, nombre in enumerate(ENCABEZADOS)}


def celda(fila, i):
    return fila[i].strip() if i < len(fila) and isinstance(fila[i], str) else (str(fila[i]) if i < len(fila) else "")


def estado_de_detalle(estado):
    """Estado escrito a mano para un PR abierto: no vacío y que no diga que ya se mergeó o cerró."""
    return bool(estado) and estado.lower() not in {e.lower() for e in ESTADOS.values() if e != "Abierto"}


class Formula(str):
    """Texto que va a la hoja como formulaValue y no como stringValue."""


def formula_pr(repo, numero):
    url = f"https://github.com/{owner_de(repo)}/{repo}/pull/{numero}"
    return Formula(f'=HYPERLINK("{url}";"#{numero}")')


def valor_api(valor):
    """Valor de Python -> CellData de la API. Vacío -> celda sin valor."""
    if isinstance(valor, Formula):
        return {"userEnteredValue": {"formulaValue": str(valor)}}
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return {"userEnteredValue": {"numberValue": valor}}
    if valor in (None, ""):
        return {}
    return {"userEnteredValue": {"stringValue": str(valor)}}


def celdas_pr_de(ruta):
    """get_spreadsheet con includeGridData de '<hoy>'!B1:B2000 -> {indice de fila: userEnteredValue}."""
    datos = cargar(ruta)
    hojas = (datos.get("content") or datos).get("sheets", [])
    bloques = (hojas[0].get("data") or [{}]) if hojas else [{}]
    salida = {}
    for i, fila in enumerate(bloques[0].get("rowData") or []):
        valores = fila.get("values") or [{}]
        salida[i] = valores[0].get("userEnteredValue") or {}
    return salida


def llave_de(fila, col):
    repo = celda(fila, col["Repo"])
    m = re.search(r"\d+", celda(fila, col["PR"]))
    return (repo, int(m.group())) if repo and m else None


def nombre(actor):
    login = (actor or {}).get("login") or ""
    if login in NOMBRES:
        return NOMBRES[login]
    completo = ((actor or {}).get("name") or "").strip()
    return completo.split()[0].capitalize() if completo else login


def es_bot(actor):
    return not actor or actor.get("__typename") == "Bot" or (actor.get("login") or "").endswith("[bot]")


def mi_login():
    return gh(["api", "user", "--jq", ".login"]).strip()


# ---------------------------------------------------------------- cálculo de columnas

def rondas_extra(pr):
    """Vueltas que se agregan dentro del PR: después de un review, commits nuevos y otra vez review pedido o hecho."""
    autor = (pr.get("author") or {}).get("login")
    eventos = []
    for n in pr["timelineItems"]["nodes"]:
        t = n["__typename"]
        if t == "PullRequestReview":
            if n.get("state") == "PENDING" or es_bot(n.get("author")) or n["author"].get("login") == autor:
                continue
            eventos.append((n["submittedAt"], "review"))
        elif t == "PullRequestCommit":
            eventos.append((n["commit"]["committedDate"], "commit"))
        elif t == "HeadRefForcePushedEvent":
            eventos.append((n["createdAt"], "commit"))
        elif t == "ReviewRequestedEvent":
            eventos.append((n["createdAt"], "pedido"))
    extra, hubo_review, pendiente = 0, False, False
    for _, tipo in sorted(eventos):
        if tipo == "commit":
            pendiente = pendiente or hubo_review
        elif pendiente:  # review pedido o hecho tras atender comentarios
            extra, pendiente = extra + 1, False
            hubo_review = tipo == "review"
        elif tipo == "review":
            hubo_review = True
    return extra


def aprobado(pr):
    estados = [r["state"] for r in pr["latestOpinionatedReviews"]["nodes"] if not es_bot(r.get("author"))]
    return "Sí" if "APPROVED" in estados and "CHANGES_REQUESTED" not in estados else "No"


def revisores(pr):
    """Solo quien ya envió un review (Approve, Changes requested o Comment). Un review pedido no cuenta."""
    autor = (pr.get("author") or {}).get("login")
    vistos = []
    for r in pr["reviews"]["nodes"]:
        a = r.get("author")
        if r.get("state") != "PENDING" and not es_bot(a) and a.get("login") != autor:
            vistos.append(nombre(a))
    return ", ".join(dict.fromkeys(v for v in vistos if v))


def sin_acentos(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").casefold()


def revisor_con_nuevos(actual, calculado):
    """Agrega a la celda los revisores que faltan, sin quitar ni reordenar lo que ya tiene."""
    ya = {sin_acentos(n.strip()) for n in actual.split(",") if n.strip()}
    nuevos = [n for n in calculado.split(", ") if n and sin_acentos(n) not in ya]
    return ", ".join([actual.strip()] + nuevos) if actual.strip() and nuevos else (actual or calculado)


def jira(pr):
    for texto in (pr["headRefName"], pr["title"]):
        for m in RE_JIRA.finditer(texto):
            if m.group(1) != "NOJIRA" and not m.group(1).startswith("NOJIRA"):
                return m.group(1)
        m = RE_JIRA_MIN.search(texto)
        if m:
            return m.group(1).upper()
    return "No aplica"


# ---------------------------------------------------------------- subcomandos

def preparar(a):
    fecha = hoy()
    props = pestanas_de(a.pestanas)
    actual = next((p for p in props if p["title"] == fecha), None)
    anteriores = sorted((p for p in props if RE_FECHA.match(p["title"]) and p["title"] < fecha),
                        key=lambda p: p["title"])
    fuente = anteriores[-1] if anteriores else None
    return {
        "hoy": fecha,
        "pestana_hoy": {"existe": bool(actual), "sheetId": actual and actual["sheetId"]},
        "fuente": fuente and {"title": fuente["title"], "sheetId": fuente["sheetId"]},
        "siguiente": "registrar" if actual else ("rollover" if fuente else "crear"),
    }


def id_nuevo(fecha, props):
    usados = {p["sheetId"] for p in props}
    nuevo = int(fecha.replace("-", ""))
    while nuevo in usados:
        nuevo += 1
    return nuevo


def rollover(a):
    fecha = hoy()
    props = pestanas_de(a.pestanas)
    if any(p["title"] == fecha for p in props):
        return {"hoy": fecha, "requests": [], "avisos": [f"La pestaña {fecha} ya existe; no se duplica."]}
    info = preparar(a)
    nuevo = id_nuevo(fecha, props)
    if not info["fuente"]:
        celdas = [{"userEnteredValue": {"stringValue": e}} for e in ENCABEZADOS]
        return {"hoy": fecha, "sheetId": nuevo, "fuente": None, "quitadas": [], "avisos": [], "requests": [
            {"addSheet": {"properties": {"sheetId": nuevo, "title": fecha, "index": 0,
                                         "gridProperties": {"frozenRowCount": 1}}}},
            {"updateCells": {"start": {"sheetId": nuevo, "rowIndex": 0, "columnIndex": 0},
                             "rows": [{"values": celdas}], "fields": "userEnteredValue"}}]}
    if not a.filas:
        raise SystemExit(f"Falta --filas con los valores de la pestaña {info['fuente']['title']}.")
    filas = valores_de(a.filas)
    col = columnas(filas[0] if filas else [])
    llaves ={i: llave_de(f, col) for i, f in enumerate(filas) if i > 0}
    estado_gh = leer_prs([k for k in llaves.values() if k], CAMPOS_ESTADO)
    quitar, avisos = [], []
    for i, k in llaves.items():
        en_hoja = celda(filas[i], col["Estado"]).lower()
        pr = estado_gh.get(k) if k else None
        if k and pr is None:
            avisos.append(f"Fila {i + 1}: no pude leer {k[0]}#{k[1]} en GitHub; se queda.")
        motivo = None
        if pr and pr["state"] in ("MERGED", "CLOSED"):
            motivo = ESTADOS[pr["state"]] + " en GitHub"
        elif en_hoja in ("mergeado", "cerrado"):
            motivo = celda(filas[i], col["Estado"]) + " en la hoja"
        if motivo:
            quitar.append({"fila": i + 1, "pr": f"{k[0]}#{k[1]}" if k else celda(filas[i], col["PR"]),
                           "motivo": motivo})
    requests = [{"duplicateSheet": {"sourceSheetId": info["fuente"]["sheetId"], "insertSheetIndex": 0,
                                    "newSheetId": nuevo, "newSheetName": fecha}}]
    for q in sorted(quitar, key=lambda q: -q["fila"]):  # de abajo hacia arriba para no mover índices
        requests.append({"deleteDimension": {"range": {"sheetId": nuevo, "dimension": "ROWS",
                                                       "startIndex": q["fila"] - 1, "endIndex": q["fila"]}}})
    return {"hoy": fecha, "sheetId": nuevo, "fuente": info["fuente"]["title"], "quitadas": quitar,
            "avisos": avisos, "requests": requests}


def parse_pr(texto):
    m = re.match(r"^\s*([\w.-]+)\s*#?\s*(\d+)\s*$", texto)
    if not m:
        raise SystemExit(f"--pr inválido: {texto!r} (usa repo#N)")
    return m.group(1), int(m.group(2))


def buscar_mios(desde):
    encontrados = []
    for base in BASES:
        salida = gh(["search", "prs", "--author", "@me", "--owner", ORG, "--base", base, "--state", "open",
                     "--created", f">={desde}", "--limit", "100", "--json", "repository,number,isDraft"])
        for p in json.loads(salida):
            repo = p["repository"]["name"]
            if p.get("isDraft") or repo in REPOS_FUERA:
                continue
            if repo.startswith(REPOS_PREFIJOS) or repo in REPOS_EXTRA:
                encontrados.append((repo, p["number"]))
    for repo, exc in EXCEPCIONES.items():
        for base in exc["bases"]:
            salida = gh(["search", "prs", "--author", "@me", "--repo", f"{exc['owner']}/{repo}", "--base", base,
                         "--state", "open", "--created", f">={desde}", "--limit", "100", "--json", "number,isDraft"])
            encontrados += [(repo, p["number"]) for p in json.loads(salida) if not p.get("isDraft")]
    return encontrados


def ronda_de(llave, prs, sigue, rondas_hoja, profundidad=0):
    pr = prs.get(llave)
    base = 1
    previo = sigue.get(llave)
    if previo and profundidad < 5:
        base = ronda_de(previo, prs, sigue, rondas_hoja, profundidad + 1) + 1
    calculada = base + (rondas_extra(pr) if pr else 0)
    return max(calculada, rondas_hoja.get(llave, 0))


def registrar(a):
    yo = mi_login()
    props = pestanas_de(a.pestanas)
    fecha = hoy()
    actual = next((p for p in props if p["title"] == fecha), None)
    if not actual:
        raise SystemExit(f"No existe la pestaña {fecha}: corre primero `rollover`.")
    filas = valores_de(a.filas)
    col = columnas(filas[0] if filas else ENCABEZADOS)
    en_hoja = {}
    for i, f in enumerate(filas):
        k = llave_de(f, col) if i > 0 else None
        if k and k not in en_hoja:
            en_hoja[k] = i
    avisos = []

    # Seguimientos: argumento --sigue o "Sigue a #M" en Notas.
    sigue = {}
    for k, i in en_hoja.items():
        m = RE_SIGUE.search(celda(filas[i], col["Notas"]))
        if m:
            sigue[k] = (k[0], int(m.group(1)))
    for s in a.sigue or []:
        izq, _, der = s.partition("=")
        k = parse_pr(izq)
        sigue[k] = (k[0], int(re.sub(r"\D", "", der)))

    rondas_hoja = {}
    for k, i in en_hoja.items():
        try:
            rondas_hoja[k] = int(float(celda(filas[i], col["Ronda"]) or 0))
        except ValueError:
            pass

    # Autor de cada fila de hoy: solo se tocan las tuyas.
    autores = leer_prs(list(en_hoja), CAMPOS_ESTADO)
    mias_en_hoja = [k for k, pr in autores.items() if pr and (pr.get("author") or {}).get("login") == yo]
    for k, pr in autores.items():
        if pr is None:
            avisos.append(f"Fila {en_hoja[k] + 1}: no pude leer {k[0]}#{k[1]} en GitHub.")

    pedidos = [parse_pr(p) for p in a.pr or []]
    barrido = buscar_mios(a.desde) if not a.solo_pr else []
    candidatos = list(dict.fromkeys(mias_en_hoja + pedidos + barrido + list(sigue)))
    candidatos += [v for v in sigue.values() if v not in candidatos]
    prs = leer_prs(candidatos, CAMPOS_PR)

    # Sin --celdas-pr no se sabe qué celdas PR ya son fórmula: se reescriben todas las tuyas (es idempotente).
    celdas_pr = celdas_pr_de(a.celdas_pr) if a.celdas_pr else None

    agregar, detalle, requests, actualizados, sin_cambios, omitidos = [], [], [], [], [], []
    sheet_id = actual["sheetId"]

    def update(fila_idx, nombre_col, valor):
        requests.append({"updateCells": {"start": {"sheetId": sheet_id, "rowIndex": fila_idx,
                                                   "columnIndex": col[nombre_col]},
                                         "rows": [{"values": [valor_api(valor)]}],
                                         "fields": "userEnteredValue"}})

    for k in sorted(dict.fromkeys(mias_en_hoja + pedidos + barrido)):
        pr = prs.get(k)
        etiqueta = f"{k[0]}#{k[1]}"
        if pr is None:
            omitidos.append({"pr": etiqueta, "motivo": "no existe o no se pudo leer"})
            continue
        if (pr.get("author") or {}).get("login") != yo:
            omitidos.append({"pr": etiqueta, "motivo": f"es de {pr['author']['login']}, no tuyo"})
            continue
        if pr["baseRefName"] not in bases_de(k[0]):
            omitidos.append({"pr": etiqueta, "motivo": f"va a {pr['baseRefName']}"})
            continue
        ronda = ronda_de(k, prs, sigue, rondas_hoja)
        calculado = {"Ronda": ronda, "Aprobado": aprobado(pr), "Revisor": revisores(pr),
                     "Estado": ESTADOS[pr["state"]]}
        if k in en_hoja:
            i = en_hoja[k]
            cambios = {}
            if pr["state"] == "OPEN" and estado_de_detalle(celda(filas[i], col["Estado"])):
                # Mientras el PR siga abierto, se respeta el detalle que lleva el equipo
                # ("Aprobado, falta merge", "Con comentarios", "Esperando review"...).
                calculado["Estado"] = celda(filas[i], col["Estado"])
            for c in ("Ronda", "Aprobado", "Estado"):
                viejo = celda(filas[i], col[c])
                if viejo != str(calculado[c]):
                    cambios[c] = [viejo, calculado[c]]
                    update(i, c, calculado[c])
            viejo = celda(filas[i], col["Revisor"])
            nuevo = revisor_con_nuevos(viejo, calculado["Revisor"])
            if nuevo != viejo:
                cambios["Revisor"] = [viejo, nuevo]
                update(i, "Revisor", nuevo)
            if celdas_pr is None or "formulaValue" not in celdas_pr.get(i, {}):
                cambios["PR"] = [celda(filas[i], col["PR"]), "hipervínculo"]
                update(i, "PR", formula_pr(*k))
            (actualizados if cambios else sin_cambios).append(
                {"fila": i + 1, "pr": etiqueta, "titulo": pr["title"], **({"cambios": cambios} if cambios else {})})
            continue
        if pr["state"] != "OPEN" and k not in pedidos:
            omitidos.append({"pr": etiqueta, "motivo": ESTADOS[pr["state"]].lower() + " y no estaba en la hoja"})
            continue
        if pr["isDraft"] and k not in pedidos:
            omitidos.append({"pr": etiqueta, "motivo": "borrador"})
            continue
        notas = f"Sigue a #{sigue[k][1]}" if k in sigue else EXCEPCIONES.get(k[0], {}).get("nota", "")
        valores = {"Repo": k[0], "PR": formula_pr(*k), "Título": pr["title"],
                   "Ambiente": bases_de(k[0])[pr["baseRefName"]],
                   "Responsables": nombre({"login": yo}), "Jira": EXCEPCIONES.get(k[0], {}).get("jira") or jira(pr),
                   "Notas": notas, **calculado}
        fila = [""] * (max(col.values()) + 1)
        for c, v in valores.items():
            fila[col[c]] = v
        agregar.append({"values": [valor_api(v) for v in fila]})
        detalle.append({"pr": etiqueta, "url": pr["url"], "ambiente": valores["Ambiente"], "ronda": ronda,
                        "revisor": valores["Revisor"] or "(sin revisor)", "jira": valores["Jira"]})

    # Filas nuevas al final, con appendCells: siempre desde la columna A y con la celda PR como fórmula,
    # sin depender de cómo append_values detecta la tabla ni de su valueInputOption.
    if agregar:
        requests.append({"appendCells": {"sheetId": sheet_id, "rows": agregar, "fields": "userEnteredValue"}})

    return {"hoy": fecha, "pestana": fecha, "sheetId": sheet_id, "agregar_detalle": detalle,
            "requests": requests, "actualizados": actualizados, "sin_cambios": sin_cambios,
            "omitidos": omitidos, "avisos": avisos}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for nombre_cmd in ("preparar", "rollover", "registrar"):
        s = sub.add_parser(nombre_cmd)
        s.add_argument("--pestanas", required=True, help="JSON de get_spreadsheet con sheets.properties")
        if nombre_cmd != "preparar":
            s.add_argument("--filas", required=nombre_cmd == "registrar", help="JSON de get_values (con encabezado)")
        if nombre_cmd == "registrar":
            s.add_argument("--pr", action="append", help="repo#N a registrar aunque sea anterior al corte")
            s.add_argument("--sigue", action="append", help="repo#N=M: el PR N sigue al M del mismo repo")
            s.add_argument("--desde", default=CORTE, help=f"fecha de creación mínima del barrido (def. {CORTE})")
            s.add_argument("--solo-pr", action="store_true", help="no barrer: solo --pr y tus filas de hoy")
            s.add_argument("--celdas-pr", help="JSON de get_spreadsheet (includeGridData) de la columna PR, "
                                               "'<hoy>'!B1:B2000; sin él se reescriben todas tus celdas PR")
    a = p.parse_args()
    if a.cmd == "registrar" and a.desde < CORTE:
        a.desde = CORTE
    try:
        res = {"preparar": preparar, "rollover": rollover, "registrar": registrar}[a.cmd](a)
    except RuntimeError as e:
        res = {"error": str(e)}
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
