#!/bin/bash
#hacer imagen
echo exportando imagen
app_name=$(cat ./app_name)
# docker build . -t $app_name
docker save -o $app_name.tar.gz $app_name

#copiar imagen a hera
echo cargando credenciales
hera_user=$(/opt/lib_anasac/anasac/cli_anasac.py api get hera_user)
hera_pass=$(/opt/lib_anasac/anasac/cli_anasac.py api get hera_pass)
hera_ip=$(/opt/lib_anasac/anasac/cli_anasac.py api get hera_ip)

echo copiando a hera
sshpass -p $hera_pass scp $app_name.tar.gz $hera_user@$hera_ip:/home/hera/$app_name.tar.gz

#instalar imagen
echo instalando imagen en hera
# sshpass -p $hera_pass ssh $hera_user@$hera_ip docker load /home/hera/$app_name.tar.gz $app_name
sshpass -p $hera_pass ssh $hera_user@$hera_ip docker load --input /home/hera/$app_name.tar.gz

#limpiar
echo limpiando
rm $app_name.tar.gz
sshpass -p $hera_pass ssh $hera_user@$hera_ip rm /home/hera/$app_name.tar.gz