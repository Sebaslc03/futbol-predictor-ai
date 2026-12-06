

def main():
    if not RUTA.exists():
        raise SystemExit(f"ERROR: No existe {RUTA}")
    datos = json.loads(RUTA.read_text(encoding="utf-8"))
    partidos = datos.get("partidos", []) if isinstance(datos, dict) else datos
    if not isinstance(partidos, list):
        raise SystemExit("ERROR: El formato de partidos históricos no es válido.")

    estados = defaultdict(int)
    por_campo = defaultdict(int)
    por_liga = defaultdict(lambda: {"corners": 0, "total": 0})
    cualquier_estadistica = 0

    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        estado = str(partido.get("estadisticas_estado") or "sin_estado")
        estados[estado] += 1
        local, visitante = lados(partido)
        tiene_alguna = False
        for campo in CAMPOS:
            completo = tiene_valor(local, campo) and tiene_valor(visitante, campo)
            if completo:
                por_campo[campo] += 1
                tiene_alguna = True
        if any(local.values()) or any(visitante.values()):
            cualquier_estadistica += 1
        liga = str(partido.get("liga") or "Sin competición")
        por_liga[liga]["total"] += 1
        if tiene_valor(local, "corners") and tiene_valor(visitante, "corners"):
            por_liga[liga]["corners"] += 1

    total = len(partidos)
    disponibles = estados.get("disponibles", 0)
    incompletas = estados.get("incompletas", 0)
    sin_datos = estados.get("sin_datos", 0)
    reconocidos = disponibles + incompletas + sin_datos
    otros = total - reconocidos

    print("==============================================")
    print("VORTEX AI - DIAGNÓSTICO DE ESTADÍSTICAS")
    print("==============================================")
    print("Registros históricos revisados:", total)
    print("Estado 'disponibles':", disponibles)
    print("Estado 'incompletas':", incompletas)
    print("Estado 'sin_datos':", sin_datos)
    print("Estados no reconocidos:", otros)
    print("Partidos con al menos un dato estadístico:", cualquier_estadistica)
    print("----------------------------------------------")
    print("COBERTURA POR MERCADO (dato presente en ambos equipos)")
    for campo, etiqueta in CAMPOS.items():
        print(f"{etiqueta}: {por_campo[campo]} / {total}")
    print("----------------------------------------------")
    print("COMPETICIONES CON MAYOR COBERTURA DE CÓRNERS")
    ordenadas = sorted(por_liga.items(), key=lambda item: (item[1]["corners"], item[1]["total"]), reverse=True)
    for liga, conteo in ordenadas[:30]:
        print(f"{liga}: {conteo['corners']} partidos con córners / {conteo['total']} registros")
    print("==============================================")


if __name__ == "__main__":
    main()

