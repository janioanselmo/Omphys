# Official image: FEniCSx + omphys. Used by integration tests and by users on Windows.
#   docker build -f docker/Dockerfile -t omphys .
#   docker run --rm -it -v "$PWD":/work omphys omphys modules
FROM ghcr.io/fenics/dolfinx/dolfinx:stable

WORKDIR /opt/omphys
COPY core ./core
COPY modules ./modules

# Gmsh: use the image's copy when present, otherwise install the wheel.
RUN python3 -c "import gmsh" 2>/dev/null || pip install --no-cache-dir gmsh \
 && pip install --no-cache-dir -e ./core -e ./modules/heat -e ./modules/electric -e ./modules/solid -e ./modules/species -e ./modules/multiphysics

WORKDIR /work
CMD ["omphys", "--help"]
