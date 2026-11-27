#!/usr/bin/env python3
"""Arma las filas de la hoja de despliegues a produccion con los PRs tuyos que ya llegaron a PRO.

Para cada repo de la hoja (una pestana por repo, configuradas en PESTANAS):
  1. Lee los Deployments exitosos de Production de GitHub y los separa en deploy de imagen
     (deploy*.yml / release*.yml) y de manifiestos (setup-k8s.yml).
  2. Para cada despliegue desde --desde, compara su commit contra el despliegue anterior del mismo tipo
     y saca los PRs a deploy_PRO que entraron en ese despliegue.
  3. Se queda con los PRs tuyos (autor del PR o de algun commit) y descarta los que ya estan en la hoja
     (archivo --registrados, con lo que devolvio la API de Sheets por pestana).

No escribe en la hoja ni toca los repos: imprime JSON con las filas listas para `append_values`.
Reutiliza las funciones de la skill pendientes-pro (lectura de Deployments, compare y detalle de PRs).
"""
import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pendientes-pro"))
import pendientes_pro as pp  # noqa: E402

# ---------- Configuración del equipo: ajústala antes de usar la skill ----------
SPREADSHEET_ID = "<id-de-la-hoja-de-despliegues>"  # el que va en docs.google.com/spreadsheets/d/<id>/edit
OWNER = "mi-org"  # organización de GitHub dueña de los repos
PESTANAS = {  # repo de GitHub -> nombre de su pestaña en la hoja
    "mi-bff": "BFF",
    "mi-servicio-pedidos": "Pedidos",
    "mi-servicio-pagos": "Pagos",
}
DESDE_DEFAULT = "2026-11-01"  # día desde el que se llena la hoja
# ---------- Fin de la configuración ----------
PR_EN_NOTAS = re.compile(r"PR #(\d+)")


def registrados_por_pestana(ruta):
    """{pestana: set(numeros de PR)} a partir de lo que ya tiene la hoja (cualquier celda con 'PR #N')."""
    if not ruta:
        return {}
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    return {pestana: {int(n) for fila in filas for celda in fila for n in PR_EN_NOTAS.findall(str(celda))}
            for pestana, filas in datos.items()}


def desde_utc(texto):
    """Fecha AAAA-MM-DD en hora CDMX -> datetime con zona, para comparar con las fechas ISO de GitHub."""
    return datetime.strptime(texto, "%Y-%m-%d").replace(tzinfo=pp.CDMX)


