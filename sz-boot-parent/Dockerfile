# syntax=docker/dockerfile:1.7
FROM maven:3.9.9-eclipse-temurin-21 AS builder

WORKDIR /workspace
COPY . .

RUN --mount=type=cache,target=/root/.m2 \
    mvn -B -pl sz-service/sz-service-admin -am package -DskipTests && \
    JAR_FILE=$(ls sz-service/sz-service-admin/target/sz-service-admin-*.jar | grep -v '\.original$' | head -n 1) && \
    cp "$JAR_FILE" /workspace/app.jar

FROM eclipse-temurin:21-jre-jammy

ENV TZ=Asia/Shanghai \
    SPRING_PROFILES_ACTIVE=prod \
    JAVA_OPTS="-Xms256m -Xmx768m"

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl tzdata && \
    ln -snf "/usr/share/zoneinfo/$TZ" /etc/localtime && echo "$TZ" > /etc/timezone && \
    rm -rf /var/lib/apt/lists/* && \
    mkdir -p /app/config /app/logs

WORKDIR /app

COPY --from=builder /workspace/app.jar /app/app.jar
COPY config/ /app/config/

VOLUME ["/app/config", "/app/logs"]

EXPOSE 9991

HEALTHCHECK --interval=20s --timeout=5s --start-period=60s --retries=5 \
    CMD curl -fsS http://127.0.0.1:9991/api/actuator/health || exit 1

ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8 -jar /app/app.jar"]
