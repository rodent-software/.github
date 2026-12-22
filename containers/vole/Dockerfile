# syntax=docker/dockerfile:1
# Vole server image built from source. The build context is a Vole checkout
# with this directory's entrypoint.sh and vole.toml copied to deploy/docker/.
#
# The base images are pinned by digest so a rebuild compiles with the toolchain
# the release uses. CGO is off, matching the release workflow: the SQLite driver
# is pure Go, so one source tree cross-compiles for both published platforms.

FROM --platform=$BUILDPLATFORM golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e AS build

ARG TARGETOS=linux
ARG TARGETARCH=amd64
ARG VERSION=dev

WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .

RUN CGO_ENABLED=0 GOOS=${TARGETOS} GOARCH=${TARGETARCH} \
    go build -trimpath -ldflags "-s -w -buildid= -X main.version=${VERSION}" \
    -o /out/vole ./cmd/vole

FROM debian:13-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

LABEL org.opencontainers.image.title="Vole" \
      org.opencontainers.image.description="The forge that lives in your Git repo." \
      org.opencontainers.image.source="https://github.com/rodent-software/vole" \
      org.opencontainers.image.licenses="Apache-2.0"

# git is what the server shells out to for every push and clone; curl is the
# health check. Vole is one process with no database server beside it.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

# The same layout the packages install: a service account that owns the instance
# and nothing else, and a state directory under it. Creating the data directory
# in the image is what lets a fresh named volume start out owned by that account.
RUN groupadd --system vole \
    && useradd --system --gid vole --home-dir /var/lib/vole --no-create-home \
        --shell /usr/sbin/nologin --comment "Vole software forge" vole \
    && install -d -o vole -g vole -m 0750 /var/lib/vole /var/lib/vole/data /etc/vole

COPY --from=build /out/vole /usr/bin/vole
COPY deploy/docker/vole.toml /etc/vole/vole.toml
COPY deploy/docker/entrypoint.sh /usr/local/bin/vole-entrypoint
RUN chmod 0755 /usr/local/bin/vole-entrypoint

# Every command in the container finds the instance without being told where it
# is: `docker run --rm <image> admin account list` works.
ENV VOLE_CONFIG=/etc/vole/vole.toml

USER vole

# 2222 is Git over SSH, the only write transport. 8080 is the web interface and
# anonymous clone; put a TLS proxy in front of it, or switch the configuration to
# https_addr and publish 80 and 443 instead.
EXPOSE 2222 8080

VOLUME ["/var/lib/vole"]

ENTRYPOINT ["/usr/local/bin/vole-entrypoint"]
CMD ["serve"]
