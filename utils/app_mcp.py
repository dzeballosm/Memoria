#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################

from fastmcp import FastMCP
import requests
from starlette.responses import JSONResponse
from datetime import datetime, timezone
import re
import html
import unicodedata
import json
from typing import Optional, List
from bs4 import BeautifulSoup, Tag
import pandas as pd


mcp = FastMCP("MCP_monitor_noticias")

def _bd_persefone(sql:str):
    persefone = anasac.db_persefone()
    Noticia = pd.read_sql(sql, persefone)
    persefone.close()
    
    return Noticia

# ---------------------------
# Networking
# ---------------------------
def _descargar_pagina_raw(url: str, timeout: int = 15) -> str:
    """
    Descarga el HTML de una URL y lo devuelve como string (sin procesar).
    Lanza excepción si el status no es 2xx.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0 Safari/537.36"
        ),
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.text
# ---------------------------
# Utilidades de limpieza
# ---------------------------
def _clean_text(s: str) -> str:
    """Normaliza espacios y entidades HTML."""
    if not s:
        return ""
    s = html.unescape(s)
    s = unicodedata.normalize("NFKC", s)
    # Normaliza saltos y espacios
    s = s.replace("\r", "\n")
    # Reduce 3+ saltos a 2
    s = re.sub(r"\n{3,}", "\n\n", s)
    # Colapsa espacios múltiples
    s = re.sub(r"[ \t]{2,}", " ", s)
    # Reemplaza espacios alrededor de saltos
    s = re.sub(r" *\n *", "\n", s)
    s = s.strip()
    return s
def _extract_meta(soup: BeautifulSoup, names) -> Optional[str]:
    """Busca en <meta> por property=... o name=... devolviendo content si aparece."""
    for n in names:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if tag and tag.get("content"):
            val = tag.get("content").strip()
            if val:
                return val
    return None
# ---------------------------
# Metadatos
# ---------------------------
def _guess_title(soup: BeautifulSoup) -> Optional[str]:
    title = _extract_meta(soup, ["og:title", "twitter:title"])
    if title:
        return title
    if soup.title and soup.title.string:
        return _clean_text(soup.title.string)
    h1 = soup.find("h1")
    return _clean_text(h1.get_text(" ", strip=True)) if h1 else None
def _guess_publisher(soup: BeautifulSoup) -> Optional[str]:
    publisher = _extract_meta(soup, ["og:site_name", "twitter:site", "publisher", "application-name"])
    if publisher:
        return publisher.lstrip("@")
    author = _extract_meta(soup, ["author"])
    return author
def _guess_published_date(soup: BeautifulSoup) -> Optional[str]:
    """
    Intenta encontrar una fecha de publicación y normaliza a YYYY-MM-DD.
    Si no puede parsear, devuelve None.
    """
    candidates = [
        "article:published_time", "og:published_time", "pubdate", "publish-date",
        "date", "dc.date", "dc.date.issued"
    ]
    raw = _extract_meta(soup, candidates)
    if not raw:
        t = soup.find("time")
        raw = (t.get("datetime") or t.get_text(strip=True)) if t else None
    if not raw:
        return None
    raw = raw.strip()

    # ISO-like
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.date().isoformat()
    except Exception:
        pass

    # Otros formatos frecuentes
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%b %d, %Y",
        "%d %b %Y",
        "%B %d, %Y",
        "%d %B %Y",
    ):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except Exception:
            continue
    return None
# ---------------------------
# Contenido principal (solo texto)
# ---------------------------
def _extraer_contenido_principal(
    html_text: str,
    *,
    max_chars: Optional[int] = 3000,
    min_parrafo_len: int = 20,
) -> str:
    """
    Extrae SOLO encabezados (h1..h6) y párrafos <p> en orden de aparición.
    Devuelve texto plano con saltos de línea dobles entre bloques.

    - max_chars: si se especifica, recorta el resultado a ese máximo (sin cortar a mitad de palabra).
    - min_parrafo_len: descarta párrafos muy cortos (evita “Leer más”, “Publicidad”, etc.)
    """
    soup = BeautifulSoup(html_text, "html.parser")

    # Elimina elementos que suelen meter ruido
    for sel in ["script", "style", "noscript", "iframe", "template", "header", "nav", "footer", "form", "aside"]:
        for tag in soup.find_all(sel):
            tag.decompose()

    bloques = []

    def push(text: str, is_heading: bool) -> None:
        t = _clean_text(text)
        if not t:
            return
        if is_heading:
            # Puedes dejarlo en mayúsculas o tal cual; aquí dejo tal cual para no gritar :)
            bloques.append(t)
        else:
            if len(t) >= min_parrafo_len:
                bloques.append(t)

    # Recorremos el DOM y recogemos H1..H6 y P en el mismo orden
    # Usamos set para headings válidos
    heading_names = {f"h{i}" for i in range(1, 7)}
    for node in (soup.body.descendants if soup.body else soup.descendants):
        if isinstance(node, Tag):
            name = node.name.lower()
            if name in heading_names:
                if node.string or node.get_text(strip=True):
                    push(node.get_text(" ", strip=True), is_heading=True)
            elif name == "p":
                txt = node.get_text(" ", strip=True)
                push(txt, is_heading=False)

    contenido = "\n\n".join(bloques).strip()
    if not contenido:
        return ""

    if max_chars is not None and len(contenido) > max_chars:
        corte = contenido.rfind(" ", 0, max_chars)
        if corte == -1:
            corte = max_chars
        contenido = contenido[:corte].rstrip() + "…"

    return contenido

"""
HERRAMIENTAS

