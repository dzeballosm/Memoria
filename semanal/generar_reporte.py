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

from anasac import mail
import pandas as pd
from sqlalchemy.sql import text
import requests
import html as html_lib
from datetime import date, timedelta
import time
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import regex as re
from typing import Dict, Any
import io
import requests
from PIL import Image
import language_tool_python
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter


def _build_session():
    s = requests.Session()
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        backoff_factor=1.0,  # 1s, 2s, 4s, 8s...
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "HEAD"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=50, pool_maxsize=50)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s

tool = language_tool_python.LanguageTool("es")
_SESSION = _build_session()

def crop_cover_from_url(path: str, url: str, out_w: int, out_h: int, y_focus: float = 0.5) -> bytes:
    """
    Descarga imagen, la adapta tipo CSS cover a (out_w,out_h) y la recorta.
    y_focus: 0.0 arriba, 0.5 centro, 1.0 abajo (para "bajar" el encuadre)
    Retorna bytes JPEG.
    """
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()

    img = Image.open(io.BytesIO(r.content)).convert("RGB")
    w, h = img.size

    # escala para cubrir
    scale = max(out_w / w, out_h / h)
    nw, nh = int(w * scale + 0.5), int(h * scale + 0.5)
    img = img.resize((nw, nh), Image.LANCZOS)

    # recorte centrado (con foco vertical ajustable)
    left = (nw - out_w) // 2
    max_top = max(0, nh - out_h)
    top = int(max_top * y_focus)  # 0=arriba, 0.5=centro, 1=abajo
    img = img.crop((left, top, left + out_w, top + out_h))

    # exporta JPEG optimizado
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82, optimize=True, progressive=True)
    hero_bytes = out.getvalue()
    with open(path, "wb") as f:
        f.write(hero_bytes)
    return 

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

def parse_resumen(raw: str) -> Dict[str, Any]:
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

    Resumen = extraer(r"-Resumen:\s*(.*?)\n-Titulo:")
    Titulo = extraer(r"-Titulo:\s*(.*?)\n-Categoria:")
    Categoria = extraer(r"-Categoria:\s*(.*?)\n-Icono:")
    Icono = extraer(r"-Icono:\s*(\X)")

    return {"resumen": Resumen, "categoria": Categoria, "icono": Icono, "titulo": Titulo}

def rango_semana(fecha=None):
    MESES = [
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"
    ]

    if fecha is None:
        fecha = date.today()

    fin = fecha
    inicio = fecha - timedelta(days=7)

    if inicio.month == fin.month:
        return f"Del {inicio.day} al {fin.day} de {MESES[fin.month - 1]}"
    else:
        return (
            f"Del {inicio.day} de {MESES[inicio.month - 1]} "
            f"al {fin.day} de {MESES[fin.month - 1]}"
        )

def filtro_IA_resumen(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    df = df.copy().reset_index(drop=True)
    conv = create_conversation(agente="NoticiasDuplicadasReporte")
    print(conv.conversation_id)
    
    try:

        mensaje = "(URL)".join(df['url'].fillna("").astype(str).tolist())
        respuesta, mark = ask_and_wait_reply(conv=conv, text=mensaje, timeout_s=600, watermark=None)
        with open("files/copilot_filtro.txt", "a", encoding="utf-8") as f:
            f.write("\n======================================================\n")
            f.write(str(respuesta))
        respuesta, _ = ask_and_wait_reply(conv=conv, text="DAME LOS GRUPOS", timeout_s=600, watermark=mark)
        with open("files/copilot_filtro.txt", "a", encoding="utf-8") as f:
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
        
    finally:
        close_conversation(conv)
        
    return df_out

def _normaliza_img_url(base_url: str, src: str) -> str | None:
    src = (src or "").strip()
    if not src:
        return None
    low = src.lower()

    # evita data URIs y otros esquemas no descargables por requests
    if low.startswith("data:image/"):
        return None
    if low.startswith(("mailto:", "tel:", "javascript:")):
        return None

    # algunos sitios ponen //cdn.com/img.jpg
    if src.startswith("//"):
        src = "https:" + src

    # convierte relativas a absolutas
    return urljoin(base_url, src)

def obtener_url_imagen(noticia_url: str, timeout=(10, 30)) -> str | None:
    PLACEHOLDER = "https://st2.depositphotos.com/2586633/46477/v/1600/depositphotos_464771766-stock-illustration-no-photo-or-blank-image.jpg"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Connection": "close",
    }

    try:
        r = _SESSION.get(noticia_url, headers=headers, timeout=timeout, allow_redirects=True)
        if r.status_code >= 400:
            return PLACEHOLDER
    except requests.exceptions.RequestException:
        return PLACEHOLDER

    soup = BeautifulSoup(r.text, "html.parser")
    
    try:
        # 1) Open Graph
        for prop in ("og:image:secure_url", "og:image"):
            tag = soup.find("meta", property=prop)
            if tag and tag.get("content"):
                u = _normaliza_img_url(noticia_url, tag["content"])
                if u:
                    return u

        # 2) Twitter Card
        for name in ("twitter:image", "twitter:image:src"):
            tag = soup.find("meta", attrs={"name": name})
            if tag and tag.get("content"):
                u = _normaliza_img_url(noticia_url, tag["content"])
                if u:
                    return u

        # 3) Primera img “real”
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src") or img.get("data-original")
            u = _normaliza_img_url(noticia_url, src)
            if not u:
                continue
            if any(x in u.lower() for x in ("sprite", "logo", "icon", "favicon")):
                continue
            return u
        
    except Exception as e:
        print(f"Error obteniendo imagen de {noticia_url}: {e}")

    return PLACEHOLDER

