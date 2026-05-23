#!/usr/bin/python3
################ NO BORRAR #######################
import os
import sys
  
if not '/opt/lib_anasac' in sys.path:
    sys.path.append('/opt/lib_anasac')

import anasac
################ NO BORRAR #######################

from anasac import mail

try:

    # Ruta de la plantilla
    template_path = "Plantillas_HTML/GPT_1.html"

    print("Leyendo plantilla HTML...")

    with open(template_path, "r", encoding="utf-8") as f:
        html = f.read()

    print("Enviando correo de prueba...")

    mail.send_mail(
        receiver_email=["dzeballos@anasac.cl"],
        subject="DEBUG - Plantilla HTML Noticias",
        message=html,
        template_file=None
    )

    print("Correo enviado correctamente")

except Exception as e:
    print("Error:", str(e))