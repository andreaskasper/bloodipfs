FROM ubuntu:24.04 AS build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates clang curl git lld
RUN git clone -q --depth 1 --branch v0.0.28 https://github.com/anomalyco/blood /opt/blood \
 && sh /opt/blood/tools/install/install.sh --version 0.0.28
ENV PATH="/root/.blood/bin:${PATH}"
# Empty means x86-64-v3 (Haswell, Zen and newer) or plain arm64. "generic" runs on any CPU.
ARG BLOOD_CPU=
COPY src /src
WORKDIR /src
RUN [ -n "$BLOOD_CPU" ] && export BLOOD_CPU || unset BLOOD_CPU; \
    blood test && blood build --release --lto full --opt 2 -o /bloodipfs
# The binary needs libc and its loader. The certificates are for `fetch` and `announce`.
RUN mkdir -p /out/usr/local/bin /out/etc/ssl/certs /out/data \
 && cp /bloodipfs /out/usr/local/bin/ && ln -s bloodipfs /out/usr/local/bin/bipfs \
 && cp -L /etc/ssl/certs/ca-certificates.crt /out/etc/ssl/certs/ \
 && cp --parents -L $(ldd /bloodipfs | grep -o '/lib[^ ]*') /out/ \
 && chown 65534:65534 /out/data

FROM scratch
LABEL org.opencontainers.image.source=https://github.com/andreaskasper/bloodipfs \
      org.opencontainers.image.description="A small, fast IPFS node" \
      org.opencontainers.image.licenses=MIT
COPY --from=build /out/ /
USER 65534:65534
ENV PATH=/usr/local/bin BLOODIPFS_PATH=/data \
    BIPFS_GATEWAY=0.0.0.0:8080 BIPFS_SWARM=0.0.0.0:4001 BIPFS_API=off
VOLUME /data
EXPOSE 8080/tcp 4001/tcp
ENTRYPOINT ["/usr/local/bin/bloodipfs"]
CMD ["serve"]
