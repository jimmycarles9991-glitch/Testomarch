# LineageOS snowcastle build environment (Ubuntu 24.04 + Android build deps
# + aarch64 cross gcc for m1n1). The kernel itself uses the tree's clang.
# Build args UID/GID match the host user so artifacts on the mounted volume
# stay host-owned. The ubuntu base already has user `ubuntu` (1000:1000);
# remap it to the requested ids instead of creating a second user.
FROM ubuntu:24.04
ARG UID=1000
ARG GID=1000
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y \
    bc bison build-essential ccache curl flex git git-lfs gnupg gperf imagemagick \
    lib32ncurses-dev lib32z1-dev liblz4-tool libncurses-dev libssl-dev \
    libxml2 libxml2-utils lzop pngcrush rsync squashfs-tools xsltproc zip \
    zlib1g-dev python3 device-tree-compiler xz-utils pkg-config libelf-dev \
    gcc-13-aarch64-linux-gnu g++-13-aarch64-linux-gnu \
    gcc-aarch64-linux-gnu g++-aarch64-linux-gnu \
    binutils-aarch64-linux-gnu sudo \
    && rm -rf /var/lib/apt/lists/*
RUN groupmod -g ${GID} ubuntu || true; \
    usermod -u ${UID} -g ${GID} ubuntu || true; \
    echo "ubuntu ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ubuntu; \
    mkdir -p /home/ubuntu/.cargo/bin; chown -R ${UID}:${GID} /home/ubuntu
USER ubuntu
WORKDIR /work
