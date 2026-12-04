            }
            marcador_probable = f"{marcador[0]} - {marcador[1]}"
            mercados_ordenados = [
                {
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                }
                for nombre, prob in sorted(
                    mercados.items(), key=lambda item: item[1], reverse=True
                )
            ]
            candidatos = [
                {
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                    "requiere_cuota": True,
                }
                for nombre, prob in mercados.items()
                if prob >= UMBRAL_PROBABILIDAD
            ]
            candidatos.sort(
                key=lambda item: item["probabilidad"], reverse=True
            )

            if minimo_muestras >= 8 and referencia_n >= 30:
                confianza = "Media"
            else:
                confianza = "Limitada"
            estado_modelo = "Muestra suficiente para evaluación"
            explicacion = (
                f"Modelo Poisson ajustado con {cantidad_local} partidos "
                f"previos del local, {cantidad_visitante} del visitante y "
                f"{referencia_n} partidos de referencia ({origen})."
            )

        analisis_corners = analizar_corners(
            local_id, visitante_id, fecha_partido,
            historial_corners_equipos, historial_corners_global
        )

        predicciones.append({
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
            "goles_esperados": goles_esperados,
            "marcador_mas_probable": marcador_probable,
            "muestras": {
                "local": cantidad_local,
                "visitante": cantidad_visitante,
                "referencia": referencia_n,
                "origen_referencia": origen,
            },
            "confianza": confianza,
            "estado_modelo": estado_modelo,
            "explicacion": explicacion,
            "mercados": mercados_ordenados,
            "candidatos_para_comparar_cuotas": candidatos,
            "analisis_corners": analisis_corners,
            "analisis_tarjetas": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de tarjetas.",
            },
            "analisis_tiros": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de tiros.",
            },
            "analisis_faltas": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de faltas.",
            },
        })

    resultado = {
        "modelo": "Poisson ajustado + análisis histórico de córners",
        "version": 4,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_historicos_utilizados": len(historial_global),
        "partidos_con_datos_de_corners": len(historial_corners_global),
        "partidos_analizados": len(predicciones),
        "partidos_con_datos_insuficientes": sum(
            p["confianza"] == "Baja" for p in predicciones
        ),
        "partidos_con_candidatos": sum(
            bool(p["candidatos_para_comparar_cuotas"]) for p in predicciones
        ),
        "nota": (
            "Probabilidades estadísticas experimentales, no garantías. "
            "Las cuotas justas son estimaciones del modelo y deben compararse "
            "con cuotas reales. Los mercados sin historial suficiente no se "
            "calculan ni se rellenan con valores inventados."
        ),
        "predicciones": predicciones,
    }

    CARPETA.mkdir(parents=True, exist_ok=True)
    ARCHIVO_SALIDA.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("MOTOR DE PREDICCIONES EJECUTADO (V4)")
    print("Partidos históricos válidos:", len(historial_global))
    print("Partidos históricos con córners:", len(historial_corners_global))
    print("Partidos analizados:", len(predicciones))
    print("Partidos con datos insuficientes:", resultado["partidos_con_datos_insuficientes"])
    print("Partidos con candidatos:", resultado["partidos_con_candidatos"])
    print("Archivo generado:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    try:
        construir_motor()
    except Exception as error:
        print("ERROR EN EL MOTOR:", error)
        sys.exit(1)
