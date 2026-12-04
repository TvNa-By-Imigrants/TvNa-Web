FROM python:3.12-slim

ARG APP_UID=1000
ARG APP_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid "${APP_GID}" tvna \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --no-create-home --shell /usr/sbin/nologin tvna

COPY requirements.lock.txt ./
RUN python -m pip install --no-cache-dir -r requirements.lock.txt

COPY --chown=${APP_UID}:${APP_GID} . .

# Owned by the app user so the production named volume starts writable.
RUN install -d -o "${APP_UID}" -g "${APP_GID}" /app/data/results

USER ${APP_UID}:${APP_GID}

EXPOSE 8765
CMD ["python", "review_app.py"]
