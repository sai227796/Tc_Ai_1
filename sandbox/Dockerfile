FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pytest gcc g++ libc6-dev openjdk-17-jdk-headless nodejs && rm -rf /var/lib/apt/lists/*
COPY inside.py /inside.py
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python3","-I","/inside.py"]
