"""Puerta de historial P2 para evidencia finalizada y trazable."""
from adaptador_reloj_p2 import instante
from auditoria_p2 import hash_payload, contenido_integridad
from validar_valores_p2 import validar_valores_p2


def validar_antecedente_historico_p2(a):
    """Valida evidencia histórica final; el hash detecta cambios, no autentica al proveedor."""
    requeridos = ("fixture_id", "home_team_id", "away_team_id", "league_id", "family",
                  "status", "values", "kickoff_at", "finished_at", "retrieved_at",
                  "source", "source_record_id", "request_id", "payload",
                  "payload_hash", "timestamp_quality", "observed_at")
    if not isinstance(a, dict) or any(k not in a for k in requeridos):
        return False, "procedencia_historica_incompleta"
    if not isinstance(a["source"], str) or not a["source"].strip():
        return False, "fuente_historica_invalida"
    if a["source_record_id"] is not None and (
        not isinstance(a["source_record_id"], str) or not a["source_record_id"].strip()
    ):
        return False, "registro_fuente_historico_invalido"
    if not isinstance(a["request_id"], str) or not a["request_id"].strip():
        return False, "solicitud_historica_invalida"
    if not isinstance(a["payload"], dict) or not isinstance(a["payload_hash"], str):
        return False, "evidencia_historica_invalida"
    if hash_payload(contenido_integridad(a)) != a["payload_hash"]:
        return False, "hash_historico_invalido"
    if not validar_valores_p2(a)[0]:
        return False, "valores_historicos_invalidos"
    if any(type(a.get(c)) is not int or a[c] <= 0 for c in
           ("fixture_id", "home_team_id", "away_team_id", "league_id")):
        return False, "identificadores_historicos_invalidos"
    if a["home_team_id"] == a["away_team_id"]:
        return False, "equipos_historicos_invalidos"
    inicio, fin, recuperado = (instante(a.get(c)) for c in
                               ("kickoff_at", "finished_at", "retrieved_at"))
    raw = a.get("observed_at")
    observado = instante(raw) if raw is not None else None
    if not inicio or not fin or not recuperado or not inicio < fin <= recuperado:
        return False, "reloj_historico_invalido"
    calidad = "provider_observed" if raw is not None else "retrieval_only"
    if a["timestamp_quality"] != calidad:
        return False, "calidad_temporal_historica_inconsistente"
    if raw is not None and (not observado or not fin <= observado <= recuperado):
        return False, "observacion_historica_invalida"
    return True, "antecedente_historico_auditable"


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
        huella_bruta = tuple(a.get(c) for c in (
            "home_team_id", "away_team_id", "league_id", "status", "kickoff_at",
            "finished_at", "retrieved_at", "observed_at", "values", "source",
            "source_record_id", "request_id", "payload", "payload_hash", "timestamp_quality"
        ))
        if fid in duplicados and duplicados[fid] != huella_bruta:
            return False, "fixture_duplicado_conflictivo"
        duplicados[fid] = huella_bruta
        if a.get("status") != "available":
            continue
        valido, _ = validar_antecedente_historico_p2(a)
        if not valido:
            continue
        inicio, fin, recuperado = (instante(a.get(c)) for c in ("kickoff_at", "finished_at", "retrieved_at"))
        if recuperado >= corte:
            continue
        huella = (a["home_team_id"], a["away_team_id"], a["league_id"], inicio, fin,
                  a["values"]["home"], a["values"]["away"])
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
