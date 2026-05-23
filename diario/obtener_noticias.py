#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

sys.path.append("/monitor_noticias/SDK")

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

from anasac import mail
import pandas as pd
import warnings
from sqlalchemy.sql import text
import requests
from simhash import Simhash
import difflib
import duckdb
import re

def similar_title(a, b, threshold=0.8):
    return difflib.SequenceMatcher(None, a, b).ratio() >= threshold

def parse_grupos_confianza_ids(texto: str):
    if not texto:
        return []

    s = texto.strip()

    patron = re.compile(
        r"-Grupo\s*(\d+)\s*:\s*\[(.*?)\]\s*-\s*Confianza\s*:\s*(\d+)",
        re.DOTALL
    )

    grupos = []
    for m in patron.finditer(s):
        grupo_id = int(m.group(1))
        ids_raw = m.group(2).strip()
        confianza = int(m.group(3))

        # extraer todos los números dentro de [...]
        ids = [int(x) for x in re.findall(r"\d+", ids_raw)]

        if len(ids) <= 1:
            continue

        grupos.append({"grupo": grupo_id, "confianza": confianza, "ids": ids})

    return grupos

def hamming(a, b):
    return bin(a ^ b).count("1")

def filtrar_noticias(df):
    if df.empty:
        return df
    
    df_original = len(df)

    # URL Duplicadas
    df = df.drop_duplicates(subset=["url"])

    # Normalización
    df["titulo_norm"] = (
        df["titulo"]
        .fillna("")
        .str.lower()
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )

    df["content_norm"] = (
        df["content"]
        .fillna("")
        .str.lower()
        .str.replace(r"[^\w\s]", "", regex=True)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )

    # Duplicados exactos
    df = df.drop_duplicates(subset=["titulo_norm"])
    df = df.drop_duplicates(subset=["content_norm"])

    # Simhash + buckets
    df["simhash"] = df["content_norm"].apply(lambda x: Simhash(x[:700]).value)
    df["bucket"] = df["simhash"].apply(lambda x: x >> 8)

    indices_a_eliminar = set()

    for _, grupo in df.groupby("bucket"):
        filas = grupo.index.tolist()
        for i in range(len(filas)):
            for j in range(i + 1, len(filas)):
                idx_a = filas[i]
                idx_b = filas[j]

                # Hamming umbral más relajado
                hamming_dist = hamming(df.at[idx_a, "simhash"], df.at[idx_b, "simhash"])
                if hamming_dist <= 8 and similar_title(df.at[idx_a, "titulo_norm"], df.at[idx_b, "titulo_norm"], threshold=0.75):
                    indices_a_eliminar.add(idx_b)


    # Eliminar duplicados detectados
    df = df.drop(index=list(indices_a_eliminar))

    # Limpiar columnas auxiliares
    df = df.drop(columns=["titulo_norm", "content_norm", "simhash", "bucket"])

    print(f"Noticias eliminadas manualmente: {df_original - len(df)} - Quedan: {len(df)}")
    return df.reset_index(drop=True)

def filtro_IA(df: pd.DataFrame) -> pd.DataFrame:
    len_original = len(df)
    if df.empty:
        return df

    conv = create_conversation(agente="AnalizadorNoticiasSimilares")
    try:
        titulos = df["titulo"].fillna("").astype(str).tolist()
        mensaje = "\n".join([f"{i+1}. {t}" for i, t in enumerate(titulos)])

        respuesta, _ = ask_and_wait_reply(conv=conv, text=mensaje, watermark=None)
    
    except Exception as e:
        print("ERROR en filtro IA: ", e)
        close_conversation(conv=conv)
        return df
        

    with open("files/copilot_filtro_TITULOS.txt", "w", encoding="utf-8") as f:
        f.write(str(respuesta))

    grupos = parse_grupos_confianza_ids(respuesta)
    if not grupos:
        print("No se pudo parsear la respuesta")
        return df.reset_index(drop=True)

    # Marca de eliminación (NO borrar aún)
    df = df.copy()
    df["drop_ia"] = False

    # Trabajar SIEMPRE sobre IDs del listado ORIGINAL (1..len_original)
    for g in grupos:
        if g.get("confianza", 0) < 75:
            continue

        ids = g.get("ids", [])
        if not ids or len(ids) < 2:
            continue

        # Nos quedamos con todos menos el primero del grupo
        ids_a_eliminar_1based = ids[1:]

        for id1 in ids_a_eliminar_1based:
            if not isinstance(id1, int):
                continue
        
        if 1 <= id1 <= len_original:
            idx0 = id1 - 1  # 0-based
            df.at[idx0, "drop_ia"] = True
        
        else:
            print(f"ID fuera de rango (1-{len_original}): {id1}")
        
    df_out = df[~df["drop_ia"]].drop(columns=["drop_ia"]).reset_index(drop=True)

    print(f"Noticias eliminadas por IA: {len_original - len(df_out)} - Quedan: {len(df_out)}")
    return df_out