"""
# ---------------------------
# Orquestador: URL -> JSON(str)
# ---------------------------
@mcp.tool
def url_a_noticia_json_str(url: str,*,content_char_limit: int = 20000,language_hint: Optional[str] = None) -> str:
    """
    Descarga la URL, extrae metadatos y contenido principal, y devuelve un JSON (string).
    - content_char_limit: recorta 'content' si supera el límite y marca 'truncated': true.
    - language_hint: si conoces el idioma (e.g., 'es'), pásalo; evita depender de detectores externos.
    """
    retrieved_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    request_timeout = 30
    try:
        html_text = _descargar_pagina_raw(url, timeout=request_timeout)
        soup = BeautifulSoup(html_text, "html.parser")

        title = _guess_title(soup)
        publisher = _guess_publisher(soup)
        published_date = _guess_published_date(soup)
        content = _extraer_contenido_principal(
            html_text,
            max_chars=content_char_limit if content_char_limit and content_char_limit < 30000 else 30000,  # tope interno
            min_parrafo_len=20
        )

        truncated = False
        if content_char_limit and len(content) > content_char_limit:
            content = content[:content_char_limit].rstrip()
            truncated = True

        doc = {
            "source_url": url,
            "retrieved_at": retrieved_at,
            "title": title,
            "publisher": publisher,
            "published_date": published_date,
            "language": language_hint,
            "content": content,
            "content_length": len(content),
            "truncated": truncated
        }
        return json.dumps(doc, ensure_ascii=False)

    except Exception as e:
        error_doc = {
            "source_url": url,
            "retrieved_at": retrieved_at,
            "error": {
                "type": type(e).__name__,
                "message": str(e)
            }
        }
        return json.dumps(error_doc, ensure_ascii=False)

@mcp.tool
def dataframe_con_noticias(i: int = 15):
    """
    Devuelve un DataFrame con i noticias desde la base de datos de mayor a menor

    Cada fila representa una noticia y contiene, entre otras, las siguientes columnas:
    - url: enlace único de la noticia
    - titulo: título de la noticia (puede no estar en español)
    - resumen: resumen del contenido
    - relevancia: explicación textual de la importancia
    - score: puntaje de relevancia (0–100)
    - etiqueta: nivel de importancia (ALTA / MEDIA / BAJA / IRRELEVANTE)
    - fecha_noticia: fecha de publicación

    Uso esperado:
    - Analizar similitud entre noticias
    - Detectar noticias que hablan del mismo evento
    - Seleccionar una noticia principal y agrupar duplicados semánticos
    - No modifica ni escribe en la base de datos
    """
    
    sql = f"SELECT TOP {i} * FROM dsc.monitor_noticias_data WHERE (status = 1 AND score >= 60) ORDER BY score DESC"
    Noticias = _bd_persefone(sql)
    return Noticias

@mcp.tool
def Obtener_contenido(ListUrl: str,*,content_char_limit: int = 20000) -> List[str]:
    """
    Descarga una lista de URLs separadas por (URL) y devuelve
    una lista con solo los contenidos principales de las páginas.
    """
    request_timeout = 30
    urls = [u.strip() for u in ListUrl.split("(URL)") if u.strip()]

    content_return: List[str] = []

    for url in urls:
        try:
            html_text = _descargar_pagina_raw(url, timeout=request_timeout)

            content = _extraer_contenido_principal(
                html_text,
                max_chars=(
                    content_char_limit
                    if content_char_limit and content_char_limit < 30000
                    else 30000
                ),
                min_parrafo_len=20
            )

            if not content:
                content_return.append("")
            else:
                if content_char_limit and len(content) > content_char_limit:
                    content = content[:content_char_limit].rstrip()

                content_return.append(content)

        except Exception:
            content_return.append("")

    return content_return

# ----------------------------
# Comprobacion Funcionamiento
# ----------------------------
@mcp.custom_route("/health", methods=["GET"])
async def health_check(request):
    return JSONResponse({
        "status": "healthy",
        "service": "mcp-server"
    })

@mcp.custom_route("/", methods=["GET"])
async def basic(request):
    return JSONResponse({
        "status": "healthy",
        "service": "mcp-server"
    })


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=3333
    )