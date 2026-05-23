#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

sys.path.append("/monitor_noticias/SDK")

import anasac
################ NO BORRAR #######################

import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
import mimetypes
import json
import requests

DIRECT_LINE_BASE_URL = "https://directline.botframework.com/v3/directline"

class DirectLineError(RuntimeError):
    pass

@dataclass
class Conversation:
    conversation_id: str
    token: str
    expires_in: Optional[int] = None
    stream_url: Optional[str] = None

@dataclass
class ActivitiesPage:
    activities: List[Dict[str, Any]]
    watermark: Optional[str]

def _raise_for_status(resp: requests.Response) -> None:
    if 200 <= resp.status_code < 300:
        return
    try:
        body = resp.text
    except Exception:
        body = "<no body>"
    raise DirectLineError(f"DirectLine HTTP {resp.status_code}: {body[:2000]}")

def _auth_headers(secret_or_token: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {secret_or_token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

def create_conversation(agente: str) -> Conversation:
    """
    Crea una conversación Direct Line.
    Input: Nombre del agente sin espacios (AnalizadorNoticiasSimilares).
    Output: Conversation(conversation_id, token, expires_in, stream_url)
    """
    secret = anasac.key_vault.get_value(f"copilot-secret-{agente}")
    url = f"{DIRECT_LINE_BASE_URL}/conversations"
    resp = requests.post(url, headers=_auth_headers(secret), json={})
    _raise_for_status(resp)
    data = resp.json()
    return Conversation(
        conversation_id=data["conversationId"],
        token=data.get("token", ""),
        expires_in=data.get("expires_in"),
        stream_url=data.get("streamUrl"),
    )

def close_conversation(conv: Conversation,user_id: str = "user1",reason: str = "conversation_finished",) -> dict:
    url = f"{DIRECT_LINE_BASE_URL}/conversations/{conv.conversation_id}/activities"

    payload = {"type": "endOfConversation","from": {"id": user_id},"reason": reason,}

    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {conv.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        data=json.dumps(payload).encode("utf-8"),
    )

    _raise_for_status(resp)
    return resp.json()

def generate_token(secret: str, user_id: Optional[str] = None) -> str:
    """
    (Opcional) Genera un token temporal desde el SECRET.
    Útil si NO quieres usar el SECRET en runtime.
    """
    url = f"{DIRECT_LINE_BASE_URL}/tokens/generate"
    payload = {}
    if user_id:
        payload = {"user": {"id": user_id}}

    resp = requests.post(url, headers=_auth_headers(secret), json=payload)
    _raise_for_status(resp)
    data = resp.json()
    token = data.get("token")
    if not token:
        raise DirectLineError(f"No token returned: {data}")
    return token


def send_message(token_or_secret: str,conversation_id: str,text: str,user_id: str = "user1",channel_data: Optional[Dict[str, Any]] = None) -> str:
    """
    Envía un mensaje al bot.
    Retorna activityId (string) del mensaje enviado.
    """
    url = f"{DIRECT_LINE_BASE_URL}/conversations/{conversation_id}/activities"
    activity: Dict[str, Any] = {
        "type": "message",
        "from": {"id": user_id},
        "text": text,
    }
    if channel_data:
        activity["channelData"] = channel_data

    resp = requests.post(url, headers=_auth_headers(token_or_secret), json=activity)
    _raise_for_status(resp)
    data = resp.json()
    activity_id = data.get("id")
    if not activity_id:
        raise DirectLineError(f"No activity id returned: {data}")
    return activity_id


def get_activities(token_or_secret: str,conversation_id: str,watermark: Optional[str] = None) -> ActivitiesPage:
    """
    Lee actividades de la conversación.
    Usa watermark para pedir solo nuevas actividades.
    """
    url = f"{DIRECT_LINE_BASE_URL}/conversations/{conversation_id}/activities"
    params = {}
    if watermark is not None:
        params["watermark"] = watermark

    resp = requests.get(url, headers=_auth_headers(token_or_secret), params=params)
    _raise_for_status(resp)
    data = resp.json()
    return ActivitiesPage(activities=data.get("activities", []),watermark=data.get("watermark"))


def extract_bot_messages(activities: List[Dict[str, Any]],user_id: str = "user1") -> List[str]:
    """
    Filtra textos del bot (type=message y from.id != user_id).
    Devuelve lista de strings.
    """
    out: List[str] = []
    for a in activities:
        if a.get("type") != "message":
            continue
        from_id = (a.get("from") or {}).get("id")
        if from_id and from_id != user_id:
            text = a.get("text")
            if text:
                out.append(text)
    return out


def ask_and_wait_reply(conv: Conversation,text: str,user_id: str = "user1",watermark: Optional[str] = None,timeout_s: int = 300,poll_interval_s: float = 0.8,) -> Tuple[str, Optional[str]]:
    """
    Atajo: envía mensaje y espera respuestas del bot (polling).
    Retorna: (respuesta str del agente, watermark_actualizado)
    """
    send_message(conv.token, conv.conversation_id, text, user_id=user_id)

    start = time.time()
    last_watermark = watermark

    while True:
        page = get_activities(conv.token, conv.conversation_id, watermark=last_watermark)
        last_watermark = page.watermark
        bot_msgs = extract_bot_messages(page.activities, user_id=user_id)

        if bot_msgs:
            return bot_msgs[0], last_watermark

        if time.time() - start >= timeout_s:
            return None, last_watermark

        time.sleep(poll_interval_s)

#--------------------------------------------------
# NO PROBADO
#--------------------------------------------------
def send_file_to_copilot(
    token: str,
    conversation_id: str,
    file_path: str,
    message: str = "Adjunto archivo",
    user_id: str = "user1",
) -> dict:
    """
    1) Sube un archivo a Direct Line
    2) Envía un mensaje al agente con el archivo adjunto

    Requiere:
      - token: token de la conversación (conv.token)
      - conversation_id
    """

    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)

    filename = os.path.basename(file_path)
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

    # ------------------------------------------------------------------
    # 1) Upload del archivo
    # ------------------------------------------------------------------
    upload_url = (
        f"{DIRECT_LINE_BASE_URL}/conversations/"
        f"{conversation_id}/upload"
    )

    with open(file_path, "rb") as f:
        files = {"file": (filename, f, content_type)}
        resp = requests.post(
            upload_url,
            headers={"Authorization": f"Bearer {token}"},
            files=files,
        )

    _raise_for_status(resp)
    upload_info = resp.json()
    # upload_info -> { id, name, type, contentUrl }

    # ------------------------------------------------------------------
    # 2) Enviar mensaje con attachment
    # ------------------------------------------------------------------
    message_url = (
        f"{DIRECT_LINE_BASE_URL}/conversations/"
        f"{conversation_id}/activities"
    )

    payload = {
        "type": "message",
        "from": {"id": user_id},
        "text": message,
        "attachments": [
            {
                "contentType": upload_info.get("type", content_type),
                "contentUrl": upload_info["contentUrl"],
                "name": upload_info.get("name", filename),
            }
        ],
    }

    resp = requests.post(
        message_url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        data=json.dumps(payload).encode("utf-8"),
    )

    _raise_for_status(resp)
    return resp.json()