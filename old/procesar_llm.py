#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################
print("procesar init")
from anasac import mail
import pandas as pd
import duckdb
import warnings
from sqlalchemy.sql import text
import requests, json, re
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

warnings.filterwarnings("ignore")
emails = ["analytics@anasac.com"]
MODEL = "qwen2.5:1.5b-instruct-q8_0"
#MODEL = "llama3.1:8b-instruct-q4_0"
log_buffer = ""
template_prompt_noticia = ""

try:
  #el prompt sale desde un template
  with open("prompt_noticia.md", "r") as f:
    template_prompt_noticia=f.read()
  
  
  #leemos lo necesario desde persefone
  persefone = anasac.db_persefone()
  targets = pd.read_sql(text("""
  SELECT top 3 
    M.id, M.url, M.title
  FROM dsc.monitor_noticias_url m
  LEFT JOIN dsc.monitor_noticias_resumen_llm R
    ON R.ID = M.ID
  where m.status = 1 
  and m.status_llm = 1
  AND R.RELEVANCE_SCORE IS NULL
  and m.publish_date >= dateadd(day, -14, GETDATE()) --ULTIMOS 14 DIAS
  """), persefone)
  keywords = pd.read_sql(text("select * from corp.dsc.monitor_noticias_dict"), persefone)
  persefone.close()
  log_buffer += f"<pre>"
  # Preparar session persistente con retries
  session = requests.Session()
  retries = Retry(total=3, backoff_factor=1, status_forcelist=[429,500,502,503,504])
  adapter = HTTPAdapter(max_retries=retries, pool_connections=10, pool_maxsize=10)
  session.mount("http://", adapter)
  session.mount("https://", adapter)
  headers = {"User-Agent": "monitor_noticias/1.0 (+https://anasac.cl)"}

  # Cargar stopwords desde la tabla en Persefone: dsc.monitor_noticias_stopwords
  # La tabla se asume con columna 'stopword' (si no existe, se intenta 'word').
  stopwords = []
  try:
    con_sw = anasac.db_persefone()
    try:
      df_sw = pd.read_sql(text("select stopword from dsc.monitor_noticias_stopwords"), con_sw)
      if 'stopword' in df_sw.columns:
        stopwords = [str(v).strip().lower() for v in df_sw['stopword'].dropna().unique()]
    except Exception:
      try:
        df_sw = pd.read_sql(text("select word from dsc.monitor_noticias_stopwords"), con_sw)
        if 'word' in df_sw.columns:
          stopwords = [str(v).strip().lower() for v in df_sw['word'].dropna().unique()]
      except Exception:
        stopwords = []
    con_sw.close()
  except Exception:
    stopwords = []

  if not stopwords:
    stopwords = [
      'spotify', 'bayer', 'leverkusen', 'futbol', 'deportes', 'farandula', 'entretenimiento',
      'celebridad', 'serie', 'pelicula', 'festival'
    ]

  # helper para parsear JSON robustamente
  def extract_json(text):
    # intentos directos
    try:
      return json.loads(text)
    except Exception:
      pass
    # intentar extraer primer objeto JSON con regex
    try:
      m = re.search(r"\{(?:[^{}]|(?R))*\}", text, re.DOTALL)
      if m:
        return json.loads(m.group(0))
    except Exception:
      pass
    # fallback: buscar la primera '{' y la última '}'
    try:
      start = text.find('{')
      end = text.rfind('}')
      if start != -1 and end != -1 and end > start:
        return json.loads(text[start:end+1])
    except Exception:
      pass
    # no se pudo parsear
    return None

  # ASUMIR QUE LOS MD estan en la carpeta files
  for i,t in targets.iterrows():
    # t = targets.iloc[0] #DEBUG
    try:
      log_buffer += f"-----------\n{t.id}\n"
      markdown_noticia = ""
      # cargar la versión completa del markdown (no usar short_path)
      full_path = f"files/{t.id}.md"
      print(full_path)
      if os.path.exists(full_path):
        with open(full_path, "r", encoding="utf-8") as f:
          markdown_noticia = f.read()
      else:
        log_buffer += f"No se encontro markdown para id {t.id}\n"
        continue

      # antes de construir prompt, comprobar stopwords en url, title o contenido corto
      combined_check = " ".join([str(t.url or ""), str(getattr(t, 'title', '') or ""), markdown_noticia[:1000]]).lower()
      matched_sw = None
      for sw in stopwords:
        if sw and sw in combined_check:
          matched_sw = sw
          break
      if matched_sw:
        log_buffer += f"SKIPPED id {t.id} due to stopword match: '{matched_sw}'\n"
        # marcar como procesado y clasificacion BAJA
        parsed = {
          "clasificacion": "BAJA",
          "relevance_score": 0.0,
          "summary": "Noticia descartada por stopword.",
          "important_elements": [],
          "suggested_actions": [],
          "impact_logistics": "",
          "impact_sales_projections": "",
          "confidence": 1.0,
          "notes": f"Skipped due to stopword '{matched_sw}'"
        }
        # guardar archivo resumen
        os.makedirs("files", exist_ok=True)
        with open(f"files/{t.id}_resumen.json", "w", encoding="utf-8") as f:
          f.write(json.dumps(parsed, indent=4, ensure_ascii=False))
        # insertar en tabla resumen y actualizar estado
        persefone = anasac.db_persefone()
        try:
          # insertar con clasificacion y relevance_score (skip -> parsed tiene valores)
          sw_relevance = parsed.get("relevance_score") if isinstance(parsed, dict) else None
          persefone.execute(text(
            "INSERT INTO dsc.monitor_noticias_resumen_llm (id, url, clasificacion, relevance_score, resumen_json, created_at) VALUES (:id, :url, :clas, :relevance_score, :resumen, GETDATE())"
          ), {"id": int(t.id), "url": t.url, "clas": parsed.get("clasificacion"), "relevance_score": sw_relevance, "resumen": json.dumps(parsed, ensure_ascii=False)})
        except Exception as ex_ins:
          log_buffer += f"\nWarning: no se pudo insertar resumen en BD para id {t.id} (skip): {ex_ins}\n"
        persefone.execute(text("UPDATE dsc.monitor_noticias_url SET status_llm = 1, clasificacion_llm = 'BAJA' WHERE id = :id"), {"id": t.id})
        persefone.commit()
        persefone.close()
        continue

      prompt = template_prompt_noticia.replace("@@markdown_noticia", markdown_noticia)

      payload = {
        "model": MODEL,
        "messages": [
          {"role": "system", "content": "Eres un asistente en español que ayuda a clasificar noticias para la empresa Anasac (sector agroquímico). Responde SIEMPRE en español y devuelve SOLO un JSON válido siguiendo las instrucciones del prompt."},
          {"role": "user", "content": prompt}
        ],
        "stream": False,
        "format": "json",
        "options": {
          "temperature": 0.2,
          "num_ctx": 15000
        }
      }
      log_buffer += f"Enviando solicitud LLM para id {t.id}...\n{prompt}\n"
      resp = session.post("http://pandora.anasac.cl:10000/ollama/api/chat", json=payload, headers=headers)
      last_resp = resp
      log_buffer += f"status: {resp.status_code} elapsed: {getattr(resp.elapsed, 'total_seconds', lambda: 0)():.2f}s size: {len(resp.content)}\n"
      print(f"status: {resp.status_code} elapsed: {getattr(resp.elapsed, 'total_seconds', lambda: 0)():.2f}s size: {len(resp.content)}\n")
      content = ""
      try:
        content = resp.json().get("message", {}).get("content", "")
      except Exception:
        content = resp.text

      parsed = extract_json(content)
      if parsed is None:
        # intentar reintentar con instruccion estricta
        log_buffer += f"JSON parse failed for id {t.id}, attempting strict re-prompt\n"
        retry_prompt = "RESPONDE SOLO CON JSON VALIDO. Si no puedes, devuelve {\"error\":\"unable_to_parse\"}.\n" + prompt
        payload["messages"][1]["content"] = retry_prompt
        resp2 = session.post("http://pandora.anasac.cl:10000/ollama/api/chat", json=payload, headers=headers, timeout=500)
        last_resp = resp2
        try:
          content2 = resp2.json().get("message", {}).get("content", "")
        except Exception:
          content2 = resp2.text
        parsed = extract_json(content2)

      if parsed is None:
        log_buffer += f"Failed to parse JSON for id {t.id}. Raw response truncated:\n{content[:200]}\n"
        parsed = {"error": "parse_failed", "raw": content[:1000]}

      # si llegamos aquí, registramos métricas relacionadas con la llamada y la respuesta
      try:
        payload_bytes = len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
      except Exception:
        payload_bytes = None
      try:
        response_bytes = len(last_resp.content) if 'last_resp' in locals() and last_resp is not None else None
      except Exception:
        response_bytes = None
      try:
        latency_s = last_resp.elapsed.total_seconds() if 'last_resp' in locals() and hasattr(last_resp, 'elapsed') else None
      except Exception:
        latency_s = None

      # extraer scores si están presentes
      relevance_score = None
      confidence_val = None
      for key in ("relevance_score", "relevancia", "relevancia_score", "score"):
        if key in (parsed or {}):
          try:
            relevance_score = float(parsed.get(key))
            break
          except Exception:
            try:
              relevance_score = float(str(parsed.get(key)).replace(',', '.'))
              break
            except Exception:
              relevance_score = None
      if "confidence" in (parsed or {}):
        try:
          confidence_val = float(parsed.get("confidence"))
        except Exception:
          try:
            confidence_val = float(str(parsed.get("confidence")).replace(',', '.'))
          except Exception:
            confidence_val = None

      log_buffer += f"METRICS id={t.id} payload_bytes={payload_bytes} response_bytes={response_bytes} latency_s={latency_s} relevance_score={relevance_score} confidence={confidence_val}\n"

      # normalizar campos y compatibilidad
      # posibles claves: 'classification'|'clasificacion'|'relevancia'
      cls = None
      for k in ["clasificacion", "classification", "relevancia", "classification_label"]:
        if k in parsed:
          cls = str(parsed[k]).upper()
          break
      # mapear inglés a español si es necesario
      if cls in ["HIGH", "ALTA", "HIGHER"]:
        cls = "ALTA"
      elif cls in ["MEDIUM", "MEDIA"]:
        cls = "MEDIA"
      elif cls in ["LOW", "BAJA"]:
        cls = "BAJA"

      # intentar inferir desde relevance_score si está presente y priorizarlo
      score = parsed.get("relevance_score") or parsed.get("score") or parsed.get("relevancia_score")
      try:
        sc = float(score) if score is not None else None
      except Exception:
        try:
          sc = float(str(score).replace(',', '.'))
        except Exception:
          sc = None

      if sc is not None:
        # Aplicar umbrales solicitados: >=0.7 ALTA, >=0.4 MEDIA, <0.4 BAJA
        if sc >= 0.7:
          cls = "ALTA"
        elif sc >= 0.4:
          cls = "MEDIA"
        else:
          cls = "BAJA"
      else:
        # si no hay score y cls no fue deducido, asegurar un valor por defecto
        if cls is None:
          cls = "BAJA"

      parsed["clasificacion"] = cls
      parsed["url"] = t.url
      parsed["id"] = t.id

      # guardar resumen
      os.makedirs("files", exist_ok=True)
      with open(f"files/{t.id}_resumen.json", "w", encoding="utf-8") as f:
        data_content = json.dumps(parsed, indent=4, ensure_ascii=False)
        f.write(data_content)
        log_buffer += f"\n{data_content}\n"

      # insertar resumen en tabla específica y actualizar estado en la tabla principal
      persefone = anasac.db_persefone()
      try:
        # Intentar insertar el JSON en una tabla separada: dsc.monitor_noticias_resumen_llm
        # La tabla debe tener al menos columnas (id INT, url NVARCHAR(...), clasificacion NVARCHAR(32), relevance_score FLOAT, resumen_json NVARCHAR(MAX), created_at DATETIME)
        persefone.execute(text(
          "INSERT INTO dsc.monitor_noticias_resumen_llm (id, url, clasificacion, relevance_score, resumen_json, created_at) VALUES (:id, :url, :clas, :relevance_score, :resumen, GETDATE())"
        ), {"id": int(t.id), "url": t.url, "clas": cls, "relevance_score": relevance_score, "resumen": data_content})

      except Exception as ex_ins:
        # si la inserción falla, no detenemos el flujo: registramos en log_buffer
        log_buffer += f"\nWarning: no se pudo insertar resumen en BD para id {t.id}: {ex_ins}\n"

      # actualizar estado en la tabla principal (parameterizado)
      persefone.execute(text("UPDATE dsc.monitor_noticias_url SET status_llm = 1, clasificacion_llm = :clas WHERE id = :id"), {"clas": cls, "id": t.id})
      persefone.commit()
      persefone.close()
    except Exception as e:
      print(f"no se pudo procesar el id {t.id}\n{t.url}\n{e}")
    # break #quitar
  log_buffer += f"</pre> \nprocess ended"
  #mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: LLM OK", attach_files=[], message=log_buffer)
except Exception as e:
  print(f"hubo un error en procesar_llm. ex: {e}")
  log_buffer += f"</pre>process ended. \n An error has ocurred <pre style='color:red'>{e}</pre>"
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: LLM Error", attach_files=[], message=log_buffer)
