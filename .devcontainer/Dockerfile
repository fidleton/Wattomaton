FROM mcr.microsoft.com/devcontainers/python:1-3.13-bookworm

RUN rm -f /etc/apt/sources.list.d/yarn*.list \
    && rm -f /etc/apt/trusted.gpg.d/yarn*.gpg \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        ffmpeg \
        libpcap0.8 \
        libturbojpeg0 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && case "$(uname -m)" in \
        x86_64) go2rtc_arch=amd64 ;; \
        aarch64) go2rtc_arch=arm64 ;; \
        armv7l) go2rtc_arch=arm ;; \
        *) echo "Unsupported architecture: $(uname -m)" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "https://github.com/AlexxIT/go2rtc/releases/download/v1.9.14/go2rtc_linux_${go2rtc_arch}" \
        -o /usr/local/bin/go2rtc \
    && chmod 0755 /usr/local/bin/go2rtc
