# syntax=docker/dockerfile:1
# Omphys engine image (ADR 0030, Decision 1): the locked FEM stack (conda-lock.yml, linux-64,
# exact packages) plus the Omphys wheels (not editable, without the desktop GUI) on a minimal
# Debian, `omphys` and `gmsh` on the PATH, non-root user `omphys`. The same tree, exported, is
# the WSL distribution (target `wsl`). Build from the repository root:
#
#   docker build -f docker/Dockerfile -t omphys .
#   docker run --rm -it -v "$PWD":/work omphys omphys modules
#
# By default the wheels are built from this checkout (stage `wheels`). The release workflow
# replaces that stage with the files it uploaded to PyPI (wheels plus requirements.txt from
# docker/export-requirements.sh --no-gui):
#
#   docker build -f docker/Dockerfile --build-context wheels=dist -t omphys:X.Y.Z .
#
# Base images are pinned by digest; Dependabot (docker ecosystem) updates them.

# ---- 1. Omphys wheels and the PyPI dependencies pinned by uv.lock -----------------------------
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS wheel-build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY . .
RUN python scripts/release.py build /dist \
 && sh docker/export-requirements.sh --no-gui /dist/requirements.txt

FROM scratch AS wheels
COPY --from=wheel-build /dist/ /

# ---- 2. The locked conda environment in /opt/omphys -------------------------------------------
FROM mambaorg/micromamba:2.10.0-debian13-slim@sha256:e1476182cd40eb1f7c0cfae4adec9bfd78f3d7f05c61368306abfdc8939c1198 AS env
USER root
COPY conda-lock.yml /tmp/conda-lock.yml
# The licence texts live in each package's info/ folder, which only the package cache keeps:
# copy them into the environment before the cache is removed (ADR 0030, section 5). The cache
# folder is found rather than assumed (micromamba's default has moved between releases).
RUN micromamba create -y -p /opt/omphys -f /tmp/conda-lock.yml \
 && find / -xdev -type d -path '*/info/licenses' -not -path '/opt/omphys/*' \
      -not -path '/proc/*' > /tmp/licence-dirs \
 && echo "licence folders found: $(wc -l < /tmp/licence-dirs), e.g. $(head -n 1 /tmp/licence-dirs)" \
 && while read -r dir; do \
      pkg=$(basename "$(dirname "$(dirname "$dir")")"); \
      mkdir -p "/opt/omphys/share/licenses/conda/$pkg"; \
      cp -r "$dir"/. "/opt/omphys/share/licenses/conda/$pkg/"; \
    done < /tmp/licence-dirs \
 && test "$(wc -l < /tmp/licence-dirs)" -gt 100 \
 && micromamba clean -a -y -f \
 && rm -rf /tmp/licence-dirs /tmp/conda-lock.yml "$MAMBA_ROOT_PREFIX/pkgs" /root/.cache
COPY --from=wheels /requirements.txt /tmp/requirements.txt
COPY --from=wheels /*.whl /tmp/wheels/
# numpy and Gmsh are not in requirements.txt: the conda ones stay. --no-deps everywhere: every
# dependency is either in the lock or pinned with its hash in requirements.txt. The folder of
# the released wheels holds the GUI's too: it is for the desktop, not for the engine.
RUN rm -f /tmp/wheels/omphys_gui-*.whl \
 && /opt/omphys/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
      -r /tmp/requirements.txt \
 && /opt/omphys/bin/python -m pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
 && rm -rf /tmp/requirements.txt /tmp/wheels

# ---- 3. The image: minimal Debian plus /opt/omphys --------------------------------------------
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS image
ARG VERSION=dev
LABEL org.opencontainers.image.title="Omphys" \
      org.opencontainers.image.description="Omphys multiphysics simulator with its locked FEniCSx engine" \
      org.opencontainers.image.source="https://github.com/janioanselmo/Omphys" \
      org.opencontainers.image.documentation="https://janioanselmo.github.io/Omphys/" \
      org.opencontainers.image.licenses="BSD-3-Clause AND GPL-2.0-or-later" \
      io.github.janioanselmo.omphys.licence-inventory="/usr/share/omphys/licences.md" \
      org.opencontainers.image.version="${VERSION}"
COPY --from=env /opt/omphys /opt/omphys
COPY docker/omphys-env.sh /etc/profile.d/omphys.sh
COPY --chmod=755 docker/omphys-entrypoint.sh /usr/local/bin/omphys-entrypoint
COPY docker/licence_inventory.py /usr/share/omphys/licence_inventory.py
# Wrappers so that `omphys` and `gmsh` work from any shell, login or not (`wsl -- omphys`).
RUN for cmd in omphys gmsh mpirun mpiexec; do \
      printf '#!/bin/bash\n. /etc/profile.d/omphys.sh\nexec /opt/omphys/bin/%s "$@"\n' "$cmd" \
        > "/usr/local/bin/$cmd"; \
      chmod 755 "/usr/local/bin/$cmd"; \
    done \
 && echo "${VERSION}" > /usr/share/omphys/version \
 && /opt/omphys/bin/python /usr/share/omphys/licence_inventory.py --version "${VERSION}" \
      > /usr/share/omphys/licences.md \
 && useradd --create-home --uid 1000 --shell /bin/bash omphys \
 && mkdir -p /work && chown omphys:omphys /work
ENV PATH=/opt/omphys/bin:$PATH \
    CONDA_PREFIX=/opt/omphys
USER omphys
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/omphys-entrypoint"]
CMD ["omphys", "--help"]

# ---- 4. The WSL distribution (exported to Omphys-<version>.wsl) -------------------------------
FROM image AS wsl
USER root
COPY docker/wsl/wsl.conf /etc/wsl.conf
COPY docker/wsl/wsl-distribution.conf /etc/wsl-distribution.conf
COPY --chmod=755 docker/wsl/oobe.sh /usr/lib/wsl/omphys-oobe.sh

# The default target is the Docker image.
FROM image
