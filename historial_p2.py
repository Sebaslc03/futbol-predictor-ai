""""Puerta de historial P2 para antecedentes ya validados."""
from adaptador_reloj_p2 import instante
from validar_valores_p2 import validar_valores_p2


def evaluar_historial_p2(objetivo, antecedentes):
    if not isinstance(objetivo, dict) or not isinstance(antecedentes, list):
        return False, "entrada_invalida"
    corte = instante(objetivo.get("kickoff_at"))

    def id_valido(v):
        return type(v) is int and v > 0

    campos = ("fixture_id", "home_team_id", "away_team_id", "league_id")
    familia = objetivo.get("family")
    familias = {"corners", "yellows", "shots_on_target", "total_shots", "fouls"}
    if not isinstance(familia, str) or familia not in familias:
        return False, "objetivo_invalido"
    if not corte or any(not id_valido(objetivo.get(c)) for c in campos) or objetivo["home_team_id"] == objetivo["away_team_id"]:
        return False, "objetivo_invalido"
    locales, visitantes, referencia, vistos, duplicados = set(), set(), set(), {}, {}
    for a in antecedentes:
        if not isinstance(a, dict):
            continue
        fid = a.get("fixture_id")
        if not id_valido(fid) or fid == objetivo["fixture_id"] or a.get("family") != familia:
            continue
        # Detectar conflictos antes de filtrar status o timestamps: una copia
        # incompleta/no disponible no debe ocultar otra versión del mismo fixture.
        huella_bruta = tuple(repr(a.get(c)) for c in (
            "home_team_id", "away_team_id", "league_id", "status", "kickoff_at",
            "finished_at", "retrieved_at", "observed_at", "values"
        ))
        if fid in duplicados and duplicados[fid] != huella_bruta:
            return False, "fixture_duplicado_conflictivo"
        duplicados[fid] = huella_bruta
        if a.get("status") != "available":
            continue
        inicio, fin, recuperado = (instante(a.get(c)) for c in ("kickoff_at", "finished_at", "retrieved_at"))
        observado = instante(a.get("observed_at")) if a.get("observed_at") is not None else None
        if not inicio or not fin or not recuperado or not inicio < fin <= recuperado < corte:
            continue
        if a.get("observed_at") is not None and (not observado or not inicio < observado <= recuperado):
            continue
        if not validar_valores_p2(a)[0] or any(not id_valido(a.get(c)) for c in ("home_team_id", "away_team_id", "league_id")) or a["home_team_id"] == a["away_team_id"]:
            continue
        huella = (a["home_team_id"], a["away_team_id"], a["league_id"], inicio, fin, a["values"]["home"], a["values"]["away"])
        if fid in vistos and vistos[fid] != huella:
            return False, "fixture_duplicado_conflictivo"
        vistos[fid] = huella
    for fid, (local, visitante, liga, *_) in vistos.items():
        if local == objetivo["home_team_id"]:
            locales.add(fid)
        if visitante == objetivo["away_team_id"]:
            visitantes.add(fid)
        if liga == objetivo["league_id"]:
            referencia.add(fid)
    return (len(locales) >= 3 and len(visitantes) >= 3 and len(referencia) >= 8,
            {"local": len(locales), "visitante": len(visitantes), "referencia": len(referencia)})
"