FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b AS source
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates cmake curl g++ git libexpat1-dev ninja-build && rm -rf /var/lib/apt/lists/*
RUN git init -q /src/geant4 && cd /src/geant4 && \
    git fetch -q --depth 1 https://github.com/Geant4/geant4.git refs/tags/v11.4.3 && \
    git checkout -q --detach FETCH_HEAD && \
    test "$(git rev-parse HEAD)" = 2ee379e6843e55b9c6bbb835d2a2b03cc998fef0
ENV PATH="/opt/geant4/bin:${PATH}"
ENV LD_LIBRARY_PATH="/opt/geant4/lib"
RUN cmake -S /src/geant4 -B /build/toolkit -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/opt/geant4 -DCMAKE_INSTALL_LIBDIR=lib \
    -DGEANT4_BUILD_MULTITHREADED=OFF -DGEANT4_INSTALL_DATA=OFF \
    -DGEANT4_USE_QT=OFF -DGEANT4_USE_OPENGL_X11=OFF -DGEANT4_USE_GDML=OFF

FROM source AS toolkit
ARG BUILD_JOBS=2
RUN cmake --build /build/toolkit --parallel ${BUILD_JOBS} && cmake --install /build/toolkit
RUN geant4-config --install-datasets && geant4-config --check-datasets
RUN cmake -S /src/geant4/examples/basic/B1 -B /build/b1 -G Ninja -DCMAKE_PREFIX_PATH=/opt/geant4 && \
    cmake --build /build/b1 --parallel 2 && \
    printf '/run/initialize\n/run/beamOn 3\n' > /build/b1/smoke.mac && \
    cd /build/b1 && ./exampleB1 smoke.mac > smoke.log && grep -F 'The run is 3 ' smoke.log

FROM toolkit AS application
COPY . /src/e05
RUN cmake -S /src/e05 -B /build/e05 -G Ninja -DCMAKE_PREFIX_PATH=/opt/geant4 && \
    cmake --build /build/e05 --parallel 2 && cmake --install /build/e05
RUN mkdir -p /opt/e05-build && cd /src/e05 && \
    tar --sort=name --mtime=@0 -czf /opt/e05-build/transport-source.tar.gz . && \
    geant4-config --datasets > /opt/e05-build/datasets.txt && \
    geant4-config --check-datasets > /opt/e05-build/installed.txt && \
    cp /src/geant4/cmake/Modules/G4DatasetDefinitions.cmake /opt/e05-build/ && \
    cp /build/toolkit/CMakeCache.txt /opt/e05-build/ && \
    cp /build/b1/smoke.log /opt/e05-build/b1.log && \
    (git -C /src/geant4 rev-parse HEAD && c++ --version && cmake --version && uname -m && \
     du -sk /opt/geant4/share/Geant4*/data && du -sk /opt/geant4) > /opt/e05-build/toolchain.txt
ENTRYPOINT ["cowan_reines_sim"]
