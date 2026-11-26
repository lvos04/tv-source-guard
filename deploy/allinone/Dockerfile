# syntax=docker/dockerfile:1.7
# Leon TV Source Architect: one image (API + UI + scheduler + FFmpeg), runs as 568:568 (TrueNAS "apps").
#   docker build -f deploy/allinone/Dockerfile -t leon-tv:dev .
# Install as a standard TrueNAS Custom App: one port 30470, one storage /appdata (see deploy/truenas/CUSTOM_APP.md).
ARG PYTHON_IMAGE=mirror.gcr.io/library/python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

FROM ${PYTHON_IMAGE} AS build
WORKDIR /src
COPY apps/api/pyproject.toml ./
COPY apps/api/src ./src
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --prefix=/install .

FROM ${PYTHON_IMAGE}
ARG VERSION=0.1.0
LABEL org.opencontainers.image.title="leon-tv-source-architect" \
      org.opencontainers.image.description="Leon TV Source Architect: local TV source search, recording and archive" \
      org.opencontainers.image.source="https://github.com/lvos04/tv-source-guard" \
      org.opencontainers.image.licenses="GPL-3.0-only" \
      org.opencontainers.image.version="${VERSION}"
# ffmpeg/ffprobe from Debian; no curl/wget/shell tools beyond the base image
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /appdata && chown 568:568 /appdata
COPY --from=build /install /usr/local
ENV LEONTV_DATA_DIR=/appdata LEONTV_PORT=30470 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 568:568
VOLUME ["/appdata"]
EXPOSE 30470
HEALTHCHECK --interval=30s --timeout=8s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:30470/readyz', timeout=5).status == 200 else 1)"]
ENTRYPOINT ["leontv"]
CMD ["serve"]
