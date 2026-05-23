#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################
from anasac import mail
import pandas as pd
import duckdb
import warnings
from sqlalchemy.sql import text
import requests, json
#API token obtenido desde el key vault
# kv_rrhh = az_key_vault.KeyVaultClient("https://kv-analytics-user.vault.azure.net/")


warnings.filterwarnings("ignore")
emails = ["analytics@anasac.com"]

log_buffer = "<h3>Keywords</h3>"



try:
  ### APIs KEY ###
  GNEWS_API_KEY = "0b82f345df9c9612ceaa046a4a5c8652"
# WORLDNEWS_API_KEY = "f02e35d61f2846eeace2a18bf9e4b1d9"
  NEWSDATA_API_KEY = "pub_4ac546aaa0f84735a7adc3be9557c8d0"
  
  #leemos lo necesario desde persefone
  persefone = anasac.db_persefone()
  df = pd.read_sql(text("select * from corp.dsc.monitor_noticias_dict"), persefone)
  sitios = pd.read_sql(text("select base_url from corp.dsc.monitor_noticias_admitted_sites"), persefone)
  persefone.close()
  
  
  #buscaremos la api key y preparamos lo necesario para interactuar con la api de noticias
  sitios_admitidos = ",".join(sitios["base_url"])
  log_buffer += f"Consultando keywords\n<pre>"
  
  
  
  
  acum = pd.DataFrame() #acumulador de url desde api
  
  #proceso de captura de enlaces
  for i, k in df.iterrows():
    # k = df.iloc[0]  #debug
    keyword = k["keyword"]
    print("-------------------")
    print(f"keyword: {keyword}")
    log_buffer += f"\n------------\nkeyword:{keyword}\n"    #realizar busqueda
    #para mejorar los parametros de la url usar la documentacion oficial: https://docs.gnews.io/endpoints/search-endpoint
    # url = f"https://api.worldnewsapi.com/search-news?text={keyword}&language=es&news-sources={sitios_admitidos}"
    url = f"https://gnews.io/api/v4/search?q=\"{keyword}\"&apikey={GNEWS_API_KEY}"
    print(url)
    headers = {
      # 'x-api-key': api_key
    }
    response = requests.get(url, headers=headers, timeout=20)
    response.encoding = 'utf-8'
    log_buffer += f"response {response.status_code}\n" #X-API-Quota-Left:{response.headers['X-API-Quota-Left']}\n"
    
    
    if response.status_code == 200:
      data = response.json()
      #capturamos listado de enlaces
      # df = pd.DataFrame(data["news"]) #worldnewsapi
      df = pd.DataFrame(data["articles"]) #gnews.io
      if len(df) == 0:
        log_buffer += f"found 0 results\n"
        continue
      df["text"] = df["description"].astype(str).str.slice(0, 1000) if "description" in df.columns else ""
      df["summary"] = df["content"].astype(str).str.slice(0, 1000) if "content" in df.columns else ""
      df["publish_date"] = pd.to_datetime(df["publishedAt"])
      df["country"] = df["source"].apply(lambda x: x["country"] if "country" in x else None)
      df["base_site"] = df["source"].apply(lambda x: x["url"] if "url" in x else None)
      acum = pd.concat([acum, df])
      log_buffer += f"found {len(df)} results\n"
      log_buffer += f"{df[['publish_date','title', 'url']].to_html()}"
  #indicamos que terminamos la catura e indicamos que iniciaremos scraping de contenido    
  log_buffer += f"done.\n extracting url content...\n"  
  
  #revisamos que no hayan URL duplicadas ni consultadas previamente
  persefone = anasac.db_persefone()
  url_existing = pd.read_sql(text("select distinct url from corp.dsc.monitor_noticias_url"), persefone)
  #descartar URL que ya visitamos previamente
  df = duckdb.query("""
    select 
       x.id
      ,x.title
      ,x.text
      ,x.summary
      ,x.url
      ,x.image
      ,NULL AS video
      ,x.publish_date
      ,NULL AS author
      ,NULL AS authors
      ,null AS language
      ,NULL AS source_country
      ,NULL AS category
      ,x.rn
      ,x.base_site 
      ,0 as status
      ,0 as status_llm
    from (
      select 
        a.*, 
        row_number() over (partition by a.url order by 1) as rn 
      FROM acum a
      LEFT JOIN url_existing u
        on u.url = a.url
      where u.url is NULL
    ) x
    where x.rn = 1
  """).to_df()
  log_buffer = "<h3>Resultados (URL)</h3>"
  #almacenamos la data a persefone (para registrar que las vimos)
  if len(df) > 0:
    print("hay noticias nuevas")
    log_buffer += f"{df[['publish_date','title', 'url']].to_html()}<pre>"
    for c in df.columns:
      print(f"columna:{c} tipo:{df[c].dtype}, largo: max:{df[c].astype(str).str.len().max()}")
      log_buffer += f"columna:{c} tipo:{df[c].dtype}, largo: max:{df[c].astype(str).str.len().max()}\n"
    log_buffer += "</pre>"
    df["publish_date"] = df["publish_date"].dt.strftime('%Y-%m-%d %H:%M:%S.000') 
    df.to_sql("monitor_noticias_url", schema="dsc", con=persefone, if_exists="append")
    persefone.commit()
  else:
    print("no hay noticias nuevas... omitiendo")
    log_buffer += "no hay noticias nuevas ... omitiendo"
    
  persefone.close()
  log_buffer += f"</pre>process ended."
  #NO ENVIAR CORREO, PARA EVITAR SATURAMIENTO, SOLO ENVIAR SI HAY ERRORES
  # mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: URL Capture OK", attach_files=[], message=log_buffer)
  print(log_buffer)
except Exception as e:
  log_buffer += f"</pre>process ended. \n An error has ocurred <pre style='color:red'>{e}</pre>"
  print(e)
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: URL Capture Error", attach_files=[], message=log_buffer)

