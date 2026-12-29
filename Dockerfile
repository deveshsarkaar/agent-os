FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Requirements first so the dependency layer stays cached across app-only
# changes. psycopg[binary] ships a manylinux wheel with libpq bundled, so
# the slim (Debian/glibc) base needs no apt packages for Postgres; the
# import check fails the build instead of the first Postgres boot if the
# wheel ever stops matching this base image.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import psycopg"
COPY app ./app
COPY web ./web
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