def iso_a_dt(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def candidatos_del_repo(repo, data, desde):
    """Por cada despliegue exitoso desde `desde`: los PRs que entraron respecto al anterior del mismo tipo."""
    out = {"repo": repo["name"], "full": repo["full"], "avisos": [], "candidatos": {}, "despliegues": 0}
    if "error" in data:
        out["error"] = data["error"]
        return out
    por_tipo = {"imagen": [], "manifiestos": []}
    for dep in pp.despliegues_exitosos(repo["full"], data["deployments"]["nodes"]):
        por_tipo[dep["tipo"]].append(dep)  # del mas reciente al mas viejo
    for tipo, lista in por_tipo.items():
        for i, dep in enumerate(lista):
            if iso_a_dt(dep["fecha"]) < desde:
                break
            out["despliegues"] += 1
            anterior = lista[i + 1] if i + 1 < len(lista) else None
            if not anterior:
                out["avisos"].append(f"El deploy de {tipo} {dep['sha'][:7]} ({pp.fecha(dep['fecha'])}) es el más "
                                     "viejo que guarda GitHub: no hay contra qué compararlo.")
                continue
            if anterior["sha"] == dep["sha"]:
                continue  # redeploy del mismo commit
            try:
                _, _, behind, commits = pp.compare(repo["full"], anterior["sha"], dep["sha"])
            except pp.GhError as e:
                out["avisos"].append(f"No se pudo comparar el deploy de {tipo} {dep['sha'][:7]}: {e}")
                continue
            if behind and not commits:
                out["avisos"].append(f"El deploy de {tipo} del {pp.fecha(dep['fecha'])} ({dep['sha'][:7]}) "
                                     "regresó a un commit anterior (rollback).")
            for c in commits:
                if (n := pp.numero_pr(c["message"])):
                    out["candidatos"].setdefault(n, []).append(dep)
    return out


def elegir_despliegue(pr, deps):
    """El despliegue que llevo el PR a PRO: el primer deploy de imagen si trae codigo, si no el de manifiestos."""
    paths = [f["path"] for f in pr["files"]["nodes"]]
    codigo, manifiestos, _ = pp.clasificar(paths)
    codigo = codigo or pr["files"]["totalCount"] > len(paths)  # mas de 100 archivos: se asume codigo
    ordenados = sorted(deps, key=lambda d: d["fecha"])
    imagen = next((d for d in ordenados if d["tipo"] == "imagen"), None)
    manif = next((d for d in ordenados if d["tipo"] == "manifiestos"), None)
    if codigo:
        return imagen or manif, manif if manifiestos else None
    if manifiestos:
        return manif or imagen, None
    return None, None


def notas(pr, dep, manif_extra):
    texto = (f"PR #{pr['number']} {pr['url']} · deploy de {dep['tipo']} {dep['sha'][:7]} "
             f"({dep['workflow']}) · run {dep['url']}")
    if manif_extra and manif_extra is not dep:
        texto += f" · manifiestos de PRO aplicados el {pp.fecha(manif_extra['fecha'])}"
    if dep.get("run_conclusion") not in (None, "success"):
        texto += f" · el run terminó en {dep['run_conclusion']} aunque el deploy salió bien"
    return texto


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Filas nuevas para la hoja de despliegues a PRO (solo lectura).")
    ap.add_argument("--desde", default=DESDE_DEFAULT, help=f"fecha AAAA-MM-DD (hora CDMX); default {DESDE_DEFAULT}")
    ap.add_argument("--registrados", help="JSON {pestana: filas} con lo que ya tiene la hoja, para no duplicar")
    ap.add_argument("--repo", action="append", help="solo estos repos (nombre del repo o de la pestana)")
    ap.add_argument("--autor", action="append", help="login de GitHub o email extra que cuenta como tuyo")
    args = ap.parse_args()

    repos = [{"owner": OWNER, "name": n, "full": f"{OWNER}/{n}", "pestana": p} for n, p in PESTANAS.items()]
    if args.repo:
        filtro = {x.lower() for x in args.repo}
        repos = [r for r in repos if r["name"].lower() in filtro or r["pestana"].lower() in filtro]
    if not repos:
        print(json.dumps({"error": f"Ningún repo coincide con {args.repo}"}, ensure_ascii=False))
        return 1

    datos, login = pp.consultar_repos(repos)
    emails, logins = pp.emails_propios(args.autor)
    if login:
        logins.add(login.lower())
    if not logins and not emails:
        print(json.dumps({"error": "No pude saber quién eres: revisa `gh auth status` o pasa --autor."}))
        return 1
    try:
        nombre = (pp.gh_json("api", "user", "--jq", "{name, login}") or {}).get("name") or login
    except pp.GhError:
        nombre = login
    ya = registrados_por_pestana(args.registrados)
    desde = desde_utc(args.desde)

    with ThreadPoolExecutor(max_workers=pp.HILOS) as ex:
        parciales = list(ex.map(lambda r: candidatos_del_repo(r, datos[r["full"]], desde), repos))
    pedidos = {o["full"]: set(o["candidatos"]) for o in parciales if o["candidatos"]}
    prs = pp.detalle_prs(pedidos) if pedidos else {}

    resultado = {"spreadsheetId": SPREADSHEET_ID, "desde": args.desde, "autor": nombre,
                 "identidad": ", ".join(sorted(logins | emails)), "sin_registrados": not args.registrados,
                 "repos": []}
    for repo, o in zip(repos, parciales):
        r = {"repo": repo["name"], "pestana": repo["pestana"], "despliegues": o["despliegues"],
             "avisos": o["avisos"], "filas": [], "ya_registrados": [], "sin_efecto": [], "de_otros": []}
        if o.get("error"):
            r["error"] = o["error"]
            resultado["repos"].append(r)
            continue
        detalle = prs.get(repo["full"], {})
        nuevas = []
        for n, deps in o["candidatos"].items():
            pr = detalle.get(n)
            if not pr or pr["baseRefName"] != pp.RAMA or not pr.get("mergeCommit"):
                continue
            dep, manif_extra = elegir_despliegue(pr, deps)
            resumen = {"numero": n, "titulo": pr["title"], "autor": (pr["author"] or {}).get("login")}
            if not pp.pr_es_mio(pr, logins, emails):
                if dep:
                    r["de_otros"].append({**resumen, "aplicado": pp.fecha(dep["fecha"])})
                continue
            if not dep:
                r["sin_efecto"].append(resumen)
                continue
            if n in ya.get(repo["pestana"], set()):
                r["ya_registrados"].append(resumen)
                continue
            nuevas.append((dep["fecha"], [pp.fecha(pr["mergedAt"]), pp.fecha(dep["fecha"]), nombre,
                                          pr.get("headRefName") or "", pr["title"], notas(pr, dep, manif_extra)]))
        r["filas"] = [fila for _, fila in sorted(nuevas, key=lambda x: x[0])]
        resultado["repos"].append(r)

    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
