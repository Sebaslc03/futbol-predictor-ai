                "modelos_respaldo_global": 0,

        "partidos_sin_referencia": partidos_sin_referencia,

        "partidos_con_candidatos": partidos_con_candidatos,

        "total_competiciones_con_historial": total_ligas,

        "competiciones_destacadas_por_datos": (
            total_ligas_destacadas
        ),

        "filtros_selector": {
            "interesante_desde": UMBRAL_INTERESANTE,
            "alta_desde": UMBRAL_ALTA,
            "muy_alta_desde": UMBRAL_MUY_ALTA,
            "ligas_destacadas_maximas": LIMITE_LIGAS_DESTACADAS
        },

        "oportunidades_pendientes_de_cuota": (
            len(oportunidades_globales)
        ),

        "oportunidades": oportunidades_globales,

        "nota": (
            "Las probabilidades son estimaciones estadísticas experimentales, "
            "no garantías. V8 solo genera mercados cuando dispone de al menos "
            f"{MIN_PARTIDOS_EQUIPO} antecedentes previos del equipo en el mismo rol "
            f"y {MIN_PARTIDOS_REFERENCIA} partidos previos de su competición. "
            "No utiliza respaldos globales ni de competición como pronósticos. "
            "Los partidos sin muestra suficiente quedan sin probabilidades. "
            "Las oportunidades requieren modelo individual y confianza media. "
            "Las cuotas justas no son cuotas reales de Betano."
        ),

        "predicciones": predicciones
    }

    CARPETA.mkdir(
        parents=True,
        exist_ok=True
    )

    ARCHIVO_SALIDA.write_text(
        json.dumps(
            resultado,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    # ======================================================
    # INFORME DE EJECUCIÓN
    # ======================================================

    print("")
    print("========================================")
    print("       VORTEX AI - MOTOR V8")
    print("========================================")

    print("Historial original:", diagnostico["historico_validos"])

    print(
        "Partidos finalizados agregados:",
        diagnostico["partidos_finalizados_agregados"]
    )

    print(
        "Duplicados detectados:",
        diagnostico["duplicados_detectados"]
    )

    print("Historial combinado:", len(historial_global))

    print(
        "Partidos con estadísticas de córners:",
        len(historial_corners_global)
    )

    print("Competiciones con historial:", total_ligas)

    print("Ligas destacadas:", total_ligas_destacadas)

    print("Partidos analizados:", len(predicciones))

    print("Modelos individuales:", modelos_individuales)

    print("Respaldos desactivados: 0")

    print("Sin referencia suficiente:", partidos_sin_referencia)

    print("Partidos con modelo:", partidos_con_modelo)

    print(
        "Partidos con datos insuficientes:",
        partidos_con_datos_insuficientes
    )

    print("Partidos con candidatos:", partidos_con_candidatos)

    print(
        "Oportunidades pendientes de cuota:",
        len(oportunidades_globales)
    )

    print("")
    print("Archivo generado:", ARCHIVO_SALIDA)
    print("========================================")


# ==========================================================
# EJECUCIÓN
# ==========================================================

if __name__ == "__main__":

    try:
        construir_motor()

    except Exception as error:

        print("")
        print("ERROR EN EL MOTOR VORTEX AI:")
        print(str(error))

        sys.exit(1)
