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
from markdownify import markdownify as md
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# optional: BeautifulSoup to extract the main article when available
try:
  from bs4 import BeautifulSoup
  _HAS_BS4 = True
except Exception:
  _HAS_BS4 = False
#API token obtenido desde el key vault
# kv_rrhh = az_key_vault.KeyVaultClient("https://kv-analytics-user.vault.azure.net/")


warnings.filterwarnings("ignore")
emails = ["analytics@anasac.com"]

log_buffer = ""

try:
  #leemos lo necesario desde persefone
  persefone = anasac.db_persefone()
  urls = pd.read_sql(text("select id, url from dsc.monitor_noticias_url where status = 0"), persefone)
  if len(urls) > 0:
    print("extrayendo URL a scrapear")
    log_buffer += f"scrap list: {len(urls)} \n----------\n<pre>"
  
    for i,u in urls.iterrows():
      print(u)
      id = u.id
      url = u.url
      log_buffer += f"----\n url: {url}\n"
      try:
        # Preparar session con retries y headers (reduce overhead y mejora resiliencia)
        session = requests.Session()
        retries = Retry(total=3, backoff_factor=1, status_forcelist=[429,500,502,503,504])
        adapter = HTTPAdapter(max_retries=retries, pool_connections=10, pool_maxsize=10)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        #le indicamos al sitio web que somos un navegador normal... shhh... es solo para aparentar. Algunos sitios bloquean si no es un navegador
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0"}

        # extraer el html del sitio web
        response = session.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        log_buffer += f"status: {response.status_code} elapsed: {response.elapsed.total_seconds():.2f}s size: {len(response.content)} bytes\n"

        # asegurar que exista carpeta files/
        os.makedirs("files", exist_ok=True)

        # decodificar correctamente a texto (requests hace esto en .text)
        html_text = response.text

        # guardar HTML limpio
        with open(f"files/{id}.html", "w", encoding="utf-8") as f:
          f.write(html_text)
          log_buffer += f"HTML: OK\n"

        # intentar extraer el contenido principal (article/main) con BeautifulSoup si está disponible
        def extract_main_html(html):
            if not _HAS_BS4:
                return html
            soup = BeautifulSoup(html, "html.parser")
            # priorizar <article>
            article = soup.find("article")
            if article and article.get_text(strip=True):
                return str(article)
            # luego <main>
            main = soup.find("main")
            if main and main.get_text(strip=True):
                return str(main)
            # buscar el div/section con más texto
            candidates = soup.find_all(["div", "section"], recursive=True)
            best = None
            best_len = 0
            for c in candidates:
                txt = c.get_text(strip=True)
                if txt and len(txt) > best_len:
                    best = c
                    best_len = len(txt)
            if best and best_len > 200:
                return str(best)
            # fallback al body o al html completo
            if soup.body:
                return str(soup.body)
            return html

        main_html = extract_main_html(html_text)

        # convertir noticia a formato markdown (usa markdownify)
        clean_text = md(main_html, heading_style="ATX")

        # guardar markdown completa
        with open(f"files/{id}.md", "w", encoding="utf-8") as f:
          f.write(clean_text)
          log_buffer += f"Markdown: OK\n"

        # crear una versión truncada (preservando palabras) para prompts LLM (opcional)
        def truncate_preserve_words(s, limit=4000, ellipsis="..."):
            if len(s) <= limit:
                return s
            cut = s[: max(0, limit - len(ellipsis)) ]
            idx = cut.rfind("\n")
            if idx <= 0:
                idx = cut.rfind(" ")
            if idx > 0:
                return cut[:idx] + ellipsis
            return cut + ellipsis

        short_md = truncate_preserve_words(clean_text, limit=4000)
        with open(f"files/{id}_short.md", "w", encoding="utf-8") as f:
            f.write(short_md)

        # marcar que fue procesado (usar parámetros para evitar SQL injection)
        persefone.execute(text("UPDATE dsc.monitor_noticias_url set status = 1 where url = :url"), {"url": url})
        persefone.commit()
      except Exception as e:
        log_buffer += f"error: {e}\n"
    log_buffer += f"</pre>process ended."
    mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: URL Extract OK", attach_files=[], message=log_buffer)
  #cerrar conexion
  persefone.close()
except Exception as e:
  log_buffer += f"</pre>process ended. \n An error has ocurred <pre style='color:red'>{e}</pre>"
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: URL Extract Error", attach_files=[], message=log_buffer)


