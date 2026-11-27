#!/usr/bin/env python3
"""Pendientes de despliegue a PRO en los repos de un directorio.

Para cada repo con rama deploy_PRO en origin (GitHub):
  1. Busca el ultimo despliegue exitoso a Production en los Deployments de GitHub.
     - Imagen/codigo: corridas de deploy*.yml / release*.yml.
     - Manifiestos: corridas de setup-k8s.yml (job k8s-pro).
  2. Compara ese commit contra deploy_PRO y lista los PRs (y commits directos) que aun no llegan a PRO.
  3. Lista los PRs abiertos hacia deploy_PRO que ya tienen todos los approves.

Solo lectura: no hace fetch ni toca los repos locales; todo sale de la API de GitHub con `gh`.
Las consultas se agrupan (GraphQL por lotes de repos) porque abrir cada conexion puede tardar segundos.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

RAMA = "deploy_PRO"
AMBIENTES_PRO = ["Production", "production", "PRO", "Pro", "prod", "PRD"]
CDMX = timezone(timedelta(hours=-6))
MAX_COMMITS_COMPARE = 500
LOTE_REPOS = 3
LOTE_PRS = 40
HILOS = 8

# Archivos que no cambian lo que corre en PRO: CI, docs, pruebas y configuracion del repo.
NO_RUNTIME = [
    re.compile(p) for p in (
        r"^\.github/", r"^\.githooks/", r"^docs?/", r"(^|/)README[^/]*$", r"\.md$",
        r"^\.gitignore$", r"^\.gitattributes$", r"^\.editorconfig$", r"(^|/)CODEOWNERS$",
        r"^\.codacy", r"^sonar-project\.properties$", r"(^|/)src/test/", r"(^|/)__tests__/",
        r"\.(spec|test)\.[jt]sx?$", r"^\.husky/", r"^\.vscode/", r"^\.idea/",
    )
]
K8S = re.compile(r"^(kubernetes|k8s)/")
K8S_OTRO_AMBIENTE = re.compile(r"^(kubernetes|k8s)/overlays/(dev|qa|qas)/")
K8S_OVERLAY_PRO = re.compile(r"^(kubernetes|k8s)/overlays/pro/")

REPO_CAMPOS = """
  ref(qualifiedName:"refs/heads/deploy_PRO"){ target{ oid } }
  deployments(environments:$envs, first:50, orderBy:{field:CREATED_AT,direction:DESC}){
    nodes{ commitOid createdAt ref{name} statuses(first:10){ nodes{ state logUrl createdAt } } }
  }
  pullRequests(baseRefName:"deploy_PRO", states:OPEN, first:50, orderBy:{field:CREATED_AT,direction:DESC}){
    nodes{
      number title url isDraft createdAt author{login} reviewDecision mergeStateStatus
      latestOpinionatedReviews(first:30){ nodes{ state author{login} } }
      reviewRequests(first:20){ totalCount }
      commits(last:100){ nodes{ commit{ author{ email user{login} } } } }
      ultimo: commits(last:1){ nodes{ commit{ statusCheckRollup{ state } } } }
    }
  }"""

PR_CAMPOS = """number title url mergedAt baseRefName headRefName author{login} mergeCommit{oid}
  files(first:100){ totalCount nodes{ path } }
  commits(first:100){ totalCount nodes{ commit{ oid author{ email user{login} } } } }"""


class GhError(Exception):
    pass


DEBUG = bool(os.environ.get("PENDIENTES_PRO_DEBUG"))


def gh(*args, tolerar_error=False):
    inicio = time.monotonic()
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if DEBUG:
        print(f"[debug] {time.monotonic() - inicio:5.1f}s gh {' '.join(a[:60] for a in args[:2])}", file=sys.stderr)
    if r.returncode != 0 and not (tolerar_error and r.stdout.strip().startswith("{")):
        raise GhError((r.stderr or r.stdout).strip()[:300])
    return r.stdout


def gh_json(*args, tolerar_error=False):
    salida = gh(*args, tolerar_error=tolerar_error)
    return json.loads(salida) if salida.strip() else None


def graphql(query, envs=None):
    """GraphQL con resultado parcial: si un repo del lote no existe, los demas si regresan."""
    args = ["api", "graphql", "-f", f"query={query}"]
    for item in envs or []:
        args += ["-f", f"envs[]={item}"]
    data = gh_json(*args, tolerar_error=True)
    if data.get("errors") and not data.get("data"):
        raise GhError(data["errors"][0].get("message", "error de GraphQL"))
    return data.get("data") or {}, data.get("errors") or []


def fecha(iso):
    if not iso:
        return "?"
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(CDMX)
    return dt.strftime("%Y-%m-%d %H:%M")


def lotes(items, n):
    return [items[i:i + n] for i in range(0, len(items), n)]


def repos_del_directorio(base):
    candidatos = [base] + [os.path.join(base, d) for d in sorted(os.listdir(base))]
    repos = []
    for ruta in candidatos:
        if not os.path.isdir(os.path.join(ruta, ".git")):
            continue
        r = subprocess.run(["git", "-C", ruta, "remote", "get-url", "origin"], capture_output=True, text=True)
        m = re.search(r"github\.com[:/]([^/]+)/(.+?)(\.git)?$", r.stdout.strip())
        if m:
            repos.append({"dir": os.path.basename(ruta) or ruta, "owner": m.group(1), "name": m.group(2),
                          "full": f"{m.group(1)}/{m.group(2)}"})
    return repos


def emails_propios(extra):
    emails, logins = set(), set()
    r = subprocess.run(["git", "config", "--global", "user.email"], capture_output=True, text=True)
    if r.stdout.strip():
        emails.add(r.stdout.strip().lower())
    for x in extra or []:
        (emails if "@" in x else logins).add(x.lower())
    return emails, logins


def es_mio_autor(author, logins, emails):
    if not author:
        return False
    login = ((author.get("user") or {}).get("login") or "").lower()
    email = (author.get("email") or "").lower()
    return login in logins or email in emails or any(
        email.endswith(f"+{lg}@users.noreply.github.com") for lg in logins)


def pr_es_mio(pr, logins, emails):
    return ((pr.get("author") or {}).get("login") or "").lower() in logins or any(
        es_mio_autor(c["commit"]["author"], logins, emails) for c in pr["commits"]["nodes"])


def clasificar(paths):
    """codigo: requiere deploy de imagen. manifiestos: requiere setup-k8s a PRO."""
    codigo = any(not K8S.match(p) and not any(rx.search(p) for rx in NO_RUNTIME) for p in paths)
    k8s = [p for p in paths if K8S.match(p) and not K8S_OTRO_AMBIENTE.match(p)]
    return codigo, bool(k8s), bool(k8s) and not any(K8S_OVERLAY_PRO.match(p) for p in k8s)


def numero_pr(mensaje):
    titulo = mensaje.splitlines()[0] if mensaje else ""
    m = re.match(r"Merge pull request #(\d+)", titulo) or re.search(r"\(#(\d+)\)\s*$", titulo)
    return int(m.group(1)) if m else None


def aprobado(pr):
    """Todos los approves: reviewDecision APPROVED; sin regla de reviews, al menos uno y nada pendiente."""
    if pr["reviewDecision"]:
        return pr["reviewDecision"] == "APPROVED"
    estados = [r["state"] for r in pr["latestOpinionatedReviews"]["nodes"]]
    return "APPROVED" in estados and "CHANGES_REQUESTED" not in estados and pr["reviewRequests"]["totalCount"] == 0


# ---------- Fase 1: datos de todos los repos en pocas llamadas GraphQL ----------

def consultar_repos(repos):
    def un_lote(lote):
        partes = " ".join(f'r{i}: repository(owner:"{r["owner"]}",name:"{r["name"]}"){{ {REPO_CAMPOS} }}'
                          for i, r in enumerate(lote))
        q = f"query($envs:[String!]){{ viewer{{ login }} {partes} }}"
        try:
            return lote, *graphql(q, envs=AMBIENTES_PRO), None
        except GhError as e:
            return lote, {}, [], str(e)

    datos, login = {}, None
    with ThreadPoolExecutor(max_workers=HILOS) as ex:
        respuestas = list(ex.map(un_lote, lotes(repos, LOTE_REPOS)))
    for lote, data, errores, fallo in respuestas:
        if fallo:
            for r in lote:
                datos[r["full"]] = {"error": fallo}
            continue
        login = login or (data.get("viewer") or {}).get("login")
        for i, r in enumerate(lote):
            if data.get(f"r{i}") is None:
                msg = next((e.get("message") for e in errores if e.get("path", [None])[0] == f"r{i}"), "sin acceso")
                datos[r["full"]] = {"error": msg}
            else:
                datos[r["full"]] = data[f"r{i}"]
    return datos, login


# ---------- Fase 2: por repo, que workflow hizo cada despliegue y que falta en deploy_PRO ----------

def runs_de_deploy_pro(full):
    salida = gh("api", f"repos/{full}/actions/runs?branch={RAMA}&per_page=100",
                "--jq", ".workflow_runs[] | {id, path, conclusion, html_url}")
    return {str(r["id"]): r for r in (json.loads(l) for l in salida.splitlines() if l.strip())}


def despliegues_exitosos(full, deployments):
    """Genera, del mas reciente al mas viejo, cada despliegue exitoso con su tipo ('imagen' o 'manifiestos').

    Es un generador para que quien solo necesita el ultimo de cada tipo corte sin pedir mas corridas a la API.
    Tambien lo usa la skill registrar-despliegues-pro."""
    try:
        runs = runs_de_deploy_pro(full)
    except GhError:
        runs = {}
    for dep in deployments:
        ok = next((s for s in dep["statuses"]["nodes"] if s["state"] == "SUCCESS"), None)
        m = re.search(r"/actions/runs/(\d+)", (ok or {}).get("logUrl") or "")
        if not m:
            continue
        run_id = m.group(1)
        if run_id not in runs:
            try:
                runs[run_id] = gh_json("api", f"repos/{full}/actions/runs/{run_id}", "--jq",
                                       "{id, path, conclusion, html_url}")
            except GhError:
                runs[run_id] = {}
        run = runs[run_id]
        path = (run.get("path") or "").lower()
        info = {"sha": dep["commitOid"], "fecha": ok.get("createdAt") or dep["createdAt"],
                "ref": (dep.get("ref") or {}).get("name"), "workflow": os.path.basename(path),
                "run": run_id, "run_conclusion": run.get("conclusion"), "url": run.get("html_url")}
        if "setup-k8s" in path:
            yield {**info, "tipo": "manifiestos"}
        elif re.search(r"(deploy|release)[^/]*\.ya?ml$", path):
            yield {**info, "tipo": "imagen"}


def ultimo_despliegue(full, deployments):
    """Devuelve (imagen, manifiestos): el despliegue exitoso mas reciente de cada tipo."""
    ultimo = {}
    for dep in despliegues_exitosos(full, deployments):
        ultimo.setdefault(dep["tipo"], dep)
        if len(ultimo) == 2:
            break
    return ultimo.get("imagen"), ultimo.get("manifiestos")


def compare(full, base, head):
    commits, page = [], 1
    while True:
        d = gh_json("api", f"repos/{full}/compare/{base}...{head}?per_page=100&page={page}", "--jq",
                    "{status, ahead_by, behind_by, total_commits, commits: [.commits[] | "
                    "{sha, parents: [.parents[].sha], login: .author.login, message: .commit.message, "
                    "name: .commit.author.name, email: .commit.author.email, date: .commit.author.date}]}")
        commits += d["commits"]
        if len(commits) >= d["total_commits"] or not d["commits"] or len(commits) >= MAX_COMMITS_COMPARE:
            return d["status"], d["ahead_by"], d["behind_by"], commits
        page += 1


def fase2(repo, data):
    out = {"repo": repo["name"], "dir": repo["dir"], "full": repo["full"], "avisos": []}
    if "error" in data:
        out["error"] = data["error"]
        return out
    if not data.get("ref"):
        out["sin_rama"] = True
        return out
    head = out["head"] = data["ref"]["target"]["oid"]
    imagen, manif = ultimo_despliegue(repo["full"], data["deployments"]["nodes"])
    out["despliegue_imagen"], out["despliegue_manifiestos"] = imagen, manif
    for clave, dep in (("imagen", imagen), ("manifiestos", manif)):
        if not dep:
            continue
        try:
            _, ahead, behind, commits = compare(repo["full"], dep["sha"], head)
        except GhError as e:
            out["avisos"].append(f"No se pudo comparar {dep['sha'][:7]} contra {RAMA}: {e}")
            continue
        out[f"commits_{clave}"] = commits
        if clave == "imagen":
            out["adelante"] = ahead
            if behind:
                out["avisos"].append(f"En PRO corre {dep['sha'][:7]}, que tiene {behind} commits que no están en "
                                     f"{RAMA} (se desplegó desde {dep['ref'] or 'otra rama'}).")
    return out


# ---------- Fase 3: detalle de los PRs que aparecen en las comparaciones ----------

def detalle_prs(pedidos):
    """pedidos: {full: set(numeros)} -> {full: {numero: pr}}"""
    plano = [(full, n) for full, nums in pedidos.items() for n in sorted(nums)]
    resultado = {full: {} for full in pedidos}
    for lote in lotes(plano, LOTE_PRS):
        por_repo = {}
        for full, n in lote:
            por_repo.setdefault(full, []).append(n)
        alias = {f"r{i}": full for i, full in enumerate(por_repo)}
        partes = " ".join(
            f'r{i}: repository(owner:"{full.split("/")[0]}",name:"{full.split("/")[1]}"){{ '
            + " ".join(f"p{n}: pullRequest(number:{n}){{ {PR_CAMPOS} }}" for n in por_repo[full]) + " }"
            for i, full in enumerate(por_repo))
        try:
            data, _ = graphql(f"query{{ {partes} }}")
        except GhError:
            continue
        for a, full in alias.items():
            for n in por_repo[full]:
                pr = (data.get(a) or {}).get(f"p{n}")
                if pr:
                    resultado[full][n] = pr
    return resultado


def armar(out, data, prs, logins, emails, todos):
    if out.get("error") or out.get("sin_rama"):
        return out
    # PRs abiertos hacia deploy_PRO
    abiertos = []
    for pr in data["pullRequests"]["nodes"]:
        mio = pr_es_mio(pr, logins, emails)
        if not (mio or todos):
            continue
        checks = (((pr["ultimo"]["nodes"] or [{}])[0].get("commit") or {}).get("statusCheckRollup") or {}).get("state")
        abiertos.append({
            "numero": pr["number"], "titulo": pr["title"], "url": pr["url"], "autor": (pr["author"] or {}).get("login"),
            "mio": mio, "creado": pr["createdAt"], "aprobado": aprobado(pr), "decision": pr["reviewDecision"],
            "draft": pr["isDraft"], "merge_state": pr["mergeStateStatus"], "checks": checks,
            "aprobadores": sorted({r["author"]["login"] for r in pr["latestOpinionatedReviews"]["nodes"]
                                   if r["state"] == "APPROVED" and r.get("author")})})
    out["prs_aprobados"] = [p for p in abiertos if p["aprobado"]]
    out["prs_sin_aprobar"] = [p for p in abiertos if not p["aprobado"]]

    commits_img = out.pop("commits_imagen", [])
    commits_k8s = out.pop("commits_manifiestos", None)
    set_img = {c["sha"] for c in commits_img}
    set_k8s = None if commits_k8s is None else {c["sha"] for c in commits_k8s}
    validos = {n: p for n, p in prs.items() if p["baseRefName"] == RAMA and p.get("mergeCommit")}

    cubiertos, pendientes = set(), []
    for n, p in sorted(validos.items(), key=lambda kv: kv[1]["mergedAt"] or ""):
        mc = p["mergeCommit"]["oid"]
        cubiertos |= {c["commit"]["oid"] for c in p["commits"]["nodes"]} | {mc}
        paths = [f["path"] for f in p["files"]["nodes"]]
        codigo, manifiestos, solo_base = clasificar(paths)
        if p["files"]["totalCount"] > len(paths):
            codigo = True  # mas de 100 archivos: se asume que trae codigo
        falta = []
        if codigo and mc in set_img:
            falta.append("imagen")
        if manifiestos:
            if set_k8s is None:
                if mc in set_img:
                    falta.append("manifiestos?")
            elif mc in set_k8s:
                falta.append("manifiestos")
        if not falta and mc not in set_img:
            continue  # entro antes del ultimo deploy de imagen y sus manifiestos ya estan aplicados
        pendientes.append({
            "numero": n, "titulo": p["title"], "url": p["url"], "autor": (p["author"] or {}).get("login"),
            "merge": p["mergedAt"], "mio": pr_es_mio(p, logins, emails), "falta": falta,
            "imagen_desplegada": codigo and mc not in set_img, "solo_base_k8s": solo_base,
            "sin_falta": "" if falta else ("manifiestos ya aplicados" if manifiestos else "CI, docs o pruebas")})
    out["pendientes"] = pendientes

    # Commits directos: los de la cadena de primer padre de deploy_PRO que no son merge/squash de un PR.
    por_sha, cadena, actual = {c["sha"]: c for c in commits_img}, [], out.get("head")
    while actual in por_sha:
        cadena.append(por_sha[actual])
        actual = (por_sha[actual]["parents"] or [None])[0]
    directos = []
    for c in reversed(cadena):
        if c["sha"] in cubiertos or numero_pr(c["message"]):
            continue
        autor = {"email": c["email"], "user": {"login": c["login"]}}
        directos.append({"sha": c["sha"], "titulo": c["message"].splitlines()[0], "fecha": c["date"],
                         "autor": c["login"] or c["name"], "mio": es_mio_autor(autor, logins, emails),
                         "merge": len(c["parents"]) > 1})
    out["directos"] = directos

    out["tiene_algo_mio"] = bool(out["prs_aprobados"]) or any(p["mio"] and p["falta"] for p in pendientes) or any(
        d["mio"] for d in directos)
    out["tiene_algo"] = bool(out["prs_aprobados"]) or any(p["falta"] for p in pendientes) or bool(directos)
    return out


# ---------- Salida ----------

def etiqueta_falta(p):
    partes = []
    if "imagen" in p["falta"]:
        partes.append("falta deploy de imagen")
    if "manifiestos" in p["falta"] or "manifiestos?" in p["falta"]:
        txt = "faltan manifiestos (setup-k8s a PRO)" if "manifiestos" in p["falta"] else \
            "manifiestos sin registro de setup-k8s a PRO"
        if p["imagen_desplegada"]:
            txt = "imagen ya en PRO, pero " + txt
        if p["solo_base_k8s"]:
            txt += "; solo toca kubernetes/base, y setup-k8s solo corre si cambia overlays/pro"
        partes.append(txt)
    return "; ".join(partes)


def imprimir(resultados, todos, identidad):
    relevantes = [r for r in resultados if r.get("tiene_algo") and (todos or r.get("tiene_algo_mio"))]
    print(f"# Pendientes de PRO — {datetime.now(CDMX):%Y-%m-%d %H:%M} (hora CDMX)")
    print(f"Identidad: {identidad}{' — incluye cambios de todos' if todos else ''}\n")
    if not relevantes:
        print(f"Nada pendiente: no hay cambios {'' if todos else 'tuyos '}sin desplegar ni PRs aprobados hacia {RAMA}.\n")
    for r in relevantes:
        img, man = r.get("despliegue_imagen"), r.get("despliegue_manifiestos")
        print(f"## {r['repo']}")
        if img:
            extra = "" if img["run_conclusion"] in (None, "success") else f"; el run terminó en {img['run_conclusion']}"
            print(f"- En PRO: {img['sha'][:7]} desde {fecha(img['fecha'])} ({img['workflow']}, run {img['run']}{extra})."
                  f" {RAMA} va {r.get('adelante', 0)} commits adelante.")
        else:
            print("- Sin despliegue exitoso de imagen a PRO en los últimos 50 deployments de GitHub.")
        if man:
            print(f"- Manifiestos: último setup-k8s a PRO en {man['sha'][:7]} el {fecha(man['fecha'])}.")
        for a in r["avisos"]:
            print(f"- ⚠️ {a}")
        mios = [p for p in r["pendientes"] if p["mio"] and p["falta"]]
        otros = [p for p in r["pendientes"] if not p["mio"] and p["falta"]]
        sin_efecto = [p for p in r["pendientes"] if not p["falta"]]
        if mios:
            print("- Tuyos sin desplegar:")
            for p in mios:
                print(f"  - #{p['numero']} {p['titulo']} (merge {fecha(p['merge'])}) — {etiqueta_falta(p)}")
        if otros:
            print(f"- {'Sin desplegar' if todos else 'También se irían en el siguiente deploy'} (de otros):")
            for p in otros:
                print(f"  - #{p['numero']} {p['titulo']} ({p['autor']}, merge {fecha(p['merge'])}) — {etiqueta_falta(p)}")
        if sin_efecto:
            print("- Entraron después del último deploy pero no hace falta desplegarlos: "
                  + ", ".join(f"#{p['numero']} ({p['sin_falta']})" for p in sin_efecto) + ".")
        if r["directos"]:
            mios_d = [d for d in r["directos"] if d["mio"]]
            print(f"- Commits directos a {RAMA} sin PR: {len(r['directos'])} (tuyos: {len(mios_d)}).")
            for d in (r["directos"] if todos else mios_d)[:10]:
                print(f"  - {d['sha'][:7]} {d['titulo']} ({d['autor']}, {fecha(d['fecha'])})")
        if r["prs_aprobados"]:
            print(f"- PRs abiertos a {RAMA} con todos los approves:")
            for p in r["prs_aprobados"]:
                quien = ("" if p["mio"] else f" ({p['autor']})") + (" [draft: no se puede mergear así]" if p["draft"] else "")
                print(f"  - #{p['numero']} {p['titulo']}{quien} — aprobado por {', '.join(p['aprobadores']) or '?'};"
                      f" mergeable: {p['merge_state']}; checks: {p['checks'] or '-'} — {p['url']}")
        sin_ap = r["prs_sin_aprobar"]
        if sin_ap:
            print(f"- PRs abiertos a {RAMA} que aún no tienen todos los approves: "
                  + ", ".join(f"#{p['numero']}" + (" (draft)" if p["draft"] else "") for p in sin_ap) + ".")
        print()

    con_rama = [r for r in resultados if not r.get("sin_rama") and not r.get("error")]
    sin_rama = [r["repo"] for r in resultados if r.get("sin_rama")]
    errores = [f"{r['repo']} ({r['error']})" for r in resultados if r.get("error")]
    sin_deploy = [r["repo"] for r in con_rama if r not in relevantes and not r.get("despliegue_imagen")]
    limpios = [r["repo"] for r in con_rama if r not in relevantes and r.get("despliegue_imagen")]
    print("## Resumen")
    n = len(resultados)
    print(f"- {n} repo{'s' if n != 1 else ''} en el directorio; {len(con_rama)} con {RAMA} en origin; "
          f"{len(relevantes)} con pendientes.")
    if limpios:
        print(f"- Sin nada {'pendiente' if todos else 'tuyo pendiente'}: {', '.join(limpios)}.")
    if sin_deploy:
        print(f"- Sin despliegue de imagen a PRO registrado en GitHub, no se puede calcular lo pendiente: "
              f"{', '.join(sin_deploy)}.")
    if sin_rama:
        print(f"- Sin {RAMA} en origin (no se revisaron): {', '.join(sin_rama)}.")
    if errores:
        print(f"- No se pudieron leer: {'; '.join(errores)}.")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Pendientes de despliegue a PRO en los repos de un directorio.")
    ap.add_argument("directorio", nargs="?", default=os.getcwd())
    ap.add_argument("--todos", action="store_true", help="incluir cambios y PRs de cualquier autor")
    ap.add_argument("--autor", action="append", help="login de GitHub o email extra que cuenta como tuyo")
    ap.add_argument("--repo", action="append", help="revisar solo estos repos (nombre de carpeta o de repo)")
    ap.add_argument("--json", action="store_true", help="salida en JSON")
    args = ap.parse_args()

    repos = repos_del_directorio(os.path.abspath(args.directorio))
    if args.repo:
        filtro = {x.lower() for x in args.repo}
        repos = [r for r in repos if r["dir"].lower() in filtro or r["name"].lower() in filtro]
    if not repos:
        print(f"No hay repos de GitHub en {args.directorio}.")
        return 1

    datos, login = consultar_repos(repos)
    emails, logins = emails_propios(args.autor)
    if login:
        logins.add(login.lower())
    if not logins and not emails:
        print("No pude saber quién eres: revisa `gh auth status` o pasa --autor.")
        return 1

    with ThreadPoolExecutor(max_workers=HILOS) as ex:
        parciales = list(ex.map(lambda r: fase2(r, datos[r["full"]]), repos))

    pedidos = {}
    for o in parciales:
        for c in o.get("commits_imagen", []) + (o.get("commits_manifiestos") or []):
            if (n := numero_pr(c["message"])):
                pedidos.setdefault(o["full"], set()).add(n)
    prs = detalle_prs(pedidos) if pedidos else {}

    resultados = [armar(o, datos[o["full"]], prs.get(o["full"], {}), logins, emails, args.todos) for o in parciales]
    identidad = ", ".join(sorted(logins | emails))
    if args.json:
        print(json.dumps({"identidad": identidad, "repos": resultados}, ensure_ascii=False, indent=2, default=str))
    else:
        imprimir(resultados, args.todos, identidad)
    return 0


if __name__ == "__main__":
    sys.exit(main())
