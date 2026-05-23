#!/bin/bash
app_name=$(cat ./app_name)
docker build . -t $app_name
