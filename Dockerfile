FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY manage.py ./
COPY config/ ./config/
COPY core/ ./core/
COPY static/ ./static/
COPY templates/ ./templates/

RUN useradd --create-home --uid 10001 cheapybuild
USER cheapybuild

EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
