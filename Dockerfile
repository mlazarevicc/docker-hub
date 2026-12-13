FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY . .

RUN SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
    python manage.py collectstatic --noinput

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/logs /app/log-shipper-state \
    && chown -R appuser:appuser /app/staticfiles /app/logs /app/log-shipper-state
USER appuser

EXPOSE 8000

CMD ["gunicorn", "dockerhub.wsgi:application", "--bind", "0.0.0.0:8000"]
