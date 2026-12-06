#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Muestra un resumen de los archivos de datos de VORTEX AI."""
import json
from pathlib import Path

archivos = [
    "datos/partidos.json",
    "datos/historico_resultados.json",
    "datos/predicciones.json",
]
print("VORTEX AI")
print("===================")
for nombre in archivos:
    archivo = Path(nombre)
    if not archivo.exists():
        print("NO EXISTE:", nombre)
        continue
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        print("\nARCHIVO:", nombre)
        if isinstance(datos, dict):
            for campo in (
                "total", "total_partidos", "total_predicciones",
                "partidos_historicos_utilizados", "partidos_con_modelo",
                "partidos_con_candidatos",
            ):
                if campo in datos:
                    print(campo, ":", datos[campo])
        elif isinstance(datos, list):
            print("REGISTROS:", len(datos))
    except Exception as error:
        print("ERROR LEYENDO", nombre, error)