def filtro_IA_resumen(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    df = df.copy().reset_index(drop=True)
    conv = create_conversation(agente="NoticiasDuplicadasReporte")
    print(conv.conversation_id)
    
    try:

        mensaje = "(URL)".join(df['url'].fillna("").astype(str).tolist())
        respuesta, mark = ask_and_wait_reply(conv=conv, text=mensaje, timeout_s=600, watermark=None)
        with open("files/copilot_filtro_CONTENIDO.txt", "a", encoding="utf-8") as f:
            f.write("\n======================================================\n")
            f.write(str(respuesta))
        respuesta, _ = ask_and_wait_reply(conv=conv, text="DAME LOS GRUPOS", timeout_s=600, watermark=mark)
        with open("files/copilot_filtro_CONTENIDO.txt", "a", encoding="utf-8") as f:
            f.write("\n======================================================\n")
            f.write(str(respuesta))

        grupos = parse_grupos_confianza_ids(respuesta) or []
        if not grupos:
            print("No se pudo parsear la respuesta")
            return df

        df["drop_ia"] = False

        for g in grupos:
            if g.get("confianza", 0) < 70:
                continue

            ids = g.get("ids", [])
            if not ids or len(ids) < 2:
                continue

            
            def to_int(x):
                try: return int(x)
                except: return None

            ids_norm = sorted([to_int(i) for i in ids])
            ids_norm = [i for i in ids_norm if i is not None]


            # conservar el primero (menor), eliminar el resto
            for id1 in ids_norm[1:]:
                idx_real = int(id1) - 1
                if 0 <= idx_real < len(df):
                    df.loc[idx_real, "drop_ia"] = True
                else:
                    print("ID Filtro Resumen Fuera de randon:", idx_real)

        df_out = df.loc[~df["drop_ia"]].drop(columns=["drop_ia"]).reset_index(drop=True)

        print(f"Noticias eliminadas por IA resumen: {len(df) - len(df_out)} - Quedan: {len(df_out)}")
        close_conversation(conv)
        return df_out
    
    except Exception as e:
        close_conversation(conv)
        return df    

def normalizar(texto):
    return texto.lower().replace("\n", " ").strip()

def obtenerNoticias_NEWDATA(API_KEY, keywords, sitios_rechazados, page = None):
    try:
        if len(keywords) > 99:
            keywords = keywords[:99]
            if keywords.endswith(" OR "):
                keywords = keywords[:-4]
            elif keywords.endswith(" OR"):
                keywords = keywords[:-3]
            elif keywords.endswith(" O"):
                keywords = keywords[:-2]
            
            keywords += ")"
            
        timeframe=24 # No usar plan gratuito
        sort="relevancy" # options: fetched_at, relevancy
        datatype = "news" # news, blog, multimedia, forum, press_release, review, research, opinion, analysis, podcast.

        url = f"https://newsdata.io/api/1/news?apikey={API_KEY}&q={keywords}&sort={sort}&datatype={datatype}"
        if len(sitios_rechazados) != 0:
            url += f"&exclude_domains={sitios_rechazados}"
        if page is not None:
            url += f"&page={page}"
        headers = {}
        response = requests.get(url, headers=headers, timeout=60)
        response.encoding = 'utf-8'
        if response.status_code == 200:
            data = response.json()
            df = pd.DataFrame(data["results"])
            print(f"NewsData {len(df)} noticias")
            if len(df) == 0:
                return pd.DataFrame()

            df_return = pd.DataFrame(columns=["titulo", "url", "base_site", "publish_date", "country", "content", "API"])
            
            df_return["titulo"] = (df["title"].astype(str).str.slice(0, 1000)if "title" in df.columns else None)
            df_return["url"] = (df["link"].astype(str).str.slice(0, 1000)if "link" in df.columns else None)
            df_return["base_site"] = (df["source_url"].astype(str)if "source_url" in df.columns else None)
            df_return["publish_date"] = pd.to_datetime(df["pubDate"], errors="coerce", utc=True).dt.tz_convert(None)
            df_return["country"] = (df["country"].apply(lambda x: x[0] if isinstance(x, list) and x else None)if "country" in df.columns else None)
            df_return["content"] = (df["description"].astype(str).apply(normalizar).str.slice(0, 500)if "description" in df.columns else None)
            df_return["API"] = "NEWSDATA"

            next_page = data.get("nextPage")
            if next_page is not None:
                next_page_num = int(next_page)  # convertir a int
                if next_page_num <= 4:
                    df_aux = obtenerNoticias_NEWDATA(API_KEY, keywords, sitios_rechazados, page=next_page_num)
                    df_return = pd.concat([df_return, df_aux], ignore_index=True)

            
            #filtrar sitios rechazados
            if len(sitios_rechazados) != 0:
                df_return = df_return[~df_return["base_site"].str.contains(sitios_rechazados, na=False)]
            return df_return
        else:
            return pd.DataFrame()
        
    except Exception as e:
        print("Error NEWSDATA: ", e)
        return pd.DataFrame()

def ObtenerNoticias_GNEWS(API_KEY, keywords, sitios_rechazados):
    try:
        date_from = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=7)
        date_to = pd.Timestamp.now(tz="UTC")
        sortby = "relevance"  # options: publishedAt, relevance
        search_in = "title,description,content" 
        nullable = "image"
        url = f"https://gnews.io/api/v4/search?q={keywords}&apikey={API_KEY}&max=10&from={date_from}&to={date_to}&sortby={sortby}&in={search_in}&nullable={nullable}"
        headers = {}
        response = requests.get(url, headers=headers, timeout=20)
        response.encoding = 'utf-8'
        if response.status_code == 200:
            data = response.json()
            df = pd.DataFrame(data["articles"])
            
            print(f"GNews {len(df)} noticias")
            if len(df) == 0:
                return pd.DataFrame()

            
            df_return = pd.DataFrame(columns=["titulo","url","base_site","publish_date","country", "content", "API"])
            
            df_return["titulo"] = df["title"].astype(str).str.slice(0, 1000) if "title" in df.columns else ""
            df_return["url"] = df["url"].astype(str).str.slice(0, 1000) if "url" in df.columns else ""
            df_return["base_site"] = df["source"].apply(lambda x: x["url"] if "url" in x else None)
            df_return["publish_date"] = pd.to_datetime(df["publishedAt"], errors="coerce", utc=True).dt.tz_convert(None)
            df_return["country"] = df["source"].apply(lambda x: x["country"] if "country" in x else None)
            df_return["content"] = df["content"].astype(str).apply(normalizar).str.slice(0, 500) if "content" in df.columns else ""
            df_return["API"] = "GNEWS"
            
            #filtrar sitios rechazados
            if len(sitios_rechazados) != 0:
                df_return = df_return[~df_return["base_site"].str.contains(sitios_rechazados, na=False)]
            return df_return
        
        else:
            return pd.DataFrame()
    except Exception as e:
        print("Error GNEWS: ", e)
        return pd.DataFrame()

