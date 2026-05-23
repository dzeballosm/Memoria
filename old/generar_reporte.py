#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################
print("reporte init.")

from anasac import mail
import pandas as pd
import pandas_toon
import glob
import time

import warnings
from sqlalchemy.sql import text
import requests, json



warnings.filterwarnings("ignore")
emails = ["jcamposs@anasac.cl"] #["analytics@anasac.com"]
# MODEL = "llama3.1:8b"
MODEL = "qwen2.5:1.5b-instruct-q8_0"
log_buffer = ""
template_prompt_noticia = ""

try:
  #el prompt sale desde un template
  with open("prompt_reporte.md", "r") as f:
    template_prompt_noticia=f.read()
  
  template_prompt_noticia=template_prompt_noticia.replace("\n", """\n\r""")
    
  #obtener las noticias mas importantes de los ultimos 8 dias
  persefone = anasac.db_persefone()
  noticias = pd.read_sql(text("""
  select distinct top 10 id, clasificacion_llm, publish_date as fecha, url, title as titulo
  from dsc.monitor_noticias_url 
  where status = 2 and status_llm = 1 and clasificacion_llm IN ('ALTA', 'MEDIA')
  and publish_date >= dateadd(day, -810, GETDATE()) --ULTIMOS 8 DIAS
  """), persefone)
  keywords = pd.read_sql(text("select * from corp.dsc.monitor_noticias_dict"), persefone)
  persefone.close()
  
  #complementar noticias con resultados JSON previos
  # persefone = anasac.db_persefone()
  # # Match all `.txt` files in a directory
  # files = glob.glob('files/*.json')
  # for f in files:
  #   tmp = f.split("_")[0].replace("files/", "")
  #   with open(f, "r") as file:
  #     data = json.loads(file.read())
  #     persefone.execute(text(f"""UPDATE dsc.monitor_noticias_url SET status_llm = 1, clasificacion_llm = upper('{data['relevancia']}') WHERE url = '{data['url']}'"""))
  # persefone.commit()
  # persefone.close()
  
  
  for i,n in noticias.iterrows():
    try:
      id = n["id"]
      #asumimos que la noticia json esta en la carpeta files
      with open(f"files/{id}_resumen.json", "r") as f:
        data = json.loads(f.read())
        resumen = data["resumen"]
        importancia = ";".join(data["importancia"])
        acciones = ";".join(data["acciones_sugeridas"])
        noticias.loc[i, "resumen_ejecutivo"] = resumen
        noticias.loc[i, "importancia"] = importancia
        noticias.loc[i, "acciones_sugeridas"] = acciones
    except Exception as e:
      print(f"no pude abrir el json para id {id} error:{e}")

  
  
  noticias_toon = noticias.to_toon()
  prompt = template_prompt_noticia.replace("@@NOTICIAS", noticias_toon)

  with open("prompt_final.txt", "w") as f:
    f.write(prompt)  

  # 
  # log_buffer += f"""
  # Se ha enviado las siguientes noticias en formato toon a <code>Llama3.2:1b</code> :
  #   <pre>{noticias_toon}</pre>
  #   <hr/>
  # """
  inicio_total = time.time()
  ##==========================================================
  payload = {
    "model": MODEL, #"llama3.2:1b-instruct-q4_K_M",
    "messages": [
      {"role": "system", "content": "Eres un analizador de noticias para el sector agricola/quimico y un experto en generación de informes HTML limpios y profesionales para gerentes. No inventes nada, limitate a la informacion que te es entregada."},
      {"role": "user", "content": f"""Aquí tienes un listado de noticias en formato TOON: \n {noticias_toon}.\n {prompt}"""},
    ],
    "options": {
      "num_ctx": 15000,
      "temperature": 0.3,
    },
    "stream": False,
    "keep_alive": "30m"   # importante: mantiene el contexto mucho tiempo
  }
  # print(payload)
  response = requests.post(
    "http://pandora.anasac.cl:10000/ollama/api/chat",
    json=payload
  )
  print(response.status_code)
  print(response.content)
  # log_buffer+= f"<br/>second prompt: <pre>{response.content}</pre><br/>"
  print("═" * 60)
  fin_total = time.time()
  
  # Extraer estadísticas de Ollama
  data = response.json()
  total_duration = data.get("total_duration", 0) / 1_000_000_000   # ns → segundos
  load_duration = data.get("load_duration", 0) / 1_000_000_000
  prompt_eval_count = data.get("prompt_eval_count", 0)
  prompt_eval_duration = data.get("prompt_eval_duration", 0) / 1_000_000_000
  eval_count = data.get("eval_count", 0)
  eval_duration = data.get("eval_duration", 0) / 1_000_000_000
  # Cálculos
  velocidad_prompt = prompt_eval_count / prompt_eval_duration if prompt_eval_duration > 0 else 0
  velocidad_generacion = eval_count / eval_duration if eval_duration > 0 else 0
  
  print("RESULTADOS DE RENDIMIENTO".center(60, "═"))
  print(f"Modelo usado        : {MODEL}")
  print(f"Tiempo total real   : {fin_total - inicio_total:.3f} segundos (Python)")
  print(f"Tiempo Ollama total : {total_duration:.3f} segundos")
  print(f"Carga del modelo    : {load_duration:.3f} segundos")
  print(f"Tokens prompt       : {prompt_eval_count}")
  print(f"Tokens generados    : {eval_count}")
  print(f"Velocidad prompt    : {velocidad_prompt:.1f} tokens/s")
  print(f"VELOCIDAD GENERACIÓN: {velocidad_generacion:.1f} tokens/s")
  print("═" * 60)
  data = response.json()["message"]["content"]
  
  with open("test.html", "w") as f:
    f.write(data)
  
  log_buffer = f"""MODEL: <b>{MODEL}</b><br/>
  {data}"""
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: Generador Reporte OK", attach_files=[], message=log_buffer)
except Exception as e:
  print(f"hubo un error en generar_reporte.py. ex: {e}")
  log_buffer += f"An error has ocurred <pre style='color:red'>{e}</pre>"
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: Generador Reporte Error", attach_files=[], message=log_buffer)
