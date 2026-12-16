FROM golang:1.25-bookworm AS build
ARG MINIO_VERSION=RELEASE.2025-10-15T17-29-55Z
RUN CGO_ENABLED=0 go install -ldflags="-s -w" github.com/minio/minio@${MINIO_VERSION}

FROM debian:bookworm-slim
COPY --from=build /go/bin/minio /usr/local/bin/minio
RUN mkdir -p /data /home/minio && chown 10002:10002 /data /home/minio
ENV HOME=/home/minio MINIO_BROWSER=off
USER 10002:10002
ENTRYPOINT ["minio", "server", "/data"]