warnings.filterwarnings("ignore")
emails = ["dzeballos@anasac.cl"]

try:
    log_buffer = "<h3>Keywords</h3>"  
    ### APIs KEY ###
    GNEWS_API_KEY = "0b82f345df9c9612ceaa046a4a5c8652"
    #GNEWS_API_KEY = "786a736182122b5099ba6d6802b4301e"
    #NEWSDATA_API_KEY = "pub_5f256b24afb545bc9bce87d8834ce6f1"
    NEWSDATA_API_KEY = "pub_13f1ca6d51384795b41325cd41f24252"
    
    ### LEEMOS LO NECESARIO DESDE PERSEFONE ###
    persefone = anasac.db_persefone()
    keywords = pd.read_sql(text("select * from corp.dsc.monitor_noticias_keywords"), persefone)
    sitios = pd.read_sql(text("select base_url from corp.dsc.monitor_noticias_rejected_sites"), persefone)
    persefone.close()
    
    keywords_rechazados = " OR ".join(keywords.loc[keywords["incluir"] == 0, "keyword"].dropna().astype(str))
    sitios = ",".join(sitios["base_url"].dropna().astype(str))
    URLs_Noticias = pd.DataFrame()
    
    log_buffer += f"Consultando keywords\n<pre>"
    # PROCESO DE CAPTACION DE NOTICIAS ###
    for i, k in keywords[keywords["incluir"] == 1].iterrows():
        keyword = k["keyword"]
        print("-------------------")
        print(f"{i+1}/{len(keywords[keywords['incluir'] == 1])}")
        print(f"keyword: {keyword}")
        
        filtro = f'{keyword} AND NOT ({keywords_rechazados})'
        log_buffer += f"\n------------\nkeyword:{keyword}\n"
        
        Noticias = ObtenerNoticias_GNEWS(GNEWS_API_KEY, filtro, sitios)
        URLs_Noticias = pd.concat([Noticias, URLs_Noticias], ignore_index=True)
        
        Noticias = obtenerNoticias_NEWDATA(NEWSDATA_API_KEY, filtro, sitios)
        URLs_Noticias = pd.concat([Noticias, URLs_Noticias], ignore_index=True)
    
    # URLs_Noticias.to_excel("files/aux.xlsx", index=False)

    # URLs_Noticias = pd.read_excel("files/aux.xlsx")  
    if len(URLs_Noticias) > 0:  
        print("Limpiando las noticias")
        URLs_Noticias = filtrar_noticias(URLs_Noticias)
        URLs_Noticias = filtro_IA(URLs_Noticias)
        
        persefone = anasac.db_persefone()
        url_existing = pd.read_sql(text("select distinct url from corp.dsc.monitor_noticias_data"), persefone)
            
        # --- Normalizar publish_date: sin timezone (arregla Excel + DuckDB) ---
        URLs_Noticias["publish_date"] = pd.to_datetime(URLs_Noticias["publish_date"], errors="coerce")
        if getattr(URLs_Noticias["publish_date"].dt, "tz", None) is not None:
            URLs_Noticias["publish_date"] = URLs_Noticias["publish_date"].dt.tz_convert(None)

        # DuckDB (robusto)
        con = duckdb.connect()
        con.register("URLs_Noticias", URLs_Noticias)
        con.register("url_existing", url_existing)

        df = con.execute("""
            SELECT
                a.titulo,
                a.url,
                '0' AS status,
                CAST(a.publish_date AS DATE) AS fecha_noticia,
                CURRENT_DATE AS actualizacion_status,
                a.base_site AS url_base
            FROM (
                SELECT
                    a.*,
                    ROW_NUMBER() OVER (
                        PARTITION BY a.url
                        ORDER BY a.publish_date DESC
                    ) AS rn
                FROM URLs_Noticias a
                LEFT JOIN url_existing u
                    ON u.url = a.url
                WHERE u.url IS NULL
            ) a
            WHERE a.rn = 1
        """).df()
    
        df_aux = df.copy()
        try:
            df = filtro_IA_resumen(df)
        except Exception as e:
            df = df_aux
            print("ERROR: filtro IA resumen. ", e)
    
        if len(df) > 0:
            print(f"Hay {len(df)} noticias nuevas")
            
            df["fecha_noticia"] = pd.to_datetime(df["fecha_noticia"], errors="coerce").dt.date

            # actualizacion_status -> DATE (hoy UTC)
            df["actualizacion_status"] = pd.Timestamp.utcnow().date()
            df["score"] = 0
            

            df.to_sql("monitor_noticias_data", schema="dsc", con=persefone, if_exists="append", index=False)
            persefone.commit()
        else:
            print("no hay noticias nuevas... omitiendo")
            log_buffer += "no hay noticias nuevas ... omitiendo"
    
    persefone.close()
    
except Exception as e:
  log_buffer += f"</pre>process ended. \n An error has ocurred <pre style='color:red'>{e}</pre>"
  print(f"ERROR: {e}")
  mail.send_mail(receiver_email=emails, subject="Monitor Noticias :: URL Capture Error", attach_files=[], message=log_buffer)
  