def esc(x):
    return html_lib.escape("" if x is None else str(x))

def TIPs(noticia: str) -> str:
    if noticia is None or noticia.strip() == "":
        return "<div><\div>"
    
    out = '<tr><td><table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="font-size:13px;line-height:19px;color:#56616b;">'
    for tip in noticia.split("--A--"):
        out += '<tr><td style="width:18px;">✅</td><td>' + esc(tip) + '</td></tr>'
        
    out += "</table></td></tr>"
    
    return out

def agregar_resumen(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    conv = create_conversation(agente="GeneradorResumenCategoria")
    watermark = None    

    rows_out = []

    
    for i, row in df.iterrows():
        print(f"Generando Resumenes {i+1}/{len(df)}")
        url = row["url"]
        
        parsed = {}
        for i in range(3):  # reintentar hasta 3 veces si no se parsea bien
            try:
                aux, watermark = ask_and_wait_reply(conv=conv, text=url, watermark=watermark)
                with open("files/copilot_resumen.txt", "a", encoding="utf-8") as f:
                    f.write("\n======================================================\n")
                    f.write(f"Intento {i} URL: {url}\n")
                    f.write(str(aux))
                
                parsed = parse_resumen(aux) or {}
                if parsed.get("resumen") and parsed.get("categoria") and parsed.get("icono"):
                    break
                
                conv = close_conversation(conv)
                conv = create_conversation(agente="GeneradorResumenCategoria")
                watermark = None  
                if(i == 2):
                    print(f"Error parseando resumen: {aux}")
                print("No se pudo parsear bien la respuesta, reintentando...")
                time.sleep(1.5*(i+1))
            
            except Exception as e:
                print(f"ERROR: {e} - pasando")
        

        out = row.to_dict()
        out["titulo"] = parsed.get("titulo") or "ERROR OBTENER titulo"
        out["resumen"] = parsed.get("resumen") or "ERROR OBTENER RESUMEN"
        out["categoria"] = parsed.get("categoria") or "ERROR OBTENER CATEGORIA"
        out["icono"] = parsed.get("icono") or "*"


        rows_out.append(out)
        close_conversation(conv)

    return pd.DataFrame(rows_out)


try:
    persefone = anasac.db_persefone()
    emails = pd.read_sql(text("SELECT * FROM dsc.monitor_noticias_emails"), persefone)
    fecha = date.today() - timedelta(days=8)

    Noticia = pd.read_sql(
        text("""
            SELECT *
            FROM dsc.monitor_noticias_data
            WHERE status = 1
            AND score >= 60
            AND fecha_noticia >= :fecha
            ORDER BY score DESC
        """),
        persefone,
        params={"fecha": fecha},
    )

    persefone.execute(
        text("""
            UPDATE dsc.monitor_noticias_data
            SET status = 3
            WHERE status = 1
            AND (score < 60 OR fecha_noticia < :fecha)
        """),
        {"fecha": fecha},
    )

    persefone.commit()

    persefone.close()

    if Noticia.empty:
        print("SIN_NOTICIAS")
        raise SystemExit(0)
    
    print("Filtrando Noticias")
    
    TOP = pd.DataFrame()
    vistos = set()

    MAX_ITER = 20
    i = 0

    while len(TOP) < 10 and not Noticia.empty and i < MAX_ITER:
        base = Noticia.head(14)

        Noticia_TOP = filtro_IA_resumen(base)
        if Noticia_TOP is None or len(Noticia_TOP) == 0:
            break

        Noticia_TOP = Noticia_TOP[~Noticia_TOP["ID"].isin(vistos)]

        if len(Noticia_TOP) == 0:
            break

        # 3) tomar sólo lo que falta para llegar a 15
        faltan = 10 - len(TOP)
        to_add = Noticia_TOP.head(faltan)

        TOP = pd.concat([TOP, to_add], ignore_index=True)

        # 4) actualizar vistos y remover del universo
        nuevos_ids = set(to_add["ID"].tolist())
        vistos |= nuevos_ids
        Noticia = Noticia[~Noticia["ID"].isin(vistos)]

        i += 1

    
    if(len(TOP) < 10):
        print(f"ERROR: largo TOP - {len(TOP)}")
    
    print("## Agregando Resumenes")
    
    TOP = agregar_resumen(TOP)
    
    TOP.to_excel("files/top.xlsx")

    # TOP = pd.read_excel("files/top.xlsx")
    
    # TOP 1
    PRIN = TOP.iloc[0].to_dict()
    SEC_A = TOP.iloc[1].to_dict() if len(TOP) > 1 else {}
    SEC_B = TOP.iloc[2].to_dict() if len(TOP) > 2 else {}
    SEC_C = TOP.iloc[3].to_dict() if len(TOP) > 3 else {}
    EXT_1 = TOP.iloc[4].to_dict() if len(TOP) > 4 else {}
    EXT_2 = TOP.iloc[5].to_dict() if len(TOP) > 5 else {}
    EXT_3 = TOP.iloc[6].to_dict() if len(TOP) > 6 else {}
    EXT_4 = TOP.iloc[7].to_dict() if len(TOP) > 7 else {}
    EXT_5 = TOP.iloc[8].to_dict() if len(TOP) > 8 else {}
    EXT_6 = TOP.iloc[9].to_dict() if len(TOP) > 9 else {}
    
    template = open("Plantillas_HTML/GPT_1.html", "r", encoding="utf-8").read()

    print("## Definiendo parametros")
    crop_cover_from_url("/tmp/top1.jpg",obtener_url_imagen(PRIN.get("url", "")), 600, 200)
    crop_cover_from_url("/tmp/top2.jpg",obtener_url_imagen(SEC_A.get("url", "")), 600, 300)
    crop_cover_from_url("/tmp/top3.jpg",obtener_url_imagen(SEC_B.get("url", "")), 600, 300)
    crop_cover_from_url("/tmp/top4.jpg",obtener_url_imagen(SEC_C.get("url", "")), 600, 300)
    
    replacements = {
    "{{WEEK_RANGE}}": rango_semana(),
    "{{TOP1_TITLE}}": esc(PRIN.get("titulo","")),
    "{{TOP1_DATE}}": esc(str(PRIN.get("fecha_noticia",""))),
    "{{TOP1_SUMMARY}}": esc(PRIN.get("resumen","")),
    "{{TOP1_JUSTIFICATION}}": esc(PRIN.get("relevancia","")),
    "{{TOP1_URL}}": esc(PRIN.get("url","")),
    "{{TOP1_SOURCE}}": esc(PRIN.get("url_base","")),
    "{{TOP1_CATEGORY}}": (esc(PRIN.get("icono","")) + " " + esc(PRIN.get("categoria",""))),
    "{{TOP1_REC_1}}": TIPs(PRIN.get("acciones","")),
    
    # "{{TOP2_IMAGE_URL}}": esc(obtener_url_imagen(SEC_A.get("url", ""))),
    "{{TOP2_TITLE}}": esc(SEC_A.get("titulo","")),
    "{{TOP2_DATE}}": esc(str(SEC_A.get("fecha_noticia",""))),
    "{{TOP2_SUMMARY}}": esc(SEC_A.get("resumen", "")),
    "{{TOP2_JUSTIFICATION}}": esc(SEC_A.get("relevancia", "")),
    "{{TOP2_URL}}": esc(SEC_A.get("url","")),
    "{{TOP2_CATEGORY}}": (esc(SEC_A.get("icono","")) + " " + esc(SEC_A.get("categoria",""))),
    
    # "{{TOP3_IMAGE_URL}}": esc(obtener_url_imagen(SEC_B.get("url", ""))),
    "{{TOP3_TITLE}}": esc(SEC_B.get("titulo","")),
    "{{TOP3_DATE}}": esc(str(SEC_B.get("fecha_noticia",""))),
    "{{TOP3_SUMMARY}}": esc(SEC_B.get("resumen", "")),
    "{{TOP3_JUSTIFICATION}}": esc(SEC_B.get("relevancia", "")),
    "{{TOP3_URL}}": esc(SEC_B.get("url","")),
    "{{TOP3_CATEGORY}}": (esc(SEC_B.get("icono","")) + " " + esc(SEC_B.get("categoria",""))),
    
    # "{{TOP4_IMAGE_URL}}": esc(obtener_url_imagen(SEC_C.get("url", ""))),
    "{{TOP4_TITLE}}": esc(SEC_C.get("titulo","")),
    "{{TOP4_DATE}}": esc(str(SEC_C.get("fecha_noticia",""))),
    "{{TOP4_SUMMARY}}": esc(SEC_C.get("resumen","")),
    "{{TOP4_JUSTIFICATION}}": esc(SEC_C.get("relevancia", "")),
    "{{TOP4_URL}}": esc(SEC_C.get("url","")),
    "{{TOP4_CATEGORY}}": (esc(SEC_C.get("icono","")) + " " + esc(SEC_C.get("categoria",""))),
    
    "{{EX1_TITLE}}": esc(EXT_1.get("titulo","")),
    "{{EX1_DATE}}": esc(str(EXT_1.get("fecha_noticia",""))),
    "{{EX1_URL}}": esc(EXT_1.get("url","")),
    "{{EX1_CATEGORY}}": (esc(EXT_1.get("icono","")) + " " + esc(EXT_1.get("categoria",""))),
    
    "{{EX2_TITLE}}": esc(EXT_2.get("titulo","")),
    "{{EX2_DATE}}": esc(str(EXT_2.get("fecha_noticia",""))),
    "{{EX2_URL}}": esc(EXT_2.get("url","")),
    "{{EX2_CATEGORY}}": (esc(EXT_2.get("icono","")) + " " + esc(EXT_2.get("categoria",""))),
    
    "{{EX3_TITLE}}": esc(EXT_3.get("titulo","")),
    "{{EX3_DATE}}": esc(str(EXT_3.get("fecha_noticia",""))),
    "{{EX3_URL}}": esc(EXT_3.get("url","")),
    "{{EX3_CATEGORY}}": (esc(EXT_3.get("icono","")) + " " + esc(EXT_3.get("categoria",""))),
    
    "{{EX4_TITLE}}": esc(EXT_4.get("titulo","")),
    "{{EX4_DATE}}": esc(str(EXT_4.get("fecha_noticia",""))),
    "{{EX4_URL}}": esc(EXT_4.get("url","")),
    "{{EX4_CATEGORY}}": (esc(EXT_4.get("icono","")) + " " + esc(EXT_4.get("categoria",""))),
    
    "{{EX5_TITLE}}": esc(EXT_5.get("titulo","")),
    "{{EX5_DATE}}": esc(str(EXT_5.get("fecha_noticia",""))),
    "{{EX5_URL}}": esc(EXT_5.get("url","")),
    "{{EX5_CATEGORY}}": (esc(EXT_5.get("icono","")) + " " + esc(EXT_5.get("categoria",""))),
    
    "{{EX6_TITLE}}": esc(EXT_6.get("titulo","")),
    "{{EX6_DATE}}": esc(str(EXT_6.get("fecha_noticia",""))),
    "{{EX6_URL}}": esc(EXT_6.get("url","")),
    "{{EX6_CATEGORY}}": (esc(EXT_6.get("icono","")) + " " + esc(EXT_6.get("categoria",""))),

    }

    print("## Generando HTML y Enviando Mail")

    html = template
    for k,v in replacements.items():
        html = html.replace(k, str(v))

    open("files/noticia_render.html","w",encoding="utf-8").write(html)
    
    
    mail.send_mail(receiver_email=emails["emails"].tolist(), subject="Monitor de Tendencias Analítica", attach_files=["/tmp/top1.jpg","/tmp/top2.jpg","/tmp/top3.jpg","/tmp/top4.jpg"], message=html, template_file=None)
    
    print("Marcando Noticias")
    persefone = anasac.db_persefone()
    persefone.execute(text(f"""
                        UPDATE dsc.monitor_noticias_data 
                        SET status = 2 
                        WHERE ID IN ({PRIN["ID"]} , {SEC_A["ID"]} , {SEC_B["ID"]} , {SEC_C["ID"]} , 
                        {EXT_1["ID"]} , {EXT_2["ID"]} , {EXT_3["ID"]} , {EXT_4["ID"]} , {EXT_5["ID"]} , {EXT_6["ID"]})
                        """
                        ))
    
    persefone.execute(text(f"""
                        UPDATE dsc.monitor_noticias_data 
                        SET status = 4 
                        WHERE status = 1
                        """
                        ))
    

    
    persefone.commit()
    persefone.close()
    
    
    

except Exception as e:
    try:
        emails = emails[emails["categoria"] == 0 ]
        mail.send_mail(receiver_email=emails["emails"].tolist(), subject="Error en Generación Reporte Monitor de Noticias", message=str(e))
    except:
        pass
    print("Error:", str(e))