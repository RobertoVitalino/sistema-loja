#!/usr/bin/env bash
# Roda a cada publicação na nuvem
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py check --deploy --fail-level ERROR
python manage.py migrate --no-input
