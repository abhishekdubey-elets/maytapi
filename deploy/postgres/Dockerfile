# PostgreSQL 16 (Alpine) + pgvector, built from source.
#
# Deliberately stays on the same Alpine/musl base as the original `postgres:16-alpine` image instead of
# switching to the Debian-based `pgvector/pgvector` image: changing the C library under an existing data
# volume changes text collation order and can silently corrupt text indexes.
ARG PG_MAJOR=16
FROM postgres:${PG_MAJOR}-alpine

ARG PGVECTOR_VERSION=0.8.0
RUN set -eux; \
    apk add --no-cache --virtual .build-deps git build-base; \
    git clone --branch "v${PGVECTOR_VERSION}" --depth 1 https://github.com/pgvector/pgvector.git /tmp/pgvector; \
    cd /tmp/pgvector; \
    # with_llvm=no: skip JIT bitcode, so no clang/llvm version pinning against the base image is needed.
    make OPTFLAGS="" with_llvm=no; \
    make install with_llvm=no; \
    cd /; rm -rf /tmp/pgvector; \
    apk del .build-deps
