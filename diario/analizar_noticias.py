#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################

BASE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..")
)
sys.path.append(BASE_DIR)

from utils.app_copilot import (
    create_conversation,
    ask_and_wait_reply,
    close_conversation
)

################ UTILS #######################

import pandas as pd
from sqlalchemy.sql import text
import re
from typing import Any, Dict
from datetime import date, timedelta

def parsear_mensaje(raw: str) -> Dict[str, Any]:
    # Normalizar a string
    if isinstance(raw, list):
        text = "\n".join(str(x) for x in raw)
    else:
        text = str(raw)

    # Convertir "\n" escapados a saltos reales (por si vienen así)
    text = text.replace("\\n", "\n").strip()

    def extraer(patron: str):
        m = re.search(patron, text, re.DOTALL)
        return m.group(1).strip() if m else None

    justificacion = extraer(r"-Justificacion:\s*(.*?)\n-Acciones:")
    acciones = extraer(r"-Acciones:\s*(.*?)\n-Score:")
    score = extraer(r"-Score:\s*(\d+)")

    return {"score": score, "justificacion": justificacion, "acciones": acciones}

persefone = None
conv = None

try:
    #leemos lo necesario desde persefone
    fecha = date.today() - timedelta(days=8)
    persefone = anasac.db_persefone()
    urls = pd.read_sql(text("SELECT ID, url FROM dsc.monitor_noticias_data WHERE (status = 0 AND fecha_noticia >= :fecha)"), persefone, params={"fecha": fecha})
    persefone.execute(text("UPDATE dsc.monitor_noticias_data SET status = 3 WHERE (fecha_noticia < :fecha)"), {"fecha": fecha})
    persefone.commit()
    
    conv = create_conversation(agente = "NewsRelevanceAnalyzer")
    watermark = None    
    with open(f"files/copilot_analizar.txt", "a", encoding="utf-8") as f:    
        f.write(f"Conversation ID: {conv.conversation_id}\n")
            
    for i, row in urls.iterrows():
        print(f"Analizando noticias {i}/{len(urls)}")
        url = row['url']
        aux, watermark = ask_and_wait_reply(conv=conv, text=url, watermark=watermark)
        
        with open(f"files/copilot_analizar.txt", "a", encoding="utf-8") as f:
            f.write("\n" + "=" * 80 + "\n")
            f.write(f"- ID: {row['ID']}\n")
            f.write(f"- URL: {url}\n")
            f.write(str(aux).replace("\\n", "\n").strip() + "\n")
            
        parsed = parsear_mensaje(aux)
    
        relevancia = parsed["justificacion"] if parsed["justificacion"] is not None else "sin importancia / parse fallido"
        score = parsed["score"] if parsed["score"] is not None else 0
        acciones = parsed["acciones"] if parsed["acciones"] is not None else "sin acciones / parse fallido"
        today = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
            
        if len(relevancia) > 1990:
            relevancia = relevancia[:1990] + "..."
        
        persefone.execute(
            text("""
                UPDATE dsc.monitor_noticias_data
                SET status = 1,
                    score = :score,
                    actualizacion_status = :today,
                    relevancia = :relevancia,
                    acciones = :acciones
                WHERE ID = :ID
            """),
            {"score": score, "acciones": acciones, "ID": row['ID'], "today": today, "relevancia": relevancia}
            )
        
        persefone.commit()
        
except Exception as e:
    print("Error: ", e)
    
finally:    
    if conv is not None: close_conversation(conv=conv)
    if persefone is not None: persefone.close()