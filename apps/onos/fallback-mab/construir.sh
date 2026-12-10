#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
docker run --rm -v "$here:/app" -v onos-m2:/root/.m2 -w /app \
  maven:3.8.6-eclipse-temurin-11 mvn -B test package
ls -l "$here"/target/fallback-mab-1.1.2.oar
