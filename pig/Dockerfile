FROM eclipse-temurin:8-jre-jammy

ARG PIG_VERSION=0.17.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates python3 python3-pymongo \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL https://archive.apache.org/dist/pig/pig-${PIG_VERSION}/pig-${PIG_VERSION}.tar.gz \
      | tar -xz -C /opt \
 && ln -s /opt/pig-${PIG_VERSION} /opt/pig

ENV PIG_HOME=/opt/pig PATH=/opt/pig/bin:$PATH JAVA_HOME=/opt/java/openjdk
WORKDIR /work
COPY batch.pig export.py import_results.py run.sh /opt/batch/
RUN sed -i 's/\r$//' /opt/batch/run.sh && chmod +x /opt/batch/run.sh
CMD ["/opt/batch/run.sh"]
