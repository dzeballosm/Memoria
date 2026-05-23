# Ejemplo de dockerfile
FROM anasac/docker_analytics

#Rclone (current, el mas nuevo, a veces cambia)
RUN wget -O rclone.deb https://downloads.rclone.org/rclone-current-linux-amd64.deb \
  && apt install -y ./rclone.deb \
  && rm ./rclone.deb \
  && mkdir -p ~/.config/rclone/ \
  && touch  ~/.config/rclone/rclone.conf

RUN apt-get update \
  && apt-get install -y openjdk-17-jre-headless \
  && rm -rf /var/lib/apt/lists/*


# copiar requirements primero (mejor cache)
COPY requirements.txt /tmp/requirements.txt

# instalar dependencias python
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt



# instalar app
RUN mkdir /opt/app
COPY . /opt/app/

WORKDIR /opt/app
CMD ["/bin/sh","./semanal.sh"]

